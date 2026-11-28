"""CoFound Lab — Project Room AI agent.

Two roles in one LangGraph agent:
  * Task Designer  — designs a 1–14 day trial sprint for a team of 2–4 people
  * Project Assistant — shows status, moves/creates tasks, sends reminders

External services (free):
  * Nager.Date  — public holidays of Georgia (no key)
  * Google Sheets via a Google Apps Script web app (sprint board storage + email)
LLM: Groq (free tier), model set by GROQ_MODEL.

Destructive / irreversible actions (delete_task, send_reminder_email) stop the
graph with interrupt() and run only after a human approves.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import requests
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.types import interrupt

TZ = ZoneInfo("Asia/Tbilisi")
DEFAULT_MODEL = "openai/gpt-oss-120b"
NAGER_URL = "https://date.nager.at/api/v3/PublicHolidays/{year}/GE"
HTTP_TIMEOUT = 25


def today() -> date:
    return datetime.now(TZ).date()


# ---------------------------------------------------------------------------
# Storage: Google Sheets through Apps Script, or a local in-memory fallback
# ---------------------------------------------------------------------------
class SheetsStore:
    """Talks to the Apps Script web app (see apps_script/Code.gs)."""

    name = "Google Sheets"

    def __init__(self, url: str, secret: str):
        self.url, self.secret = url, secret

    def _call(self, action: str, **payload) -> Any:
        body = {"secret": self.secret, "action": action, **payload}
        resp = requests.post(self.url, data=json.dumps(body),
                             headers={"Content-Type": "text/plain"},
                             timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as exc:  # HTML error page from Google
            raise RuntimeError("Apps Script-მა JSON არ დააბრუნა. შეამოწმე /exec ბმული და deployment.") from exc
        if not data.get("ok"):
            raise RuntimeError(f"Apps Script error: {data.get('error')}")
        return data.get("result")

    def list(self, sheet: str) -> list[dict]:
        return self._call("list", sheet=sheet)

    def append(self, sheet: str, row: dict) -> dict:
        return self._call("append", sheet=sheet, row=row)

    def update(self, sheet: str, row_id: str, fields: dict) -> dict:
        return self._call("update", sheet=sheet, id=row_id, fields=fields)

    def delete(self, sheet: str, row_id: str) -> dict:
        return self._call("delete", sheet=sheet, id=row_id)

    def send_email(self, to: str, subject: str, body: str) -> dict:
        return self._call("email", to=to, subject=subject, body=body)


class LocalStore:
    """Offline fallback for local testing. Data lives only in this process."""

    name = "Local memory (demo mode, not Google Sheets)"

    def __init__(self):
        self.data: dict[str, list[dict]] = {"Sprints": [], "Tasks": [], "Log": []}
        self.outbox: list[dict] = []

    def list(self, sheet):
        return [dict(r) for r in self.data[sheet]]

    def append(self, sheet, row):
        self.data[sheet].append(dict(row))
        return row

    def update(self, sheet, row_id, fields):
        for r in self.data[sheet]:
            if r["id"] == row_id:
                r.update(fields)
                return r
        raise RuntimeError(f"{row_id} not found")

    def delete(self, sheet, row_id):
        before = len(self.data[sheet])
        self.data[sheet] = [r for r in self.data[sheet] if r["id"] != row_id]
        if len(self.data[sheet]) == before:
            raise RuntimeError(f"{row_id} not found")
        return {"deleted": row_id}

    def send_email(self, to, subject, body):
        self.outbox.append({"to": to, "subject": subject, "body": body})
        return {"sent": False, "note": "demo mode: email stored locally, not sent"}


def make_store() -> SheetsStore | LocalStore:
    url, secret = os.getenv("SHEETS_WEBAPP_URL"), os.getenv("SHEETS_SECRET")
    if url and secret:
        return SheetsStore(url, secret)
    return LocalStore()


STORE: SheetsStore | LocalStore = make_store()


def set_store(store) -> None:
    global STORE
    STORE = store


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
_HOLIDAY_CACHE: dict[int, list[dict]] = {}


def fetch_holidays(year: int) -> list[dict]:
    if year not in _HOLIDAY_CACHE:
        r = requests.get(NAGER_URL.format(year=year), timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        _HOLIDAY_CACHE[year] = [
            {"date": h["date"], "name": h["localName"], "name_en": h["name"]}
            for h in r.json()
        ]
    return _HOLIDAY_CACHE[year]


def holidays_between(start: date, end: date) -> dict[str, str]:
    out = {}
    for y in range(start.year, end.year + 1):
        for h in fetch_holidays(y):
            d = date.fromisoformat(h["date"])
            if start <= d <= end:
                out[h["date"]] = f'{h["name"]} ({h["name_en"]})'
    return out


def parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValueError(f"თარიღი უნდა იყოს YYYY-MM-DD ფორმატში, მივიღე: {value!r}") from exc


def latest_sprint_id() -> str | None:
    sprints = STORE.list("Sprints")
    return sprints[-1]["id"] if sprints else None


def get_sprint(sprint_id: str) -> dict | None:
    return next((s for s in STORE.list("Sprints") if s["id"] == sprint_id), None)


def short_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6].upper()}"


VALID_STATUS = {"todo": "To do", "in_progress": "In progress", "done": "Done"}


# ---------------------------------------------------------------------------
# Tools — external service 1: Nager.Date
# ---------------------------------------------------------------------------
@tool
def get_georgia_holidays(year: int) -> list[dict]:
    """Return official public holidays in Georgia for a year (Nager.Date API).

    Use when the user asks about holidays or days off in Georgia.
    """
    return fetch_holidays(year)


@tool
def get_sprint_calendar(start_date: str, days: int) -> dict:
    """Plan the calendar of a trial sprint before creating it.

    start_date: YYYY-MM-DD, days: sprint length 1–14.
    Returns end date, Georgian public holidays inside the sprint (Nager.Date),
    the stress-moment day (at ~55% of the sprint) and working days.
    ALWAYS call this before create_sprint.
    """
    if not 1 <= days <= 14:
        return {"error": "სპრინტი უნდა იყოს 1–14 დღე."}
    start = parse_date(start_date)
    end = start + timedelta(days=days - 1)
    hol = holidays_between(start, end)
    stress_offset = max(0, round(days * 0.55) - 1)
    stress_day = start + timedelta(days=stress_offset)
    while stress_day.isoformat() in hol and stress_day < end:
        stress_day += timedelta(days=1)
    working = [
        (start + timedelta(days=i)).isoformat() for i in range(days)
        if (start + timedelta(days=i)).isoformat() not in hol
    ]
    return {
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "holidays_in_sprint": hol,
        "stress_moment_date": stress_day.isoformat(),
        "working_days": working,
        "source": "date.nager.at",
    }


# ---------------------------------------------------------------------------
# Tools — external service 2: Google Sheets (board)
# ---------------------------------------------------------------------------
@tool
def create_sprint(name: str, goal: str, start_date: str, days: int,
                  members: list[dict], tasks: list[dict],
                  stress_moment: str) -> dict:
    """Task Designer: save a new trial sprint and put its tasks in the To do column.

    name, goal: short project name and goal (must NOT be the founder's real idea).
    start_date: YYYY-MM-DD; days: 1–14.
    members: 2–4 items like {"name": "Nino", "role": "designer", "skills": "Figma, UX", "hours": "10-20"}.
    tasks: items like {"title": "...", "owner": "<member name>", "due_date": "YYYY-MM-DD", "instruction": "..."}.
        Load must be balanced: task counts per member may differ by at most 1.
    stress_moment: what changes on the stress day (e.g. deadline shortened by 2 days).
    Due dates that fall on a Georgian public holiday are moved to the next working day.
    """
    errors = []
    if not 1 <= days <= 14:
        errors.append("days უნდა იყოს 1–14.")
    if not 2 <= len(members) <= 4:
        errors.append("გუნდში უნდა იყოს 2–4 ადამიანი.")
    names = [m.get("name", "").strip() for m in members]
    for t in tasks:
        if t.get("owner", "").strip() not in names:
            errors.append(f"დავალებას '{t.get('title')}' აქვს უცნობი პასუხისმგებელი: {t.get('owner')}")
    counts = {n: sum(1 for t in tasks if t.get("owner", "").strip() == n) for n in names}
    if counts and max(counts.values()) - min(counts.values()) > 1:
        errors.append(f"დატვირთვა არათანაბარია: {counts}. გადაანაწილე დავალებები.")
    if errors:
        return {"saved": False, "errors": errors}

    cal = get_sprint_calendar.invoke({"start_date": start_date, "days": days})
    start, end = parse_date(cal["start_date"]), parse_date(cal["end_date"])
    holidays = cal["holidays_in_sprint"]
    sprint_id = short_id("S")
    STORE.append("Sprints", {
        "id": sprint_id, "name": name, "goal": goal,
        "start_date": start.isoformat(), "end_date": end.isoformat(),
        "stress_date": cal["stress_moment_date"], "stress_moment": stress_moment,
        "members": json.dumps(members, ensure_ascii=False),
        "created_at": datetime.now(TZ).isoformat(timespec="seconds"),
    })
    saved, moved = [], []
    for t in tasks:
        due = parse_date(t.get("due_date", end.isoformat()))
        due = min(max(due, start), end)
        while due.isoformat() in holidays and due < end:
            moved.append(f"{t['title']}: {due} არის {holidays[due.isoformat()]}")
            due += timedelta(days=1)
        row = {
            "id": short_id("T"), "sprint_id": sprint_id, "title": t["title"],
            "owner": t["owner"].strip(), "status": "todo",
            "due_date": due.isoformat(), "instruction": t.get("instruction", ""),
            "created_at": datetime.now(TZ).isoformat(timespec="seconds"),
        }
        STORE.append("Tasks", row)
        saved.append(row)
    return {"saved": True, "sprint_id": sprint_id, "storage": STORE.name,
            "end_date": end.isoformat(), "stress_moment_date": cal["stress_moment_date"],
            "tasks_created": len(saved), "due_dates_moved_for_holidays": moved,
            "tasks": [{"id": r["id"], "title": r["title"], "owner": r["owner"],
                       "due_date": r["due_date"]} for r in saved]}


@tool
def list_sprints() -> list[dict]:
    """List all saved sprints (id, name, goal, dates, members)."""
    return [{k: s.get(k) for k in ("id", "name", "goal", "start_date", "end_date",
                                    "stress_date", "members")}
            for s in STORE.list("Sprints")]


@tool
def list_tasks(sprint_id: str = "", status: str = "", owner: str = "") -> list[dict]:
    """List tasks on the board. All filters optional.

    sprint_id: defaults to the latest sprint. status: todo | in_progress | done.
    owner: member name.
    """
    sid = sprint_id or latest_sprint_id()
    rows = [t for t in STORE.list("Tasks") if t["sprint_id"] == sid]
    if status:
        rows = [t for t in rows if t["status"] == status]
    if owner:
        rows = [t for t in rows if t["owner"].lower() == owner.lower()]
    return rows


@tool
def project_status(sprint_id: str = "") -> dict:
    """Project Assistant: answer "what is left?" for a sprint.

    Returns progress %, done / remaining / overdue tasks, days left and the
    stress moment. sprint_id defaults to the latest sprint.
    """
    sid = sprint_id or latest_sprint_id()
    sprint = get_sprint(sid) if sid else None
    if not sprint:
        return {"error": "აქტიური სპრინტი ვერ მოიძებნა. ჯერ შექმენი სპრინტი."}
    tasks = [t for t in STORE.list("Tasks") if t["sprint_id"] == sid]
    now = today()
    done = [t for t in tasks if t["status"] == "done"]
    open_ = [t for t in tasks if t["status"] != "done"]
    overdue = [t for t in open_ if parse_date(str(t["due_date"])[:10]) < now]
    start = parse_date(str(sprint["start_date"])[:10])
    end = parse_date(str(sprint["end_date"])[:10])
    stress = parse_date(str(sprint["stress_date"])[:10])
    if now < start:
        phase = f"სპრინტი ჯერ არ დაწყებულა: იწყება {start} ({(start - now).days} დღეში)"
    elif now > end:
        phase = "სპრინტი დასრულდა, რივიუს დროა"
    else:
        phase = f"მიმდინარეობს: დღე {(now - start).days + 1} / {(end - start).days + 1}"
    return {
        "sprint": f'{sprint["name"]} ({sid})', "today": now.isoformat(), "phase": phase,
        "progress_percent": round(100 * len(done) / len(tasks)) if tasks else 0,
        "sprint_days_left": (end - max(now, start)).days + 1 if now <= end else 0,
        "done": [t["title"] for t in done],
        "remaining": [{"id": t["id"], "title": t["title"], "owner": t["owner"],
                       "status": VALID_STATUS.get(t["status"], t["status"]),
                       "due_date": t["due_date"]} for t in open_],
        "overdue": [t["title"] for t in overdue],
        "stress_moment": {"date": stress.isoformat(), "what": sprint["stress_moment"],
                          "active": now >= stress},
        "storage": STORE.name,
    }


@tool
def add_task(title: str, owner: str, due_date: str, instruction: str = "",
             sprint_id: str = "") -> dict:
    """Add one task to the To do column. due_date: YYYY-MM-DD. sprint_id defaults to latest."""
    sid = sprint_id or latest_sprint_id()
    sprint = get_sprint(sid) if sid else None
    if not sprint:
        return {"error": "სპრინტი ვერ მოიძებნა."}
    members = [m["name"] for m in json.loads(sprint["members"])]
    if owner not in members:
        return {"error": f"{owner} ამ გუნდის წევრი არ არის. წევრები: {members}"}
    parse_date(due_date)
    row = {"id": short_id("T"), "sprint_id": sid, "title": title, "owner": owner,
           "status": "todo", "due_date": due_date, "instruction": instruction,
           "created_at": datetime.now(TZ).isoformat(timespec="seconds")}
    STORE.append("Tasks", row)
    return {"added": row, "storage": STORE.name}


@tool
def update_task_status(task_id: str, status: str) -> dict:
    """Move a task between columns. status: todo | in_progress | done."""
    if status not in VALID_STATUS:
        return {"error": f"status უნდა იყოს: {list(VALID_STATUS)}"}
    row = STORE.update("Tasks", task_id, {"status": status})
    return {"updated": task_id, "new_status": VALID_STATUS[status], "row": row}


# ---------------------------------------------------------------------------
# Sensitive tools — stop and ask a human first (interrupt)
# ---------------------------------------------------------------------------
@tool
def delete_task(task_id: str) -> dict:
    """Permanently delete a task from the board. Needs human approval."""
    task = next((t for t in STORE.list("Tasks") if t["id"] == task_id), None)
    if not task:
        return {"error": f"დავალება {task_id} ვერ მოიძებნა."}
    approved = interrupt({
        "action": "delete_task",
        "question": "წავშალო ეს დავალება? ამის დაბრუნება შეუძლებელია.",
        "details": {"id": task_id, "title": task["title"], "owner": task["owner"],
                    "status": VALID_STATUS.get(task["status"]), "due_date": task["due_date"]},
    })
    if not approved:
        return {"deleted": False, "reason": "მომხმარებელმა უარი თქვა. დავალება უცვლელია."}
    STORE.delete("Tasks", task_id)
    return {"deleted": True, "id": task_id, "title": task["title"]}


@tool
def send_reminder_email(to: str, subject: str, body: str) -> dict:
    """Send a deadline / stress-moment reminder email through Google Apps Script.

    Needs human approval. The email is signed by the CoFound Lab assistant,
    never in the name of a team member.
    """
    full_body = body.strip() + "\n\n— CoFound Lab AI ასისტენტი (ავტომატური შეხსენება)"
    approved = interrupt({
        "action": "send_reminder_email",
        "question": "გავაგზავნო ეს იმეილი? გაგზავნილს ვერ დავაბრუნებ.",
        "details": {"to": to, "subject": subject, "body": full_body},
    })
    if not approved:
        return {"sent": False, "reason": "მომხმარებელმა უარი თქვა. იმეილი არ გაიგზავნა."}
    result = STORE.send_email(to, subject, full_body)
    return {"sent": True, "to": to, "result": result}


SAFE_TOOLS = [get_georgia_holidays, get_sprint_calendar, create_sprint, list_sprints,
              list_tasks, project_status, add_task, update_task_status]
SENSITIVE_TOOLS = [delete_task, send_reminder_email]
TOOLS = SAFE_TOOLS + SENSITIVE_TOOLS
TOOLS_BY_NAME = {t.name: t for t in TOOLS}
SENSITIVE_NAMES = {t.name for t in SENSITIVE_TOOLS}


# ---------------------------------------------------------------------------
# Graph
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """შენ ხარ CoFound Lab-ის Project Room-ის AI აგენტი. დღეს არის {today} (თბილისი).
CoFound Lab-ზე დამფუძნებლები პარტნიორის არჩევამდე ერთად მუშაობენ 1–14 დღიან საცდელ სპრინტზე.

შენი ორი როლი:
1) დავალების დიზაინერი: გუნდის (2–4 ადამიანი) როლებისა და უნარების მიხედვით ადგენ საცდელ პროექტს:
   მიზანი, დავალებები (თითოეულს პასუხისმგებელი, ვადა, მოკლე ინსტრუქცია) და ერთი სტრეს-მომენტი.
   - პროექტი არ უნდა ეხებოდეს დამფუძნებლის რეალურ იდეას; შექმენი ნეიტრალური სავარჯიშო პროექტი.
   - ჯერ გამოიძახე get_sprint_calendar, მერე create_sprint. დატვირთვა თანაბარი იყოს.
   - თუ გუნდის წევრები, როლები ან დაწყების თარიღი უცნობია, ჯერ ჰკითხე. არ გამოიგონო ადამიანები.
2) პროექტის ასისტენტი: აჩვენებ რა დასრულდა, რა დარჩა, რა აგვიანდება; ამატებ და გადაადგილებ ბარათებს;
   საჭიროებისას გზავნი შეხსენებას.
   - მესიჯს გუნდის წევრის სახელით არ წერ და დავალებას მის ნაცვლად არ ასრულებ.

წესები:
- მონაცემი აიღე მხოლოდ ინსტრუმენტებიდან. თუ ინსტრუმენტმა შეცდომა დააბრუნა, თქვი პირდაპირ.
- წაშლა და იმეილის გაგზავნა ადამიანის დადასტურებას საჭიროებს, მაგრამ დადასტურებას ტექსტით არ ითხოვ:
  პირდაპირ გამოიძახე delete_task ან send_reminder_email. ინსტრუმენტი თავად გაჩერდება და ადამიანს ჰკითხავს.
  თუ უარი მიიღე, თქვი რომ მოქმედება არ შესრულდა.
- ერთ ნაბიჯზე მაქსიმუმ ერთი წაშლა ან იმეილი.
- უპასუხე ქართულად (თუ მომხმარებელი ინგლისურად წერს, ინგლისურად), მიმართე „შენ“-ით.
  ტონი მეგობრული, მაგრამ საქმიანი: მოკლე წინადადებები.
- არასოდეს გამოიყენო ძახილის ნიშანი (!) და თავაზიანი მრავლობითი ფორმები („თქვენ“, „გსურთ“, „გვაცნობეთ“, „დაგეხმაროთ“).
  სწორია: „გინდა“, „მომწერე“, „დაგეხმარო“.
"""


def build_llm(model: str | None = None):
    from langchain_groq import ChatGroq

    return ChatGroq(
        model=model or os.getenv("GROQ_MODEL", DEFAULT_MODEL),
        temperature=0,
        max_tokens=4096,
        max_retries=6,  # free tier: 429 rate limits are retried with backoff
    )


def build_graph(llm=None, checkpointer=None):
    """Build and compile the agent graph. Pass a fake llm for offline tests."""
    llm = llm or build_llm()
    llm_with_tools = llm.bind_tools(TOOLS)

    def agent(state: MessagesState):
        system = SystemMessage(SYSTEM_PROMPT.format(today=today().isoformat()))
        reply = llm_with_tools.invoke([system] + state["messages"])
        return {"messages": [reply]}

    def tools(state: MessagesState):
        """Run tool calls one by one.

        A sensitive call is run first, because interrupt() restarts this node on
        resume; anything executed before it would run twice. Only one sensitive
        call is allowed per step for the same reason.
        """
        calls = state["messages"][-1].tool_calls
        sensitive = [c for c in calls if c["name"] in SENSITIVE_NAMES]
        safe = [c for c in calls if c["name"] not in SENSITIVE_NAMES]
        ordered = sensitive[:1] + safe
        results = []
        for call in ordered:
            tool_fn = TOOLS_BY_NAME.get(call["name"])
            if tool_fn is None:
                content = {"error": f"unknown tool {call['name']}"}
            else:
                try:
                    content = tool_fn.invoke(call["args"])
                except GraphBubbleUp:  # interrupt() must reach LangGraph
                    raise
                except Exception as exc:  # noqa: BLE001 - surface errors to the LLM
                    content = {"error": f"{type(exc).__name__}: {exc}"}
            results.append(ToolMessage(json.dumps(content, ensure_ascii=False, default=str),
                                       tool_call_id=call["id"], name=call["name"]))
        for call in sensitive[1:]:
            results.append(ToolMessage(
                json.dumps({"skipped": "ერთ ნაბიჯზე მხოლოდ ერთი სენსიტიური მოქმედება. მოითხოვე ცალკე."},
                           ensure_ascii=False),
                tool_call_id=call["id"], name=call["name"]))
        order = {c["id"]: i for i, c in enumerate(calls)}
        results.sort(key=lambda m: order[m.tool_call_id])  # keep the LLM's call order
        return {"messages": results}

    def route(state: MessagesState):
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else END

    g = StateGraph(MessagesState)
    g.add_node("agent", agent)
    g.add_node("tools", tools)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", route, {"tools": "tools", END: END})
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer or InMemorySaver())


def pending_interrupt(graph, config) -> dict | None:
    """Return the interrupt payload if the conversation is waiting for approval."""
    state = graph.get_state(config)
    for task in state.tasks:
        if task.interrupts:
            return task.interrupts[0].value
    return None

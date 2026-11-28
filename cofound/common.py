"""CoFound Lab — shared core for the four agents.

Storage (Google Sheets through Apps Script, or a local fallback), the Nager.Date
holiday helper, the LLM factory and one graph builder used by every agent.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import requests
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, MessagesState, StateGraph

TZ = ZoneInfo("Asia/Tbilisi")
PRIMARY_MODEL = "openai/gpt-oss-120b"
FALLBACK_MODEL = "openai/gpt-oss-20b"
NAGER_URL = "https://date.nager.at/api/v3/PublicHolidays/{year}/GE"
HTTP_TIMEOUT = 25

SHEETS = {
    "Profiles": ["id", "name", "email", "role", "skills", "looking_for", "goal", "hours",
                 "city", "languages", "bio", "interests", "created_at",
                 "user_id", "side", "university", "linkedin", "idea"],
    "Users": ["id", "name", "email", "pass_hash", "salt", "created_at"],
    "Matches": ["id", "from_name", "to_name", "status", "created_at"],
    "Messages": ["id", "match_id", "author", "text", "created_at"],
    "Proposals": ["id", "match_id", "plan", "confirmed_by", "status", "created_at"],
    "Sprints": ["id", "name", "goal", "start_date", "end_date", "stress_date", "stress_moment",
                "members", "created_at", "template"],
    "Tasks": ["id", "sprint_id", "title", "owner", "status", "due_date", "instruction",
              "created_at", "done_at"],
    "Chat": ["id", "sprint_id", "author", "text", "created_at"],
    "Reviews": ["id", "sprint_id", "reviewer", "reviewee", "q1_delivery", "q2_deadlines",
                "q3_change", "q4_conflict", "q5_communication", "q6_skills_fit",
                "q7_continue", "q8_text", "created_at"],
    "Comments": ["id", "review_id", "author", "text", "created_at"],
    "Log": ["time", "action", "detail"],
}

ROLES = ["მარკეტერი", "დიზაინერი", "დეველოპერი", "ბიზნესი / პროდუქტი", "სხვა"]
GOALS = ["მაქვს იდეა", "ვეძებ იდეას", "მინდა გუნდში ჩართვა"]
HOURS = ["5-10", "10-20", "20+"]
STATUS = {"todo": "To do", "in_progress": "In progress", "done": "Done"}


def today() -> date:
    return datetime.now(TZ).date()


def now_iso() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def short_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6].upper()}"


def parse_date(value: str) -> date:
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError as exc:
        raise ValueError(f"თარიღი უნდა იყოს YYYY-MM-DD ფორმატში, მივიღე: {value!r}") from exc


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------
class SheetsStore:
    """Google Sheets through the Apps Script web app (apps_script/Code.gs)."""

    name = "Google Sheets"

    def __init__(self, url: str, secret: str):
        self.url, self.secret = url, secret

    def _call(self, action: str, **payload) -> Any:
        body = {"secret": self.secret, "action": action, **payload}
        resp = requests.post(self.url, data=json.dumps(body),
                             headers={"Content-Type": "text/plain"}, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as exc:
            raise RuntimeError("Apps Script-მა JSON არ დააბრუნა. შეამოწმე /exec ბმული.") from exc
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
    """Offline fallback. Data lives only in this Python process."""

    name = "Local memory (demo mode, not Google Sheets)"
    IMMUTABLE = {"Reviews"}

    def __init__(self):
        self.data: dict[str, list[dict]] = {k: [] for k in SHEETS}
        self.outbox: list[dict] = []

    def list(self, sheet):
        return [dict(r) for r in self.data[sheet]]

    def append(self, sheet, row):
        self.data[sheet].append({h: str(row.get(h, "")) for h in SHEETS[sheet]})
        return row

    def update(self, sheet, row_id, fields):
        if sheet in self.IMMUTABLE:
            raise RuntimeError(f"{sheet} cannot be edited")
        for r in self.data[sheet]:
            if r["id"] == row_id:
                r.update({k: str(v) for k, v in fields.items()})
                return r
        raise RuntimeError(f"{row_id} not found")

    def delete(self, sheet, row_id):
        if sheet in self.IMMUTABLE:
            raise RuntimeError(f"{sheet} cannot be deleted")
        before = len(self.data[sheet])
        self.data[sheet] = [r for r in self.data[sheet] if r["id"] != row_id]
        if len(self.data[sheet]) == before:
            raise RuntimeError(f"{row_id} not found")
        return {"deleted": row_id}

    def send_email(self, to, subject, body):
        self.outbox.append({"to": to, "subject": subject, "body": body})
        return {"sent": False, "note": "demo mode: email stored locally, not sent"}


def make_store():
    url, secret = os.getenv("SHEETS_WEBAPP_URL"), os.getenv("SHEETS_SECRET")
    return SheetsStore(url, secret) if url and secret else LocalStore()


STORE = make_store()


def set_store(store) -> None:
    global STORE
    STORE = store


def get_store():
    return STORE


# ---------------------------------------------------------------------------
# Shared data helpers
# ---------------------------------------------------------------------------
_HOLIDAY_CACHE: dict[int, list[dict]] = {}


def fetch_holidays(year: int) -> list[dict]:
    """Georgian public holidays from Nager.Date (cached)."""
    if year not in _HOLIDAY_CACHE:
        r = requests.get(NAGER_URL.format(year=year), timeout=HTTP_TIMEOUT)
        r.raise_for_status()
        _HOLIDAY_CACHE[year] = [{"date": h["date"], "name": h["localName"], "name_en": h["name"]}
                                for h in r.json()]
    return _HOLIDAY_CACHE[year]


def holidays_between(start: date, end: date) -> dict[str, str]:
    out = {}
    for y in range(start.year, end.year + 1):
        for h in fetch_holidays(y):
            d = date.fromisoformat(h["date"])
            if start <= d <= end:
                out[h["date"]] = f'{h["name"]} ({h["name_en"]})'
    return out


def find_profile(name: str) -> dict | None:
    name = name.strip().lower()
    return next((p for p in STORE.list("Profiles") if p["name"].strip().lower() == name), None)


def latest_sprint_id() -> str | None:
    sprints = STORE.list("Sprints")
    return sprints[-1]["id"] if sprints else None


def get_sprint(sprint_id: str) -> dict | None:
    return next((s for s in STORE.list("Sprints") if s["id"] == sprint_id), None)


def sprint_members(sprint: dict) -> list[str]:
    return [m["name"] for m in json.loads(sprint.get("members") or "[]")]


# ---------------------------------------------------------------------------
# LLM + graph
# ---------------------------------------------------------------------------
def build_llm(model: str | None = None, max_retries: int = 2):
    from langchain_groq import ChatGroq

    return ChatGroq(model=model or os.getenv("GROQ_MODEL", PRIMARY_MODEL), temperature=0,
                    max_tokens=3000, max_retries=max_retries, reasoning_effort="low")


def bind_with_fallback(tools, llm=None):
    """Primary model with tools; on an error (e.g. free-tier 429) fall back to a second model."""
    if llm is not None:
        return llm.bind_tools(tools)
    primary = build_llm().bind_tools(tools)
    fallback_name = os.getenv("GROQ_FALLBACK_MODEL", FALLBACK_MODEL)
    if not fallback_name or fallback_name == os.getenv("GROQ_MODEL", PRIMARY_MODEL):
        return primary
    return primary.with_fallbacks([build_llm(fallback_name, max_retries=4).bind_tools(tools)])


def build_agent_graph(tools, sensitive_names: set[str], system_prompt: str,
                      llm=None, checkpointer=None):
    """agent → tools → agent loop with memory.

    Sensitive tools call interrupt() before acting. They run first in the tools
    node (the node restarts on resume) and only one per step, so nothing runs twice.
    """
    model = bind_with_fallback(tools, llm)
    by_name = {t.name: t for t in tools}

    def agent(state: MessagesState):
        system = SystemMessage(system_prompt.replace("{today}", today().isoformat()))
        return {"messages": [model.invoke([system] + state["messages"])]}

    def run_tools(state: MessagesState):
        calls = state["messages"][-1].tool_calls
        sensitive = [c for c in calls if c["name"] in sensitive_names]
        safe = [c for c in calls if c["name"] not in sensitive_names]
        results = []
        for call in sensitive[:1] + safe:
            fn = by_name.get(call["name"])
            try:
                content = fn.invoke(call["args"]) if fn else {"error": f"unknown tool {call['name']}"}
            except GraphBubbleUp:  # interrupt() must reach LangGraph
                raise
            except Exception as exc:  # noqa: BLE001 - show the error to the LLM
                content = {"error": f"{type(exc).__name__}: {exc}"}
            results.append(ToolMessage(json.dumps(content, ensure_ascii=False, default=str),
                                       tool_call_id=call["id"], name=call["name"]))
        for call in sensitive[1:]:
            results.append(ToolMessage(json.dumps(
                {"skipped": "ერთ ნაბიჯზე მხოლოდ ერთი სენსიტიური მოქმედება. მოითხოვე ცალკე."},
                ensure_ascii=False), tool_call_id=call["id"], name=call["name"]))
        order = {c["id"]: i for i, c in enumerate(calls)}
        results.sort(key=lambda m: order[m.tool_call_id])
        return {"messages": results}

    def route(state: MessagesState):
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else END

    g = StateGraph(MessagesState)
    g.add_node("agent", agent)
    g.add_node("tools", run_tools)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", route, {"tools": "tools", END: END})
    g.add_edge("tools", "agent")
    return g.compile(checkpointer=checkpointer or InMemorySaver())


def pending_interrupt(graph, config) -> dict | None:
    """The interrupt payload if the conversation waits for a human, else None."""
    for task in graph.get_state(config).tasks:
        if task.interrupts:
            return task.interrupts[0].value
    return None


STYLE_RULES = """სტილი:
- უპასუხე მომხმარებლის შეტყობინების ენაზე (ჩვეულებრივ ქართულად), მაშინაც, როცა ინსტრუმენტის შედეგი ინგლისურადაა. მიმართე „შენ“-ით.
- ID-ები (T-..., S-..., M-...) მომხმარებელს არ აჩვენო: დაასახელე დავალების სათაური, პასუხისმგებელი და თარიღი ციფრებით (მაგ. „30.11“).
- წერე მხოლოდ ქართული ან ლათინური ასოებით.
- მოკლე, საქმიანი წინადადებები. არ გამოიყენო ძახილის ნიშანი (!), emoji და ფორმები „თქვენ“, „გსურთ“, „გვაცნობეთ“.
- მონაცემი აიღე მხოლოდ ინსტრუმენტებიდან. არ გამოიგონო ადამიანები, რიცხვები და ფაქტები.
- სენსიტიურ მოქმედებაზე დადასტურებას ტექსტით არ ითხოვ: პირდაპირ გამოიძახე ინსტრუმენტი,
  ის თავად გაჩერდება და ადამიანს ჰკითხავს. უარის შემთხვევაში თქვი, რომ მოქმედება არ შესრულდა.
დღეს არის {today} (თბილისი)."""

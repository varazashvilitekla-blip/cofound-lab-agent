"""Agent 2 — Project Assistant (პროექტის ასისტენტი).

INPUT: a question in chat ("რა დაგვრჩა?", "შეაჯამე ჩატი", "დაგვეხმარე დალაგებაში")
or an uploaded file (CSV/text) to analyse.
PROCESS: read the board, the team chat (only for summaries) or the file → LLM answer;
never writes as a team member and never does a member's task.
OUTPUT: status, chat summary, priorities, file analysis, reminders (sent after approval).
"""

from __future__ import annotations

import csv
import io
import statistics
from datetime import timedelta

from langchain_core.tools import tool
from langgraph.types import interrupt

from cofound.common import (STATUS, STYLE_RULES, build_agent_graph, find_profile, get_sprint,
                            get_store, latest_sprint_id, now_iso, parse_date, short_id,
                            sprint_members, today)


def _sprint_or_error(sprint_id: str):
    sid = sprint_id or latest_sprint_id()
    sprint = get_sprint(sid) if sid else None
    return sid, sprint


@tool
def project_status(sprint_id: str = "") -> dict:
    """Status of a sprint: phase, progress %, done / remaining / overdue tasks, stress moment.
    sprint_id defaults to the latest sprint."""
    sid, sprint = _sprint_or_error(sprint_id)
    if not sprint:
        return {"error": "სპრინტი ვერ მოიძებნა."}
    tasks = [t for t in get_store().list("Tasks") if t["sprint_id"] == sid]
    now = today()
    start, end = parse_date(sprint["start_date"]), parse_date(sprint["end_date"])
    stress = parse_date(sprint["stress_date"])
    if now < start:
        phase = f"ჯერ არ დაწყებულა: იწყება {start} ({(start - now).days} დღეში)"
    elif now > end:
        phase = "დასრულდა, რივიუს დროა"
    else:
        phase = f"მიმდინარეობს: დღე {(now - start).days + 1} / {(end - start).days + 1}"
    done = [t for t in tasks if t["status"] == "done"]
    open_ = [t for t in tasks if t["status"] != "done"]
    return {
        "sprint": f'{sprint["name"]} ({sid})', "today": now.isoformat(), "phase": phase,
        "progress_percent": round(100 * len(done) / len(tasks)) if tasks else 0,
        "done": [t["title"] for t in done],
        "remaining": [{"id": t["id"], "title": t["title"], "owner": t["owner"],
                       "status": STATUS.get(t["status"]), "due_date": t["due_date"]} for t in open_],
        "overdue": [t["title"] for t in open_ if parse_date(t["due_date"]) < now],
        "stress_moment": {"date": stress.isoformat(), "what": sprint["stress_moment"],
                          "active": now >= stress},
    }


@tool
def list_tasks(sprint_id: str = "", status: str = "", owner: str = "") -> list[dict]:
    """Tasks on the board. Filters optional: status todo|in_progress|done, owner name."""
    sid = sprint_id or latest_sprint_id()
    rows = [t for t in get_store().list("Tasks") if t["sprint_id"] == sid]
    if status:
        rows = [t for t in rows if t["status"] == status]
    if owner:
        rows = [t for t in rows if t["owner"].lower() == owner.lower()]
    return rows


@tool
def suggest_priorities(sprint_id: str = "") -> dict:
    """Order open tasks by urgency: overdue first, then nearest deadline, then To do before
    In progress. Returns the ordered list with a reason for each task."""
    sid = sprint_id or latest_sprint_id()
    now = today()
    rows = [t for t in get_store().list("Tasks") if t["sprint_id"] == sid and t["status"] != "done"]
    def key(t):
        due = parse_date(t["due_date"])
        return (due >= now, due, t["status"] != "todo")
    ordered = []
    for t in sorted(rows, key=key):
        days = (parse_date(t["due_date"]) - now).days
        reason = "ვადა გავიდა" if days < 0 else f"ვადამდე {days} დღე"
        ordered.append({"id": t["id"], "title": t["title"], "owner": t["owner"],
                        "status": STATUS.get(t["status"]), "reason": reason})
    return {"priorities": ordered}


@tool
def update_task_status(task_id: str, status: str) -> dict:
    """Move a card between columns. status: todo | in_progress | done.
    Use only when the user (the task's owner) asks; do not finish work for someone."""
    if status not in STATUS:
        return {"error": f"status უნდა იყოს: {list(STATUS)}"}
    fields = {"status": status, "done_at": now_iso() if status == "done" else ""}
    get_store().update("Tasks", task_id, fields)
    return {"updated": task_id, "new_status": STATUS[status]}


@tool
def get_team_chat(sprint_id: str = "", limit: int = 30) -> dict:
    """Read the team chat of a sprint. Use ONLY when the user asks for a chat summary."""
    sid = sprint_id or latest_sprint_id()
    msgs = [m for m in get_store().list("Chat") if m["sprint_id"] == sid][-limit:]
    return {"sprint_id": sid, "count": len(msgs),
            "messages": [{"author": m["author"], "text": m["text"], "time": m["created_at"]}
                         for m in msgs]}


@tool
def analyze_csv(csv_text: str) -> dict:
    """Analyse an uploaded CSV file (e.g. research data): rows, columns, numeric
    statistics and the most common values of text columns. Pass the file content."""
    rows = list(csv.DictReader(io.StringIO(csv_text.strip())))
    if not rows:
        return {"error": "ფაილი ცარიელია ან CSV ფორმატში არ არის."}
    summary = {}
    for col in rows[0].keys():
        values = [r[col].strip() for r in rows if r.get(col) not in (None, "")]
        nums = []
        for v in values:
            try:
                nums.append(float(v.replace(",", ".")))
            except ValueError:
                pass
        if values and len(nums) == len(values):
            summary[col] = {"type": "number", "n": len(nums), "mean": round(statistics.mean(nums), 2),
                            "min": min(nums), "max": max(nums)}
        else:
            counts = {}
            for v in values:
                counts[v] = counts.get(v, 0) + 1
            top = sorted(counts.items(), key=lambda kv: -kv[1])[:5]
            summary[col] = {"type": "text", "n": len(values), "top_values": top}
    return {"rows": len(rows), "columns": list(rows[0].keys()), "summary": summary}


@tool
def find_due_reminders(sprint_id: str = "") -> dict:
    """Find who should get a reminder now: open tasks due within 24 hours, overdue tasks,
    and today's stress moment. Returns suggested recipients; it does not send anything."""
    sid, sprint = _sprint_or_error(sprint_id)
    if not sprint:
        return {"error": "სპრინტი ვერ მოიძებნა."}
    now = today()
    out = []
    for t in get_store().list("Tasks"):
        if t["sprint_id"] != sid or t["status"] == "done":
            continue
        due = parse_date(t["due_date"])
        if due <= now + timedelta(days=1):
            p = find_profile(t["owner"]) or {}
            out.append({"to_name": t["owner"], "to_email": p.get("email", ""), "task": t["title"],
                        "due_date": t["due_date"], "overdue": due < now})
    stress = {"today": parse_date(sprint["stress_date"]) == now, "what": sprint["stress_moment"],
              "members": sprint_members(sprint)}
    return {"task_reminders": out, "stress_moment": stress}


@tool
def send_reminder_email(to: str, subject: str, body: str) -> dict:
    """Send a reminder email (Google Apps Script). Needs human approval.
    The email is signed by the CoFound Lab assistant, never in a member's name."""
    full = body.strip() + "\n\n— CoFound Lab AI ასისტენტი (ავტომატური შეხსენება)"
    approved = interrupt({"action": "send_reminder_email",
                          "question": "გავაგზავნო ეს იმეილი? გაგზავნილს ვერ დავაბრუნებ.",
                          "details": {"to": to, "subject": subject, "body": full}})
    if not approved:
        return {"sent": False, "reason": "მომხმარებელმა უარი თქვა. იმეილი არ გაიგზავნა."}
    return {"sent": True, "to": to, "result": get_store().send_email(to, subject, full)}


@tool
def delete_task(task_id: str) -> dict:
    """Permanently delete a card from the board. Needs human approval."""
    task = next((t for t in get_store().list("Tasks") if t["id"] == task_id), None)
    if not task:
        return {"error": f"დავალება {task_id} ვერ მოიძებნა."}
    approved = interrupt({"action": "delete_task",
                          "question": "წავშალო ეს დავალება? ამის დაბრუნება შეუძლებელია.",
                          "details": {k: task[k] for k in ("id", "title", "owner", "due_date")}})
    if not approved:
        return {"deleted": False, "reason": "მომხმარებელმა უარი თქვა. დავალება უცვლელია."}
    get_store().delete("Tasks", task_id)
    return {"deleted": True, "id": task_id, "title": task["title"]}


def post_chat_message(sprint_id: str, author: str, text: str) -> dict:
    """Used by the website when a member writes in the team chat (not an agent tool)."""
    row = {"id": short_id("M"), "sprint_id": sprint_id, "author": author, "text": text,
           "created_at": now_iso()}
    get_store().append("Chat", row)
    return row


TOOLS = [project_status, list_tasks, suggest_priorities, update_task_status, get_team_chat,
         analyze_csv, find_due_reminders, send_reminder_email, delete_task]
SENSITIVE = {"send_reminder_email", "delete_task"}

SYSTEM_PROMPT = """შენ ხარ CoFound Lab-ის Project Room-ის ასისტენტი (ორგანიზატორი).
ჯერ ამოიცანი თხოვნის ტიპი: სტატუსი, ჩატის შეჯამება, დალაგება, ფაილის ანალიზი თუ შეხსენება.
- სტატუსი: project_status. დალაგება: suggest_priorities.
- „ვის რა ვადა აქვს“, „რა დარჩა“, კონკრეტული დავალება: list_tasks (ვადები იქ წერია).
- ჩატის შეჯამება: get_team_chat (მხოლოდ ამ დროს კითხულობ ჩატს).
- ფაილი: analyze_csv, მერე მოკლე დასკვნა.
- შეხსენება: find_due_reminders, მერე send_reminder_email თითოეულზე ცალკე.
შეზღუდვები: გუნდის წევრის სახელით მესიჯს არ წერ და დავალებას მის ნაცვლად არ ასრულებ.
ბარათს მხოლოდ მაშინ გადაადგილებ, როცა მომხმარებელი პირდაპირ გთხოვს.
- მომხმარებელს დავალების ID-ს არასოდეს ჰკითხო: ჯერ list_tasks და დავალება იპოვე სათაურით ან პასუხისმგებლით. „ჩემი“ = კონტექსტში მითითებული ადამიანი.
""" + STYLE_RULES


def build_graph(llm=None, checkpointer=None):
    return build_agent_graph(TOOLS, SENSITIVE, SYSTEM_PROMPT, llm, checkpointer)

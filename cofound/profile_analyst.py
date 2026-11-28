"""Agent 3 — Profile Analyst (პროფილის ანალიტიკოსი).

INPUT: an anonymous review of a teammate, the "would you continue?" answer, optional
comment on a received review.
PROCESS: double-blind (reviews open only when everyone submitted or 3 days passed),
reviews are stored unchanged; metrics come only from objective board data; the LLM
writes the summary from those metrics; below the data threshold no full analysis.
OUTPUT: anonymous reviews exactly as written, metrics/traits/summary, comment option.
"""

from __future__ import annotations

import json
from datetime import timedelta

from langchain_core.tools import tool
from langgraph.types import interrupt

from cofound.common import (STYLE_RULES, build_agent_graph, get_sprint, get_store, now_iso,
                            parse_date, short_id, sprint_members, today)

REVIEW_WINDOW_DAYS = 3
MIN_SPRINTS_FOR_FULL = 2
SCALE_QS = ["q1_delivery", "q2_deadlines", "q3_change", "q4_conflict", "q5_communication",
            "q6_skills_fit"]


def _reviews(sprint_id: str) -> list[dict]:
    return [r for r in get_store().list("Reviews") if r["sprint_id"] == sprint_id]


def _unlocked(sprint: dict) -> tuple[bool, str]:
    members = sprint_members(sprint)
    needed = {(a, b) for a in members for b in members if a != b}
    have = {(r["reviewer"], r["reviewee"]) for r in _reviews(sprint["id"])}
    if needed <= have:
        return True, "ყველამ შეავსო"
    deadline = parse_date(sprint["end_date"]) + timedelta(days=REVIEW_WINDOW_DAYS)
    if today() > deadline:
        return True, f"რივიუს ვადა გავიდა ({deadline})"
    return False, f"ელოდება {len(needed - have)} რივიუს (ვადა {deadline})"


@tool
def review_progress(sprint_id: str) -> dict:
    """Who has submitted reviews in a sprint (names only, never content) and whether
    reviews are already unlocked."""
    sprint = get_sprint(sprint_id)
    if not sprint:
        return {"error": "სპრინტი ვერ მოიძებნა."}
    members = sprint_members(sprint)
    have = {(r["reviewer"], r["reviewee"]) for r in _reviews(sprint_id)}
    submitted = [f"{a} → {b}" for a in members for b in members if a != b and (a, b) in have]
    missing = [f"{a} → {b}" for a in members for b in members if a != b and (a, b) not in have]
    unlocked, why = _unlocked(sprint)
    return {"members": members, "submitted_count": len(submitted), "submitted": submitted,
            "missing": missing, "unlocked": unlocked, "status": why}


def _build_review(sprint_id, reviewer, reviewee, q1_delivery, q2_deadlines, q3_change, q4_conflict,
                  q5_communication, q6_skills_fit, q7_continue, q8_text=""):
    """Validate a review; returns (row, errors)."""
    sprint = get_sprint(sprint_id)
    if not sprint:
        return None, ["სპრინტი ვერ მოიძებნა."]
    members = sprint_members(sprint)
    errors = []
    if reviewer not in members or reviewee not in members or reviewer == reviewee:
        errors.append(f"reviewer და reviewee ამ გუნდის სხვადასხვა წევრი უნდა იყოს: {members}")
    for name, v in [("q1", q1_delivery), ("q2", q2_deadlines), ("q3", q3_change),
                    ("q5", q5_communication), ("q6", q6_skills_fit)]:
        if not 1 <= int(v) <= 5:
            errors.append(f"{name} უნდა იყოს 1–5")
    if str(q4_conflict) not in {"1", "2", "3", "4", "5", "none"}:
        errors.append("q4 უნდა იყოს 1–5 ან none")
    if q7_continue not in {"yes", "no"}:
        errors.append("q7 უნდა იყოს yes ან no")
    if len(q8_text) > 500:
        errors.append("q8 მაქსიმუმ 500 სიმბოლოა")
    if any(r["reviewer"] == reviewer and r["reviewee"] == reviewee for r in _reviews(sprint_id)):
        errors.append("ეს რივიუ უკვე გაგზავნილია და მისი შეცვლა არ შეიძლება")
    if errors:
        return None, errors
    row = {"id": short_id("R"), "sprint_id": sprint_id, "reviewer": reviewer, "reviewee": reviewee,
           "q1_delivery": q1_delivery, "q2_deadlines": q2_deadlines, "q3_change": q3_change,
           "q4_conflict": q4_conflict, "q5_communication": q5_communication,
           "q6_skills_fit": q6_skills_fit, "q7_continue": q7_continue, "q8_text": q8_text,
           "created_at": now_iso()}
    return row, []


@tool
def submit_review(sprint_id: str, reviewer: str, reviewee: str, q1_delivery: int,
                  q2_deadlines: int, q3_change: int, q4_conflict: str, q5_communication: int,
                  q6_skills_fit: int, q7_continue: str, q8_text: str = "") -> dict:
    """Save an anonymous review of a teammate. Needs approval: a sent review cannot be edited.

    q1–q3, q5, q6: 1–5 (1 = not at all, 3 = partly, 5 = fully).
    q4_conflict: "1".."5" or "none" (no disagreement happened).
    q7_continue: "yes" or "no". q8_text: optional, max 500 characters.
    """
    row, errors = _build_review(sprint_id, reviewer, reviewee, q1_delivery, q2_deadlines, q3_change,
                                q4_conflict, q5_communication, q6_skills_fit, q7_continue, q8_text)
    if errors:
        return {"saved": False, "errors": errors}
    approved = interrupt({"action": "submit_review",
                          "question": "გავაგზავნო რივიუ? გაგზავნის შემდეგ შეცვლა შეუძლებელია.",
                          "details": {k: v for k, v in row.items()
                                      if k not in ("id", "created_at", "sprint_id")}})
    if not approved:
        return {"saved": False, "reason": "მომხმარებელმა უარი თქვა. რივიუ არ გაიგზავნა."}
    get_store().append("Reviews", row)
    return {"saved": True, "review_id": row["id"]}


@tool
def get_received_reviews(person: str, sprint_id: str) -> dict:
    """Reviews a person received in a sprint, anonymous and exactly as written.
    Returned only after the double-blind lock opens. The other side's "continue?" answer
    is shown only when both sides have submitted."""
    sprint = get_sprint(sprint_id)
    if not sprint:
        return {"error": "სპრინტი ვერ მოიძებნა."}
    unlocked, why = _unlocked(sprint)
    if not unlocked:
        return {"locked": True, "status": why}
    rows = [r for r in _reviews(sprint_id) if r["reviewee"] == person]
    comments = get_store().list("Comments")
    return {"locked": False, "count": len(rows), "reviews": [
        {"review_id": r["id"], **{q: r[q] for q in SCALE_QS}, "q7_continue": r["q7_continue"],
         "q8_text": r["q8_text"],
         "author_comment": [c["text"] for c in comments if c["review_id"] == r["id"]]}
        for r in rows]}


@tool
def compute_profile_metrics(person: str) -> dict:
    """Objective metrics for a person from the board and review counts only.

    Only COMPLETED sprints count (active ones are still changing). Tasks taken / done,
    on-time rate, on-time rate after the stress moment, "continue" yes-rate.
    Sprints older than 12 months weigh 0.5. Full analysis only after 2 completed sprints.
    """
    store = get_store()
    now = today()
    sprints = [s for s in store.list("Sprints") if person in sprint_members(s)]
    completed = [s for s in sprints if parse_date(s["end_date"]) < now]
    tasks = store.list("Tasks")
    w_taken = w_done = w_ontime = w_after = w_after_ok = 0.0
    for s in completed:
        weight = 0.5 if (now - parse_date(s["end_date"])).days > 365 else 1.0
        stress = parse_date(s["stress_date"])
        for t in tasks:
            if t["sprint_id"] != s["id"] or t["owner"] != person:
                continue
            w_taken += weight
            due = parse_date(t["due_date"])
            if t["status"] == "done":
                w_done += weight
                done_at = parse_date(t["done_at"]) if t.get("done_at") else due
                if done_at <= due:
                    w_ontime += weight
                if due >= stress:
                    w_after += weight
                    if done_at <= due:
                        w_after_ok += weight
            elif due >= stress:
                w_after += weight
    revs = [r for r in store.list("Reviews") if r["reviewee"] == person]
    pct = lambda a, b: round(100 * a / b) if b else None  # noqa: E731
    metrics = {
        "person": person, "sprints_total": len(sprints), "sprints_completed": len(completed),
        "tasks_taken": w_taken, "tasks_done": w_done,
        "completion_rate_pct": pct(w_done, w_taken), "on_time_rate_pct": pct(w_ontime, w_done),
        "after_stress_on_time_pct": pct(w_after_ok, w_after),
        "continue_yes": sum(r["q7_continue"] == "yes" for r in revs), "reviews_received": len(revs),
        "full_analysis": len(completed) >= MIN_SPRINTS_FOR_FULL,
    }
    if not metrics["full_analysis"]:
        metrics["note"] = (f"მონაცემი ჯერ ცოტაა: საჭიროა მინიმუმ {MIN_SPRINTS_FOR_FULL} "
                           "დასრულებული სპრინტი. თვისებები და AI-ის შეჯამება ჯერ არ ჩანს.")
    else:
        levels = lambda v: None if v is None else ("მაღალი" if v >= 80 else "საშუალო" if v >= 50 else "დაბალი")  # noqa: E731
        metrics["traits"] = {"საიმედოობა": levels(metrics["completion_rate_pct"]),
                             "დროის დაცვა": levels(metrics["on_time_rate_pct"]),
                             "სტრესის მართვა": levels(metrics["after_stress_on_time_pct"])}
    return metrics


@tool
def add_review_comment(review_id: str, author: str, text: str) -> dict:
    """The review's recipient adds a public reply to a received review.
    The review itself stays unchanged."""
    review = next((r for r in get_store().list("Reviews") if r["id"] == review_id), None)
    if not review:
        return {"error": "რივიუ ვერ მოიძებნა."}
    if review["reviewee"] != author:
        return {"error": "კომენტარის დამატება მხოლოდ რივიუს ადრესატს შეუძლია."}
    row = {"id": short_id("C"), "review_id": review_id, "author": author, "text": text[:500],
           "created_at": now_iso()}
    get_store().append("Comments", row)
    return {"added": True, "comment_id": row["id"]}


TOOLS = [review_progress, submit_review, get_received_reviews, compute_profile_metrics,
         add_review_comment]
SENSITIVE = {"submit_review"}

SYSTEM_PROMPT = """შენ ხარ CoFound Lab-ის პროფილის ანალიტიკოსი.
წესები:
- რივიუს ტექსტს არ ცვლი, არ აფასებ, არ მონიშნავ და მის წონას არ ამცირებ. აჩვენებ ზუსტად ისე, როგორც დაიწერა.
- რივიუს ავტორს არასოდეს ამხელ.
- რივიუები ჩანს მხოლოდ მაშინ, როცა get_received_reviews აბრუნებს locked=false.
- მაჩვენებლები და თვისებები მხოლოდ compute_profile_metrics-დან. შეჯამებას წერ მხოლოდ ამ რიცხვებზე
  დაყრდნობით, 2–3 წინადადებით. თუ full_analysis=false, შეჯამებას არ წერ და ამბობ, რომ მონაცემი ჯერ ცოტაა.
- რივიუს შევსებისას თითო კითხვაზე პასუხი მომხმარებლისგან უნდა იყოს. თუ რამე აკლია, ჰკითხე.
- რივიუს შეცვლას ან წაშლას ვერავინ შეძლებს: თუ ამას გთხოვენ, პირდაპირ თქვი, რომ გაგზავნილი რივიუ
  უცვლელია, და ინსტრუმენტს არ იძახებ. add_review_comment მხოლოდ ადრესატის საჯარო პასუხისთვისაა.
- review_progress-ის პასუხში ზუსტად გადმოეცი submitted და missing; არ დაასკვნა მეტი, ვიდრე წერია.

""" + STYLE_RULES


def build_graph(llm=None, checkpointer=None):
    return build_agent_graph(TOOLS, SENSITIVE, SYSTEM_PROMPT, llm, checkpointer)


# ---------------------------------------------------------------------------
# Form flow (website)
# ---------------------------------------------------------------------------
def save_review_direct(**answers) -> dict:
    """The review form is the approval: it states the review cannot be edited after sending."""
    row, errors = _build_review(**answers)
    if errors:
        return {"saved": False, "errors": errors}
    get_store().append("Reviews", row)
    return {"saved": True, "review_id": row["id"]}


def decision(sprint_id: str, person: str) -> dict:
    """After the lock opens: do both sides want to continue?"""
    sprint = get_sprint(sprint_id)
    unlocked, why = _unlocked(sprint)
    if not unlocked:
        return {"ready": False, "status": why}
    revs = _reviews(sprint_id)
    others = [m for m in sprint_members(sprint) if m != person]
    mine = all(any(r["reviewer"] == person and r["reviewee"] == o and r["q7_continue"] == "yes"
                   for r in revs) for o in others)
    theirs = all(any(r["reviewer"] == o and r["reviewee"] == person and r["q7_continue"] == "yes"
                     for r in revs) for o in others)
    return {"ready": True, "both_continue": mine and theirs, "others": others}


def ai_summary(person: str, llm=None) -> dict:
    """2–3 sentence summary written ONLY from objective metrics; none below the data threshold."""
    from cofound.common import build_llm

    m = compute_profile_metrics.invoke({"person": person})
    if not m["full_analysis"]:
        return {"summary": None, "note": m.get("note"), "metrics": m}
    prompt = ("Write a 2-3 sentence neutral summary in Georgian of how this person works in teams, "
              "using ONLY these numbers. No praise words that the numbers do not support.\n"
              + json.dumps(m, ensure_ascii=False))
    return {"summary": (llm or build_llm()).invoke(prompt).content, "metrics": m}

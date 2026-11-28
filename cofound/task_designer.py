"""Agent 1 — Task Designer (დავალების დიზაინერი).

INPUT: team member names (profiles must exist), optional interest area and length.
PROCESS: profiles → template library → LLM plan → stress moment → balance/deadline
check → publish to the To do column (after human approval).
OUTPUT: a ready trial project and tasks on the board, each with owner and deadline.
"""

from __future__ import annotations

import json
from datetime import timedelta

from langchain_core.tools import tool
from langgraph.types import interrupt

from cofound.common import (STYLE_RULES, build_agent_graph, find_profile, get_store,
                            holidays_between, now_iso, parse_date, short_id)

# Neutral practice projects. None of them is a founder's real idea.
TEMPLATES = [
    {"id": "landing-test", "area": "მარკეტინგი", "title": "ლენდინგი და ინტერესის ტესტი",
     "goal": "ფიქტიური პროდუქტისთვის ლენდინგის აწყობა და 10 ადამიანზე ინტერესის შემოწმება",
     "stages": ["აუდიტორიის აღწერა", "შეტყობინება და ტექსტი", "ლენდინგი", "ტესტი და დასკვნა"],
     "fits": ["მარკეტერი", "დიზაინერი", "დეველოპერი"]},
    {"id": "edtech-micro", "area": "EdTech", "title": "მიკროგაკვეთილის პროტოტიპი",
     "goal": "ერთი 5-წუთიანი ინტერაქტიული გაკვეთილის პროტოტიპი და 5 მომხმარებლის უკუკავშირი",
     "stages": ["მომხმარებლის კვლევა", "შინაარსის გეგმა", "პროტოტიპი", "ტესტი"],
     "fits": ["დიზაინერი", "დეველოპერი", "მარკეტერი", "ბიზნესი / პროდუქტი"]},
    {"id": "fintech-budget", "area": "FinTech", "title": "სტუდენტური ბიუჯეტის კალკულატორი",
     "goal": "მარტივი ბიუჯეტის კალკულატორის კონცეფცია, დიზაინი და მუშა ვერსია",
     "stages": ["პრობლემის აღწერა", "ფუნქციების სია", "დიზაინი", "მუშა ვერსია"],
     "fits": ["დეველოპერი", "დიზაინერი", "ბიზნესი / პროდუქტი"]},
    {"id": "brand-sprint", "area": "ბრენდინგი", "title": "ბრენდის მინი-სისტემა",
     "goal": "გამოგონილი კაფესთვის სახელი, ვიზუალური მიმართულება და 3 სოციალური პოსტი",
     "stages": ["კონკურენტების მიმოხილვა", "პოზიციონირება", "ვიზუალი", "პოსტები"],
     "fits": ["დიზაინერი", "მარკეტერი"]},
    {"id": "market-research", "area": "ბიზნესი", "title": "ბაზრის სწრაფი კვლევა",
     "goal": "ერთი ნიშის მოკლე ანალიზი: ზომა, კონკურენტები, 5 ინტერვიუს შეჯამება",
     "stages": ["კითხვები", "მონაცემების შეგროვება", "ანალიზი", "პრეზენტაცია"],
     "fits": ["ბიზნესი / პროდუქტი", "მარკეტერი", "სხვა"]},
]
HOURS_PER_WEEK = {"5-10": 7.5, "10-20": 15, "20+": 25}


@tool
def get_team_profiles(names: list[str]) -> dict:
    """Read team members from the Profiles sheet: role, skills, weekly hours, goal.

    names: 2–4 member names exactly as saved in their profiles.
    """
    found, missing = [], []
    for n in names:
        p = find_profile(n)
        if p:
            found.append({k: p[k] for k in ("name", "role", "skills", "hours", "goal", "email")})
        else:
            missing.append(n)
    result = {"profiles": found, "missing": missing}
    if missing:
        result["note"] = "ამ ადამიანებს პროფილი არ აქვთ. ჯერ პროფილის ასისტენტით უნდა შექმნან."
    if not 2 <= len(names) <= 4:
        result["error"] = "გუნდში უნდა იყოს 2–4 ადამიანი."
    return result


@tool
def list_task_templates(area: str = "") -> list[dict]:
    """Return trial-project templates from the library. area filters by field (EdTech, FinTech,
    მარკეტინგი, ბრენდინგი, ბიზნესი); empty returns all."""
    if not area:
        return TEMPLATES
    picked = [t for t in TEMPLATES if area.lower() in t["area"].lower()]
    return picked or TEMPLATES


@tool
def get_sprint_calendar(start_date: str, days: int) -> dict:
    """Calendar for a 1–14 day sprint: end date, Georgian public holidays inside it
    (Nager.Date API), working days and the stress-moment date (~55% of the sprint)."""
    if not 1 <= days <= 14:
        return {"error": "სპრინტი უნდა იყოს 1–14 დღე."}
    start = parse_date(start_date)
    end = start + timedelta(days=days - 1)
    hol = holidays_between(start, end)
    stress = start + timedelta(days=max(0, round(days * 0.55) - 1))
    while stress.isoformat() in hol and stress < end:
        stress += timedelta(days=1)
    working = [(start + timedelta(days=i)).isoformat() for i in range(days)
               if (start + timedelta(days=i)).isoformat() not in hol]
    return {"start_date": start.isoformat(), "end_date": end.isoformat(),
            "holidays_in_sprint": hol, "working_days": working,
            "stress_moment_date": stress.isoformat(), "source": "date.nager.at"}


def _check(members: list[str], tasks: list[dict], start_date: str, days: int) -> list[str]:
    issues = []
    start = parse_date(start_date)
    end = start + timedelta(days=days - 1)
    hol = holidays_between(start, end)
    for t in tasks:
        if t.get("owner") not in members:
            issues.append(f"'{t.get('title')}': უცნობი პასუხისმგებელი {t.get('owner')}")
        due = parse_date(t.get("due_date", ""))
        if not start <= due <= end:
            issues.append(f"'{t.get('title')}': ვადა {due} სპრინტის გარეთაა ({start}–{end})")
        elif due.isoformat() in hol:
            issues.append(f"'{t.get('title')}': ვადა {due} უქმე დღეა ({hol[due.isoformat()]})")
    counts = {m: sum(t.get("owner") == m for t in tasks) for m in members}
    if counts and max(counts.values()) - min(counts.values()) > 1:
        issues.append(f"დატვირთვა არათანაბარია: {counts}")
    for m in members:
        p = find_profile(m) or {}
        capacity = HOURS_PER_WEEK.get(p.get("hours", ""), 10) * days / 7
        est = sum(float(t.get("hours", 3)) for t in tasks if t.get("owner") == m)
        if est > capacity:
            issues.append(f"{m}: {est:.0f} სთ დავალება, მაგრამ ხელმისაწვდომია ~{capacity:.0f} სთ")
    return issues


@tool
def check_plan(members: list[str], tasks: list[dict], start_date: str, days: int) -> dict:
    """Validate a draft plan before publishing.

    tasks: [{"title", "owner", "due_date": "YYYY-MM-DD", "hours": estimated hours, "instruction"}].
    Checks owners, dates inside the sprint, holidays, balanced load (±1 task) and weekly hours.
    If issues are returned, fix the plan and check again.
    """
    issues = _check(members, tasks, start_date, days)
    return {"ok": not issues, "issues": issues}


@tool
def publish_sprint(name: str, goal: str, template_id: str, start_date: str, days: int,
                   members: list[str], tasks: list[dict], stress_moment: str) -> dict:
    """Put the trial sprint on the board (To do column). Needs human approval.

    Call only after check_plan returned ok. stress_moment: what changes and on which day.
    """
    if not 2 <= len(members) <= 4:
        return {"published": False, "error": "გუნდში უნდა იყოს 2–4 ადამიანი."}
    issues = _check(members, tasks, start_date, days)
    if issues:
        return {"published": False, "issues": issues}
    cal = get_sprint_calendar.invoke({"start_date": start_date, "days": days})
    approved = interrupt({
        "action": "publish_sprint",
        "question": "გამოვაქვეყნო ეს სპრინტი დაფაზე? გუნდი დაინახავს დავალებებს.",
        "details": {"name": name, "goal": goal, "dates": f'{cal["start_date"]} → {cal["end_date"]}',
                    "stress_moment": f'{cal["stress_moment_date"]}: {stress_moment}',
                    "tasks": [f'{t["owner"]}: {t["title"]} (ვადა {t["due_date"]})' for t in tasks]},
    })
    if not approved:
        return {"published": False, "reason": "მომხმარებელმა უარი თქვა. დაფა უცვლელია."}
    store = get_store()
    sprint_id = short_id("S")
    team = [{"name": m, "role": (find_profile(m) or {}).get("role", "")} for m in members]
    store.append("Sprints", {
        "id": sprint_id, "name": name, "goal": goal, "start_date": cal["start_date"],
        "end_date": cal["end_date"], "stress_date": cal["stress_moment_date"],
        "stress_moment": stress_moment, "members": json.dumps(team, ensure_ascii=False),
        "template": template_id, "created_at": now_iso()})
    for t in tasks:
        store.append("Tasks", {
            "id": short_id("T"), "sprint_id": sprint_id, "title": t["title"], "owner": t["owner"],
            "status": "todo", "due_date": t["due_date"], "instruction": t.get("instruction", ""),
            "created_at": now_iso(), "done_at": ""})
    return {"published": True, "sprint_id": sprint_id, "tasks": len(tasks), "storage": store.name}


TOOLS = [get_team_profiles, list_task_templates, get_sprint_calendar, check_plan, publish_sprint]
SENSITIVE = {"publish_sprint"}

SYSTEM_PROMPT = """შენ ხარ CoFound Lab-ის დავალების დიზაინერი (Task Designer).
CoFound Lab-ზე დამფუძნებლები პარტნიორის არჩევამდე 1–14 დღიან საცდელ სპრინტზე ერთად მუშაობენ.

ნაბიჯები:
1. get_team_profiles: წაიკითხე გუნდის პროფილები. თუ ვინმეს პროფილი არ აქვს, შეჩერდი და თქვი.
2. list_task_templates: აირჩიე შაბლონი, რომელიც ინტერესის სფეროს და როლებს ერგება.
3. get_sprint_calendar: თარიღები, უქმე დღეები და სტრეს-მომენტის დღე.
4. შეადგინე გეგმა: თითო ადამიანზე 2–3 დავალება, თითოეულს owner, due_date, hours, ინსტრუქცია.
   ვადები უქმე დღეებზე არ დანიშნო. დაამატე ერთი სტრეს-მომენტი: რა იცვლება და რომელ დღეს.
5. check_plan: თუ პრობლემაა, გაასწორე და თავიდან შეამოწმე.
6. publish_sprint: დაფაზე გამოქვეყნება (ადამიანი დაადასტურებს).
პროექტი დამფუძნებლის რეალურ იდეას არ უნდა ეხებოდეს. თუ ხანგრძლივობა ან დაწყების თარიღი
არ არის ნათქვამი, გამოიყენე 7 დღე და ხვალინდელი თარიღი და ეს ცალსახად თქვი.

""" + STYLE_RULES


def build_graph(llm=None, checkpointer=None):
    return build_agent_graph(TOOLS, SENSITIVE, SYSTEM_PROMPT, llm, checkpointer)

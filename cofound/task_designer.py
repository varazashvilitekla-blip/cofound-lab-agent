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

from cofound.common import (STYLE_RULES, build_agent_graph, find_profile, get_sprint, get_store,
                            holidays_between, now_iso, parse_date, short_id, sprint_members)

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
def get_team_profiles(names: list[str] | None = None, sprint_id: str = "") -> dict:
    """Read team members from the Profiles sheet: role, skills, weekly hours, goal.

    names: 2–4 member names exactly as saved in their profiles.
    sprint_id: for an existing project pass it instead of names; members are taken from the project.
    """
    if sprint_id and not names:
        sprint = get_sprint(sprint_id)
        names = sprint_members(sprint) if sprint else []
    names = names or []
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


# ---------------------------------------------------------------------------
# Changing a published sprint: deadlines, details, or the whole idea
# ---------------------------------------------------------------------------
def _sprint_and_tasks(sprint_id: str):
    store = get_store()
    sid = sprint_id or (store.list("Sprints")[-1]["id"] if store.list("Sprints") else "")
    sprint = next((s for s in store.list("Sprints") if s["id"] == sid), None)
    tasks = [t for t in store.list("Tasks") if t["sprint_id"] == sid] if sprint else []
    return sprint, tasks


@tool
def get_sprint_plan(sprint_id: str = "") -> dict:
    """Show a published sprint with all its tasks (id, title, owner, due_date, status,
    instruction). sprint_id defaults to the latest sprint. Call before any change."""
    sprint, tasks = _sprint_and_tasks(sprint_id)
    if not sprint:
        return {"error": "სპრინტი ვერ მოიძებნა."}
    return {"sprint": {k: sprint[k] for k in ("id", "name", "goal", "start_date", "end_date",
                                               "stress_date", "stress_moment", "members")},
            "tasks": [{k: t[k] for k in ("id", "title", "owner", "due_date", "status", "instruction")}
                      for t in tasks]}


@tool
def update_task(task_id: str, title: str = "", instruction: str = "", owner: str = "",
                due_date: str = "") -> dict:
    """Change one task: title, instruction, owner or deadline (YYYY-MM-DD). Empty fields
    stay as they are. The deadline must stay inside the sprint and not fall on a Georgian
    public holiday; the owner must be a team member; load must stay balanced (±1 task)."""
    store = get_store()
    task = next((t for t in store.list("Tasks") if t["id"] == task_id), None)
    if not task:
        return {"updated": False, "error": f"დავალება {task_id} ვერ მოიძებნა."}
    sprint, tasks = _sprint_and_tasks(task["sprint_id"])
    members = [m["name"] for m in json.loads(sprint.get("members") or "[]")]
    if task["status"] == "done":
        return {"updated": False, "error": "დასრულებული დავალება აღარ იცვლება."}
    fields = {k: v.strip() for k, v in {"title": title, "instruction": instruction,
                                         "owner": owner, "due_date": due_date}.items() if v.strip()}
    if not fields:
        return {"updated": False, "error": "შესაცვლელი ველი არ არის მითითებული."}
    draft = [dict(t, **fields) if t["id"] == task_id else t for t in tasks]
    start, end = parse_date(sprint["start_date"]), parse_date(sprint["end_date"])
    issues = _check(members, draft, sprint["start_date"], (end - start).days + 1)
    if issues:
        return {"updated": False, "issues": issues}
    store.update("Tasks", task_id, fields)
    return {"updated": True, "task_id": task_id, "changed": fields,
            "before": {k: task[k] for k in fields}}


@tool
def update_sprint(sprint_id: str, goal: str = "", stress_moment: str = "",
                  end_date: str = "") -> dict:
    """Change sprint details: goal, stress-moment text, or the sprint end date
    (YYYY-MM-DD; sprint length must stay 1–14 days and every task must still fit).
    Empty fields stay as they are."""
    store = get_store()
    sprint, tasks = _sprint_and_tasks(sprint_id)
    if not sprint:
        return {"updated": False, "error": "სპრინტი ვერ მოიძებნა."}
    fields = {}
    if goal.strip():
        fields["goal"] = goal.strip()
    if stress_moment.strip():
        fields["stress_moment"] = stress_moment.strip()
    if end_date.strip():
        start, end = parse_date(sprint["start_date"]), parse_date(end_date)
        days = (end - start).days + 1
        if not 1 <= days <= 14:
            return {"updated": False, "error": f"სპრინტი უნდა იყოს 1–14 დღე, გამოდის {days}."}
        late = [t["title"] for t in tasks if parse_date(t["due_date"]) > end]
        if late:
            return {"updated": False, "error": "ჯერ ამ დავალებების ვადები შეცვალე, ახალ ბოლო თარიღს სცდება.",
                    "tasks": late}
        cal = get_sprint_calendar.invoke({"start_date": sprint["start_date"], "days": days})
        fields.update(end_date=end.isoformat(), stress_date=cal["stress_moment_date"])
    if not fields:
        return {"updated": False, "error": "შესაცვლელი ველი არ არის მითითებული."}
    store.update("Sprints", sprint["id"], fields)
    return {"updated": True, "sprint_id": sprint["id"], "changed": fields}


def _georgian(text: str) -> bool:
    """True if the text is mostly Georgian letters (Latin brand names like Figma are fine)."""
    geo = sum("\u10d0" <= ch <= "\u10ff" for ch in text)
    lat = sum(ch.isascii() and ch.isalpha() for ch in text)
    return geo > 0 and geo >= lat


@tool
def replace_sprint_idea(sprint_id: str, name: str, goal: str, template_id: str,
                        tasks: list[dict], stress_moment: str) -> dict:
    """Replace the whole trial project with a new idea: new name, goal and tasks; old tasks
    are deleted. Same team and dates. Needs human approval. Not allowed once any task
    is done (the team has already worked on the old idea).
    tasks: [{"title", "owner", "due_date", "hours", "instruction"}], check_plan rules apply.
    template_id: a template different from the current one. All text in Georgian.
    stress_moment: a change of conditions, e.g. "ვადა 2 დღით მცირდება" or "ბიუჯეტი განახევრდა"."""
    store = get_store()
    sprint, old = _sprint_and_tasks(sprint_id)
    if not sprint:
        return {"replaced": False, "error": "სპრინტი ვერ მოიძებნა."}
    if any(t["status"] == "done" for t in old):
        return {"replaced": False, "error": "სპრინტში უკვე არის დასრულებული დავალება. "
                "იდეის შეცვლა აღარ შეიძლება; ცალკეული დავალებები შეცვალე update_task-ით."}
    members = [m["name"] for m in json.loads(sprint.get("members") or "[]")]
    start, end = parse_date(sprint["start_date"]), parse_date(sprint["end_date"])
    issues = _check(members, tasks, sprint["start_date"], (end - start).days + 1)
    if template_id and template_id == sprint.get("template"):
        issues.append(f"ახალი იდეა იმავე შაბლონზეა ({template_id}). აირჩიე სხვა შაბლონი list_task_templates-დან.")
    if name.strip().lower() == sprint["name"].strip().lower():
        issues.append("სახელი ძველს ემთხვევა: ახალი იდეა მკაფიოდ განსხვავებული უნდა იყოს.")
    if not _georgian(name) or not all(_georgian(t.get("title", "")) for t in tasks):
        issues.append("სახელი და დავალებების სათაურები ქართულად დაწერე.")
    if not _georgian(stress_moment) or any(ch.isdigit() for ch in stress_moment[:4]):
        issues.append("stress_moment: აღწერე პირობის ცვლილება ქართულად (მაგ. „ვადა 2 დღით მცირდება“), არა თარიღი.")
    if issues:
        return {"replaced": False, "issues": issues,
                "next": "გაასწორე ეს პრობლემები და replace_sprint_idea თავიდან გამოიძახე. "
                        "მომხმარებელს არ უთხრა, რომ გეგმა მზადაა, სანამ ინსტრუმენტი replaced:true-ს არ დააბრუნებს."}
    approved = interrupt({
        "action": "replace_sprint_idea",
        "question": "შევცვალო პროექტის იდეა? ძველი დავალებები წაიშლება.",
        "details": {"old": f'{sprint["name"]}: {len(old)} დავალება',
                    "new": f"{name}: {goal}", "stress_moment": stress_moment,
                    "tasks": [f'{t["owner"]}: {t["title"]} (ვადა {t["due_date"]})' for t in tasks]},
    })
    if not approved:
        return {"replaced": False, "reason": "მომხმარებელმა უარი თქვა. ძველი იდეა რჩება."}
    for t in old:
        store.delete("Tasks", t["id"])
    store.update("Sprints", sprint["id"], {"name": name, "goal": goal, "template": template_id,
                                           "stress_moment": stress_moment})
    for t in tasks:
        store.append("Tasks", {
            "id": short_id("T"), "sprint_id": sprint["id"], "title": t["title"], "owner": t["owner"],
            "status": "todo", "due_date": t["due_date"], "instruction": t.get("instruction", ""),
            "created_at": now_iso(), "done_at": ""})
    return {"replaced": True, "sprint_id": sprint["id"], "removed": len(old), "added": len(tasks)}


TOOLS = [get_team_profiles, list_task_templates, get_sprint_calendar, check_plan, publish_sprint,
         get_sprint_plan, update_task, update_sprint, replace_sprint_idea]
SENSITIVE = {"publish_sprint", "replace_sprint_idea"}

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

გუნდს გეგმის შეცვლა შეუძლია:
- გამოქვეყნებამდე: თუ რამე არ მოსწონთ, გეგმა საუბარში გადააკეთე, check_plan და ისევ აჩვენე.
- გამოქვეყნების შემდეგ ჯერ get_sprint_plan, მერე:
  * ვადა ან დეტალი (სათაური, ინსტრუქცია, პასუხისმგებელი) → update_task;
  * სპრინტის მიზანი, სტრეს-მომენტი ან ბოლო თარიღი → update_sprint;
  * „სხვა იდეა გვინდა“ → შაბლონებიდან აირჩიე სხვა (ან ახლის მოფიქრება), იმავე გუნდზე და
    თარიღებზე შეადგინე ახალი დავალებები, check_plan, მერე replace_sprint_idea (ადამიანი დაადასტურებს).
- თუ ცვლილება ვერ გავიდა (issues), ახსენი რატომ და შესთავაზე სწორი ვარიანტი, მაგრამ თავად არ შეცვალო:
  დაელოდე, სანამ გუნდი აირჩევს.
- თუ თხოვნის მიმართულება ორაზროვანია (მაგ. „ვადა გადაწიე“ — ადრე თუ გვიან?), ჯერ ჰკითხე.
  „გადაწევა“, „გადავადება“ ნიშნავს გვიან თარიღს, თუ სხვა რამ არ არის ნათქვამი.
პროექტი დამფუძნებლის რეალურ იდეას არ უნდა ეხებოდეს. თუ ხანგრძლივობა ან დაწყების თარიღი
არ არის ნათქვამი, გამოიყენე 7 დღე და ხვალინდელი თარიღი და ეს ცალსახად თქვი.


- მომხმარებელს დავალების ID-ს არასოდეს ჰკითხო. ჯერ გამოიძახე get_sprint_plan და დავალება იპოვე სათაურით ან პასუხისმგებლით. „ჩემი“ ნიშნავს კონტექსტში მითითებულ ადამიანს; „პირველი“ = ყველაზე ადრეული ვადით. თუ მაინც ორაზროვანია, შესთავაზე 2–3 ვარიანტი სათაურებით.
- არსებული პროექტის გუნდის პროფილებისთვის get_team_profiles-ს გადაეცი sprint_id (სახელებს ნუ გამოიცნობ).
- „სხვა იდეა“ = სხვა შაბლონი (არა მიმდინარე), ახალი სახელი, ყველა ტექსტი ქართულად. stress_moment = პირობის ცვლილება, არა თარიღი.
- თუ ინსტრუმენტმა issues დააბრუნა, გაასწორე და იგივე ინსტრუმენტი ხელახლა გამოიძახე. არასოდეს თქვა „მზადაა“, თუ ცვლილება არ შესრულდა ან დადასტურებას არ ელოდება.
""" + STYLE_RULES


def build_graph(llm=None, checkpointer=None):
    return build_agent_graph(TOOLS, SENSITIVE, SYSTEM_PROMPT, llm, checkpointer)


# ---------------------------------------------------------------------------
# Form flow (website): the agent drafts a plan; every member confirms it.
# The confirmations are the human approval step for publishing.
# ---------------------------------------------------------------------------
def draft_plan(members: list[str], area: str = "", days: int = 14, start_date: str = "",
               avoid: str = "", llm=None) -> dict:
    """Generate a checked trial-project plan (not published). avoid: previous idea to differ from."""
    from datetime import timedelta as _td

    from pydantic import BaseModel, Field

    from cofound.common import build_llm, today

    class Task(BaseModel):
        title: str
        owner: str = Field(description=f"one of {members}")
        due_date: str = Field(description="YYYY-MM-DD inside the sprint, not a holiday")
        hours: float = 3
        instruction: str = Field(description="1 sentence, Georgian")

    class Plan(BaseModel):
        template_id: str
        name: str = Field(description="short project name, Georgian")
        goal: str = Field(description="1 sentence, Georgian, measurable")
        roles: dict[str, str] = Field(description="member name -> what they own, Georgian")
        milestones: list[str] = Field(description="3-4 items like 'დღე 3: ...'")
        stress_moment: str = Field(description="a sudden change of conditions announced mid-sprint that the team must react to, e.g. 'ვადა 2 დღით მცირდება', 'კლიენტმა სამიზნე აუდიტორია შეცვალა', 'ბიუჯეტი განახევრდა'. NOT a planned milestone and no date in the text. Georgian, 1 sentence")
        tasks: list[Task]

    start = start_date or (today() + _td(days=1)).isoformat()
    days = max(1, min(14, int(days)))
    profiles = get_team_profiles.invoke({"names": members})
    cal = get_sprint_calendar.invoke({"start_date": start, "days": days})
    templates = list_task_templates.invoke({"area": area})
    model = (llm or build_llm()).with_structured_output(Plan)
    base = (f"Design a neutral trial project (not anyone's real startup idea) for this team.\n"
            f"Team: {json.dumps(profiles['profiles'], ensure_ascii=False)}\n"
            f"Templates: {json.dumps(templates, ensure_ascii=False)}\n"
            f"Calendar: {json.dumps(cal, ensure_ascii=False)}\n"
            f"2-3 tasks per person, balanced (counts differ by at most 1), due dates inside the sprint "
            f"and not on holidays. All text in Georgian.")
    if avoid:
        base += f"\nMust be clearly different from the previous version: {avoid}"
    issues: list[str] = []
    plan = None
    for _ in range(3):
        prompt = base + (f"\nFix these problems from the previous attempt: {issues}" if issues else "")
        plan = model.invoke(prompt).model_dump()
        issues = _check(members, plan["tasks"], cal["start_date"], days)
        if not issues:
            break
    plan.update(start_date=cal["start_date"], end_date=cal["end_date"], days=days,
                stress_date=cal["stress_moment_date"], members=members,
                holidays=cal["holidays_in_sprint"])
    return {"plan": plan, "ok": not issues, "issues": issues}


def publish_plan(plan: dict) -> str:
    """Write a confirmed plan to the board. Returns sprint id."""
    store = get_store()
    sprint_id = short_id("S")
    team = [{"name": m, "role": (find_profile(m) or {}).get("role", "")} for m in plan["members"]]
    store.append("Sprints", {
        "id": sprint_id, "name": plan["name"], "goal": plan["goal"],
        "start_date": plan["start_date"], "end_date": plan["end_date"],
        "stress_date": plan["stress_date"], "stress_moment": plan["stress_moment"],
        "members": json.dumps(team, ensure_ascii=False), "created_at": now_iso(),
        "template": plan.get("template_id", "")})
    for t in plan["tasks"]:
        store.append("Tasks", {
            "id": short_id("T"), "sprint_id": sprint_id, "title": t["title"], "owner": t["owner"],
            "status": "todo", "due_date": t["due_date"], "instruction": t.get("instruction", ""),
            "created_at": now_iso(), "done_at": ""})
    return sprint_id

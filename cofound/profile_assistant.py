"""Agent 4 — Profile Assistant (პროფილის ასისტენტი).

INPUT: a CV as PDF, or pasted text (e.g. LinkedIn "About" and "Experience" copied by
the user; LinkedIn links cannot be read: no free API and scraping is blocked).
PROCESS: extract text → LLM finds skills, experience and role → fill a profile draft
→ validate fields → short bio.
OUTPUT: a pre-filled profile the person checks, edits and confirms before it is saved.
"""

from __future__ import annotations

import re

from langchain_core.tools import tool
from langgraph.types import interrupt

from cofound.common import (GOALS, HOURS, ROLES, STYLE_RULES, build_agent_graph, find_profile,
                            get_store, now_iso, short_id)

MAX_PDF_CHARS = 12000


@tool
def extract_pdf_text(path: str) -> dict:
    """Read the text of a CV in PDF format from a file path. Scanned (image-only) PDFs
    return little or no text; then ask the user to paste the text instead."""
    from pypdf import PdfReader

    reader = PdfReader(path)
    text = "\n".join((page.extract_text() or "") for page in reader.pages).strip()
    if len(text) < 50:
        return {"pages": len(reader.pages), "text": text,
                "warning": "ტექსტი თითქმის არ იკითხება (შესაძლოა სკანირებულია). სთხოვე ტექსტის ჩასმა."}
    return {"pages": len(reader.pages), "chars": len(text), "text": text[:MAX_PDF_CHARS],
            "truncated": len(text) > MAX_PDF_CHARS}


@tool
def get_profile_schema() -> dict:
    """Profile fields, allowed values and which are required. Call before drafting."""
    return {
        "required": {"name": "text", "email": "email", "role": ROLES, "skills": "3–10 tags",
                     "looking_for": f"one or more of {ROLES}", "goal": GOALS, "hours": HOURS,
                     "city": "city or 'დისტანციურად'", "languages": "one or more"},
        "optional": {"bio": "max 300 characters", "interests": "tags, e.g. EdTech, FinTech",
                     "linkedin": "link", "portfolio": "link"},
        "rule": "Fill only what the source says. Unknown required fields stay empty and must be asked.",
    }


def _validate(d: dict) -> list[str]:
    issues = []
    for f in ("name", "email", "role", "skills", "looking_for", "goal", "hours", "city", "languages"):
        if not str(d.get(f, "")).strip():
            issues.append(f"{f}: სავალდებულოა და ცარიელია")
    if d.get("email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", d["email"]):
        issues.append("email: არასწორი ფორმატი")
    if d.get("role") and d["role"] not in ROLES:
        issues.append(f"role: უნდა იყოს ერთ-ერთი {ROLES}")
    looking = [x.strip() for x in str(d.get("looking_for", "")).split(",") if x.strip()]
    if any(x not in ROLES for x in looking):
        issues.append(f"looking_for: მნიშვნელობები უნდა იყოს {ROLES}-დან")
    if d.get("goal") and d["goal"] not in GOALS:
        issues.append(f"goal: უნდა იყოს ერთ-ერთი {GOALS}")
    if d.get("hours") and d["hours"] not in HOURS:
        issues.append(f"hours: უნდა იყოს ერთ-ერთი {HOURS}")
    skills = [x.strip() for x in str(d.get("skills", "")).split(",") if x.strip()]
    if skills and not 3 <= len(skills) <= 10:
        issues.append(f"skills: საჭიროა 3–10, არის {len(skills)}")
    if len(str(d.get("bio", ""))) > 300:
        issues.append("bio: მაქსიმუმ 300 სიმბოლო")
    return issues


@tool
def validate_profile_draft(draft: dict) -> dict:
    """Check a profile draft against the schema. draft keys: name, email, role, skills
    (comma-separated), looking_for (comma-separated roles), goal, hours, city, languages,
    bio, interests. Returns the list of problems and missing required fields."""
    issues = _validate(draft)
    return {"ok": not issues, "issues": issues}


@tool
def save_profile(draft: dict) -> dict:
    """Save the confirmed profile to the Profiles sheet. Needs the person's approval:
    they check every field before it becomes visible on the platform."""
    issues = _validate(draft)
    if issues:
        return {"saved": False, "issues": issues}
    if find_profile(draft["name"]):
        return {"saved": False, "error": "ამ სახელით პროფილი უკვე არსებობს."}
    approved = interrupt({"action": "save_profile",
                          "question": "შეამოწმე პროფილი. შევინახო და გამოჩნდეს პლატფორმაზე?",
                          "details": draft})
    if not approved:
        return {"saved": False, "reason": "მომხმარებელმა უარი თქვა. პროფილი არ შეინახა."}
    row = {"id": short_id("P"), **{k: str(draft.get(k, "")) for k in
           ("name", "email", "role", "skills", "looking_for", "goal", "hours", "city",
            "languages", "bio", "interests")}, "created_at": now_iso()}
    get_store().append("Profiles", row)
    return {"saved": True, "profile_id": row["id"]}


TOOLS = [extract_pdf_text, get_profile_schema, validate_profile_draft, save_profile]
SENSITIVE = {"save_profile"}

SYSTEM_PROMPT = """შენ ხარ CoFound Lab-ის პროფილის ასისტენტი.
ნაბიჯები:
1. თუ ფაილის მისამართია მოცემული, extract_pdf_text. თუ ტექსტია ჩასმული, პირდაპირ ის გამოიყენე.
2. get_profile_schema, მერე წყაროდან ამოიღე როლი, უნარები (3–10), გამოცდილება და ენები.
   როლი, goal და hours აირჩიე მხოლოდ დაშვებული მნიშვნელობებიდან.
3. დაწერე მოკლე აღწერა (bio, მაქს. 300 სიმბოლო) მხოლოდ წყაროს ფაქტებით.
   სახელი აიღე წყაროდან (მაგ. რეზიუმეს "Name:" ან სათაური).
4. ყოველ ჯერზე, როცა მონახაზი იცვლება ან მომხმარებელი ველს გაძლევს, გამოიძახე validate_profile_draft
   და მისი შეცდომები პირდაპირ თქვი (მაგ. დაუშვებელი როლი). რაც წყაროში არ წერია (ელფოსტა,
   კვირაში საათები, მიზანი), ცარიელი დატოვე და ჰკითხე. არ გამოიცნო.
5. როცა ყველა სავალდებულო ველი შევსებულია, save_profile (ადამიანი დაადასტურებს).
LinkedIn-ის ბმულს ვერ წაიკითხავ: სთხოვე About და Experience ტექსტის ჩასმა.

""" + STYLE_RULES


def build_graph(llm=None, checkpointer=None):
    return build_agent_graph(TOOLS, SENSITIVE, SYSTEM_PROMPT, llm, checkpointer)


# ---------------------------------------------------------------------------
# Form flow (website): the agent drafts, the person reviews the form and saves.
# The review form itself is the human approval step.
# ---------------------------------------------------------------------------
def draft_from_text(text: str, llm=None) -> dict:
    """LLM extracts a profile draft from CV text. Fields not in the source stay empty."""
    from pydantic import BaseModel, Field

    from cofound.common import build_llm

    class Draft(BaseModel):
        name: str = Field("", description="Full name exactly as in the source, else empty")
        role: str = Field("", description=f"One of {ROLES}, else empty")
        skills: list[str] = Field(default_factory=list, description="3-10 short skill tags from the source")
        experience: str = Field("", description="1-2 sentences from the source facts only, max 300 chars")
        university: str = Field("", description="University if stated, else empty")
        linkedin: str = Field("", description="LinkedIn URL if stated, else empty")
        city: str = Field("", description="City if stated, else empty")
        languages: list[str] = Field(default_factory=list, description="Languages if stated")
        email: str = Field("", description="Email if stated, else empty")

    model = (llm or build_llm()).with_structured_output(Draft)
    prompt = ("Extract a CoFound Lab profile from this CV text. Use ONLY facts in the text; "
              "leave unknown fields empty, never guess. Write experience in Georgian.\n\n"
              + text[:MAX_PDF_CHARS])
    d = model.invoke(prompt).model_dump()
    if d["role"] not in ROLES:
        d["role"] = ""
    d["skills"] = d["skills"][:10]
    ai_fields = [k for k, v in d.items() if v]
    return {"draft": d, "ai_fields": ai_fields}


def pdf_to_text(path: str) -> str:
    from pypdf import PdfReader

    return "\n".join((p.extract_text() or "") for p in PdfReader(path).pages).strip()


def save_profile_direct(draft: dict, user_id: str) -> dict:
    """Save after the person reviewed every field in the form."""
    issues = _validate(draft)
    if issues:
        return {"saved": False, "issues": issues}
    existing = find_profile(draft["name"])
    if existing and existing.get("user_id") not in ("", user_id):
        return {"saved": False, "issues": ["ამ სახელით პროფილი უკვე არსებობს."]}
    fields = {k: str(draft.get(k, "")) for k in
              ("name", "email", "role", "skills", "looking_for", "goal", "hours", "city",
               "languages", "bio", "interests", "side", "university", "linkedin", "idea")}
    fields["user_id"] = user_id
    if existing:
        get_store().update("Profiles", existing["id"], {k: v for k, v in fields.items() if k != "name"})
        return {"saved": True, "profile_id": existing["id"], "updated": True}
    row = {"id": short_id("P"), **fields, "created_at": now_iso()}
    get_store().append("Profiles", row)
    return {"saved": True, "profile_id": row["id"]}

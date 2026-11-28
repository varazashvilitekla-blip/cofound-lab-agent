"""CoFound Lab web app — FastAPI backend + static frontend (web/).

Run locally:  uvicorn server:app --reload --port 7860
Env: GROQ_API_KEY, SHEETS_WEBAPP_URL, SHEETS_SECRET, APP_SECRET (random string for login tokens)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import threading
import time
import uuid
from datetime import date

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import AIMessage, ToolMessage
from langgraph.types import Command
from pydantic import BaseModel

from cofound import common as C
from cofound import profile_analyst as AN
from cofound import profile_assistant as PR
from cofound import project_assistant as PA
from cofound import task_designer as TD

ROOT = os.path.dirname(os.path.abspath(__file__))
APP_SECRET = os.getenv("APP_SECRET") or secrets.token_hex(32)
TOKEN_DAYS = 14


# ---------------------------------------------------------------------------
# Storage with a short cache (Google Sheets calls take 1–3 s each)
# ---------------------------------------------------------------------------
class CachedStore:
    def __init__(self, inner, ttl: float = 6.0):
        self.inner, self.ttl, self.name = inner, ttl, inner.name
        self._cache: dict[str, tuple[float, list]] = {}
        self._lock = threading.Lock()

    def list(self, sheet):
        with self._lock:
            hit = self._cache.get(sheet)
            if hit and time.time() - hit[0] < self.ttl:
                return [dict(r) for r in hit[1]]
        rows = self.inner.list(sheet)
        with self._lock:
            self._cache[sheet] = (time.time(), rows)
        return [dict(r) for r in rows]

    def _bust(self, sheet):
        with self._lock:
            self._cache.pop(sheet, None)

    def append(self, sheet, row):
        r = self.inner.append(sheet, row)
        self._bust(sheet)
        return r

    def update(self, sheet, row_id, fields):
        r = self.inner.update(sheet, row_id, fields)
        self._bust(sheet)
        return r

    def delete(self, sheet, row_id):
        r = self.inner.delete(sheet, row_id)
        self._bust(sheet)
        return r

    def send_email(self, to, subject, body):
        return self.inner.send_email(to, subject, body)


C.set_store(CachedStore(C.make_store()))
store = C.get_store

app = FastAPI(title="CoFound Lab")


# ---------------------------------------------------------------------------
# Auth: PBKDF2 password hashes in the Users sheet, HMAC-signed bearer tokens
# ---------------------------------------------------------------------------
def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()


def _token(user_id: str) -> str:
    exp = str(int(time.time()) + TOKEN_DAYS * 86400)
    payload = f"{user_id}.{exp}"
    sig = hmac.new(APP_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}.{sig}".encode()).decode()


def current_user(authorization: str = Header("")) -> dict:
    try:
        raw = base64.urlsafe_b64decode(authorization.removeprefix("Bearer ").encode()).decode()
        user_id, exp, sig = raw.split(".")
        good = hmac.new(APP_SECRET.encode(), f"{user_id}.{exp}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good) or int(exp) < time.time():
            raise ValueError
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(401, "გთხოვ, შედი ანგარიშზე.") from exc
    user = next((u for u in store().list("Users") if u["id"] == user_id), None)
    if not user:
        raise HTTPException(401, "ანგარიში ვერ მოიძებნა.")
    user.pop("pass_hash", None)
    user.pop("salt", None)
    user["profile"] = next((p for p in store().list("Profiles") if p.get("user_id") == user_id), None)
    return user


def my_name(user: dict) -> str:
    if not user.get("profile"):
        raise HTTPException(409, "ჯერ პროფილი შექმენი.")
    return user["profile"]["name"]


class SignUp(BaseModel):
    name: str
    email: str
    password: str


class LogIn(BaseModel):
    email: str
    password: str


def _require_full_name(name: str) -> None:
    """Projects and reviews are linked by name, so a single word (e.g. a demo persona) is not enough."""
    if len(name.split()) < 2:
        raise HTTPException(400, "მიუთითე სახელი და გვარი.")


@app.post("/api/signup")
def signup(body: SignUp):
    email = body.email.strip().lower()
    if len(body.password) < 8:
        raise HTTPException(400, "პაროლი მინიმუმ 8 სიმბოლო უნდა იყოს.")
    if "@" not in email or not body.name.strip():
        raise HTTPException(400, "შეავსე სახელი და სწორი ელფოსტა.")
    _require_full_name(body.name)
    if any(u["email"] == email for u in store().list("Users")):
        raise HTTPException(409, "ეს ელფოსტა უკვე რეგისტრირებულია.")
    salt = secrets.token_hex(16)
    uid = C.short_id("U")
    store().append("Users", {"id": uid, "name": body.name.strip(), "email": email,
                             "pass_hash": _hash(body.password, salt), "salt": salt,
                             "created_at": C.now_iso()})
    return {"token": _token(uid)}


@app.post("/api/login")
def login(body: LogIn):
    email = body.email.strip().lower()
    user = next((u for u in store().list("Users") if u["email"] == email), None)
    if not user or not hmac.compare_digest(_hash(body.password, user["salt"]), user["pass_hash"]):
        raise HTTPException(401, "ელფოსტა ან პაროლი არასწორია.")
    return {"token": _token(user["id"])}


@app.get("/api/me")
def me(user: dict = Depends(current_user)):
    return user


# ---------------------------------------------------------------------------
# Profiles (Profile Assistant + Profile Analyst)
# ---------------------------------------------------------------------------
@app.post("/api/profile/extract")
async def profile_extract(file: UploadFile | None = File(None), text: str = Form(""),
                          user: dict = Depends(current_user)):
    if file is not None:
        data = await file.read()
        if len(data) > 10 * 1024 * 1024:
            raise HTTPException(400, "ფაილი 10 MB-ზე დიდია.")
        path = os.path.join(tempfile.gettempdir(), f"cv-{uuid.uuid4().hex}.pdf")
        with open(path, "wb") as fh:
            fh.write(data)
        try:
            text = PR.pdf_to_text(path)
        finally:
            os.remove(path)
        if len(text) < 50:
            raise HTTPException(422, "PDF-იდან ტექსტი ვერ წავიკითხე (შესაძლოა სკანირებულია). შეავსე ხელით.")
    if not text.strip():
        raise HTTPException(400, "ატვირთე PDF ან ჩასვი ტექსტი.")
    try:
        result = PR.draft_from_text(text)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, friendly(exc)) from exc
    if not result["draft"]["name"]:
        result["draft"]["name"] = user["name"]
    if not result["draft"]["email"]:
        result["draft"]["email"] = user["email"]
    return result


class ProfileIn(BaseModel):
    name: str
    email: str
    role: str
    skills: str
    looking_for: str
    goal: str
    hours: str
    city: str
    languages: str
    bio: str = ""
    interests: str = ""
    side: str = ""
    university: str = ""
    linkedin: str = ""
    idea: str = ""


@app.post("/api/profile")
def profile_save(body: ProfileIn, user: dict = Depends(current_user)):
    _require_full_name(body.name)
    res = PR.save_profile_direct(body.model_dump(), user["id"])
    if not res["saved"]:
        raise HTTPException(422, "; ".join(res["issues"]))
    return res


@app.get("/api/meta")
def meta():
    return {"roles": C.ROLES, "goals": C.GOALS, "hours": C.HOURS}


def _public_profile(p: dict) -> dict:
    sprints = [s for s in store().list("Sprints") if p["name"] in C.sprint_members(s)
               and not s["name"].startswith("[TEST]")]
    done = [s for s in sprints if C.parse_date(s["end_date"]) < C.today()]
    return {**{k: p.get(k, "") for k in ("id", "name", "role", "skills", "looking_for", "goal", "hours",
                                         "city", "languages", "bio", "interests", "side", "university",
                                         "linkedin", "idea")},
            "trials_completed": len(done)}


@app.get("/api/people")
def people(q: str = "", side: str = "", role: str = "", hours: str = "", city: str = "",
           language: str = "", completed: bool = False, user: dict = Depends(current_user)):
    me_name = (user.get("profile") or {}).get("name")
    out = []
    for p in store().list("Profiles"):
        if p["name"] == me_name:
            continue
        pp = _public_profile(p)
        hay = " ".join([pp["name"], pp["skills"], pp["role"], pp["bio"], pp["idea"]]).lower()
        if q and q.lower() not in hay:
            continue
        if side and pp["side"] != side:
            continue
        if role and pp["role"] != role:
            continue
        if hours and pp["hours"] != hours:
            continue
        if city and city.lower() not in pp["city"].lower():
            continue
        if language and language.lower() not in pp["languages"].lower():
            continue
        if completed and not pp["trials_completed"]:
            continue
        out.append(pp)
    return out


@app.get("/api/profile/{name}")
def profile_view(name: str, user: dict = Depends(current_user)):
    p = C.find_profile(name)
    if not p:
        raise HTTPException(404, "პროფილი ვერ მოიძებნა.")
    is_me = p.get("user_id") == user["id"]
    metrics = AN.compute_profile_metrics.invoke({"person": p["name"]})
    reviews = []
    for s in store().list("Sprints"):
        if p["name"] in C.sprint_members(s) and not s["name"].startswith("[TEST]"):
            r = AN.get_received_reviews.invoke({"person": p["name"], "sprint_id": s["id"]})
            if not r.get("locked"):
                reviews += [{"text": x["q8_text"], "continue": x["q7_continue"], "id": x["review_id"],
                             "comments": x["author_comment"], "sprint": s["name"]}
                            for x in r.get("reviews", []) if is_me or x["q8_text"]]
    projects = [{"id": s["id"], "name": s["name"], "end_date": s["end_date"],
                 "role": next((m.get("role", "") for m in json.loads(s["members"]) if m["name"] == p["name"]), "")}
                for s in store().list("Sprints") if p["name"] in C.sprint_members(s)
                and not s["name"].startswith("[TEST]")]
    return {"profile": _public_profile(p) | ({"email": p["email"]} if is_me else {}),
            "is_me": is_me, "metrics": metrics, "reviews": reviews, "projects": projects}


@app.post("/api/profile/{name}/summary")
def profile_summary(name: str, user: dict = Depends(current_user)):
    try:
        return json.loads(no_cyrillic(json.dumps(AN.ai_summary(name), ensure_ascii=False)))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, friendly(exc)) from exc


class CommentIn(BaseModel):
    review_id: str
    text: str


@app.post("/api/reviews/comment")
def review_comment(body: CommentIn, user: dict = Depends(current_user)):
    res = AN.add_review_comment.invoke({"review_id": body.review_id, "author": my_name(user),
                                        "text": body.text})
    if res.get("error"):
        raise HTTPException(403, res["error"])
    return res


# ---------------------------------------------------------------------------
# Matches + messages
# ---------------------------------------------------------------------------
class InviteIn(BaseModel):
    to_name: str
    text: str = ""


def _my_matches(name: str) -> list[dict]:
    return [m for m in store().list("Matches") if name in (m["from_name"], m["to_name"])]


def _match_for(match_id: str, name: str) -> dict:
    m = next((m for m in _my_matches(name) if m["id"] == match_id), None)
    if not m:
        raise HTTPException(404, "საუბარი ვერ მოიძებნა.")
    return m


@app.post("/api/invite")
def invite(body: InviteIn, user: dict = Depends(current_user)):
    me_name = my_name(user)
    if not C.find_profile(body.to_name) or body.to_name == me_name:
        raise HTTPException(400, "ადამიანი ვერ მოიძებნა.")
    if any({m["from_name"], m["to_name"]} == {me_name, body.to_name} and m["status"] != "declined"
           for m in _my_matches(me_name)):
        raise HTTPException(409, "მოწვევა უკვე გაგზავნილია.")
    mid = C.short_id("M")
    store().append("Matches", {"id": mid, "from_name": me_name, "to_name": body.to_name,
                               "status": "pending", "created_at": C.now_iso()})
    if body.text.strip():
        store().append("Messages", {"id": C.short_id("X"), "match_id": mid, "author": me_name,
                                    "text": body.text.strip()[:1000], "created_at": C.now_iso()})
    return {"match_id": mid}


@app.get("/api/matches")
def matches(user: dict = Depends(current_user)):
    me_name = my_name(user)
    msgs = store().list("Messages")
    props = store().list("Proposals")
    out = []
    for m in _my_matches(me_name):
        other = m["to_name"] if m["from_name"] == me_name else m["from_name"]
        last = [x for x in msgs if x["match_id"] == m["id"]][-1:] or [None]
        p = C.find_profile(other) or {}
        prop = [x for x in props if x["match_id"] == m["id"]][-1:] or [None]
        out.append({**m, "other": other, "other_role": p.get("role", ""), "incoming": m["to_name"] == me_name,
                    "last": last[0], "proposal_status": (prop[0] or {}).get("status")})
    return sorted(out, key=lambda x: (x["last"] or x)["created_at"], reverse=True)


def _answer(match_id: str, action: str, user: dict):
    me_name = my_name(user)
    m = _match_for(match_id, me_name)
    if action not in ("accept", "decline") or m["to_name"] != me_name or m["status"] != "pending":
        raise HTTPException(400, "ეს მოქმედება ახლა შეუძლებელია.")
    store().update("Matches", match_id, {"status": "accepted" if action == "accept" else "declined"})
    return {"ok": True}


@app.post("/api/matches/{match_id}/accept")
def match_accept(match_id: str, user: dict = Depends(current_user)):
    return _answer(match_id, "accept", user)


@app.post("/api/matches/{match_id}/decline")
def match_decline(match_id: str, user: dict = Depends(current_user)):
    return _answer(match_id, "decline", user)


class MessageIn(BaseModel):
    text: str


@app.get("/api/matches/{match_id}/messages")
def messages(match_id: str, user: dict = Depends(current_user)):
    _match_for(match_id, my_name(user))
    return [x for x in store().list("Messages") if x["match_id"] == match_id]


@app.post("/api/matches/{match_id}/messages")
def send_message(match_id: str, body: MessageIn, user: dict = Depends(current_user)):
    me_name = my_name(user)
    m = _match_for(match_id, me_name)
    if m["status"] == "declined":
        raise HTTPException(400, "მოწვევა უარყოფილია.")
    row = {"id": C.short_id("X"), "match_id": match_id, "author": me_name,
           "text": body.text.strip()[:1000], "created_at": C.now_iso()}
    store().append("Messages", row)
    return row


# ---------------------------------------------------------------------------
# Trial project proposals (Task Designer). Both members confirm = approval.
# ---------------------------------------------------------------------------
class ProposeIn(BaseModel):
    area: str = ""
    days: int = 14
    start_date: str = ""


def _proposal(match_id: str):
    return ([p for p in store().list("Proposals") if p["match_id"] == match_id and p["status"] != "replaced"]
            [-1:] or [None])[0]


@app.get("/api/matches/{match_id}/proposal")
def get_proposal(match_id: str, user: dict = Depends(current_user)):
    _match_for(match_id, my_name(user))
    p = _proposal(match_id)
    return p and {**p, "plan": json.loads(p["plan"]), "confirmed_by": json.loads(p["confirmed_by"] or "[]")}


@app.post("/api/matches/{match_id}/proposal")
def make_proposal(match_id: str, body: ProposeIn, user: dict = Depends(current_user)):
    me_name = my_name(user)
    m = _match_for(match_id, me_name)
    if m["status"] != "accepted":
        raise HTTPException(400, "საცდელი პროექტი მხოლოდ მიღებული მოწვევის შემდეგ იწყება.")
    old = _proposal(match_id)
    if old and old["status"] == "started":
        raise HTTPException(400, "პროექტი უკვე დაწყებულია.")
    avoid = ""
    if old:
        avoid = json.loads(old["plan"]).get("name", "")
        store().update("Proposals", old["id"], {"status": "replaced"})
    try:
        res = TD.draft_plan([m["from_name"], m["to_name"]], body.area, body.days, body.start_date, avoid)
        res = json.loads(no_cyrillic(json.dumps(res, ensure_ascii=False)))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, friendly(exc)) from exc
    if not res["ok"]:
        raise HTTPException(422, "AI-მ ვერ შეადგინა სწორი გეგმა: " + "; ".join(res["issues"]))
    pid = C.short_id("PR")
    store().append("Proposals", {"id": pid, "match_id": match_id,
                                 "plan": json.dumps(res["plan"], ensure_ascii=False),
                                 "confirmed_by": "[]", "status": "proposed", "created_at": C.now_iso()})
    return get_proposal(match_id, user)


@app.post("/api/matches/{match_id}/proposal/confirm")
def confirm_proposal(match_id: str, user: dict = Depends(current_user)):
    me_name = my_name(user)
    m = _match_for(match_id, me_name)
    p = _proposal(match_id)
    if not p or p["status"] != "proposed":
        raise HTTPException(400, "დასადასტურებელი პროექტი არ არის.")
    confirmed = set(json.loads(p["confirmed_by"] or "[]")) | {me_name}
    fields = {"confirmed_by": json.dumps(sorted(confirmed), ensure_ascii=False)}
    sprint_id = None
    if confirmed >= {m["from_name"], m["to_name"]}:
        sprint_id = TD.publish_plan(json.loads(p["plan"]))
        fields["status"] = "started"
    store().update("Proposals", p["id"], fields)
    return {"started": bool(sprint_id), "sprint_id": sprint_id}


# ---------------------------------------------------------------------------
# Projects (board)
# ---------------------------------------------------------------------------
def _my_sprint(sprint_id: str, name: str) -> dict:
    s = C.get_sprint(sprint_id)
    if not s or name not in C.sprint_members(s):
        raise HTTPException(404, "პროექტი ვერ მოიძებნა.")
    return s


def _phase(s: dict) -> str:
    now, start, end = C.today(), C.parse_date(s["start_date"]), C.parse_date(s["end_date"])
    return "upcoming" if now < start else "finished" if now > end else "active"


@app.get("/api/projects")
def projects(user: dict = Depends(current_user)):
    me_name = my_name(user)
    tasks = store().list("Tasks")
    out = []
    for s in store().list("Sprints"):
        if me_name not in C.sprint_members(s) or s["name"].startswith("[TEST]"):
            continue
        st = [t for t in tasks if t["sprint_id"] == s["id"]]
        out.append({**s, "members": json.loads(s["members"]), "phase": _phase(s),
                    "done": sum(t["status"] == "done" for t in st), "total": len(st)})
    return out[::-1]


@app.get("/api/projects/{sprint_id}")
def project(sprint_id: str, user: dict = Depends(current_user)):
    me_name = my_name(user)
    s = _my_sprint(sprint_id, me_name)
    tasks = [t for t in store().list("Tasks") if t["sprint_id"] == sprint_id]
    review = AN.review_progress.invoke({"sprint_id": sprint_id})
    my_done = [x.split(" → ")[1] for x in review["submitted"] if x.startswith(me_name + " →")]
    return {**s, "members": json.loads(s["members"]), "phase": _phase(s), "tasks": tasks,
            "stress_active": C.today() >= C.parse_date(s["stress_date"]),
            "review": {"to_review": [m for m in C.sprint_members(s) if m != me_name and m not in my_done],
                       "unlocked": review["unlocked"], "status": review["status"]},
            "decision": AN.decision(sprint_id, me_name) if _phase(s) == "finished" else None}


class TaskMove(BaseModel):
    status: str


@app.patch("/api/tasks/{task_id}")
def move_task(task_id: str, body: TaskMove, user: dict = Depends(current_user)):
    me_name = my_name(user)
    task = next((t for t in store().list("Tasks") if t["id"] == task_id), None)
    if not task:
        raise HTTPException(404, "დავალება ვერ მოიძებნა.")
    _my_sprint(task["sprint_id"], me_name)
    if task["owner"] != me_name:
        raise HTTPException(403, "ბარათს მხოლოდ მისი პასუხისმგებელი გადააადგილებს.")
    if body.status not in C.STATUS:
        raise HTTPException(400, "არასწორი სტატუსი.")
    store().update("Tasks", task_id, {"status": body.status,
                                      "done_at": C.now_iso() if body.status == "done" else ""})
    return {"ok": True}


class ReviewIn(BaseModel):
    reviewee: str
    q1_delivery: int
    q2_deadlines: int
    q3_change: int
    q4_conflict: str
    q5_communication: int
    q6_skills_fit: int
    q7_continue: str
    q8_text: str = ""


@app.post("/api/projects/{sprint_id}/review")
def review(sprint_id: str, body: ReviewIn, user: dict = Depends(current_user)):
    me_name = my_name(user)
    _my_sprint(sprint_id, me_name)
    res = AN.save_review_direct(sprint_id=sprint_id, reviewer=me_name, **body.model_dump())
    if not res["saved"]:
        raise HTTPException(422, "; ".join(res["errors"]))
    return res


# ---------------------------------------------------------------------------
# AI agents in chat (project bubble): Project Assistant + Task Designer
# ---------------------------------------------------------------------------
AGENTS = {"assistant": PA, "designer": TD}
_graphs: dict = {}
_graph_lock = threading.Lock()


def _graph(kind: str):
    with _graph_lock:
        if kind not in _graphs:
            _graphs[kind] = AGENTS[kind].build_graph()
        return _graphs[kind]


class AgentIn(BaseModel):
    agent: str
    sprint_id: str
    thread: str = ""
    message: str = ""
    approve: bool | None = None


def friendly(exc: Exception) -> str:
    t = str(exc)
    if "429" in t or "rate" in t.lower():
        return "AI-ის უფასო ლიმიტი ამოიწურა. სცადე ერთ წუთში."
    if "401" in t or "api_key" in t.lower():
        return "AI-ს გასაღები არ მუშაობს."
    return "შეცდომა: " + t[:200]



# Model glitch guard: occasionally a few Cyrillic letters leak into Georgian words.
_CYR = dict(zip("абвгдежзиклмнопрстуфхцчшщыэюяАБВГДЕЖЗИКЛМНОПРСТУФХЦЧШЩЫЭЮЯ",
                "აბვგდეჟზიკლმნოპრსტუფხცჩშშიეიააბვგდეჟზიკლმნოპრსტუფხცჩშშიეია"))


def no_cyrillic(text: str) -> str:
    return "".join(_CYR.get(ch, ch) for ch in text or "")

@app.post("/api/agent")
def agent_chat(body: AgentIn, user: dict = Depends(current_user)):
    me_name = my_name(user)
    _my_sprint(body.sprint_id, me_name)
    if body.agent not in AGENTS:
        raise HTTPException(400, "უცნობი აგენტი.")
    g = _graph(body.agent)
    thread = body.thread or f"{user['id']}-{body.agent}-{body.sprint_id}-{uuid.uuid4().hex[:6]}"
    if not thread.startswith(user["id"] + "-"):
        raise HTTPException(403, "ეს საუბარი შენი არ არის.")
    cfg = {"configurable": {"thread_id": thread}}
    try:
        before = len(g.get_state(cfg).values.get("messages", []))
        if body.approve is not None:
            result = g.invoke(Command(resume=body.approve), cfg)
        else:
            context = (f"[კონტექსტი: მე ვარ {me_name}; პროექტი (sprint_id) = {body.sprint_id}; "
                       f"დღეს {date.today().isoformat()}]\n")
            result = g.invoke({"messages": [("user", context + body.message[:2000])]}, cfg)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(503, friendly(exc)) from exc
    new = result["messages"][before:]
    last = result["messages"][-1]
    reply = no_cyrillic(last.content) if isinstance(last, AIMessage) else ""
    if reply and not any("\u10d0" <= ch <= "\u10ff" for ch in reply) and len(reply) < 200:
        # The model sometimes answers in English after a tool call; keep the UI Georgian.
        if body.approve is True:
            reply = "შესრულდა: ცვლილება შენახულია."
        elif body.approve is False:
            reply = "გაუქმდა: არაფერი შეცვლილა."
    return {"thread": thread, "pending": C.pending_interrupt(g, cfg),
            "reply": reply,
            "tools": [m.name for m in new if isinstance(m, ToolMessage)]}


# ---------------------------------------------------------------------------
# Frontend
# ---------------------------------------------------------------------------
app.mount("/static", StaticFiles(directory=os.path.join(ROOT, "web")), name="static")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str = ""):
    return FileResponse(os.path.join(ROOT, "web", "index.html"))

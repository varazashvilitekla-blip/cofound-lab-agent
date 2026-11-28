"""CoFound Lab — web app with four AI agents (Streamlit).

Run locally: python -m streamlit run app.py
"""

from __future__ import annotations

import json
import os
import tempfile
import uuid
from datetime import date

import streamlit as st

st.set_page_config(page_title="CoFound Lab", page_icon="assets/icon.png", layout="wide")

# Secrets must be in the environment before the storage is created.
for key in ("GROQ_API_KEY", "SHEETS_WEBAPP_URL", "SHEETS_SECRET", "GROQ_MODEL", "GROQ_FALLBACK_MODEL"):
    try:
        if key in st.secrets and not os.getenv(key):
            os.environ[key] = str(st.secrets[key])
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        break

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402
from langgraph.types import Command  # noqa: E402

from cofound import common as C  # noqa: E402
from cofound import profile_analyst, profile_assistant, project_assistant, task_designer  # noqa: E402

C.set_store(C.make_store())
GREEN, BEIGE, BRICK, CHARCOAL, ERROR = "#133A2D", "#EEE5D9", "#744339", "#2C2E29", "#B42318"

st.markdown(f"""
<style>
@font-face {{font-family:'FiraGO'; src:url('app/static/fonts/FiraGO-Regular.woff2') format('woff2'); font-weight:400;}}
@font-face {{font-family:'FiraGO'; src:url('app/static/fonts/FiraGO-SemiBold.woff2') format('woff2'); font-weight:600;}}
@font-face {{font-family:'FiraGO'; src:url('app/static/fonts/FiraGO-Bold.woff2') format('woff2'); font-weight:700;}}
html, body, [class*="css"], .stMarkdown, button, input, textarea {{font-family:'FiraGO', sans-serif !important;}}
.stApp {{background:{BEIGE}; color:{CHARCOAL};}}
h1, h2, h3 {{color:{GREEN}; font-weight:700;}}
.block-container {{padding-top:1.2rem;}}
.stButton>button[kind="primary"] {{background:{GREEN}; border-color:{GREEN}; color:{BEIGE};}}
.col-head {{font-weight:700; padding:6px 10px; border-radius:8px; margin-bottom:8px;}}
.col-todo {{background:{CHARCOAL}; color:{BEIGE};}} .col-prog {{background:{BRICK}; color:{BEIGE};}}
.col-done {{background:{GREEN}; color:{BEIGE};}}
.card {{background:#FBF8F3; border:1px solid #D9CFC1; border-radius:10px; padding:10px 12px; margin-bottom:8px;}}
.card .t {{font-weight:600;}} .card .m {{font-size:0.82rem; color:#5d5f58;}}
.avatar {{display:inline-block; width:22px; height:22px; border-radius:50%; background:{GREEN}; color:{BEIGE};
          text-align:center; font-size:0.75rem; line-height:22px; margin-right:6px;}}
.stress {{background:{BRICK}; color:{BEIGE}; padding:8px 12px; border-radius:8px; margin:6px 0 12px;}}
.err {{color:{ERROR}; font-weight:600;}}
.hero {{background:{CHARCOAL}; color:{BEIGE}; border-radius:14px; padding:16px 22px; margin-bottom:10px;}}
.hero b {{font-size:1.2rem;}}
.approval {{border:2px solid {BRICK}; border-radius:10px; padding:10px 12px; background:#F6EEE6;}}
.agentbox {{border-left:4px solid {GREEN}; padding:4px 12px; margin-bottom:8px; color:#45473f;}}
</style>
""", unsafe_allow_html=True)

AGENTS = {
    "designer": (task_designer, "დავალების დიზაინერი",
                 "გუნდის პროფილებით ადგენს 1–14 დღიან საცდელ სპრინტს: შაბლონი, ვადები (უქმე დღეების გათვალისწინებით), სტრეს-მომენტი. დაფაზე აქვეყნებს შენი დადასტურებით.",
                 "მაგ.: „შეგვიდგინე 7-დღიანი სპრინტი Tekla-სა და Giorgi-სთვის, სფერო EdTech, ვიწყებთ 2026-12-29-ს.“"),
    "assistant": (project_assistant, "პროექტის ასისტენტი",
                  "პასუხობს „რა დაგვრჩა?“, აჯამებს გუნდის ჩატს, ალაგებს პრიორიტეტებს, აანალიზებს CSV ფაილს და შეხსენებას გზავნის შენი დადასტურებით.",
                  "მაგ.: „რა დაგვრჩა?“ ან „შეაჯამე გუნდის ჩატი.“"),
    "analyst": (profile_analyst, "პროფილის ანალიტიკოსი",
                "ინახავს ანონიმურ რივიუს უცვლელად, აჩვენებს მხოლოდ მაშინ, როცა ყველამ შეავსო, და ითვლის მაჩვენებლებს მხოლოდ დაფის მონაცემებით.",
                "მაგ.: „მაჩვენე Tekla-ს მაჩვენებლები.“"),
    "profile": (profile_assistant, "პროფილის ასისტენტი",
                "რეზიუმედან (PDF) ან ჩასმული ტექსტიდან ავსებს პროფილის მონახაზს. რაც არ წერია, გეკითხება. ინახავს შენი დადასტურებით.",
                "მაგ.: ჩასვი LinkedIn-ის About და Experience ტექსტი."),
}


# ---------------------------------------------------------------------------
# Session: one graph, thread and history per agent per browser session
# ---------------------------------------------------------------------------
def agent_state(key: str) -> dict:
    ss = st.session_state
    if f"ag_{key}" not in ss:
        try:
            graph, error = AGENTS[key][0].build_graph(), None
        except Exception as exc:  # noqa: BLE001
            graph, error = None, str(exc)
        ss[f"ag_{key}"] = {"graph": graph, "error": error, "chat": [], "trace": [], "pending": None,
                           "config": {"configurable": {"thread_id": f"{key}-{uuid.uuid4().hex[:8]}"}}}
    return ss[f"ag_{key}"]


def friendly_error(exc: Exception) -> str:
    text = str(exc)
    if "rate" in text.lower() or "429" in text:
        return "AI მოდელის უფასო ლიმიტი ამოიწურა. სცადე ერთ წუთში."
    if "api_key" in text.lower() or "401" in text:
        return "Groq-ის გასაღები არასწორია ან არ არის დამატებული Secrets-ში."
    if "Apps Script" in text or "script.google" in text:
        return "Google Sheets-თან კავშირი ვერ შედგა. შეამოწმე SHEETS_WEBAPP_URL და SHEETS_SECRET."
    return f"შეცდომა: {text[:300]}"


def run_agent(key: str, payload) -> None:
    a = agent_state(key)
    try:
        before = len(a["graph"].get_state(a["config"]).values.get("messages", []))
        result = a["graph"].invoke(payload, a["config"])
    except Exception as exc:  # noqa: BLE001
        a["chat"].append(("error", friendly_error(exc)))
        return
    new = result["messages"][before:]
    a["trace"] = [(m.name, m.content) for m in new if isinstance(m, ToolMessage)]
    a["pending"] = C.pending_interrupt(a["graph"], a["config"])
    last = result["messages"][-1]
    if a["pending"] is None and isinstance(last, AIMessage) and last.content:
        a["chat"].append(("assistant", last.content))
    refresh_board()


def render_agent(key: str, height: int = 430, extra_input=None) -> None:
    """Chat UI for one agent, with approve / deny buttons on interrupts."""
    module, title, about, example = AGENTS[key]
    a = agent_state(key)
    st.markdown(f'<div class="agentbox"><b>{title}</b>: {about}</div>', unsafe_allow_html=True)
    if a["graph"] is None:
        st.markdown(f'<p class="err">⚠ აგენტი ვერ ჩაირთო: {a["error"]}</p>', unsafe_allow_html=True)
        return
    box = st.container(height=height)
    with box:
        if not a["chat"]:
            st.caption(example)
        for role, text in a["chat"]:
            if role == "error":
                st.markdown(f'<p class="err">⚠ {text}</p>', unsafe_allow_html=True)
            else:
                with st.chat_message(role):
                    st.markdown(text)
        if a["trace"]:
            with st.expander(f"ინსტრუმენტები ბოლო პასუხში ({len(a['trace'])})"):
                for name, content in a["trace"]:
                    st.code(f"{name}: {content[:700]}", language="json")
    if a["pending"]:
        p = a["pending"]
        st.markdown(f'<div class="approval"><b>⚠ {p["question"]}</b></div>', unsafe_allow_html=True)
        st.json(p["details"])
        c1, c2 = st.columns(2)
        if c1.button("დადასტურება", type="primary", use_container_width=True, key=f"yes-{key}"):
            with st.spinner("ვასრულებ..."):
                run_agent(key, Command(resume=True))
            st.rerun()
        if c2.button("უარი", use_container_width=True, key=f"no-{key}"):
            with st.spinner("ვაუქმებ..."):
                run_agent(key, Command(resume=False))
            st.rerun()
    text = st.chat_input("დაწერე აგენტს...", key=f"in-{key}", disabled=a["pending"] is not None)
    if extra_input and not text:
        text = extra_input
    if text:
        a["chat"].append(("user", text if len(text) < 400 else text[:400] + " …"))
        with st.spinner("აგენტი ფიქრობს..."):
            run_agent(key, {"messages": [HumanMessage(text)]})
        st.rerun()


# ---------------------------------------------------------------------------
# Board data
# ---------------------------------------------------------------------------
if "board_version" not in st.session_state:
    st.session_state.board_version = 0


def refresh_board():
    st.session_state.board_version += 1


@st.cache_data(ttl=15, show_spinner=False)
def load(sheet: str, version: int):  # version busts the cache after changes
    return C.get_store().list(sheet)


# ---------------------------------------------------------------------------
# Header + who am I
# ---------------------------------------------------------------------------
left, right = st.columns([1, 6], vertical_alignment="center")
with left:
    st.image("assets/logo.png", width=110)
with right:
    st.markdown('<div class="hero"><b>სანამ პარტნიორს აირჩევ, მასთან ერთად იმუშავე.</b><br>'
                'CoFound Lab: ოთხი AI აგენტი პროფილიდან საცდელ სპრინტამდე და რივიუმდე.</div>',
                unsafe_allow_html=True)

if isinstance(C.get_store(), C.LocalStore):
    st.warning("დემო რეჟიმი: Google Sheets არ არის დაკავშირებული, მონაცემი მხოლოდ ამ სესიაშია.")

try:
    profiles = load("Profiles", st.session_state.board_version)
    sprints = load("Sprints", st.session_state.board_version)
    tasks = load("Tasks", st.session_state.board_version)
    data_error = None
except Exception as exc:  # noqa: BLE001
    profiles, sprints, tasks, data_error = [], [], [], friendly_error(exc)
if data_error:
    st.markdown(f'<p class="err">⚠ {data_error}</p>', unsafe_allow_html=True)

with st.sidebar:
    st.subheader("ვინ ხარ?")
    names = [p["name"] for p in profiles]
    me = st.selectbox("შენი პროფილი", names or ["—"], help="გამოიყენება გუნდის ჩატში. პროფილი შექმენი „პროფილის ასისტენტით“.")
    st.caption("პროფილები: " + (", ".join(names) if names else "ჯერ არ არის"))
    if st.button("↻ მონაცემების განახლება"):
        refresh_board()
        st.rerun()

tab_room, tab_design, tab_profile, tab_review = st.tabs(
    ["🗂 Project Room", "🧩 დავალების დიზაინერი", "👤 პროფილის ასისტენტი", "⭐ რივიუ და ანალიტიკა"])

# ---------------------------------------------------------------------------
# Tab 1: Project Room = board + project assistant + team chat
# ---------------------------------------------------------------------------
with tab_room:
    board_col, side_col = st.columns([3, 2], gap="large")
    with board_col:
        real = [s for s in sprints if not s["name"].startswith("[TEST]")] or sprints
        if not real:
            st.subheader("Project Room")
            st.write("ჯერ სპრინტი არ გაქვს. გადადი „დავალების დიზაინერზე“.")
            sid = None
        else:
            labels = {s["id"]: f'{s["name"]} ({s["id"]})' for s in sprints}
            ids = [s["id"] for s in real][::-1] + [s["id"] for s in sprints if s not in real]
            sid = st.selectbox("სპრინტი", ids, format_func=labels.get)
            sprint = next(s for s in sprints if s["id"] == sid)
            st_tasks = [t for t in tasks if t["sprint_id"] == sid]
            members = json.loads(sprint.get("members") or "[]")
            start, end = date.fromisoformat(sprint["start_date"][:10]), date.fromisoformat(sprint["end_date"][:10])
            stress = date.fromisoformat(sprint["stress_date"][:10])
            done_n = sum(t["status"] == "done" for t in st_tasks)
            today = C.today()
            st.subheader(sprint["name"])
            st.caption(f'მიზანი: {sprint["goal"]}')
            m1, m2, m3 = st.columns(3)
            if today < start:
                m1.metric("დაწყებამდე დღე", (start - today).days)
            else:
                m1.metric("დარჩა დღე", max(0, (end - today).days + 1))
            m2.metric("დასრულდა", f"{done_n}/{len(st_tasks)}")
            m3.markdown("**გუნდი**<br>" + " ".join(
                f'<span class="avatar">{m["name"][:1]}</span>{m["name"]} · {m.get("role", "")}'
                for m in members), unsafe_allow_html=True)
            st.progress(done_n / len(st_tasks) if st_tasks else 0.0)
            if today >= stress:
                st.markdown(f'<div class="stress">⚡ სტრეს-მომენტი ({stress}): {sprint["stress_moment"]}</div>',
                            unsafe_allow_html=True)
            else:
                st.caption(f"⚡ სტრეს-მომენტი დაიწყება {stress}-ს.")
            cols = st.columns(3)
            nxt = {"todo": "in_progress", "in_progress": "done"}
            for col, (status, label, css) in zip(cols, [("todo", "To do", "col-todo"),
                                                         ("in_progress", "In progress", "col-prog"),
                                                         ("done", "✓ Done", "col-done")]):
                with col:
                    items = [t for t in st_tasks if t["status"] == status]
                    st.markdown(f'<div class="col-head {css}">{label} · {len(items)}</div>', unsafe_allow_html=True)
                    for t in items:
                        late = status != "done" and date.fromisoformat(t["due_date"][:10]) < today
                        st.markdown(f'<div class="card"><div class="t">{t["title"]}</div><div class="m">'
                                    f'<span class="avatar">{t["owner"][:1]}</span>{t["owner"]} · '
                                    f'{"⚠ ვადა გავიდა · " if late else ""}{t["due_date"][:10]}</div></div>',
                                    unsafe_allow_html=True)
                        with st.expander("დეტალები"):
                            st.write(t.get("instruction") or "—")
                            if status in nxt and st.button("დაწყება" if status == "todo" else "ჩაბარება",
                                                           key=f"mv-{t['id']}"):
                                try:
                                    C.get_store().update("Tasks", t["id"], {
                                        "status": nxt[status],
                                        "done_at": C.now_iso() if nxt[status] == "done" else ""})
                                    refresh_board()
                                    st.rerun()
                                except Exception as exc:  # noqa: BLE001
                                    st.error(friendly_error(exc))
    with side_col:
        t_ai, t_chat = st.tabs(["AI ასისტენტი", "გუნდის ჩატი"])
        with t_ai:
            up = st.file_uploader("CSV ფაილი ანალიზისთვის", type=["csv"], key="csv")
            extra = None
            if up is not None and st.button("გააანალიზე ფაილი", key="csv-go"):
                extra = f"გააანალიზე ეს ფაილი ({up.name}):\n" + up.getvalue().decode("utf-8", "replace")[:20000]
            render_agent("assistant", height=380, extra_input=extra)
        with t_chat:
            if sid:
                msgs = [m for m in load("Chat", st.session_state.board_version) if m["sprint_id"] == sid]
                cbox = st.container(height=360)
                with cbox:
                    if not msgs:
                        st.caption("ჩატი ცარიელია.")
                    for m in msgs[-50:]:
                        st.markdown(f'**{m["author"]}** · <span style="font-size:0.75rem">{m["created_at"][11:16]}</span><br>{m["text"]}',
                                    unsafe_allow_html=True)
                msg = st.text_input("შეტყობინება", key="team-msg", placeholder=f"წერ როგორც {me}")
                if st.button("გაგზავნა", key="team-send") and msg.strip() and me != "—":
                    project_assistant.post_chat_message(sid, me, msg.strip())
                    refresh_board()
                    st.rerun()

with tab_design:
    render_agent("designer")

with tab_profile:
    pdf = st.file_uploader("რეზიუმე (PDF)", type=["pdf"], key="cv")
    extra = None
    if pdf is not None and st.button("წაიკითხე რეზიუმე", key="cv-go"):
        path = os.path.join(tempfile.gettempdir(), f"cv-{uuid.uuid4().hex[:6]}.pdf")
        with open(path, "wb") as fh:
            fh.write(pdf.getvalue())
        extra = f"ეს არის ჩემი რეზიუმე: {path}. შეავსე პროფილის მონახაზი."
    render_agent("profile", extra_input=extra)

with tab_review:
    render_agent("analyst")

st.divider()
st.caption("CoFound Lab · საცდელი დავალება დამფუძნებლის რეალურ იდეას არ ეხება · უქმე დღეები: date.nager.at · "
           "მონაცემები: Google Sheets · AI: Groq")

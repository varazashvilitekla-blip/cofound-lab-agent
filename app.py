"""CoFound Lab — Project Room (Streamlit). Run: python -m streamlit run app.py"""

from __future__ import annotations

import json
import os
import uuid
from datetime import date

import streamlit as st

st.set_page_config(page_title="CoFound Lab — Project Room", page_icon="assets/icon.png",
                   layout="wide")

# Secrets must be in the environment before agent.py creates its storage.
for key in ("GROQ_API_KEY", "SHEETS_WEBAPP_URL", "SHEETS_SECRET", "GROQ_MODEL"):
    try:
        if key in st.secrets and not os.getenv(key):
            os.environ[key] = str(st.secrets[key])
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        break

import agent  # noqa: E402
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402
from langgraph.types import Command  # noqa: E402

GREEN, BEIGE, BRICK, CHARCOAL, ERROR = "#133A2D", "#EEE5D9", "#744339", "#2C2E29", "#B42318"

st.markdown(f"""
<style>
@font-face {{font-family:'FiraGO'; src:url('app/static/fonts/FiraGO-Regular.woff2') format('woff2'); font-weight:400;}}
@font-face {{font-family:'FiraGO'; src:url('app/static/fonts/FiraGO-SemiBold.woff2') format('woff2'); font-weight:600;}}
@font-face {{font-family:'FiraGO'; src:url('app/static/fonts/FiraGO-Bold.woff2') format('woff2'); font-weight:700;}}
html, body, [class*="css"], .stMarkdown, button, input, textarea {{font-family:'FiraGO', sans-serif !important;}}
.stApp {{background:{BEIGE}; color:{CHARCOAL};}}
h1, h2, h3 {{color:{GREEN}; font-weight:700;}}
.block-container {{padding-top:1.4rem;}}
.stButton>button[kind="primary"] {{background:{GREEN}; border-color:{GREEN}; color:{BEIGE};}}
.stButton>button[kind="secondary"] {{border-color:{GREEN}; color:{GREEN}; background:transparent;}}
.col-head {{font-weight:700; padding:6px 10px; border-radius:8px; margin-bottom:8px;}}
.col-todo {{background:{CHARCOAL}; color:{BEIGE};}}
.col-prog {{background:{BRICK}; color:{BEIGE};}}
.col-done {{background:{GREEN}; color:{BEIGE};}}
.card {{background:#FBF8F3; border:1px solid #D9CFC1; border-radius:10px; padding:10px 12px; margin-bottom:8px;}}
.card .t {{font-weight:600; color:{CHARCOAL};}}
.card .m {{font-size:0.82rem; color:#5d5f58;}}
.avatar {{display:inline-block; width:22px; height:22px; border-radius:50%; background:{GREEN}; color:{BEIGE};
          text-align:center; font-size:0.75rem; line-height:22px; margin-right:6px;}}
.stress {{background:{BRICK}; color:{BEIGE}; padding:8px 12px; border-radius:8px; margin:6px 0 12px;}}
.err {{color:{ERROR}; font-weight:600;}}
.hero {{background:{CHARCOAL}; color:{BEIGE}; border-radius:14px; padding:18px 22px; margin-bottom:14px;}}
.hero b {{color:{BEIGE}; font-size:1.25rem;}}
.approval {{border:2px solid {BRICK}; border-radius:10px; padding:10px 12px; background:#F6EEE6;}}
</style>
""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Session state: one graph, thread and chat history per browser session
# ---------------------------------------------------------------------------
def init_session():
    ss = st.session_state
    if "graph" in ss:
        return
    ss.thread_id = f"web-{uuid.uuid4().hex[:8]}"
    ss.chat = []          # list of (role, text)
    ss.trace = []         # tool calls of the last turn
    ss.pending = None     # interrupt payload waiting for approval
    try:
        agent.set_store(agent.make_store())
        ss.graph = agent.build_graph()
        ss.setup_error = None
    except Exception as exc:  # noqa: BLE001
        ss.graph = None
        ss.setup_error = str(exc)


init_session()
ss = st.session_state
CONFIG = {"configurable": {"thread_id": ss.get("thread_id", "x")}}


def friendly_error(exc: Exception) -> str:
    text = str(exc)
    if "rate" in text.lower() or "429" in text:
        return "AI მოდელის უფასო ლიმიტი ამოიწურა. სცადე ერთ წუთში."
    if "api_key" in text.lower() or "401" in text:
        return "Groq-ის გასაღები არასწორია ან არ არის დამატებული Secrets-ში."
    if "Apps Script" in text or "script.google" in text:
        return "Google Sheets-თან კავშირი ვერ შედგა. შეამოწმე SHEETS_WEBAPP_URL და SHEETS_SECRET."
    return f"შეცდომა: {text[:300]}"


def run_agent(payload):
    """Invoke the graph with a user message or a Command(resume=...)."""
    try:
        before = len(ss.graph.get_state(CONFIG).values.get("messages", []))
        result = ss.graph.invoke(payload, CONFIG)
    except Exception as exc:  # noqa: BLE001
        ss.chat.append(("error", friendly_error(exc)))
        return
    new = result["messages"][before:]
    ss.trace = [(m.name, m.content) for m in new if isinstance(m, ToolMessage)]
    ss.pending = agent.pending_interrupt(ss.graph, CONFIG)
    if ss.pending is None:
        last = result["messages"][-1]
        if isinstance(last, AIMessage) and last.content:
            ss.chat.append(("assistant", last.content))


@st.cache_data(ttl=10, show_spinner=False)
def load_board(version: int):  # version busts the cache
    sprints = agent.STORE.list("Sprints")
    tasks = agent.STORE.list("Tasks")
    return sprints, tasks


if "board_version" not in ss:
    ss.board_version = 0


def refresh_board():
    ss.board_version += 1


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------
left, right = st.columns([1, 5], vertical_alignment="center")
with left:
    st.image("assets/logo.png", width=120)
with right:
    st.markdown('<div class="hero"><b>სანამ პარტნიორს აირჩევ, მასთან ერთად იმუშავე.</b><br>'
                'Project Room: AI ადგენს საცდელ სპრინტს, შენ და გუნდი მუშაობთ დაფაზე, '
                'ასისტენტი გეუბნება რა დარჩა.</div>', unsafe_allow_html=True)

if ss.graph is None:
    st.markdown(f'<p class="err">⚠ აგენტი ვერ ჩაირთო: {ss.setup_error}</p>', unsafe_allow_html=True)
    st.info("დაამატე GROQ_API_KEY (და SHEETS_WEBAPP_URL, SHEETS_SECRET) Streamlit Secrets-ში.")
    st.stop()

if isinstance(agent.STORE, agent.LocalStore):
    st.warning("დემო რეჟიმი: Google Sheets არ არის დაკავშირებული, მონაცემი მხოლოდ ამ სესიაშია.")

# ---------------------------------------------------------------------------
# Board + assistant
# ---------------------------------------------------------------------------
board_col, chat_col = st.columns([3, 2], gap="large")

with board_col:
    try:
        sprints, tasks = load_board(ss.board_version)
        board_error = None
    except Exception as exc:  # noqa: BLE001
        sprints, tasks, board_error = [], [], friendly_error(exc)

    if board_error:
        st.markdown(f'<p class="err">⚠ {board_error}</p>', unsafe_allow_html=True)
    elif not sprints:
        st.subheader("Project Room")
        st.write("ჯერ სპრინტი არ გაქვს. დაწერე ასისტენტს გუნდის წევრები, როლები და დაწყების თარიღი.")
    else:
        names = {s["id"]: f'{s["name"]} ({s["id"]})' for s in sprints}
        sid = st.selectbox("სპრინტი", list(names)[::-1], format_func=names.get)
        sprint = next(s for s in sprints if s["id"] == sid)
        sprint_tasks = [t for t in tasks if t["sprint_id"] == sid]
        members = json.loads(sprint.get("members") or "[]")
        end = date.fromisoformat(sprint["end_date"][:10])
        stress = date.fromisoformat(sprint["stress_date"][:10])
        done_n = sum(t["status"] == "done" for t in sprint_tasks)
        today = agent.today()

        st.subheader(sprint["name"])
        st.caption(f'მიზანი: {sprint["goal"]}')
        c1, c2, c3 = st.columns(3)
        start = date.fromisoformat(sprint["start_date"][:10])
        c1.metric("დარჩა დღე" if today >= start else "დაწყებამდე დღე",
                  max(0, (end - today).days + 1) if today >= start else (start - today).days)
        c2.metric("დასრულდა", f"{done_n}/{len(sprint_tasks)}")
        c3.markdown("**გუნდი**<br>" + " ".join(
            f'<span class="avatar">{m["name"][:1]}</span>{m["name"]} · {m.get("role", "")}'
            for m in members), unsafe_allow_html=True)
        st.progress(done_n / len(sprint_tasks) if sprint_tasks else 0.0)
        if today >= stress:
            st.markdown(f'<div class="stress">⚡ სტრეს-მომენტი ({stress}): {sprint["stress_moment"]}</div>',
                        unsafe_allow_html=True)
        else:
            st.caption(f"⚡ სტრეს-მომენტი დაიწყება {stress}-ს.")

        cols = st.columns(3)
        heads = [("todo", "To do", "col-todo"), ("in_progress", "In progress", "col-prog"),
                 ("done", "✓ Done", "col-done")]
        next_status = {"todo": "in_progress", "in_progress": "done"}
        for col, (status, label, css) in zip(cols, heads):
            with col:
                items = [t for t in sprint_tasks if t["status"] == status]
                st.markdown(f'<div class="col-head {css}">{label} · {len(items)}</div>',
                            unsafe_allow_html=True)
                for t in items:
                    late = status != "done" and date.fromisoformat(t["due_date"][:10]) < today
                    st.markdown(
                        f'<div class="card"><div class="t">{t["title"]}</div>'
                        f'<div class="m"><span class="avatar">{t["owner"][:1]}</span>{t["owner"]} · '
                        f'{"⚠ ვადა გავიდა · " if late else ""}{t["due_date"][:10]}</div></div>',
                        unsafe_allow_html=True)
                    with st.expander("დეტალები", expanded=False):
                        st.write(t.get("instruction") or "—")
                        st.caption(t["id"])
                        if status in next_status:
                            btn = "დაწყება" if status == "todo" else "ჩაბარება"
                            if st.button(btn, key=f"mv-{t['id']}"):
                                try:
                                    agent.STORE.update("Tasks", t["id"], {"status": next_status[status]})
                                    refresh_board()
                                    st.rerun()
                                except Exception as exc:  # noqa: BLE001
                                    st.error(friendly_error(exc))
        if st.button("↻ დაფის განახლება"):
            refresh_board()
            st.rerun()

with chat_col:
    st.subheader("AI ასისტენტი")
    quick = st.columns(3)
    preset = None
    if quick[0].button("რა დაგვრჩა?"):
        preset = "რა დაგვრჩა?"
    if quick[1].button("ვინ რას აკეთებს?"):
        preset = "მაჩვენე დავალებები პასუხისმგებლების მიხედვით."
    if quick[2].button("უქმე დღეები"):
        preset = "რა უქმე დღეებია საქართველოში ამ თვეში და მომავალ თვეში?"

    box = st.container(height=470)
    with box:
        if not ss.chat:
            st.caption("მაგალითი: „ვართ ნინო (დიზაინერი, Figma) და ლუკა (დეველოპერი, Python). "
                       "შეგვიდგინე 7-დღიანი საცდელი სპრინტი, ვიწყებთ ხვალ.“")
        for role, text in ss.chat:
            if role == "error":
                st.markdown(f'<p class="err">⚠ {text}</p>', unsafe_allow_html=True)
            else:
                with st.chat_message(role):
                    st.markdown(text)
        if ss.trace:
            with st.expander(f"ინსტრუმენტები ბოლო პასუხში ({len(ss.trace)})"):
                for name, content in ss.trace:
                    st.code(f"{name}: {content[:600]}", language="json")

    if ss.pending:
        p = ss.pending
        st.markdown(f'<div class="approval"><b>⚠ {p["question"]}</b></div>', unsafe_allow_html=True)
        st.json(p["details"])
        a, b = st.columns(2)
        if a.button("დადასტურება", type="primary", use_container_width=True):
            with st.spinner("ვასრულებ..."):
                run_agent(Command(resume=True))
            refresh_board()
            st.rerun()
        if b.button("უარი", use_container_width=True):
            with st.spinner("ვაუქმებ..."):
                run_agent(Command(resume=False))
            refresh_board()
            st.rerun()

    prompt = st.chat_input("დაწერე ასისტენტს...", disabled=ss.pending is not None)
    text = prompt or preset
    if text:
        ss.chat.append(("user", text))
        with st.spinner("ასისტენტი ფიქრობს..."):
            run_agent({"messages": [HumanMessage(text)]})
        refresh_board()
        st.rerun()

st.divider()
st.caption("CoFound Lab · საცდელი დავალება დამფუძნებლის რეალურ იდეას არ ეხება · "
           "უქმე დღეები: date.nager.at · დაფა: Google Sheets · AI: Groq")

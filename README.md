# CoFound Lab — AI Agents

> Work together before you choose a co-founder.

Four LangGraph agents behind **CoFound Lab**, a platform where founders test collaboration on a 1–14 day trial project before committing.
BTU · Vibe Coding & AI Agents · final project.

- **Website:** https://cofound-lab.onrender.com · code: [cofound-lab-website](https://github.com/varazashvilitekla-blip/cofound-lab-website)
- **Streamlit demo:** https://cofound-lab-room.streamlit.app

## Agents

| Agent | What it does | Human approval |
|---|---|---|
| **Profile Assistant** | Fills a profile from a CV (PDF) or pasted text; marks AI-filled fields, never invents missing ones | Save profile |
| **Task Designer** | Builds a trial project from the team's roles, balances workload, skips Georgian public holidays; edits deadlines, details or the whole idea | Publish plan, replace idea |
| **Project Assistant** | Answers "what's left / who has which deadline", sets priorities, analyzes CSV, sends reminders; accepts **voice questions** (Deepgram `nova-3`, Georgian) | Send email, delete card |
| **Profile Analyst** | Stores anonymous, immutable reviews; opens them double-blind; computes metrics from board data only; writes an AI summary | Submit review |

Each agent has its own tools, memory (`thread_id`) and `interrupt()` before sensitive actions. One notebook per agent in `notebooks/` (run 1 → 4).

## Stack

LangGraph · Groq (`openai/gpt-oss-120b`, fallback `gpt-oss-20b`) · Deepgram (speech-to-text) · Nager.Date API (holidays) · Google Sheets via Apps Script (data + email).

## Structure

| Path | Purpose |
|---|---|
| `cofound/` | The four agents + shared core (installable package, `pyproject.toml`) |
| `notebooks/` | 4 notebooks with outputs and evaluation tables |
| `apps_script/Code.gs` | Google Sheets backend (reviews are append-only) |
| `app.py`, `main.py` | Streamlit demo and CLI |

## Run

1. Google Sheet → Extensions → Apps Script → paste `apps_script/Code.gs` → set Script Property `SHARED_SECRET` → run `setup()` → deploy as Web app.
2. Secrets: `GROQ_API_KEY`, `SHEETS_WEBAPP_URL`, `SHEETS_SECRET`, `DEEPGRAM_API_KEY` for voice (never commit them).
3. `pip install -r requirements.txt` → `python main.py` or `streamlit run app.py`.

Use as a package:
```bash
pip install "cofound-lab-agents @ https://github.com/varazashvilitekla-blip/cofound-lab-agent/archive/refs/heads/main.zip"
```

## Limitations

- Groq free tier: 8K tokens/min, 200K/day per model.
- Chat memory is in-memory and lost on restart; data stays in Sheets.
- Google Sheets is slow (1–3 s per call) — fine for an MVP, not for scale.
- The Sheet owner can see review authors.
- LinkedIn URLs can't be read (no free API) — use PDF or pasted text.

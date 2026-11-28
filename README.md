# CoFound Lab — Project Room Agent

> სანამ პარტნიორს აირჩევ, მასთან ერთად იმუშავე.

CoFound Lab-ზე სტარტაპის დამფუძნებლები თანადამფუძნებლის არჩევამდე ერთად მუშაობენ 1–14 დღიან საცდელ სპრინტზე. ეს რეპოზიტორია შეიცავს Project Room-ის AI აგენტს და ვებ-ინტერფეისს.

**აგენტის ორი როლი**

* **Task Designer**: გუნდის (2–4 ადამიანი) როლებისა და უნარების მიხედვით ადგენს საცდელ პროექტს. პროექტი დამფუძნებლის რეალურ იდეას არ ეხება. აგენტი ამოწმებს, რომ დატვირთვა თანაბარია და ვადები უქმე დღეებს არ ემთხვევა. სპრინტის შუაში (~55%) ამატებს სტრეს-მომენტს.
* **Project Assistant**: პასუხობს კითხვებზე „რა დაგვრჩა?“ და „ვის რა აქვს?“. გადააქვს ბარათები, ამატებს დავალებებს და გზავნის შეხსენებებს. გუნდის წევრის სახელით არაფერს წერს.

## არქიტექტურა

```
Streamlit (app.py) / CLI (main.py) / Colab notebook
        │
        ▼
LangGraph StateGraph (agent.py) ── Groq LLM (openai/gpt-oss-120b, free tier)
        │ tools
        ├── Nager.Date API ............ Georgian public holidays (no key)
        └── Google Apps Script web app  Google Sheets: Sprints / Tasks / Log, + MailApp email
```

| მოთხოვნა | სად არის |
|---|---|
| 2+ გარე სერვისი | Nager.Date, Google Sheets (Apps Script) |
| მეხსიერება | `InMemorySaver` + `thread_id` (ერთ სესიაში) |
| ადამიანის დადასტურება | `delete_task`, `send_reminder_email` → `interrupt()` → `Command(resume=True/False)` |
| Notebook | `CoFound_Lab_Agent.ipynb`: tools, graph diagram, ტესტები, approve/deny, eval ცხრილი |

## ფაილები

| ფაილი | დანიშნულება |
|---|---|
| `agent.py` | Tools, StateGraph, `build_graph()` |
| `app.py` | Streamlit Project Room: დაფა (To do / In progress / Done) + AI ასისტენტი |
| `main.py` | CLI ჩატი ტერმინალში |
| `apps_script/Code.gs` | Google Sheets backend (`doPost`, secret-ის შემოწმება, იმეილი) |
| `CoFound_Lab_Agent.ipynb` | დავალების Notebook გაშვებული შედეგებით |
| `static/fonts/` | FiraGO (SIL Open Font License, `OFL.txt`) |

## გაშვება

### 1. Google Sheets backend
1. შექმენი Google Sheet → **Extensions → Apps Script** → ჩასვი `apps_script/Code.gs`.
2. **Project Settings → Script Properties** → `SHARED_SECRET` = გრძელი შემთხვევითი სტრიქონი.
3. გაუშვი `setup()` და დაუშვი ნებართვები.
4. **Deploy → New deployment → Web app** (Execute as: Me, Access: Anyone) → დააკოპირე `/exec` ბმული.

### 2. Secrets
`.streamlit/secrets.toml` (GitHub-ზე არ იტვირთება, ნიმუში: `.streamlit/secrets.toml.example`):
```toml
GROQ_API_KEY = "..."
SHEETS_WEBAPP_URL = "https://script.google.com/macros/s/.../exec"
SHEETS_SECRET = "..."
```

### 3. ლოკალურად
```bash
python3 -m venv .venv && source .venv/bin/activate      # Windows: py -m venv .venv
python -m pip install -r requirements.txt
python main.py                      # CLI
python -m streamlit run app.py      # web
```
თუ Sheets-ის ცვლადები არ არის მითითებული, აპი დემო რეჟიმში ეშვება და მონაცემი მხოლოდ მეხსიერებაშია.

### 4. Streamlit Community Cloud
share.streamlit.io → New app → ეს რეპოზიტორია, main file `app.py` → Advanced settings → Secrets (იგივე სამი ჩანაწერი) → Deploy.

## შეზღუდვები (გულწრფელად)

* მეხსიერება დროებითია: აპის რესტარტისას საუბრის ისტორია იკარგება. დაფა Sheet-შია და რჩება.
* Apps Script endpoint საჯაროა. საერთო secret ბოროტად გამოყენებისგან სრულად არ იცავს. იმეილზე დღიური ლიმიტი 20-ია.
* Groq-ის უფასო გეგმას მოთხოვნების ლიმიტი აქვს. ლიმიტის ამოწურვისას აპი შეცდომის შეტყობინებას აჩვენებს.
* დავალების შესრულება თვითდეკლარირებულია: ბარათს Done-ში თავად პასუხისმგებელი გადაიტანს.
* MVP-ის ნაწილი არ არის: რეგისტრაცია, მეჩინგი, ჩატი გუნდელებს შორის, რივიუ და პროფილის ანალიტიკოსი.

## წყაროები
* Nager.Date API: https://date.nager.at
* Google Apps Script web apps: https://developers.google.com/apps-script/guides/web
* LangGraph interrupts: https://docs.langchain.com/oss/python/langgraph/interrupts
* Groq models & deprecations: https://console.groq.com/docs/deprecations
* FiraGO font: https://github.com/bBoxType/FiraGO (SIL OFL 1.1)

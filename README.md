# CoFound Lab — 4 AI Agents

> სანამ პარტნიორს აირჩევ, მასთან ერთად იმუშავე.

**ვებსაიტი (FastAPI + HTML/CSS/JS):** https://cofound-lab.onrender.com (Render, უფასო გეგმა: 15 წუთის უმოქმედობის შემდეგ პირველი გახსნა ~1 წუთს სჭირდება)  
**აგენტების დემო (Streamlit):** https://cofound-lab-room.streamlit.app

## ვებსაიტი

ნამდვილი ვებსაიტი: `server.py` (FastAPI API) + `web/` (HTML, CSS, vanilla JS, build-ის გარეშე). ოთხივე აგენტი საიტის შიგნით მუშაობს:

| გვერდი | აგენტი | რა ხდება |
|---|---|---|
| რეგისტრაცია → პროფილის შექმნა | პროფილის ასისტენტი | CV PDF ან ჩასმული ტექსტი → AI ავსებს ველებს (მონიშნულია `AI`), მომხმარებელი ამოწმებს და ინახავს |
| ჩატი → „საცდელი პროექტი“ | დავალების დიზაინერი | AI ადგენს გეგმას (უქმე დღეები Nager.Date-დან); „სხვა ვერსია“; დაფაზე გადის მხოლოდ ორივეს დადასტურების შემდეგ |
| პროექტის დაფა → AI ბურთულა | პროექტის ასისტენტი + დიზაინერი | To do / In progress / Done; ჩატი აგენტთან; ვადის/დეტალის/იდეის შეცვლა და იმეილი — **დადასტურება / უარი** ღილაკებით (`interrupt()`) |
| რივიუ → გადაწყვეტილება → პროფილი | პროფილის ანალიტიკოსი | ანონიმური რივიუ (შეცვლა შეუძლებელია), double-blind გახსნა, მაჩვენებლები მხოლოდ დაფის მონაცემებით, AI შეჯამება |

უსაფრთხოება: პაროლი ინახება PBKDF2 ჰეშით, შესვლა HMAC-ით ხელმოწერილი ტოკენით; ბარათს მხოლოდ მისი პასუხისმგებელი გადაიტანს; AI-ის საუბარი (thread) მხოლოდ მის ავტორს ეკუთვნის.

ლოკალურად: `pip install -r requirements.txt` → `uvicorn server:app --port 7860`. ჰოსტინგი: `Dockerfile`, Render Free Web Service (Frankfurt). საჭირო Secrets: `GROQ_API_KEY`, `SHEETS_WEBAPP_URL`, `SHEETS_SECRET`, `APP_SECRET`.

CoFound Lab-ზე სტარტაპის დამფუძნებლები თანადამფუძნებლის არჩევამდე ერთად მუშაობენ 1–14 დღიან საცდელ სპრინტზე. პლატფორმას ოთხი AI აგენტი აქვს. თითოეული ცალკე LangGraph აგენტია: საკუთარი ინსტრუმენტებით, მეხსიერებით და ადამიანის დადასტურებით.

| # | აგენტი | INPUT | OUTPUT | დადასტურება (`interrupt()`) | Notebook |
|---|---|---|---|---|---|
| 1 | **პროფილის ასისტენტი** | რეზიუმე PDF ან ჩასმული ტექსტი | წინასწარ შევსებული პროფილი | პროფილის შენახვა | `notebooks/1_Profile_Assistant.ipynb` |
| 2 | **დავალების დიზაინერი** | გუნდი, სფერო, ხანგრძლივობა; ცვლილების თხოვნები | საცდელი პროექტი დაფაზე; შეცვლილი ვადები/დეტალები ან ახალი იდეა | გამოქვეყნება, იდეის შეცვლა | `notebooks/2_Task_Designer.ipynb` |
| 3 | **პროექტის ასისტენტი** | კითხვა ჩატში ან CSV ფაილი | სტატუსი, ჩატის შეჯამება, პრიორიტეტები, ანალიზი, შეხსენება | იმეილი, ბარათის წაშლა | `notebooks/3_Project_Assistant.ipynb` |
| 4 | **პროფილის ანალიტიკოსი** | ანონიმური რივიუ, „გააგრძელებდი?“, კომენტარი | ანონიმური რივიუები, მაჩვენებლები, თვისებები | რივიუს გაგზავნა (შეცვლა შეუძლებელია) | `notebooks/4_Profile_Analyst.ipynb` |

რეკომენდებული გაშვების რიგი: 1 → 2 → 3 → 4. მე-2 Notebook-ს სჭირდება პროფილები, რომლებიც პირველში იქმნება; მე-3-ს — სპრინტი მე-2-დან.

### დავალების დიზაინერი: გეგმის შეცვლა

| გუნდს უნდა | ინსტრუმენტი | წესი |
|---|---|---|
| გამოქვეყნებამდე რაიმე არ მოსწონს | საუბარში გადაკეთება + `check_plan` | — |
| ვადის გადაწევა | `update_task(due_date)` | სპრინტის შიგნით, არა უქმე დღეზე (Nager.Date), დატვირთვა თანაბარი |
| სათაური / ინსტრუქცია / პასუხისმგებელი | `update_task` | პასუხისმგებელი გუნდის წევრია; დასრულებული დავალება აღარ იცვლება |
| სპრინტის მიზანი, სტრეს-მომენტი, ბოლო თარიღი | `update_sprint` | 1–14 დღე; ყველა დავალების ვადა ეტევა |
| მთლიანად სხვა იდეა | `replace_sprint_idea` (**დადასტურებით**) | იგივე გუნდი და თარიღები; აკრძალულია, თუ რომელიმე დავალება დასრულებულია |

## არქიტექტურა

```
Streamlit (app.py, 4 ჩანართი) / CLI (main.py) / 4 Colab notebook
        │
        ▼
cofound/common.py ── საერთო graph: agent → tools → agent, InMemorySaver, interrupt()
cofound/{profile_assistant, task_designer, project_assistant, profile_analyst}.py
        │
        ├── Groq LLM: openai/gpt-oss-120b, fallback openai/gpt-oss-20b (უფასო გეგმა)
        ├── Nager.Date API ............ საქართველოს უქმე დღეები (გასაღების გარეშე)
        └── Google Apps Script web app  Google Sheets: Profiles, Sprints, Tasks, Chat,
                                        Reviews (მხოლოდ დამატება), Comments, Log + MailApp
```

**რატომ რჩება ყველაფერი უსაფრთხოდ:**
- სენსიტიური ინსტრუმენტი `interrupt()`-ს მოქმედებამდე იძახებს და tools კვანძში პირველი სრულდება. resume-ზე კვანძი თავიდან ეშვება, ამიტომ წინ შესრულებული არაფერი მეორდება. ერთ ნაბიჯზე მხოლოდ ერთი სენსიტიური მოქმედება სრულდება.
- რივიუების შეცვლას და წაშლას Apps Script სერვერის მხარეს კრძალავს (`IMMUTABLE = ['Reviews']`).
- იმეილი ყოველთვის „CoFound Lab AI ასისტენტის“ ხელმოწერით იგზავნება, არასოდეს გუნდის წევრის სახელით.

## ფაილები

| ფაილი | დანიშნულება |
|---|---|
| `cofound/` | ოთხი აგენტი + საერთო ბირთვი |
| `app.py` | Streamlit: Project Room (დაფა, ასისტენტი, გუნდის ჩატი, CSV) + 3 აგენტის ჩანართი |
| `main.py` | CLI: აირჩიე აგენტი, `switch`, `exit` |
| `notebooks/` | 4 Notebook გაშვებული შედეგებითა და შეფასების ცხრილებით |
| `apps_script/Code.gs` | Google Sheets backend |
| `CoFound_Lab_Agent.ipynb`, `agent.py` | v1: ერთი აგენტი (Task Designer + Assistant ერთად), შენახულია ისტორიისთვის |

## გაშვება

1. **Sheets:** Google Sheet → Extensions → Apps Script → ჩასვი `apps_script/Code.gs` → Script Properties: `SHARED_SECRET` → გაუშვი `setup()` → Deploy → Web app (Execute as: Me, Access: Anyone) → დააკოპირე `/exec`.
2. **Secrets** (`.streamlit/secrets.toml`, GitHub-ზე არ იტვირთება; ნიმუში: `secrets.toml.example`): `GROQ_API_KEY`, `SHEETS_WEBAPP_URL`, `SHEETS_SECRET`.
3. **ლოკალურად:**
   ```bash
   python3 -m venv .venv && source .venv/bin/activate
   python -m pip install -r requirements.txt
   python main.py                    # CLI
   python -m streamlit run app.py    # web
   ```
4. **Streamlit Cloud:** share.streamlit.io → ეს რეპო → `app.py` → Secrets → Deploy.

## შეზღუდვები (გულწრფელად)

- **LinkedIn-ის ბმულს ვერ კითხულობს:** უფასო API არ არსებობს და scraping დაბლოკილია. სანაცვლოდ PDF ან ჩასმული ტექსტი გამოიყენება.
- **Groq-ის უფასო ლიმიტი:** 8 000 ტოკენი წუთში და 200 000 დღეში თითო მოდელზე. ლიმიტის ამოწურვისას აგენტი სათადარიგო მოდელზე გადადის, ორივეს ამოწურვისას კი შეცდომას აჩვენებს.
- **მეხსიერება დროებითია:** საუბრის ისტორია რესტარტისას იკარგება. მონაცემები Sheet-შია და რჩება.
- **Sheets ბაზა არ არის:** თითო მოთხოვნა 1–3 წამია და ბევრი მომხმარებლისთვის არ გამოდგება. რეალურ პროდუქტს Supabase/Postgres დასჭირდება.
- **ავტორიზაცია არ არის:** „ვინ ხარ?“ საიტზე უბრალო არჩევანია. რივიუს ანონიმურობა მხოლოდ აგენტის დონეზეა დაცული; Sheet-ის მფლობელი ავტორს ხედავს.
- **დავალების შესრულება თვითდეკლარირებულია:** ანალიტიკოსის მაჩვენებლები იმაზეა დამოკიდებული, ვინ როდის გადაიტანა ბარათი Done-ში.
- **ტონი:** LLM ზოგჯერ მაინც წერს „!“-ს ან უხეშ ქართულს. დეტალები შეფასების ცხრილებშია.

## წყაროები
- Nager.Date API: https://date.nager.at
- Google Apps Script web apps: https://developers.google.com/apps-script/guides/web
- LangGraph interrupts: https://docs.langchain.com/oss/python/langgraph/interrupts
- Groq rate limits: https://console.groq.com/docs/rate-limits · deprecations: https://console.groq.com/docs/deprecations
- FiraGO font: https://github.com/bBoxType/FiraGO (SIL OFL 1.1)

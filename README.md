# CoFound Lab — 4 AI აგენტი

> სანამ პარტნიორს აირჩევ, მასთან ერთად იმუშავე.

**ვებსაიტი:** https://cofound-lab.onrender.com · კოდი: [cofound-lab-website](https://github.com/varazashvilitekla-blip/cofound-lab-website)
**აგენტების დემო (Streamlit):** https://cofound-lab-room.streamlit.app

BTU · Vibe Coding & AI Agents · საბოლოო პროექტი

ეს რეპო შეიცავს მხოლოდ AI აგენტებს: Python პაკეტს `cofound`, 4 Notebook-ს, Streamlit დემოს, CLI-ს და Google Sheets backend-ს (Apps Script). ვებსაიტი ცალკე რეპოშია და აგენტებს პაკეტად აყენებს:

```bash
pip install "cofound-lab-agents @ https://github.com/varazashvilitekla-blip/cofound-lab-agent/archive/refs/heads/main.zip"
```

---

## ოთხი AI აგენტი

თითოეული ცალკე LangGraph აგენტია: საკუთარი ინსტრუმენტებით, მეხსიერებით (`thread_id`) და ადამიანის დადასტურებით (`interrupt()`) სენსიტიურ მოქმედებებზე.

| # | აგენტი | მოკლე აღწერა | სად მუშაობს საიტზე | დადასტურება | Notebook |
|---|---|---|---|---|---|
| 1 | **პროფილის ასისტენტი** | CV-დან ან ტექსტიდან ავსებს პროფილს და მონიშნავს, რომელი ველი შეავსო AI-მ. რასაც ვერ პოულობს, არ იგონებს. | რეგისტრაციის შემდეგ, „შევქმნათ შენი პროფილი“ | პროფილის შენახვა | `notebooks/1_Profile_Assistant.ipynb` |
| 2 | **დავალების დიზაინერი** | ადგენს საცდელ პროექტს გუნდის როლებით, თანაბარი დატვირთვით და საქართველოს უქმე დღეების გათვალისწინებით. ცვლის ვადებს, დეტალებს ან მთლიან იდეას. | ჩატი → „საცდელი პროექტი“; დაფაზე AI ბურთულა → „გეგმის შეცვლა“ | გამოქვეყნება, იდეის შეცვლა | `notebooks/2_Task_Designer.ipynb` |
| 3 | **პროექტის ასისტენტი** | პასუხობს, რა დარჩა და ვის რა ვადა აქვს, ალაგებს პრიორიტეტებს, აანალიზებს CSV-ს, აგზავნის შეხსენებას. გუნდის წევრის სახელით არაფერს წერს. | დაფაზე AI ბურთულა → „ასისტენტი“ | იმეილი, ბარათის წაშლა | `notebooks/3_Project_Assistant.ipynb` |
| 4 | **პროფილის ანალიტიკოსი** | ინახავს ანონიმურ რივიუს (შეცვლა შეუძლებელია), ხსნის მას double-blind წესით, ითვლის მაჩვენებლებს მხოლოდ დაფის მონაცემებით და წერს AI შეჯამებას. | რივიუ, გადაწყვეტილება, პროფილის გვერდი | რივიუს გაგზავნა | `notebooks/4_Profile_Analyst.ipynb` |

Notebook-ების რეკომენდებული რიგი: 1 → 2 → 3 → 4 (მე-2-ს სჭირდება პროფილები პირველიდან, მე-3-ს სპრინტი მე-2-დან).

### დავალების დიზაინერი: რისი შეცვლა შეიძლება

| გუნდს უნდა | ინსტრუმენტი | წესი |
|---|---|---|
| ვადის გადაწევა | `update_task(due_date)` | სპრინტის შიგნით, არა უქმე დღეზე, დატვირთვა თანაბარი |
| სათაური / ინსტრუქცია / პასუხისმგებელი | `update_task` | დასრულებული დავალება აღარ იცვლება |
| მიზანი, სტრეს-მომენტი, ბოლო თარიღი | `update_sprint` | 1–14 დღე; ყველა ვადა უნდა ეტეოდეს |
| მთლიანად სხვა იდეა | `replace_sprint_idea` (**დადასტურებით**) | სხვა შაბლონი, ქართული ტექსტი, სტრეს-მომენტი პირობის ცვლილებაა; აკრძალულია, თუ რომელიმე დავალება დასრულებულია |

---

## არქიტექტურა

```
ვებსაიტი (ცალკე რეპო) / Streamlit (app.py) / CLI (main.py) / 4 Notebook
        │
        ▼
cofound/common.py ── საერთო graph: agent → tools → agent, InMemorySaver, interrupt()
cofound/{profile_assistant, task_designer, project_assistant, profile_analyst}.py
        │
        ├── Groq LLM: openai/gpt-oss-120b, სათადარიგო openai/gpt-oss-20b (უფასო გეგმა)
        ├── Nager.Date API ........... საქართველოს უქმე დღეები (გასაღების გარეშე)
        └── Google Apps Script ....... Google Sheets: Users, Profiles, Matches, Messages, Proposals,
                                       Sprints, Tasks, Reviews (მხოლოდ დამატება), Comments, Log + MailApp
```

**უსაფრთხოება:**
- სენსიტიური ინსტრუმენტი `interrupt()`-ს მოქმედებამდე იძახებს; ერთ ნაბიჯზე მხოლოდ ერთი სენსიტიური მოქმედება სრულდება.
- რივიუს შეცვლას და წაშლას Apps Script სერვერის მხარეს კრძალავს (`IMMUTABLE = ['Reviews']`).

---

## ფაილები

| ფაილი | დანიშნულება |
|---|---|
| `cofound/` | ოთხი აგენტი და საერთო ბირთვი (პაკეტი, `pyproject.toml`) |
| `apps_script/Code.gs` | Google Sheets backend (ვებსაიტის ცხრილებიც: Users, Matches, Messages, Proposals) |
| `notebooks/` | 4 Notebook გაშვებული შედეგებითა და შეფასების ცხრილებით |
| `app.py`, `main.py` | Streamlit დემო და CLI (აგენტების სწრაფი ტესტისთვის) |
| `CoFound_Lab_Agent.ipynb`, `agent.py` | v1: ერთი აგენტი, შენახულია ისტორიისთვის |

---

## გაშვება

1. **Sheets:** Google Sheet → Extensions → Apps Script → ჩასვი `apps_script/Code.gs` → Script Properties: `SHARED_SECRET` → გაუშვი `setup()` → Deploy → Web app (Execute as: Me, Access: Anyone) → დააკოპირე `/exec` ბმული.
2. **Secrets:** `GROQ_API_KEY`, `SHEETS_WEBAPP_URL`, `SHEETS_SECRET` (`.streamlit/secrets.toml` ან Colab Secrets; ნიმუში: `secrets.toml.example`). GitHub-ზე არასოდეს ატვირთო.
3. **ლოკალურად:**
   ```bash
   python3 -m venv .venv && source .venv/bin/activate
   python -m pip install -r requirements.txt
   python main.py                    # CLI
   python -m streamlit run app.py    # Streamlit დემო
   ```
4. **Notebook-ები:** გახსენი Colab-ში, ჩართე 3 Secret და გაუშვი რიგით 1 → 4.

## ტესტები

- **დიზაინერის ცვლილებები (13):** უქმე დღე, სპრინტის გარეთ, დატვირთვის დისბალანსი, იგივე შაბლონი, ინგლისური სათაურები, დადასტურება/უარი, შეცვლა დასრულებული სამუშაოს შემდეგ.
- **ოთხივე აგენტი (18)** და Notebook-ების შეფასების ცხრილები.
- **ვებსაიტში** აგენტები ნამდვილი Groq-ით და Sheets-ით შემოწმდა (დეტალები ვებსაიტის რეპოში).

## შეზღუდვები (გულწრფელად)

- **მეხსიერება დროებითია:** საუბრის ისტორია (`InMemorySaver`) რესტარტისას იკარგება; მონაცემები Sheets-შია და რჩება.
- **Groq-ის უფასო ლიმიტი:** 8 000 ტოკენი წუთში და 200 000 დღეში თითო მოდელზე. ამოწურვისას აგენტი სათადარიგო მოდელზე გადადის.
- **Sheets ბაზა არ არის:** თითო მოთხოვნა 1–3 წამია. რეალურ პროდუქტს Postgres დასჭირდება.
- **ანონიმურობა:** აგენტი რივიუს ავტორს არავის აჩვენებს, მაგრამ Sheet-ის მფლობელი ავტორს ხედავს.
- **Streamlit დემოში ავტორიზაცია არ არის:** „ვინ ხარ?“ უბრალო არჩევანია. ავტორიზაცია ვებსაიტზეა.
- **LinkedIn-ის ბმულს ვერ კითხულობს:** უფასო API არ არსებობს. სანაცვლოდ PDF ან ჩასმული ტექსტი.
- **დავალების შესრულება თვითდეკლარირებულია:** მაჩვენებლები იმაზეა დამოკიდებული, ვინ როდის გადაიტანა ბარათი Done-ში.
- **ტონი:** LLM ზოგჯერ მაინც იყენებს ფორმალურ „გსურთ“-ს ან ინგლისურ სიტყვას.

## წყაროები
- Nager.Date API: https://date.nager.at
- Google Apps Script web apps: https://developers.google.com/apps-script/guides/web
- LangGraph interrupts: https://docs.langchain.com/oss/python/langgraph/interrupts
- Groq rate limits: https://console.groq.com/docs/rate-limits

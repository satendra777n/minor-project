# Career GPS

Career GPS is a Flask web app for assessing skills against a target job. Candidates can upload a résumé, review the gap between their profile and a role, take language assessments, follow learning recommendations, and measure improvement.

## Run locally

Use Python 3.14, the version used by CI.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

Open http://127.0.0.1:5000 and register. The local entry point initializes the database and binds to loopback. For an isolated demo candidate, set `$env:CAREER_GPS_DEMO_ENABLED = 'true'` before launching. Select **Full Stack Developer** to try a role that includes JavaScript, Python, and SQL.

## Development

- `app.py` configures Flask, request protection, and database initialization.
- `routes.py` implements the authenticated candidate workflow.
- `models.py` and `migrations/` define and version the SQLite schema.
- `data/` owns job requirements, the question bank, and learning resources. `seed.py` syncs the job and language identities used by assessment records.
- `utils/` handles résumé parsing, skill matching, scoring, and recommendations.
- `templates/` and `static/` provide the browser interface.

Assessments cover JavaScript, Python, SQL, Java, C++, and HTML/CSS. Readiness is the average of the latest assessment scores for the required skills. Unassessed skills contribute zero until assessed. The résumé parser detects keywords from text-based PDFs and DOCX files. The app stores the filename and detected skills and processes the document without retaining the original or its text. Reassessments reuse the question bank, so score changes can reflect familiarity with the questions as well as learning.

Run the regression suite and verify installed dependencies.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pip check
```

## Database and configuration

For WSGI deployment, run `python -m flask --app app init-db` once as part of release setup before serving `app:app`. Set a stable random `CAREER_GPS_SECRET_KEY` and enable `CAREER_GPS_SESSION_COOKIE_SECURE=true` for HTTPS. The default secret lasts for the process lifetime. Demo access is disabled by default.

Back up existing databases before upgrading. The initialization command adopts an unversioned database when its schema matches the baseline, preserves existing rows, and applies pending migrations. Run `python -m flask --app app db migrate -m "Describe the schema change"` to create future migrations and review the generated revision before applying it.

Keep database and uploaded files outside version control. Files previously committed can still appear in historical revisions. Existing local résumé files were moved to the ignored `instance/legacy-uploads/` directory.

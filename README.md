# CyberAware — Cybercrime Awareness & Prevention Portal

A Flask + SQLite web app: awareness content, a searchable cybercrime
type library, prevention tips, a scored interactive quiz with
certificate, a client-side password strength checker, and a
contact/report form backed by a database.

## Run it

```bash
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 — the SQLite database
(`cyberaware.db`) and its tables/seed quiz questions are created
automatically on first run.

## Project structure

```
app.py                  Flask routes, DB setup, quiz scoring logic
templates/               Jinja2 templates (one per page) + base.html layout
static/css/style.css     Design system (dark/light theme via CSS variables)
static/js/main.js        Theme toggle + mobile nav
cyberaware.db            SQLite DB (auto-created; ignore/delete to reset)
```

## Database tables

- `users` — accounts, with a `role` column (`user` or `admin`)
- `contact_messages` — feedback / report form submissions
- `quiz_questions` — seeded MCQ bank (now editable from the admin panel)
- `quiz_results` — every quiz attempt's score

## Admin panel

On first run, a default admin account is seeded automatically:

- username: `admin`
- password: the `ADMIN_PASSWORD` value in your `.env` file (no admin is created if it is empty)

Once logged in as an admin, an "Admin" link appears in the nav,
linking to `/admin`, where you can:

- See site-wide stats (users, messages, questions, attempts, avg. score)
- View and delete contact/report messages
- Add, edit, and delete quiz questions
- View all quiz attempts (most recent 200)
- Promote/demote users to admin, or delete accounts

Every `/admin/*` route is protected by an `admin_required` decorator —
anonymous visitors are redirected to log in, and logged-in non-admins are
redirected home.

## Not yet built (natural next steps)

- Downloadable PDF guide + PDF certificate export
- Charts on the admin/user dashboards using quiz_results data
- Chatbot FAQ widget
- Pagination on the admin messages/results tables (fine for a demo, but
  worth adding before real traffic)

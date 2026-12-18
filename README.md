# EventSync – Live Workshop Check-In

A Flask + SQLite workshop registration and live check-in demo based on the supplied SRS.

## 1. Requirements
- Python 3.10 or newer
- VS Code (recommended)
- Internet connection for Bootstrap styling CDN (the application itself runs locally)

## 2. Setup in VS Code (Windows PowerShell)
Open the `eventsync` folder in VS Code, then open Terminal and run:

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:5000 in your browser. On first run, the database is created and sample data is inserted automatically.

If PowerShell blocks activation, run this once in the current terminal:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

## 3. Demo accounts

| Role | Username | Password |
|---|---|---|
| Organizer | `organizer` | `organizer123` |
| Volunteer checker | `volunteer` | `volunteer123` |
| Participant demo account | `participant` | `participant123` |

The participant demo login is included to demonstrate role restrictions. Participant self-service login/registration is not part of this initial build; organizer registers participants and issues their unique code.

## 4. Demo workflow
1. Log in as organizer.
2. Open **Participants** and register a participant. A unique code is generated. Sample codes are `EVT-DEMO001`, `EVT-DEMO002`, `EVT-DEMO003`.
3. Open **Create Event**, create an event, then add a session with a seat capacity.
4. Log out and log in as volunteer.
5. Open **Check-in**, select the session, enter a participant code and confirm.
6. Open the dashboard in another browser window. Attendance refreshes every 3 seconds.
7. Try the same code again for the same session: the server rejects the duplicate. Try a new participant after the session reaches capacity: the server rejects the check-in.
8. Log in as organizer and open **Audit Log** to see accepted and rejected actions.

## 5. Database
SQLite database is created automatically as `instance/eventsync.db`. To initialise explicitly:

```powershell
flask --app app init-db
```

To reset demo data, stop the server, delete `instance/eventsync.db`, then run `python app.py` again.

## 6. Important implementation notes
- Passwords are stored as Werkzeug password hashes, never as plain text.
- Server-side role checks protect organizer and volunteer routes.
- Flask-WTF CSRF protection is enabled for form submissions and the check-in JSON endpoint.
- A database unique constraint on `(session_id, participant_id)` prevents duplicate check-ins even if two browsers submit together.
- Capacity is checked on the server; the browser display is not trusted for authorization.
- `/api/sessions/<id>/summary` provides the dashboard's polling data; the UI polls every 3 seconds.
- Audit entries record accepted and rejected check-in attempts, logins, registrations and event/session creation.

## 7. Before real deployment
Set a long random `SECRET_KEY`, use HTTPS, switch to a production database such as PostgreSQL, add database migrations, configure logging/backups, and run behind a production WSGI server. This project is a local academic demonstration and uses synthetic sample data.

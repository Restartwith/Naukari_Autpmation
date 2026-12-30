# Naukri Automation

A personal job-application automation tool built with Python and Playwright.
It opens Chromium to review recommended jobs and can report confirmed
applications by email.

## Project layout

```text
.
|-- scripts/
|   `-- setup_daily_schedule.ps1
|-- src/
|   `-- naukri_automation/
|       |-- __init__.py
|       |-- apply_jobs.py
|       `-- save_auth.py
|-- logs/                     # Created at runtime; not tracked
|-- .env.example
|-- pyproject.toml
`-- requirements.txt
```

## Setup on Windows

1. Install Python 3.10 or later.
2. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. Install the project and its dependencies:

   ```powershell
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   python -m playwright install chromium
   ```

4. Copy `.env.example` to `.env` and set `EMAIL_USER` and `EMAIL_PASS` if
   email reports are wanted.
5. Create `application_profile.json` in the project root with an `answers`
   object for application form fields. An optional `recruiter_questions`
   object can contain answers for recruiter questions.
6. Save a Naukri login session:

   ```powershell
   naukri-save-auth
   ```

7. Run the automation:

   ```powershell
   naukri-automation
   ```

The login session is written to `auth.json`; the application profile and
optional `resume.pdf` are read from the project root. Application counts are
appended to `logs/applied_jobs.csv`.

## Daily scheduling

With the virtual environment and dependencies set up, run
`scripts\setup_daily_schedule.ps1` in PowerShell to register runs at 9:00 AM,
12:00 PM, and 4:00 PM. The scheduled task uses the current Windows user's
interactive session and the project's `.venv`.

Pause future scheduled runs with:

```powershell
.\scripts\setup_daily_schedule.ps1 -Mode Disable
```

Resume them with:

```powershell
.\scripts\setup_daily_schedule.ps1 -Mode Enable
```

Run the script without `-Mode` to install or update the schedule. Disabling the task also stops an active scheduled run.

## Private local files

`.env`, `auth.json`, `application_profile.json`, `resume.pdf`, `.venv/`, and
`logs/` are excluded from Git. Do not commit credentials, saved login state,
personal profile details, or your resume.

# Movie Hub Telegram Bug Report & Customer Support Bot

An AI-powered Telegram Bug Reporting and Customer Support Bot for the **Movie Hub** Android application.

> **Note:** This bot is strictly for Movie Hub bug reporting and technical support. It does not provide movie search, streaming links, TMDB data, or recommendations.

## Features

- **User Commands:**
  - `/start` – Welcome message
  - `/report` – Guided bug report submission (description, app version, device/Android version, screenshots/logs)
  - `/help` – Instructions on how to report bugs
  - `/status` – Check the status of submitted bug reports
  - Normal messages, screenshots, and error log files are automatically tracked as bug reports
- **AI Bug Support System:**
  - Analyzes reported issues using a configurable OpenAI-compatible AI API
  - Provides simple, step-by-step troubleshooting instructions
  - Asks follow-up questions and confirms whether the solution worked
- **Automatic Escalation:**
  - Escalates to the owner (`TELEGRAM_ADMIN_ID`) if AI cannot understand/solve the issue, developer intervention is needed, or the user reports the fix did not work
  - Forwards Ticket ID, user info, app/device details, screenshots/logs, AI analysis, and conversation history
- **Admin Commands (Owner Only):**
  - `/admin` – Admin dashboard
  - `/reports` / `/pending` – View unresolved reports
  - `/reply <ticket_id> <message>` – Reply to a user (or reply directly to a forwarded ticket message)
  - `/resolve <ticket_id>` – Mark a ticket as resolved
  - `/stats` – View total, resolved, pending, and escalated counts

## Environment Variables

Set these in your `.env` file or Railway project variables:

| Variable | Description |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Telegram Bot Token from `@BotFather` |
| `TELEGRAM_ADMIN_ID` | Your numeric Telegram User ID |
| `AI_API_KEY` | API key for your AI provider |
| `AI_MODEL` | Model name (e.g., `gpt-4o-mini`) |
| `AI_BASE_URL` | *(Optional)* OpenAI-compatible base URL (defaults to `https://api.openai.com/v1`) |
| `DB_PATH` | *(Optional)* SQLite database path (defaults to `movie_hub_support.db`) |

## Local Setup & Testing

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Run tests:

```bash
pytest -v
```

## Railway Deployment

1. Push this repository to GitHub (`movie-hub-telegram-bot`).
2. Create a new project on [Railway](https://railway.app/) from the GitHub repo.
3. Add `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_ID`, `AI_API_KEY`, and `AI_MODEL` in Railway Variables.
4. Railway will automatically use `Procfile` (`worker: python main.py`) to run the bot with long polling.

# LifeAdmin Autopilot v2

A Telegram bot + web app that remembers your bills, warranties and renewals. Send a photo of a bill: AI reads it, you confirm anything doubtful, and the bot warns you on your phone before things expire, even when your laptop is off.

Tools: Telegram Bot API, Google Gemini (vision LLM), Supabase (Postgres + Storage), Streamlit, GitHub Actions, Render, Python.

```
                      +--> GitHub Actions (daily 9am IST) --> sends reminders on Telegram
Telegram <-> bot.py --+                                          (no server needed)
 (Render)    |        +--> Gemini (reads bills, answers, drafts claims)
             v
          Supabase  <---------------- app.py (Streamlit, "Connect with Telegram" login)
```

## How a visitor uses it
1. Open the Streamlit link, tap **Connect with Telegram**, press **Start** in the bot.
2. The page logs them in automatically (the bot confirms the one-time link), and they only ever see their own items.
3. Reminders (30, 7, 1, 0 days before coverage ends) arrive on their phone from the bot at 9 am IST. A monthly digest arrives on the 1st.
4. "Just look around" opens a shared demo account without Telegram (no messages are sent).

Why Telegram login: a bot can only message people who pressed Start, and the link proves who the visitor is, so nobody can read someone else's data by typing an id.

## Design points for the viva
- The AI is never trusted: it must return null for anything it cannot see; missing dates or confidence < 0.7 means nothing is saved until the user confirms or types the details.
- Reminders reserve (item, stage) in the database BEFORE sending, so two senders can never both send one, and a failed send is released and retried the next day.
- Gemini calls fall back across models on overload, rate limits or timeouts.
- Photos go to a private bucket; tables are locked behind a server-side key; login links are single-use and expire.

## 1. Setup on your laptop (once)
1. Python 3.10+ (`python --version`), then `pip install -r requirements.txt`
2. Copy `.env.example` to `.env`, fill it in (Supabase URL without `/rest/v1`, secret key, Gemini key, bot token).
3. Supabase SQL Editor: run `supabase/upgrade_login.sql` (adds the login table). For a brand-new project run `supabase/schema.sql` instead.
4. `python check.py` should print OK for every line.
5. `python bot.py` (local test, Ctrl+C to stop). Tests: `python -m unittest tests.test_core -v`

## 1b. Run the bot on n8n Cloud instead (no laptop, no Python server)
The `n8n/` folder has the same bot as an n8n workflow that talks straight to Supabase and Gemini (no ngrok, no API server).
Use ONE chat runner at a time: n8n, or `bot.py` (laptop / Render). Telegram sends a bot's messages to one place only.
1. Stop `python bot.py` and remove any Render bot service. Run `supabase/upgrade_login.sql` once if you have not.
2. In the project folder: `node n8n/configure.js` (reads your `.env`, writes `n8n/dist/`).
3. n8n: delete the old LifeAdmin workflows, then import `n8n/dist/1-chat-workflow.json` and `n8n/dist/2-reminders-workflow.json`.
4. Pick your Telegram credential on every Telegram node (7 in the chat workflow, 2 in the reminders one), then Publish both.
5. Chat workflow: photo or file -> Gemini -> save (doubtful or incomplete bills go back to the user), `add ...`, `/items`, `/expiring`, questions, claim drafts and the web-app login link (`/start <token>`).
6. Reminders workflow: daily 9 am IST (30, 7, 1, 0 days) plus the monthly digest. Each (item, stage) is reserved in the database before sending, so a reminder is never sent twice, even if the GitHub job below also runs.
Differences from `bot.py`: no `/delete` or `/remindnow` (use the web app / Execute workflow), no photo storage, one Gemini model instead of automatic fallback.
The n8n Cloud trial is time-limited (check the banner in n8n). After it ends, switch back to `bot.py` on Render + the GitHub Actions job in section 2; both versions use the same database.

## 2. Go live without your laptop
Put this whole folder in a GitHub repo (never upload `.env`).

**A. Reminders: GitHub Actions (free, no server)**
1. Repo > Settings > Secrets and variables > Actions > New repository secret. Add `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `TELEGRAM_BOT_TOKEN`.
2. Repo > Actions tab > "Daily reminders" > Run workflow (test it now). It then runs by itself every day at 9 am IST.
   Notes: GitHub can start scheduled runs a few minutes late, and pauses them if the repo has no activity for 60 days.

**B. Chat replies: Render (free web service)**
1. render.com > New > Web Service > connect the repo.
2. Runtime Python 3. Build command `pip install -r requirements-bot.txt`. Start command `python bot.py`. Instance type Free.
3. Environment variables: `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `GEMINI_KEY`, `GEMINI_MODEL`, `TELEGRAM_BOT_TOKEN`, `PYTHON_VERSION` = `3.12.3`.
4. Deploy. The bot registers a webhook with Telegram by itself (the log shows "webhook mode").
5. Free Render services sleep after about 15 minutes without traffic; Telegram's next message wakes it (up to about a minute). To keep it awake, add a free UptimeRobot monitor on your Render URL (every 5 minutes). That is a workaround, not a Render feature.
6. Once Render is live, do NOT run `python bot.py` on your laptop: it refuses to start while a webhook exists (use `--force` only if you really want to move the bot back to your laptop).

**C. Web app: Streamlit Community Cloud**
1. share.streamlit.io > Create app > your repo > main file `app.py`.
2. Advanced settings > Secrets: paste `.streamlit/secrets.toml.example` with real values (set `TELEGRAM_BOT_USERNAME`).
3. Deploy. This link is what you give your sir.

## 3. Demo data
Run `supabase/seed.sql` once (uses id `111111111`, the shared demo account). To see real reminders yourself: connect Telegram on the web app, add an item that ends within 30 days, then run the Actions workflow.

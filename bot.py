"""LifeAdmin Telegram bot - long polling, so no public URL / ngrok / n8n is needed."""
import collections
import hashlib
import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

import core

TOKEN = core.cfg("TELEGRAM_BOT_TOKEN")
API = f"https://api.telegram.org/bot{TOKEN}"
SECRET = hashlib.sha256((TOKEN or "").encode()).hexdigest()[:32]  # webhook secret derived from the token
SEEN = collections.deque(maxlen=300)  # update ids already handled (Telegram may redeliver)
PENDING = {}    # chat_id -> low-confidence extraction waiting for the user to say YES
LAST_LIST = {}  # chat_id -> items shown by the last /items (for /delete N)

HELP = ("🧾 LifeAdmin Autopilot\n\n"
        "• Send a PHOTO of a bill, warranty card or policy and I will file it.\n"
        "• Or type: add Name | Store | date | warranty months | amount\n"
        "  e.g. add Prestige Mixer | Reliance | 2026-03-14 | 24 | 4999\n"
        "• Ask things like: Is my laptop still in warranty? / What did I spend on appliances?\n"
        "• Say what broke (my mixer stopped working) and I will draft the claim email.\n\n"
        "Commands: /items  /expiring  /delete N  /remindnow  /help")


def tg(method, **params):
    return requests.post(f"{API}/{method}", json=params, timeout=40).json()


def send(chat, text):
    for i in range(0, len(text), 4000):
        tg("sendMessage", chat_id=chat, text=text[i:i + 4000])


def download(file_id):
    path = tg("getFile", file_id=file_id)["result"]["file_path"]
    return requests.get(f"https://api.telegram.org/file/bot{TOKEN}/{path}", timeout=60).content


def handle_image(chat, name, file_id, mime):
    send(chat, "🔍 Reading your bill...")
    data = download(file_id)
    try:
        d = core.extract_bill(data, mime)
    except core.GeminiError as e:
        send(chat, f"I could not read that image ({e}).\nTry again in a minute, or type:\n{core.ADD_USAGE}")
        return
    status, missing = core.assess_extraction(d)
    uid = core.get_user(chat, name)["id"]
    if status == "empty":
        send(chat, "That does not look like a bill, warranty card or policy. Please send a clear, well-lit photo of the document.")
    elif status == "missing":
        send(chat, f"I found: {d['name']}" + (f" from {d['store']}" if d.get("store") else "")
             + f". I could not see the {' and '.join(missing)}.\n\nType the details yourself:\n"
             f"add {d['name']} | {d.get('store') or 'Store'} | {d.get('purchase_date') or 'YYYY-MM-DD'} | <months> | {d.get('amount') or ''}")
    elif status == "unsure":
        PENDING[chat] = {"data": d, "image": data, "mime": mime}
        send(chat, f"I read this but I am not fully sure (confidence {float(d.get('confidence') or 0):.0%}):\n"
             f"• {d['name']} ({d.get('store') or '?'})\n• Bought: {core.fmt_date(d.get('purchase_date'))}\n"
             f"• Warranty: {d.get('warranty_months') or '?'} months\n• Amount: {d.get('amount') or '?'}\n\n"
             "Reply YES to save exactly this, or send an 'add ...' line with the right details.")
    else:
        send(chat, core.saved_text(core.add_item(uid, d, image=data, mime=mime, confidence=d.get("confidence") or 0.9)))


def handle_text(chat, name, text):
    low = text.lower().strip()
    uid = core.get_user(chat, name)["id"]
    if low.startswith("/start") and len(text.split()) > 1:
        ok = core.claim_link_token(text.split(maxsplit=1)[1].strip(), chat, name)
        send(chat, "✅ Connected! You are logged in on the web app, and I will send your reminders right here on Telegram.\n\nSend me a photo of a bill to get started. /help shows everything I can do."
             if ok else "That login link has expired or was already used. Go back to the web app and tap 'Connect with Telegram' again.")
    elif low in ("/start", "/help", "help"):
        send(chat, HELP)
    elif low == "/items":
        items = core.list_items(uid)
        LAST_LIST[chat] = items
        send(chat, core.format_items(items) + ("\n\nRemove one with /delete 2" if items else ""))
    elif low == "/expiring":
        soon = [i for i in core.list_items(uid) if i["status"] == "active" and i["days_left"] is not None and 0 <= i["days_left"] <= 30]
        send(chat, core.format_items(soon) if soon else "Nothing ends in the next 30 days. 🎉")
    elif low.startswith("/delete"):
        items = LAST_LIST.get(chat) or core.list_items(uid)
        try:
            target = items[int(low.split()[1]) - 1]
        except (IndexError, ValueError):
            send(chat, "Use /items first, then /delete 2 (the number from the list).")
            return
        core.delete_item(target["id"])
        LAST_LIST.pop(chat, None)
        send(chat, f"🗑️ Deleted {target['name']}.")
    elif low == "/remindnow":
        n = run_reminders()
        send(chat, f"Sent {n} reminder(s)." if n else "No reminders are due right now.")
    elif low in ("yes", "y", "confirm") and chat in PENDING:
        p = PENDING.pop(chat)
        try:
            send(chat, core.saved_text(core.add_item(uid, p["data"], image=p["image"], mime=p["mime"], confidence=p["data"].get("confidence") or 0.6)))
        except ValueError as e:
            send(chat, f"Could not save: {e}")
    elif low.startswith("add ") or low == "add":
        try:
            PENDING.pop(chat, None)
            send(chat, core.saved_text(core.add_item(uid, core.parse_add_command(text))))
        except ValueError as e:
            send(chat, str(e))
    else:
        try:
            ans = core.answer_question(core.list_items(uid), text)
        except core.GeminiError as e:
            send(chat, f"The AI service did not answer ({e}). Try again in a minute. You can still use /items or add ...")
            return
        send(chat, ans["reply"])
        if ans["claim"]:
            c = ans["claim"]
            core.add_claim(c["item_id"], c.get("issue", ""), c.get("draft_text", ""))


def handle(msg):
    chat = msg["chat"]["id"]
    name = (msg.get("from") or {}).get("first_name")
    try:
        doc = msg.get("document") or {}
        if msg.get("photo"):
            handle_image(chat, name, msg["photo"][-1]["file_id"], "image/jpeg")
        elif (doc.get("mime_type") or "").startswith("image/"):
            handle_image(chat, name, doc["file_id"], doc["mime_type"])
        elif (msg.get("text") or "").strip():
            handle_text(chat, name, msg["text"].strip())
        else:
            send(chat, "Send me a photo of a bill, or type a question. /help shows what I can do.")
    except Exception as e:  # noqa: BLE001  - the user always gets a reply, never silence
        traceback.print_exc()
        send(chat, f"Sorry, something went wrong ({type(e).__name__}). Please try again.")


# ------------------------------------------------------------------ optional local scheduler
def run_reminders():
    return core.run_reminders()


def scheduler():
    """Only for running on your own laptop (ENABLE_SCHEDULER=1). Online, the GitHub Actions job sends reminders."""
    last = None
    while True:
        try:
            n = core.now()
            if n.hour >= 9 and last != n.date():
                print("reminders sent:", core.run_reminders())
                if n.day == 1:
                    core.run_digests()
                last = n.date()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(300)


# ------------------------------------------------------------------ webhook server (for hosting on Render etc.)
class Hook(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, code=200, body=b"LifeAdmin bot is running"):
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._reply()

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        if self.path != "/webhook" or self.headers.get("X-Telegram-Bot-Api-Secret-Token") != SECRET:
            return self._reply(403, b"forbidden")
        try:
            upd = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return self._reply(400, b"bad json")
        self._reply(200, b"ok")  # answer Telegram immediately, work in the background
        if upd.get("message") and upd.get("update_id") not in SEEN:
            SEEN.append(upd.get("update_id"))
            threading.Thread(target=handle, args=(upd["message"],), daemon=True).start()


def main():
    if not TOKEN:
        sys.exit("TELEGRAM_BOT_TOKEN is not set. Fill in .env first.")
    me = tg("getMe")
    if not me.get("ok"):
        sys.exit(f"Telegram rejected the token: {me}")
    if os.environ.get("ENABLE_SCHEDULER") == "1":
        threading.Thread(target=scheduler, daemon=True).start()

    base = (core.cfg("WEBHOOK_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
    if base:  # hosted: Telegram calls us, so the service can sleep and wake on the first message
        res = tg("setWebhook", url=f"{base}/webhook", secret_token=SECRET, allowed_updates=["message"])
        print(f"Bot @{me['result']['username']} webhook mode ({base}/webhook): {res.get('description')}")
        ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Hook).serve_forever()
        return

    # local: long polling
    url = (tg("getWebhookInfo").get("result") or {}).get("url")
    if url and "--force" not in sys.argv:
        sys.exit(f"A webhook is already set ({url}). If that is your hosted bot, leave it running. "
                 "To take the bot over on this laptop instead, run:  python bot.py --force")
    tg("deleteWebhook")
    print(f"Bot @{me['result']['username']} is running locally. Press Ctrl+C to stop.")
    offset = None
    while True:
        try:
            data = requests.get(f"{API}/getUpdates", params={"timeout": 30, "offset": offset,
                                "allowed_updates": json.dumps(["message"])}, timeout=45).json()
            if not data.get("ok"):
                print("Telegram error:", data)
                time.sleep(5)
                continue
            for u in data["result"]:
                offset = u["update_id"] + 1
                if u.get("message"):
                    handle(u["message"])
        except requests.exceptions.RequestException as e:
            print("network problem, retrying:", e)
            time.sleep(5)
        except KeyboardInterrupt:
            print("Stopped.")
            break


if __name__ == "__main__":
    main()

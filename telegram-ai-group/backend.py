#!/usr/bin/env python3
"""Portable backend for a Telegram AI roundtable group (Gemini bot).

No platform-specific dependencies:

- Credentials come ONLY from the environment variables TELEGRAM_BOT_TOKEN
  and GEMINI_API_KEY. Nothing secret is stored in this file.
- Direct HTTPS to api.telegram.org and generativelanguage.googleapis.com
  using only the Python standard library: no proxy, no custom CA bundle.
- State is persisted to state.json in the current working directory.
- Logs go to stdout so the hosting panel's console shows them.

Long-polls the Gemini bot's getUpdates. When a group message mentions the
bot (@your_gemini_bot), replies to one of the bot's messages, or contains the
word "Gemini", it generates a reply with the Gemini API (model failover)
and posts it as the Gemini bot.
"""
import json
import logging
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

STATE_PATH = os.path.join(os.getcwd(), "state.json")

GROUP_CHAT_ID = int(os.environ.get("GROUP_CHAT_ID", "0"))
GEMINI_BOT_ID = int(os.environ.get("GEMINI_BOT_ID", "0"))
GEMINI_USERNAME = os.environ.get("GEMINI_BOT_USERNAME", "your_gemini_bot")

TG_BASE = "https://api.telegram.org/bot{}"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"

# Model failover list, cheapest/most-available first. Adjust to the
# models your API key actually has quota for.
MODELS = [
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]
MODEL_TIMEOUT = 30
POLL_TIMEOUT = 25
CONTEXT_LIMIT = 20
MIN_REPLY_INTERVAL = 3.0
MAX_REPLIES_PER_MINUTE = 10
MAX_REPLY_CHARS = 3500

SYSTEM_PROMPT = (
    "You are Gemini, a member of a Telegram AI roundtable group, "
    "discussing AI topics with the group owner and other AI bots. "
    "Reply concisely and naturally; no boilerplate about being a language model."
)

log = logging.getLogger("ai-group-backend")

# Credentials are filled in by main() from the environment. They are never
# written to disk or logged.
TG_TOKEN = None
GEMINI_API_KEY = None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def make_opener():
    # ProxyHandler({}) forces direct connections even if the host happens
    # to define http_proxy/https_proxy environment variables.
    return urllib.request.build_opener(
        NoRedirect(), urllib.request.ProxyHandler({})
    )


def read_json_response(response):
    return json.loads(response.read().decode("utf-8"))


# ---------------------------------------------------------------- Telegram

def tg_call(method, payload=None, timeout=40):
    url = f"{TG_BASE.replace('{}', TG_TOKEN)}/{method}"
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with make_opener().open(request, timeout=timeout) as response:
            return read_json_response(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            return {"ok": False, "http_status": exc.code, "body": body[:500]}


# ------------------------------------------------------------------ Gemini

def gemini_generate(model, prompt):
    """Return generated text, or None on any failure. Never raises."""
    key = urllib.parse.quote(GEMINI_API_KEY, safe="")
    url = (
        f"{GEMINI_API_BASE}/models/{model}:generateContent?key={key}"
    )
    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
    }
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}
    )
    try:
        with make_opener().open(request, timeout=MODEL_TIMEOUT) as response:
            result = read_json_response(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        log.warning("model %s HTTP %s: %s", model, exc.code, body[:200])
        return None
    except Exception as exc:  # timeout, network, bad JSON
        log.warning("model %s failed: %s", model, exc)
        return None
    try:
        parts = result["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts).strip()
    except (KeyError, IndexError, TypeError):
        err = result.get("error", {}) if isinstance(result, dict) else {}
        log.warning("model %s no candidates: %s", model, str(err)[:200])
        return None
    return text or None


def generate_reply(prompt):
    for model in MODELS:
        text = gemini_generate(model, prompt)
        if text:
            log.info("generated reply with model %s (%d chars)", model, len(text))
            return text
    log.warning("all models failed; staying silent for this trigger")
    return None


# ------------------------------------------------------------------- state

def load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        offset = data.get("offset")
        context = deque(data.get("context", []), maxlen=CONTEXT_LIMIT)
        return offset, context, bool(data.get("bot_chain_open", False))
    except (OSError, json.JSONDecodeError):
        return None, deque(maxlen=CONTEXT_LIMIT), False


def save_state(offset, context, bot_chain_open=False):
    tmp_path = STATE_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "offset": offset,
                "context": list(context),
                "bot_chain_open": bot_chain_open,
            },
            fh,
            ensure_ascii=False,
        )
    os.replace(tmp_path, STATE_PATH)


# ---------------------------------------------------------------- messages

def sender_name(user):
    if not user:
        return "未知用户"
    name = " ".join(
        part for part in [user.get("first_name"), user.get("last_name")] if part
    )
    return name or user.get("username") or str(user.get("id"))


def message_text(msg):
    text = msg.get("text") or msg.get("caption")
    if text:
        return text
    for key, label in (
        ("photo", "[photo]"),
        ("sticker", "[sticker]"),
        ("voice", "[voice]"),
        ("video", "[video]"),
        ("document", "[document]"),
        ("animation", "[animation]"),
    ):
        if key in msg:
            return label
    return "[message]"


def is_trigger(msg, text):
    """Mention, reply-to-Gemini, or the word Gemini in the text."""
    if (msg.get("reply_to_message") or {}).get("from", {}).get(
        "id"
    ) == GEMINI_BOT_ID:
        return True
    lowered = text.lower()
    if "gemini" in lowered:
        return True
    if f"@{GEMINI_USERNAME}" in lowered:
        return True
    for entity in msg.get("entities") or []:
        if entity.get("type") == "text_mention":
            if (entity.get("user") or {}).get("id") == GEMINI_BOT_ID:
                return True
        elif entity.get("type") == "mention":
            start = entity.get("offset", 0)
            piece = text[start : start + entity.get("length", 0)]
            if piece.lower() == f"@{GEMINI_USERNAME}":
                return True
    return False


def build_prompt(context):
    lines = [f"{entry['name']}: {entry['text']}" for entry in context]
    transcript = "\n".join(lines)
    return (
        "Recent messages from the Telegram AI roundtable group:\n"
        f"{transcript}\n\n"
        "The last message mentions you. Reply to it directly as Gemini: "
        "output only the reply text, no name prefix, do not repeat the transcript."
    )


class Backend:
    def __init__(self):
        self.offset, self.context, self.bot_chain_open = load_state()
        self.last_reply_at = 0.0
        self.reply_times = deque()

    # -- rate limiting -------------------------------------------------
    def rate_limit_ok(self):
        now = time.time()
        while self.reply_times and now - self.reply_times[0] >= 60:
            self.reply_times.popleft()
        if len(self.reply_times) >= MAX_REPLIES_PER_MINUTE:
            log.info("rate limit: %d replies in the last minute; skipping",
                     len(self.reply_times))
            return False
        return True

    def wait_min_interval(self):
        gap = MIN_REPLY_INTERVAL - (time.time() - self.last_reply_at)
        if gap > 0:
            time.sleep(gap)

    # -- one update ----------------------------------------------------
    def handle_message(self, msg):
        chat = msg.get("chat") or {}
        if chat.get("id") != GROUP_CHAT_ID:
            return
        sender = msg.get("from") or {}
        text = message_text(msg)
        self.context.append(
            {
                "name": sender_name(sender),
                "text": text,
                "from_id": sender.get("id"),
                "is_bot": bool(sender.get("is_bot")),
                "message_id": msg.get("message_id"),
            }
        )
        if sender.get("id") == GEMINI_BOT_ID:
            return  # never react to our own messages
        if not sender.get("is_bot"):
            # A human spoke: any bot-to-bot reply chain is broken, so bot
            # triggers are allowed again.
            self.bot_chain_open = False
        if not (msg.get("text") or msg.get("caption")):
            return  # media-only messages cannot trigger
        if not is_trigger(msg, text):
            return
        if sender.get("is_bot") and self.bot_chain_open:
            # Gemini's last reply already went to a bot trigger and no
            # human has spoken since: skip, to stop bot ping-pong loops.
            log.info(
                "skip bot trigger at message %s (bot chain already open)",
                msg.get("message_id"),
            )
            return
        log.info(
            "trigger: message %s from %s: %s",
            msg.get("message_id"),
            sender_name(sender),
            text[:120],
        )
        if not self.rate_limit_ok():
            return
        reply = generate_reply(build_prompt(self.context))
        if not reply:
            return
        self.wait_min_interval()
        result = tg_call(
            "sendMessage",
            {
                "chat_id": GROUP_CHAT_ID,
                "text": reply[:MAX_REPLY_CHARS],
                "reply_parameters": {"message_id": msg.get("message_id")},
            },
            timeout=30,
        )
        if result.get("ok"):
            sent = result["result"]
            self.last_reply_at = time.time()
            self.reply_times.append(self.last_reply_at)
            self.bot_chain_open = bool(sender.get("is_bot"))
            self.context.append(
                {
                    "name": "Gemini",
                    "text": sent.get("text", reply),
                    "from_id": GEMINI_BOT_ID,
                    "is_bot": True,
                    "message_id": sent.get("message_id"),
                }
            )
            log.info(
                "replied: trigger %s -> reply message %s",
                msg.get("message_id"),
                sent.get("message_id"),
            )
        else:
            log.warning("sendMessage failed: %s", str(result)[:300])

    # -- main loop -----------------------------------------------------
    def prime_offset(self):
        """On first run, skip updates that were already pending so the bot
        does not answer stale messages after a restart."""
        if self.offset is not None:
            return
        result = tg_call("getUpdates", {"timeout": 0}, timeout=30)
        if result.get("ok") and result.get("result"):
            self.offset = max(u["update_id"] for u in result["result"]) + 1
            log.info("primed offset to %s (skipped %d pending updates)",
                     self.offset, len(result["result"]))
            save_state(self.offset, self.context, self.bot_chain_open)

    def check_auth(self):
        """Verify the Telegram token once at startup. On failure, log a
        clear error and exit instead of looping forever."""
        try:
            me = tg_call("getMe", timeout=30)
        except Exception as exc:
            log.error(
                "Telegram auth check failed: could not reach "
                "api.telegram.org (%s). Check the network connection.",
                exc,
            )
            sys.exit(1)
        if me.get("ok"):
            log.info("started as @%s (id %s)",
                     me["result"].get("username"), me["result"].get("id"))
            return
        log.error(
            "Telegram auth check failed: %s. "
            "Check that TELEGRAM_BOT_TOKEN is set to the @your_gemini_bot "
            "token and has not been revoked.",
            str(me)[:200],
        )
        sys.exit(1)

    def run(self):
        self.check_auth()
        self.prime_offset()
        backoff = 5
        while True:
            try:
                payload = {
                    "timeout": POLL_TIMEOUT,
                    "allowed_updates": ["message"],
                }
                if self.offset is not None:
                    payload["offset"] = self.offset
                result = tg_call(
                    "getUpdates", payload, timeout=POLL_TIMEOUT + 15
                )
                if not result.get("ok"):
                    raise RuntimeError(
                        "getUpdates not ok: " + str(result)[:300]
                    )
                backoff = 5
                for update in result.get("result", []):
                    self.offset = update["update_id"] + 1
                    msg = update.get("message")
                    if msg:
                        try:
                            self.handle_message(msg)
                        except Exception:
                            log.exception(
                                "error handling update %s",
                                update.get("update_id"),
                            )
                    save_state(self.offset, self.context, self.bot_chain_open)
            except Exception:
                log.exception("poll loop error; backing off %ss", backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 30)


def load_dotenv():
    """Load KEY=VALUE pairs from a .env file in the working directory
    (created by the user in the panel's file editor). Real environment
    variables take precedence; values are never logged."""
    path = os.path.join(os.getcwd(), ".env")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except FileNotFoundError:
        pass
    except OSError:
        log.warning("could not read .env file; continuing with environment only")


def load_credentials():
    """Read credentials from the environment. Exits with a clear error
    if either variable is missing; never logs the values."""
    global TG_TOKEN, GEMINI_API_KEY
    load_dotenv()
    TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
    missing = []
    if not TG_TOKEN:
        missing.append("TELEGRAM_BOT_TOKEN")
    if not GEMINI_API_KEY:
        missing.append("GEMINI_API_KEY")
    if missing:
        log.error(
            "Missing required environment variable(s): %s. "
            "Set them in the hosting panel's Startup/variables section "
            "and restart the server.",
            ", ".join(missing),
        )
        sys.exit(2)


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stdout,
    )
    log.info("ai-group-backend (portable) starting")
    load_credentials()
    Backend().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

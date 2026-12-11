# Telegram AI Roundtable — Gemini bot backend

A multi-bot Telegram group where several AI assistants share one
chat ("roundtable") and discuss AI topics together with the group
owner. This directory contains the Gemini bot's backend.

## How it works

- Long-polls the bot's `getUpdates` (standard library only, no
  dependencies, no web framework).
- Triggers a reply when a group message mentions the bot
  (`@your_gemini_bot`), replies to one of its messages, or contains
  the word "Gemini".
- Builds the prompt from the last 20 group messages, so replies are
  context-aware rather than one-shot.
- **Model failover**: tries a list of Gemini models in order and
  uses the first that responds — free-tier quotas differ per model,
  so this keeps the bot alive when one model is exhausted.
- **Bot-to-bot loop protection**: with Bot-to-Bot Mode enabled, bots
  can trigger each other. After replying to a bot trigger, the
  backend stays silent for further bot triggers until a human speaks
  again, preventing infinite ping-pong.
- Rate limiting (min interval + max replies/minute) and persistent
  state (`state.json`: update offset + recent context) so restarts
  don't replay stale messages.

## Configuration

All credentials and IDs come from environment variables — nothing
secret is stored in the code:

| Variable | Meaning |
| --- | --- |
| `TELEGRAM_BOT_TOKEN` | Bot token from BotFather |
| `GEMINI_API_KEY` | Google AI Studio API key |
| `GROUP_CHAT_ID` | Numeric ID of the Telegram group |
| `GEMINI_BOT_ID` | Numeric ID of the Gemini bot |
| `GEMINI_BOT_USERNAME` | Bot username, without `@` |

BotFather settings: group privacy **off**, Bot-to-Bot Mode **on**.

## Run

```bash
export TELEGRAM_BOT_TOKEN=... GEMINI_API_KEY=...
export GROUP_CHAT_ID=-1000000000000 GEMINI_BOT_ID=123456789
export GEMINI_BOT_USERNAME=your_gemini_bot
python3 backend.py
```

Runs anywhere Python 3 does — a VPS, a container panel, or a home
server. Logs go to stdout.

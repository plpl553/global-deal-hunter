# GLOBAL DEAL HUNTER

A 24-hour intelligence system for free resources and deals across the
internet. It automatically discovers, verifies, and classifies free
offers — AI subscriptions, crypto airdrops, virtual cards, overseas
bank accounts, VPS/cloud credits, software, and more — and presents
them on a structured board so nothing valuable expires unnoticed.

## What it does

- **Automatic discovery** — scheduled searches run every 2 hours,
  plus a manual search button for on-demand sweeps.
- **Verification before listing** — every deal is checked against
  official pricing/terms pages where possible. Anything that cannot
  be verified is explicitly marked *unverified* instead of being
  presented as fact.
- **Deduplication** — the same offer found by multiple sources is
  merged into one record.
- **Expiry handling** — deals carry start/end dates; expired offers
  are archived automatically, and offers ending within 7 days get
  their own board section.
- **No auto-claiming** — the system only finds and organizes. It
  never registers accounts or claims offers on anyone's behalf.

## Coverage: 7 areas

| Area | Examples |
| --- | --- |
| AI subscriptions | ChatGPT / Claude / Gemini / Midjourney / Suno offers |
| Crypto | Airdrops, testnets, points programs |
| Virtual cards | U-cards and similar products |
| Overseas banking | Bank accounts and cards |
| VPS & cloud | Free VPS, cloud credits, domains |
| Software & services | Free tiers, licenses, SaaS deals |
| Other global deals | Everything else worth tracking |

## Board: 8 modules

1. **Today's finds** — newly discovered deals
2. **Top value ranking** — sorted by a worth score
3. **AI zone**
4. **Crypto zone**
5. **Overseas banks & cards**
6. **VPS & cloud services**
7. **Expiring within 7 days**
8. **Archive** — ended offers

Each deal record includes: value, conditions, region, start/end
dates, claim steps, a risk note, and a free-type classification
(truly free / free trial / deposit required / volume required /
invite required).

## Architecture

```
                ┌─────────────────────────────────────────────┐
                │              GLOBAL DEAL HUNTER             │
                │                                             │
  scheduled     │   ┌────────────┐      ┌────────────────┐    │
  searches ───► │   │  discovery │ ───► │ verify +       │    │
  (every 2h)    │   │  + dedup   │      │ classify       │    │
                │   └────────────┘      └───────┬────────┘    │
  manual        │                               │             │
  search ─────► │                               ▼             │
                │                     ┌────────────────┐      │
                │                     │  board (8      │      │
                │                     │  modules)      │      │
                │                     └────────────────┘      │
                └─────────────────────────────────────────────┘

  Companion collector ("freebie-radar"), self-hosted on a VPS:
  ┌──────────────┐   systemd    ┌──────────────┐   sync    ┌─────────┐
  │ source       │ ───────────► │ SQLite store │ ────────► │  board  │
  │ collectors   │  (2h cycle)  │ (deduped)    │           │  mirror │
  └──────────────┘              └──────────────┘           └─────────┘
```

- **freebie-radar** — a companion collection service running on a
  self-owned VPS as a systemd service (Node.js + SQLite). It sweeps
  deal sources every 2 hours, deduplicates into a local database,
  and syncs to a read-only board mirror with full-text search,
  category filters, and sorting.
- **Verification workflow** — circulating claims (social-media posts,
  deal aggregators) are treated as leads, not facts. Each is checked
  against the provider's official pricing and terms; corrections are
  recorded when official sources contradict the claim.

## Tech stack

- Node.js (collector service), SQLite (storage)
- Python (automation, classification helpers — see `examples/`)
- systemd timers/services on a self-owned VPS
- Agent-driven scheduled research with structured board sync

## Example code

[`examples/deal_pipeline.py`](examples/deal_pipeline.py) is a
simplified, self-contained illustration of the core pipeline logic:
classifying a raw deal into one of the 7 areas, scoring its worth,
deduplicating by normalized title + provider, and archiving expired
offers. It runs with the Python 3 standard library only:

```bash
python3 examples/deal_pipeline.py
```

## Related project

[`telegram-ai-group/`](telegram-ai-group/) — a multi-bot Telegram
roundtable: several AI bots share one group and reply with context
when mentioned. Standard-library-only Python backend with model
failover and bot-to-bot loop protection.

## Status

Personal project, running in production for its owner. This
repository is a showcase: architecture, workflow, and simplified
example code. The live board and full collector are not public.

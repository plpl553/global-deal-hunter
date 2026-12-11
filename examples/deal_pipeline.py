#!/usr/bin/env python3
"""Simplified example of the GLOBAL DEAL HUNTER pipeline logic.

Illustrates the three core steps applied to every raw deal lead:
  1. classify  -> assign one of the 7 coverage areas by keyword rules
  2. score     -> estimate a "worth score" for the top-value ranking
  3. dedup     -> merge duplicates by normalized (provider, title)
  4. archive   -> move expired deals out of the active board

This is a teaching example with sample data, not the production
collector. Standard library only; no network, no credentials.

Run:  python3 deal_pipeline.py
"""
import re
from datetime import date, timedelta

AREAS = {
    "ai_subscriptions": ["chatgpt", "claude", "gemini", "midjourney",
                         "suno", "ai credits", "llm"],
    "crypto": ["airdrop", "testnet", "points", "token", "defi"],
    "virtual_cards": ["u-card", "virtual card", "prepaid card"],
    "overseas_banking": ["bank account", "iban", "savings account"],
    "vps_cloud": ["vps", "cloud credits", "free server", "domain"],
    "software_services": ["saas", "license", "free tier", "software"],
    # anything unmatched lands in "other"
}

FREE_TYPES = ("truly_free", "free_trial", "deposit_required",
              "volume_required", "invite_required")


def classify(deal):
    """Assign a coverage area by keyword match on title + description."""
    text = f"{deal['title']} {deal.get('description', '')}".lower()
    best_area, best_hits = "other", 0
    for area, keywords in AREAS.items():
        hits = sum(1 for kw in keywords if kw in text)
        if hits > best_hits:
            best_area, best_hits = area, hits
    return best_area


def worth_score(deal, today):
    """Rough 0-100 score: value, free-type, verification, urgency."""
    score = min(deal.get("value_usd", 0), 200) / 200 * 50  # up to 50
    score += {"truly_free": 25, "free_trial": 12,
              "deposit_required": 5, "volume_required": 5,
              "invite_required": 8}.get(deal["free_type"], 0)
    if deal.get("verified"):
        score += 15
    days_left = (deal["end_date"] - today).days
    if 0 <= days_left <= 7:
        score += 10  # expiring soon: surface it before it's gone
    return round(score, 1)


def dedup_key(deal):
    title = re.sub(r"[^a-z0-9]+", " ", deal["title"].lower()).strip()
    return (deal["provider"].lower(), title)


def run_pipeline(raw_deals, today):
    active, archive, seen = [], [], {}
    for deal in raw_deals:
        deal = dict(deal)
        deal["area"] = classify(deal)
        deal["score"] = worth_score(deal, today)
        key = dedup_key(deal)
        if key in seen:
            # Keep the better-verified / higher-scored copy.
            existing = seen[key]
            if (deal["verified"], deal["score"]) > \
               (existing["verified"], existing["score"]):
                seen[key] = deal
            continue
        seen[key] = deal
    for deal in seen.values():
        (archive if deal["end_date"] < today else active).append(deal)
    active.sort(key=lambda d: d["score"], reverse=True)
    return active, archive


SAMPLE_DEALS = [
    {"provider": "ExampleCloud", "title": "Free VPS for 12 months",
     "description": "1 vCPU free server, no card required",
     "value_usd": 60, "free_type": "truly_free", "verified": True,
     "end_date": date.today() + timedelta(days=30)},
    {"provider": "examplecloud", "title": "Free VPS for 12 months!",
     "description": "reposted by an aggregator, unverified",
     "value_usd": 60, "free_type": "truly_free", "verified": False,
     "end_date": date.today() + timedelta(days=30)},
    {"provider": "ModelHub", "title": "AI credits for developers",
     "description": "LLM API credits, Gemini and Claude models",
     "value_usd": 100, "free_type": "truly_free", "verified": True,
     "end_date": date.today() + timedelta(days=5)},
    {"provider": "ChainQuest", "title": "Testnet points program",
     "description": "airdrop points for testnet activity",
     "value_usd": 0, "free_type": "volume_required", "verified": False,
     "end_date": date.today() + timedelta(days=90)},
    {"provider": "OldPromo", "title": "Software license giveaway",
     "description": "free tier license, ended last week",
     "value_usd": 40, "free_type": "free_trial", "verified": True,
     "end_date": date.today() - timedelta(days=7)},
]


if __name__ == "__main__":
    active, archive = run_pipeline(SAMPLE_DEALS, date.today())
    print(f"active board ({len(active)} deals, ranked by worth):")
    for d in active:
        mark = "verified" if d["verified"] else "UNVERIFIED"
        print(f"  [{d['score']:>5}] {d['area']:<18} {d['title']} "
              f"({d['free_type']}, {mark}, ends {d['end_date']})")
    print(f"archived ({len(archive)}): "
          + ", ".join(d["title"] for d in archive))

#!/usr/bin/env python3
"""Estimate what each paid campaign post has earned, from its view count.

Usage: python3 scripts/campaign_earnings.py SUBMIT.json CAMPAIGNS.json VIEWS.json OUT.json

SUBMIT.json    list of submit rows from the home page store (data/campaigns/submit): {id, clip, title, campaign,
               campaign_url, platform, link, posted, status}. Task rows (action "task") are ignored.
CAMPAIGNS.json {campaign title: {cpm, max_per_clip, min_views}} (pay per 1,000 views, cap per clip, views needed
               before a clip pays at all).
VIEWS.json     {link: views} gathered by Claude from free sources (Windsor, vidIQ Instagram insights, public pages).
               TikTok links missing here are fetched from the public page (playCount).

Writes OUT.json: a list, one row per post {clip, campaign, platform, link, posted, submitted, views, est_pay, note},
sorted by est_pay. Estimates only: campaigns count views in their own way and approve by hand.
"""
import json
import re
import sys
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"


def tiktok_views(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
        m = re.search(r'"playCount":(\d+)', html)
        return int(m.group(1)) if m else None
    except Exception:  # noqa: BLE001
        return None


def main():
    submit, campaigns, views, out = sys.argv[1:5]
    rows = [r for r in json.load(open(submit)) if r.get("action") not in ("task", "send_file") and r.get("link")]
    camps = json.load(open(campaigns))
    seen = json.load(open(views))
    result, totals = [], {}
    for r in rows:
        link = r["link"]
        v = seen.get(link)
        if v is None and "tiktok.com" in link:
            v = tiktok_views(link)
        c = camps.get(r.get("campaign"), {})
        cpm, cap, mvr = c.get("cpm", 0), c.get("max_per_clip") or 1e9, c.get("min_views", 0)
        if v is None:
            pay, note = 0.0, "views not available"
        elif v < mvr:
            pay, note = 0.0, f"below the {mvr:,} view minimum"
        else:
            raw = v / 1000 * cpm + (c.get("flat") or 0)
            pay, note = min(cap, raw), ("at the cap" if raw >= cap else "")
        result.append({"clip": r.get("title") or r.get("clip"), "campaign": r.get("campaign"), "platform": r.get("platform"),
                       "link": link, "posted": r.get("posted"), "submitted": r.get("status") == "submitted",
                       "views": v, "est_pay": round(pay, 2), "note": note})
        t = totals.setdefault(r.get("campaign"), {"campaign": r.get("campaign"), "posts": 0, "views": 0, "est_pay": 0.0})
        t["posts"] += 1
        t["views"] += v or 0
        t["est_pay"] = round(t["est_pay"] + pay, 2)
    result.sort(key=lambda x: (-(x["est_pay"]), -(x["views"] or 0)))
    json.dump(result, open(out, "w"), indent=1)  # the home page adds up totals per campaign
    print(f"{len(result)} posts, est ${sum(t['est_pay'] for t in totals.values()):.2f}")


if __name__ == "__main__":
    main()

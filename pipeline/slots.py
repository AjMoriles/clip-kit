#!/usr/bin/env python3
"""Next free posting slots, following the strategy doc (US Eastern, 2 clips a day per platform).

Usage:
    python3 pipeline/slots.py N [--taken taken.json] [--after ISO]

taken.json: a JSON list of ISO times already used on YouTube (one per clip; each clip's
YouTube time identifies its day-slot). Prints N JSON objects, one per clip, each with
youtube / instagram / tiktok as ISO-8601 UTC times.

Slots (ET): YouTube 10:00 + 17:00 daily.
Instagram 12:00 + 18:00 weekdays, 11:00 + 18:00 weekends.
TikTok 15:00 + 20:00 weekdays, 09:00 + 20:00 weekends.
"""
import argparse
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
WEEKDAY = [{"youtube": (10, 0), "instagram": (12, 0), "tiktok": (15, 0)},
           {"youtube": (17, 0), "instagram": (18, 0), "tiktok": (20, 0)}]
WEEKEND = [{"youtube": (10, 0), "instagram": (11, 0), "tiktok": (9, 0)},
           {"youtube": (17, 0), "instagram": (18, 0), "tiktok": (20, 0)}]


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def next_slots(n, taken, after):
    taken = {iso(datetime.fromisoformat(t.replace("Z", "+00:00"))) for t in taken}
    out = []
    day = after.astimezone(ET).date()
    while len(out) < n:
        plan = WEEKEND if day.weekday() >= 5 else WEEKDAY
        for slot in plan:
            times = {p: datetime(day.year, day.month, day.day, h, m, tzinfo=ET) for p, (h, m) in slot.items()}
            if min(times.values()) < after or iso(times["youtube"]) in taken:
                continue
            out.append({p: iso(t) for p, t in times.items()})
            if len(out) == n:
                break
        day += timedelta(days=1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("n", type=int)
    ap.add_argument("--taken", help="JSON file with a list of ISO YouTube times already used")
    ap.add_argument("--after", help="ISO time; default now + 45 minutes")
    a = ap.parse_args()
    taken = json.load(open(a.taken)) if a.taken else []
    after = (datetime.fromisoformat(a.after.replace("Z", "+00:00")) if a.after
             else datetime.now(timezone.utc) + timedelta(minutes=45))
    for s in next_slots(a.n, taken, after):
        print(json.dumps(s))


if __name__ == "__main__":
    main()

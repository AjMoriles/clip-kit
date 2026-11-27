#!/usr/bin/env python3
"""Plan posting times for PAID (tap-to-post) clips so they fit around the unpaid Buffer grid
without ever moving an unpaid post.

usage: paid_plan.py queue.json buffer_posts.json plan_out.json [--now ISO] [--fixed fixed.json]

queue.json        list of queue rows {id, account, order, platforms, status, post_at?, parts?}
                  (status queued|ready; rows already "posted"/"skipped" are ignored)
buffer_posts.json list of {ch, due, sent, status} for the account's channels (sent + scheduled)
fixed.json        optional list of {id, account, platform, at} taps already promised (kept as is)

Rules (CLAUDE.md "Paid posting plan"):
- Paid slots sit between the unpaid grid slots (ET), set per account in config/accounts.json. One paid clip per slot.
- >= 30 min from any other post on the same account.
- YouTube: <= 5 per rolling 24 h per channel (sent + scheduled + planned), <= 2 paid per ET day.
- TikTok: <= 6 per rolling 24 h (API + hand); while the API is blocked the TikTok part is a HAND post.
- Parts are planned separately: if YouTube is full, the TikTok part still goes at the earliest slot and YouTube later.
- Instagram only if the clip's platforms include it.
Output: {id: {post_at, parts: {platform: "api"|"hand"}, slot_et}} in queue order.
"""
import json, sys, argparse
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo('America/New_York')
import os as _os
# Accounts come from config/accounts.json (copy config/accounts.example.json and fill in your Buffer channel ids).
_CFG = json.load(open(_os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), 'config', 'accounts.json')))
PAID_SLOTS = {a: v['paid_slots_et'] for a, v in _CFG['accounts'].items()}
CH = {a: v['buffer_channels'] for a, v in _CFG['accounts'].items()}
GRID = {a: v['unpaid_grid_et'] for a, v in _CFG['accounts'].items()}
# TikTok API blocks: account -> {platform: blocked-until UTC}
BLOCKS = _CFG.get('blocks', {})
CAP = {'youtube': 5, 'tiktok': 6, 'instagram': 25}


def ts(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')).astimezone(timezone.utc)


def iso(d):
    return d.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def plats(row):
    p = str(row.get('platforms', '')).lower()
    return [k for k in ('tiktok', 'instagram', 'youtube') if k in p]


def slots(account, start, days=10):
    d0 = start.astimezone(ET).date()
    for i in range(days):
        for hm in PAID_SLOTS[account]:
            h, m = map(int, hm.split(':'))
            t = datetime(d0.year, d0.month, d0.day, h, m, tzinfo=ET) + timedelta(days=i)
            if t >= start:
                yield t.astimezone(timezone.utc)


def rolling_ok(times, t, cap):
    allt = sorted(times + [t])
    for u in allt:
        if abs((u - t).total_seconds()) > 86400:
            continue
        if sum(1 for v in allt if u - timedelta(hours=24) < v <= u) > cap:
            return False
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('queue'); ap.add_argument('posts'); ap.add_argument('out')
    ap.add_argument('--now'); ap.add_argument('--fixed')
    ap.add_argument('--reflow', help='account: plan paid YouTube first, then move unpaid YouTube posts that no longer fit (writes moves into out)')
    a = ap.parse_args()
    now = ts(a.now) if a.now else datetime.now(timezone.utc)
    queue = json.load(open(a.queue)); posts = json.load(open(a.posts))
    fixed = json.load(open(a.fixed)) if a.fixed else []
    by_ch = {}
    reflow = []
    for p in posts:
        t = p.get('sent') or p.get('due')
        if a.reflow and p.get('status') == 'scheduled' and p['ch'] == CH[a.reflow]['youtube']:
            reflow.append(p); continue
        if t and p.get('status') in ('sent', 'sending', 'scheduled'):
            by_ch.setdefault(p['ch'], []).append(ts(t))
    acct_times = {}
    for acct, chs in CH.items():
        acct_times[acct] = [t for c in chs.values() for t in by_ch.get(c, [])]
    paid_yt_day = {}
    hand_times = set()
    taken = set()
    out = {}

    def book(acct, plat, t):
        by_ch.setdefault(CH[acct][plat], []).append(t)
        acct_times[acct].append(t)
        if plat == 'youtube':
            k = (acct, t.astimezone(ET).date())
            paid_yt_day[k] = paid_yt_day.get(k, 0) + 1

    for f in fixed:
        t = ts(f['at']); book(f['account'], f['platform'], t); taken.add((f['account'], t))
        if f.get('mode') == 'hand':
            hand_times.add(t)
        out.setdefault(f['id'], {'post_at': iso(t), 'parts': {}, 'slot_et': t.astimezone(ET).strftime('%a %-I:%M %p')})
        out[f['id']]['parts'][f['platform']] = f.get('mode', 'api')

    rows = [r for r in queue if r.get('status') in ('queued', 'ready') and r['id'] not in out]
    rows.sort(key=lambda r: (r.get('order', 0)))
    def fits(acct, p, t):
        blk = BLOCKS.get(acct, {}).get(p)
        if blk and t < ts(blk):
            # HAND post (user posts it from the app): not an API post, so only the safe ceiling of 6 per ET day applies
            day = t.astimezone(ET).date()
            n = sum(1 for u in by_ch.get(CH[acct][p], []) if u.astimezone(ET).date() == day)
            return 'hand' if n < 6 else None
        if not rolling_ok([u for u in by_ch.get(CH[acct][p], []) if u not in hand_times], t, CAP[p]):
            return None
        if p == 'youtube' and paid_yt_day.get((acct, t.astimezone(ET).date()), 0) >= 2:
            return None
        return 'api'

    for r in rows:
        acct = r['account']; left = plats(r) or ['tiktok', 'instagram', 'youtube']
        start = max(now + timedelta(minutes=20), ts(r['not_before'])) if r.get('not_before') else now + timedelta(minutes=20)
        plan = {}
        for t in slots(acct, start, days=14):
            if not left:
                break
            if (acct, t) in taken or any(abs((t - u).total_seconds()) < 30 * 60 for u in acct_times[acct]):
                continue
            got = {p: m for p in left if (m := fits(acct, p, t))}
            if not got:
                continue
            for p, m in got.items():
                book(acct, p, t)
                if m == 'hand':
                    hand_times.add(t)  # hand posts count toward the per-platform daily ceiling too
                plan[p] = {'at': iso(t), 'mode': m}
            taken.add((acct, t)); left = [p for p in left if p not in got]
        if plan:
            first = min(v['at'] for v in plan.values())
            out[r['id']] = {'post_at': first, 'parts': {p: v['mode'] for p, v in plan.items() if v['at'] == first},
                            'plan': plan, 'slot_et': ts(first).astimezone(ET).strftime('%a %-I:%M %p')}
    moves = []
    if a.reflow:
        acct = a.reflow; yt = CH[acct]['youtube']
        grid = GRID[acct]
        def gslots(start):
            d0 = start.astimezone(ET).date() - timedelta(days=1)
            for i in range(14):
                for hm in grid:
                    h, m = map(int, hm.split(':'))
                    t = datetime(d0.year, d0.month, d0.day, h, m, tzinfo=ET) + timedelta(days=i + (1 if h < 5 else 0))
                    if t >= start:
                        yield t.astimezone(timezone.utc)
        for p in sorted(reflow, key=lambda p: p['due']):
            t0 = ts(p['due'])
            if rolling_ok(by_ch.get(yt, []), t0, CAP['youtube']):
                by_ch.setdefault(yt, []).append(t0); continue
            paid_t = [ts(v['post_at']) for v in out.values() if isinstance(v, dict) and 'post_at' in v]
            for t in gslots(t0 + timedelta(minutes=1)):
                cur = by_ch.get(yt, [])
                if t in cur or any(abs((t - u).total_seconds()) < 30 * 60 for u in paid_t):
                    continue
                if rolling_ok(cur, t, CAP['youtube']):
                    by_ch.setdefault(yt, []).append(t); moves.append({'id': p['id'], 'from': p['due'], 'to': iso(t), 'text': p.get('text', '')}); break
        out['_moves'] = moves
    json.dump(out, open(a.out, 'w'), indent=1)
    for mv in moves:
        print('MOVE unpaid YouTube', mv['from'], '->', mv['to'], mv['text'][:40])
    for k, v in sorted(((k, v) for k, v in out.items() if k != '_moves'), key=lambda kv: kv[1]['post_at']):
        print(v['slot_et'], k, {p: (x['at'][5:16], x['mode']) for p, x in v.get('plan', {}).items()} or v['parts'])


if __name__ == '__main__':
    main()

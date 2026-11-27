#!/usr/bin/env python3
"""Add a royalty-free music bed + sound effects to a finished clip (brand sheet v5).

usage: add_music.py IN.mp4 OUT.mp4 [--text "caption or title"] [--mood M] [--track "Name"] [--account A]
                    [--sfx "t:name,t:name"] [--no-auto-sfx] [--music-db -17]
prints JSON: {"track", "mood", "credit", "sfx": [...]}

- Music: assets/music/popular/*.mp3 (Kevin MacLeod, incompetech.com, CC BY 4.0 -> the post caption/description must
  carry the credit line printed here). Track picked by mood, rotated per account (assets/music/used.json) so the same
  track is not used twice in a row on an account.
- Background only (user 2026-11-26): ~34 dB under while anyone talks (whisper speech segments), rises to ~22 dB under
  the clip audio in gameplay-only gaps; light sidechain on top; fades out over the last 0.6 s.
- Auto SFX (original, assets/sfx): whoosh at 0.05 s; on the loudest reaction in the back 60 % of the clip a boom
  (and a riser leading into it when there is room). Max 3 effects.
- Master: loudnorm to -14 LUFS / -1.5 dBTP. Video is stream-copied.
"""
import argparse, json, os, random, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MUS = os.path.join(ROOT, 'assets', 'music', 'popular')
SFX = os.path.join(ROOT, 'assets', 'sfx')
USED = os.path.join(ROOT, 'assets', 'music', 'used.json')

MOODS = [  # first match wins
    ('sneaky', r'heist|steal|stole|snitch|sneak|scam|lawyer|safe|rob|armored|money|\$'),
    ('tense', r'timer|stressful|skyscraper|hanging|clutch|last lap|survive|seconds left|tense'),
    ('chaos', r'crash|explo|chaos|shootout|cops|police|wanted|stars|run|chase|wild|insane|no chill|granny'),
    ('awkward', r'restaurant|milk|sorry|awkward|bouncer|excuse|green|light was|elevator|cringe|confess|cheat'),
    ('epic', r'finally|legendary|boss|niko|liberty|movie|vice city|underwater|epic|insane shot|hole in one'),
    ('sad', r'fail|lost|ended|died|dead|rip|lesson|hard drive|heartbreak|💔'),
    ('hype', r'bugatti|ferrari|car|drive|race|speed|hype|w gta'),
]
TRACKS = {}
with open(os.path.join(MUS, 'list.tsv')) as f:
    for line in f:
        t, m = line.rstrip('\n').split('\t')
        if os.path.exists(os.path.join(MUS, t + '.mp3')):
            TRACKS.setdefault(m, []).append(t)
FALLBACK = {'sneaky': 'silly', 'tense': 'sneaky', 'chaos': 'silly', 'awkward': 'silly', 'epic': 'hype', 'sad': 'awkward',
            'hype': 'silly', 'chill': 'awkward'}


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def duration(p):
    return float(run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', p]).stdout.strip())


def loudness_curve(p, step=0.1):
    """momentary loudness (LUFS) every ~0.1 s from ebur128."""
    r = run(['ffmpeg', '-nostdin', '-i', p, '-vn', '-af', 'ebur128=metadata=1,ametadata=print:key=lavfi.r128.M', '-f', 'null', '-'])
    vals, t = [], None
    for line in (r.stdout + r.stderr).splitlines():
        m = re.search(r'pts_time:([\d.]+)', line)
        if m:
            t = float(m.group(1))
        m = re.search(r'lavfi\.r128\.M=(-?[\d.]+|-inf)', line)
        if m and t is not None:
            v = float(m.group(1)) if m.group(1) != '-inf' else -70.0
            vals.append((t, v))
    return vals


def speech_segments(p):
    """[(start, end)] where someone talks, from whisper.cpp (base.en), merged when < 0.6 s apart."""
    import tempfile
    home = os.path.expanduser('~/tools')
    cli = os.path.join(home, 'whisper.cpp/build/bin/whisper-cli'); model = os.path.join(home, 'whisper.cpp/models/ggml-base.en.bin')
    with tempfile.TemporaryDirectory() as td:
        wav = os.path.join(td, 'a.wav')
        run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-i', p, '-vn', '-ar', '16000', '-ac', '1', '-y', wav])
        r = run([cli, '-m', model, '-f', wav, '-oj', '-of', os.path.join(td, 'o'), '-np'])
        try:
            j = json.load(open(os.path.join(td, 'o.json')))
        except Exception:
            return []
    segs = []
    for x in j.get('transcription', []):
        txt = x.get('text', '').strip()
        if not txt or re.fullmatch(r'[\[\(].*[\]\)]|[\s.♪-]*', txt):
            continue  # [music], (gunshots), blanks
        a = x['offsets']['from'] / 1000.0; b = x['offsets']['to'] / 1000.0
        if segs and a - segs[-1][1] < 0.6:
            segs[-1][1] = b
        else:
            segs.append([a, b])
    return segs


def gain_expr(segs, hi_db, lo_db):
    """volume expression: lo while speaking (0.25 s ramp in before, 0.5 s ramp out after), hi in the gaps."""
    hi = 10 ** (hi_db / 20); lo = 10 ** (lo_db / 20)
    if not segs:
        return f'{hi:.5f}'
    parts = [f'clip((t-{a - 0.3:.2f})/0.25,0,1)*clip(({b + 0.5:.2f}-t)/0.5,0,1)' for a, b in segs[:60]]
    duck = parts[0]
    for q in parts[1:]:
        duck = f'max({duck},{q})'
    return f'{hi:.5f}-({hi - lo:.5f})*{duck}'


def pick(mood, account, forced=None):
    if forced:
        return forced
    import fcntl
    lk = open(USED + '.lock', 'w'); fcntl.flock(lk, fcntl.LOCK_EX)  # parallel runs share used.json
    used = {}
    try:
        used = json.load(open(USED))
    except Exception:
        pass
    hist = used.get(account or '_', [])
    m = mood
    while m and not TRACKS.get(m):
        m = FALLBACK.get(m)
    pool = TRACKS.get(m or 'silly') or sum(TRACKS.values(), [])
    fresh = [t for t in pool if t not in hist[-6:]] or pool
    t = random.choice(fresh)
    used[account or '_'] = (hist + [t])[-30:]
    json.dump(used, open(USED, 'w'), indent=0)
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('inp'); ap.add_argument('out')
    ap.add_argument('--text', default=''); ap.add_argument('--mood'); ap.add_argument('--track'); ap.add_argument('--account')
    ap.add_argument('--sfx', default=''); ap.add_argument('--no-auto-sfx', action='store_true')
    ap.add_argument('--music-db', type=float, default=-22.0, help='music level in gameplay-only gaps (vs the clip audio)')
    ap.add_argument('--speech-db', type=float, default=-34.0, help='music level while anyone talks')
    a = ap.parse_args()
    D = duration(a.inp)
    mood = a.mood
    if not mood:
        low = a.text.lower()
        mood = next((m for m, rx in MOODS if re.search(rx, low)), 'silly')
    track = pick(mood, a.account, a.track)
    sfx = []
    if a.sfx:
        for it in a.sfx.split(','):
            t, n = it.split(':'); sfx.append((float(t), n))
    elif not a.no_auto_sfx:
        sfx.append((0.05, 'whoosh'))
        curve = [(t, v) for t, v in loudness_curve(a.inp) if 0.4 * D <= t <= D - 0.8]
        if curve:
            vals = sorted(v for _, v in loudness_curve(a.inp))
            med = vals[len(vals) // 2] if vals else -30
            tp, vp = max(curve, key=lambda x: x[1])
            if vp > med + 6:
                if tp > 2.5:
                    sfx.append((max(0.3, tp - 1.6), 'riser'))
                sfx.append((max(0.0, tp - 0.05), 'boom'))
    sfx = sfx[:3]
    # filter graph
    inputs = ['-i', a.inp, '-stream_loop', '-1', '-i', os.path.join(MUS, track + '.mp3')]
    for _, n in sfx:
        inputs += ['-i', os.path.join(SFX, n + '.wav')]
    fade_st = max(0.0, D - 0.6)
    segs = speech_segments(a.inp)
    g = [f'[0:a]aresample=48000,asplit=2[voice][key]',
         f"[1:a]aresample=48000,atrim=0:{D:.3f},asetpts=N/SR/TB,volume='{gain_expr(segs, a.music_db, a.speech_db)}':eval=frame[mraw]",
         '[mraw][key]sidechaincompress=threshold=0.05:ratio=4:attack=10:release=250:makeup=1[mduck]',
         f'[mduck]afade=t=in:d=0.3,afade=t=out:st={fade_st:.3f}:d=0.6[music]']
    mix = ['[voice]', '[music]']
    for i, (t, n) in enumerate(sfx):
        ms = int(t * 1000)
        vol = {'boom': -9, 'whoosh': -16, 'riser': -18, 'ding': -14, 'pop': -12, 'fail': -14}.get(n, -14)
        g.append(f'[{i + 2}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol}dB,adelay={ms}|{ms}[s{i}]')
        mix.append(f'[s{i}]')
    g.append(''.join(mix) + f'amix=inputs={len(mix)}:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11,'
             f'aresample=48000[aout]')
    cmd = ['ffmpeg', '-nostdin', '-loglevel', 'error', '-y'] + inputs + ['-filter_complex', ';'.join(g),
           '-map', '0:v', '-map', '[aout]', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k', '-t', f'{D:.3f}',
           '-movflags', '+faststart', a.out]
    r = run(cmd)
    if r.returncode:
        print(r.stderr[-2000:], file=sys.stderr); sys.exit(1)
    credit = f'🎵 {track} by Kevin MacLeod (incompetech.com) CC BY 4.0'
    print(json.dumps({'track': track, 'mood': mood, 'credit': credit, 'sfx': sfx, 'speech': len(segs)}))


if __name__ == '__main__':
    main()

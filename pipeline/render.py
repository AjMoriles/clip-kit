#!/usr/bin/env python3
"""Stage 4: render one clip spec into a finished vertical video, following brand sheet v3.

Usage:
    python3 pipeline/render.py specs/<source-stem>/<slug>.json [--draft]

Output: exports/<source-stem>/<slug>.mp4, <slug>.jpg (thumbnail), <slug>.json (post metadata)

Spec fields (times are seconds in the SOURCE video, rects are [x, y, w, h] in source pixels):
{
  "source": "inbox/stream.mp4",  "slug": "short-name",
  "layout": "A" | "B" | "C" | "D" | "E" | "F",   "window": "1:1" | "4:5"  (layout A only),
  "in": 120.0, "out": 150.0,
  "crop": {"main": rect, "cam": rect, "top": rect, "bottom": rect},  (missing = centre crop)
  "reframe": [{"from": t, "to": t, "main": rect}],   hard-cut punch-ins
  "pause": 0.4,             remove silences longer than this (null keeps everything)
  "cam_lag": 0.85,           optional: the webcam runs this many s behind the mic in the source; the cam box is taken that much later
  "keep": [[t0, t1]],       ranges never trimmed (reactions, action without speech)
  "cut": [[t0, t1]],        ranges removed entirely (a dull line mid-clip), joined by a hard cut
  "tail": 1.0,              seconds held on the reaction after the last word (smooth ending; 0 = none)
  "title": {"lines": ["LINE 1", "LINE 2"], "emoji": "1f62d", "credit": "Name · Game live"},
  "captions": {"mode": "default" | "serious", "max_words": 3, "emphasis": ["word"],
               "hype": ["word"], "speaker2": [[t0, t1]], "raise": [[t0, t1]],
               "actions": [{"t": t, "d": 1.2, "text": "*SCREAMS*"}], "skip": [[t0, t1]],
               "fix": [{"t": t, "w": "corrected"}]},
  "ending": "meme" | null,
  "post": {"title": "...", "description": "...", "hashtags": ["#tag"]}
}
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "brand/fonts"
EMOJI = ROOT / "brand/emoji"
W, H, FPS = 1080, 1920, 30
CAP_Y, CAP_Y_RAISED = 1500, 1380
BRAND_VERSION = 3

# (role -> (x, y, w, h) on the 1080x1920 canvas)
LAYOUTS = {
    "A": {"main": (0, 420, 1080, 1080)},
    "A45": {"main": (0, 380, 1080, 1350)},
    "B": {"header": (0, 0, 1080, 245), "cam": (0, 245, 1080, 710), "main": (0, 955, 1080, 965)},
    "C": {"cam": (0, 0, 1080, 900), "main": (0, 900, 1080, 1020)},
    "D": {"main": (0, 0, 1080, 1920)},
    "E": {"main": (0, 0, 1080, 1920)},
    "F": {"top": (0, 0, 1080, 960), "bottom": (0, 960, 1080, 960)},
}

SWEARS = [
    (re.compile(r"^FUCK", re.I), lambda w: "F**K" + w[4:]),
    (re.compile(r"^SHIT", re.I), lambda w: "SH*T" + w[4:]),
    (re.compile(r"^BITCH", re.I), lambda w: "B*TCH" + w[5:]),
    (re.compile(r"^(CUNT|DICK|PUSSY|NIGG\w*|FAG\w*)$", re.I), lambda w: w[0] + "*" * (len(w) - 2) + w[-1]),
]


def run(cmd):
    p = subprocess.run(cmd, text=True, capture_output=True)
    if p.returncode:
        sys.exit(f"command failed: {' '.join(map(str, cmd))[:400]}\n{p.stderr[-2000:]}")
    return p.stdout


def probe(src):
    j = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height", "-of", "json", str(src)]))
    s = j["streams"][0]
    return s["width"], s["height"]


def even(v):
    return int(round(v / 2)) * 2


def fit(rect, aspect, sw, sh):
    """Trim a source rect to the target aspect around its centre, clamped inside the frame."""
    x, y, w, h = rect
    if w / h > aspect:
        nw = h * aspect
        x, w = x + (w - nw) / 2, nw
    else:
        nh = w / aspect
        y, h = y + (h - nh) / 2, nh
    w, h = min(w, sw), min(h, sh)
    x = min(max(0, x), sw - w)
    y = min(max(0, y), sh - h)
    return even(x), even(y), even(w), even(h)


def layout_key(spec):
    lay = spec["layout"].upper()
    return "A45" if lay == "A" and spec.get("window") == "4:5" else lay


# ---------------------------------------------------------------- timeline

def build_pieces(spec, words):
    t_in, t_out = spec["in"], spec["out"]
    pause = spec.get("pause", 0.4)
    if pause is None:
        ivals = [[t_in, t_out]]
    else:
        ivals = [[max(t_in, w["s"] - 0.08), min(t_out, min(w["e"], w["s"] + 0.25 + 0.075 * len(w["w"])) + 0.15)]
                 for w in words if not w["nonspeech"] and w["e"] > t_in and w["s"] < t_out]
        ivals += [list(r) for r in spec.get("keep", [])]
        ivals += [[a["t"], a["t"] + a.get("d", 1.0)] for a in spec.get("captions", {}).get("actions", [])]
        ivals = sorted([max(t_in, a), min(t_out, b)] for a, b in ivals if b > t_in and a < t_out)
        merged = []
        for a, b in ivals:
            if merged and a - merged[-1][1] <= pause:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        ivals = merged
    # smooth ending: hold on the reaction for `tail` seconds after the last word (source keeps playing)
    tail = spec.get("tail", 1.0)
    if ivals and tail:
        ivals[-1][1] += tail
    # "cut": source ranges removed entirely (a dull line in the middle); a hard cut joins what remains
    for ca, cb in spec.get("cut", []):
        out = []
        for a, b in ivals:
            if b <= ca or a >= cb:
                out.append([a, b])
            else:
                if a < ca:
                    out.append([a, ca])
                if b > cb:
                    out.append([cb, b])
        ivals = out
    # split at reframe boundaries so each piece has one framing (punch-ins are hard cuts)
    bounds = sorted({r["from"] for r in spec.get("reframe", [])} | {r["to"] for r in spec.get("reframe", [])})
    pieces = []
    for a, b in ivals:
        cuts = [a] + [t for t in bounds if a < t < b] + [b]
        for s, e in zip(cuts, cuts[1:]):
            if e - s >= 0.12:
                crops = dict(spec.get("crop", {}))
                for r in spec.get("reframe", []):
                    if r["from"] <= s + 1e-3 and e <= r["to"] + 1e-3:
                        crops.update({k: v for k, v in r.items() if k not in ("from", "to")})
                pieces.append({"s": s, "e": e, "crops": crops})
    t = 0.0
    for k, p in enumerate(pieces):
        p["o"] = t
        t += p["e"] - p["s"]
        p["fade_in"] = not (k and abs(pieces[k - 1]["e"] - p["s"]) < 1e-3)
        p["fade_out"] = not (k + 1 < len(pieces) and abs(pieces[k + 1]["s"] - p["e"]) < 1e-3)
    return pieces, t


def to_out(pieces, t):
    for p in pieces:
        if p["s"] - 1e-3 <= t <= p["e"] + 1e-3:
            return p["o"] + (t - p["s"])
    return None


# ---------------------------------------------------------------- captions (ASS)

def ass_color(hexrgb):
    r, g, b = hexrgb[0:2], hexrgb[2:4], hexrgb[4:6]
    return f"&H00{b}{g}{r}&".upper()


YELLOW, GREEN, CYAN, WHITE = ass_color("FFF200"), ass_color("4CFF00"), ass_color("1AF2F2"), ass_color("FFFFFF")


def clean_word(w):
    w = w.strip().upper()
    w = re.sub(r"[^A-Z0-9'!?*\-]", "", w)
    for pat, fn in SWEARS:
        core = re.sub(r"[^A-Z]", "", w)
        if pat.search(core):
            tail = w[len(core):] if w.startswith(core) else ""
            return fn(core) + tail
    return w


def in_ranges(t, ranges):
    return any(a <= t <= b for a, b in ranges)


def tstamp(t):
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


CAP_FONT = {False: ("Bangers-Regular.ttf", 1.757), True: ("Montserrat-Black.ttf", 1.562)}  # (file, libass size per em)


def cap_size(text, em, serious, max_w=840):
    """libass \\fs value so the caption is `em` px (like CSS font-size), shrunk to fit max_w."""
    fname, k = CAP_FONT[serious]
    if serious:
        em = int(em * 0.72)
    while em > 40:
        f = ImageFont.truetype(str(FONTS / fname), em)
        b = f.getbbox(text, stroke_width=10)
        if b[2] - b[0] <= max_w:
            break
        em -= 4
    return int(em * k)


def build_ass(spec, words, pieces, total, path):
    cap = spec.get("captions", {})
    serious = cap.get("mode") == "serious"
    font = "Montserrat Black" if serious else "Bangers"
    max_words = cap.get("max_words", 3)
    emph = {re.sub(r"[^a-z']", "", w.lower()) for w in cap.get("emphasis", [])}
    hype = {re.sub(r"[^a-z']", "", w.lower()) for w in cap.get("hype", [])}
    skip = cap.get("skip", [])
    ws = []
    for w in words:
        if w["nonspeech"] or in_ranges(w["s"], skip):
            continue
        o = to_out(pieces, w["s"])
        if o is None:
            continue
        txt = clean_word(w["w"])
        if not txt or not re.search(r"[A-Z0-9]", txt):
            continue
        ws.append({"o": o, "oe": to_out(pieces, w["e"]) or o + 0.3, "src": w["s"], "txt": txt,
                   "key": re.sub(r"[^a-z']", "", w["w"].lower()), "punct": w["w"].strip()[-1:] in ".!?,"})
    # group words into captions of 1-3 words
    chunks, cur = [], []
    for w in ws:
        if cur and (len(cur) >= max_words or w["o"] - cur[0]["o"] > 0.9 or cur[-1]["punct"]
                    or w["o"] - cur[-1]["oe"] > 0.35):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    events = []
    for i, ch in enumerate(chunks):
        start = ch[0]["o"]
        nxt = chunks[i + 1][0]["o"] if i + 1 < len(chunks) else total
        end = min(nxt, ch[-1]["oe"] + 0.5, total)
        base = CYAN if in_ranges(ch[0]["src"], cap.get("speaker2", [])) else WHITE
        if serious:
            base = WHITE
        parts = []
        for w in ch:
            col = base
            if not serious and w["key"] in emph:
                col = YELLOW
            elif not serious and w["key"] in hype:
                col = GREEN
            parts.append(f"{{\\c{col}}}{w['txt']}")
        size = cap_size(" ".join(w["txt"] for w in ch), 110 if len(ch) == 1 else 96, serious)
        y = CAP_Y_RAISED if in_ranges(ch[0]["src"], cap.get("raise", [])) else CAP_Y
        pop = "\\fscx90\\fscy90\\t(0,100,\\fscx100\\fscy100)"
        events.append((start, end, f"{{\\an5\\pos(540,{y})\\fs{size}{pop}}}" + " ".join(parts)))
    for a in cap.get("actions", []):
        o = to_out(pieces, a["t"])
        if o is None:
            continue
        y = CAP_Y_RAISED if in_ranges(a["t"], cap.get("raise", [])) else CAP_Y
        events.append((o, min(total, o + a.get("d", 1.0)),
                       f"{{\\an5\\pos(540,{y})\\fs{cap_size(a['text'].upper(), 96, False)}\\c{CYAN}\\fscx90\\fscy90\\t(0,100,\\fscx100\\fscy100)}}"
                       + " ".join(clean_word(t) for t in a["text"].replace("-", " ").split())))
    events.sort()
    # never let two captions overlap on screen
    for i in range(len(events) - 1):
        s, e, txt = events[i]
        if e > events[i + 1][0]:
            events[i] = (s, events[i + 1][0], txt)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},110,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,2,0,1,10,4,5,100,140,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [f"Dialogue: 0,{tstamp(s)},{tstamp(e)},Cap,,0,0,0,,{t}" for s, e, t in events if e - s > 0.04]
    path.write_text(head + "\n".join(lines) + "\n")
    return len(lines)


# ---------------------------------------------------------------- title overlay (PNG)

def text_w(draw, s, font, stroke=0):
    b = draw.textbbox((0, 0), s, font=font, stroke_width=stroke)
    return b[2] - b[0]


def emoji_img(code, size):
    p = EMOJI / f"{code}.png"
    if not p.exists():
        return None
    return Image.open(p).convert("RGBA").resize((size, size), Image.LANCZOS)


def build_overlay(spec, path):
    """Full-canvas transparent PNG holding the title (and credit) for this layout."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    title = spec.get("title") or {}
    lines = [l.upper() for l in title.get("lines", [])]
    lay = layout_key(spec)
    d = ImageDraw.Draw(im)
    if not lines or lay in ("C", "F"):
        im.save(path)
        return
    if lay == "B":
        f1 = ImageFont.truetype(str(FONTS / "Montserrat-ExtraBold.ttf"), 44)
        cols = ["#FFFFFF", "#FFF200"]
        ys = [66, 138]
        for i, line in enumerate(lines[:2]):
            while text_w(d, line, f1) > 980 and f1.size > 28:
                f1 = ImageFont.truetype(str(FONTS / "Montserrat-ExtraBold.ttf"), f1.size - 2)
            d.text((W / 2, ys[i]), line, font=f1, fill=cols[i], anchor="mm", stroke_width=2, stroke_fill="#000000")
        if title.get("credit"):
            f3 = ImageFont.truetype(str(FONTS / "Montserrat-ExtraBold.ttf"), 22)
            d.text((W / 2, 210), title["credit"], font=f3, fill="#C9C9C9", anchor="mm")
        im.save(path)
        return
    # A / A45 / D / E: Poppins ExtraBold Italic, centred, emoji at the end of the last line
    stroke = 0 if lay in ("A", "A45") else 7
    size = 84 if lay in ("A", "A45") else 76
    fp = FONTS / "Poppins-ExtraBoldItalic.ttf"
    font = ImageFont.truetype(str(fp), size)
    emo = title.get("emoji")
    while max(text_w(d, l, font, stroke) for l in lines) + (size if emo else 0) > 960 and size > 44:
        size -= 4
        font = ImageFont.truetype(str(fp), size)
    lh = int(size * 1.12)
    centre = {"A": 300, "A45": 205, "D": 250, "E": 250}[lay]
    y0 = centre - lh * len(lines) / 2 + lh / 2
    for i, line in enumerate(lines):
        y = y0 + i * lh
        last = i == len(lines) - 1
        e = emoji_img(emo, int(size * 0.95)) if (last and emo) else None
        tw = text_w(d, line, font, stroke) + (e.width + 14 if e else 0)
        x = (W - tw) / 2
        d.text((x, y), line, font=font, fill="#FFFFFF", anchor="lm", stroke_width=stroke, stroke_fill="#000000")
        if e:
            im.alpha_composite(e, (int(x + tw - e.width), int(y - e.height / 2)))
    im.save(path)


# ---------------------------------------------------------------- video

def compose_filter(spec, crops, sw, sh, dur, fade_in=True, fade_out=True):
    lay = LAYOUTS[layout_key(spec)]
    parts, chains = [], []
    roles = [r for r in lay if r != "header"]
    srcs = {}
    for r in roles:
        rect = crops.get(r) or crops.get("main") or [0, 0, sw, sh]
        srcs[r] = rect
    n = len(roles) + (1 if "header" in lay else 0)
    lag_cam = bool(spec.get("cam_lag")) and "cam" in roles
    parts.append(f"[0:v]fps={FPS},split={n}" + "".join(f"[s{i}]" for i in range(n)))
    if lag_cam:  # webcam lags the mic in the source: take the cam box from input 1 (same video, cam_lag s later)
        parts.append(f"[1:v]fps={FPS}[camsrc]")
    parts.append(f"color=black:s={W}x{H}:r={FPS}:d={dur:.3f}[bg]")
    last = "bg"
    i = 0
    if "header" in lay:
        x, y, w, h = lay["header"]
        cx, cy, cw, ch = fit(srcs.get("cam") or srcs["main"], w / h, sw, sh)
        parts.append(f"[s{i}]crop={cw}:{ch}:{cx}:{cy},scale={w}:{h},boxblur=18:2,eq=brightness=-0.32[r{i}]")
        parts.append(f"[{last}][r{i}]overlay={x}:{y}:shortest=1[o{i}]")
        last = f"o{i}"
        i += 1
    for r in roles:
        x, y, w, h = lay[r]
        cx, cy, cw, ch = fit(srcs[r], w / h, sw, sh)
        src_lbl = "camsrc" if (lag_cam and r == "cam") else f"s{i}"
        if src_lbl != f"s{i}":
            parts.append(f"[s{i}]trim=duration={dur:.3f},nullsink")
        parts.append(f"[{src_lbl}]crop={cw}:{ch}:{cx}:{cy},scale={w}:{h}:flags=lanczos,setsar=1[r{i}]")
        parts.append(f"[{last}][r{i}]overlay={x}:{y}:shortest=1[o{i}]")
        last = f"o{i}"
        i += 1
    parts.append(f"[{last}]format=yuv420p[v]")
    fade = min(0.015, dur / 4)
    af = []
    if fade_in:
        af.append(f"afade=t=in:d={fade:.3f}")
    if fade_out:
        af.append(f"afade=t=out:st={max(0, dur - fade):.3f}:d={fade:.3f}")
    parts.append(f"[0:a]{','.join(af) or 'anull'}[a]")
    return ";".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--draft", action="store_true", help="fast, lower quality encode for previews")
    a = ap.parse_args()
    t0 = time.time()
    spec_path = Path(a.spec)
    spec = json.loads(spec_path.read_text())
    src = (ROOT / spec["source"]).resolve()
    stem = src.stem
    words = json.loads((ROOT / "work" / stem / "words.json").read_text())
    for fx in spec.get("captions", {}).get("fix", []):  # correct words Whisper misheard
        for w in words:
            if abs(w["s"] - fx["t"]) < 0.06:
                w["w"] = fx["w"]
    sw, sh = probe(src)
    lay = layout_key(spec)
    if spec.get("auto_frame", True) and lay in ("A", "A45", "D", "E"):
        from framing import auto_reframes
        x, y, w, h = LAYOUTS[lay]["main"]
        auto = auto_reframes(src, spec["in"], spec["out"], w / h, sw, sh, fill=spec.get("face_fill"))
        spec["reframe"] = auto + spec.get("reframe", [])  # hand-made punch-ins win over auto framing
        print(f"[render] auto-framed {len(auto)} shots")
    pieces, total = build_pieces(spec, words)
    if not pieces:
        sys.exit("nothing to render: no speech or keep ranges inside in/out")
    out_dir = ROOT / "exports" / stem
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = spec["slug"]
    tmp = Path(tempfile.mkdtemp(prefix="render-"))
    try:
        # 1. cut the needed range once (accurate seek), so later steps never decode the whole source
        pre_s = max(0, spec["in"] - 2)
        pre = tmp / "pre.mkv"
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{pre_s:.3f}", "-i", str(src), "-t", f"{spec['out'] - pre_s + 2:.3f}",
             "-c:v", "libx264", "-crf", "10", "-preset", "ultrafast", "-c:a", "pcm_s16le", "-ar", "48000", str(pre)])
        # 1b. "cam_lag": the streamer's webcam runs late vs the mic (seen on Kai Cenat's Kick VODs, ~0.85 s).
        #     Make a second copy whose clock is cam_lag s ahead; the cam box is cropped from it.
        lag = float(spec.get("cam_lag") or 0)
        pre_cam = tmp / "pre_cam.mkv"
        if lag:
            run(["ffmpeg", "-y", "-v", "error", "-ss", f"{pre_s + lag:.3f}", "-i", str(src), "-t", f"{spec['out'] - pre_s + 2:.3f}",
                 "-an", "-c:v", "libx264", "-crf", "10", "-preset", "ultrafast", str(pre_cam)])
        # 2. each kept piece, composed into the layout with its own framing
        listing = []
        for k, p in enumerate(pieces):
            dur = p["e"] - p["s"]
            seg = tmp / f"seg{k:03d}.mkv"
            cam_in = ["-ss", f"{p['s'] - pre_s:.3f}", "-t", f"{dur:.3f}", "-i", str(pre_cam)] if lag else []
            run(["ffmpeg", "-y", "-v", "error", "-ss", f"{p['s'] - pre_s:.3f}", "-t", f"{dur:.3f}", "-i", str(pre), *cam_in, "-t", f"{dur:.3f}",
                 "-filter_complex", compose_filter(spec, p["crops"], sw, sh, dur, p["fade_in"], p["fade_out"]), "-map", "[v]", "-map", "[a]",
                 "-c:v", "libx264", "-crf", "12", "-preset", "ultrafast", "-c:a", "pcm_s16le", "-ar", "48000", str(seg)])
            listing.append(f"file '{seg}'")
        (tmp / "list.txt").write_text("\n".join(listing))
        joined = tmp / "joined.mkv"
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(tmp / "list.txt"), "-c", "copy", str(joined)])
        # 3. title, captions, ending, loudness
        overlay = tmp / "overlay.png"
        build_overlay(spec, overlay)
        ass = tmp / "captions.ass"
        n_caps = build_ass(spec, words, pieces, total, ass)
        vf = "[0:v]"
        chain = []
        if spec.get("ending") == "meme":
            st = max(0, total - 1.5)
            chain.append(f"[0:v]hue=s=0:enable='gte(t,{st:.3f})'[g]")
            chain.append(f"[g][1:v]overlay=0:0[t]")
            chain.append(f"[2:v]scale=150:150[sk];[t][sk]overlay=(W-w)/2:(H-h)/2-80:enable='gte(t,{st:.3f})'[k]")
            vf = "[k]"
        else:
            chain.append("[0:v][1:v]overlay=0:0[k]")
            vf = "[k]"
        chain.append(f"{vf}ass={ass}:fontsdir={FONTS},format=yuv420p[v]")
        # two-pass loudness: measure the joined audio, then normalise linearly to -14 LUFS
        meas = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(joined), "-vn", "-af",
                               "loudnorm=I=-14:TP=-1.0:LRA=11:print_format=json", "-f", "null", "-"],
                              text=True, capture_output=True).stderr
        m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", meas)
        if m:
            j = json.loads(m.group(0))
            ln = (f"loudnorm=I=-14:TP=-1.0:LRA=11:measured_I={j['input_i']}:measured_TP={j['input_tp']}:"
                  f"measured_LRA={j['input_lra']}:measured_thresh={j['input_thresh']}:offset={j['target_offset']}:linear=true")
        else:
            ln = "loudnorm=I=-14:TP=-1.0:LRA=11"
        # ease the sound out over the last 0.4 s so clips don't stop dead (no visual fade: brand rule)
        chain.append(f"[0:a]{ln},aresample=48000,afade=t=out:st={max(0, total - 0.4):.3f}:d=0.4[a]")
        out = out_dir / f"{slug}.mp4"
        q = ["-crf", "26", "-preset", "veryfast"] if a.draft else ["-crf", "18", "-preset", "medium"]
        run(["ffmpeg", "-y", "-v", "error", "-i", str(joined), "-loop", "1", "-i", str(overlay),
             "-loop", "1", "-i", str(EMOJI / "1f480.png"), "-filter_complex", ";".join(chain),
             "-map", "[v]", "-map", "[a]", "-t", f"{total:.3f}", "-r", str(FPS), "-c:v", "libx264", *q,
             "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)])
        thumb = out_dir / f"{slug}.jpg"
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{total * 0.4:.2f}", "-i", str(out), "-frames:v", "1", "-q:v", "3", str(thumb)])
        meta = {
            "file": out.name, "thumbnail": thumb.name, "duration": round(total, 2),
            "post": spec.get("post", {}),
            "source": spec["source"], "source_in": spec["in"], "source_out": spec["out"],
            "layout": layout_key(spec), "pieces": len(pieces), "captions": n_caps,
            "brand_sheet_version": BRAND_VERSION, "rendered_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "status": "ready_to_post",
        }
        (out_dir / f"{slug}.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
        print(f"[render] {out.relative_to(ROOT)}  {total:.1f}s, {len(pieces)} cuts, {n_caps} captions, "
              f"{time.time() - t0:.0f}s to render")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Stage 3: build a review pack so Claude can WATCH each candidate before choosing.

Usage:
    python3 pipeline/review.py work/<video-stem> [--ranks 1,2,3] [--pad 10]

For each candidate writes work/<stem>/review/cand_NN.jpg (frame grid, one frame
every 2 s with timestamps) and cand_NN.txt (timed transcript + signal summary).
"""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = ROOT / "brand/fonts/Montserrat-ExtraBold.ttf"


def fmt(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def grid(frames_dir, start, end, out, cols=6):
    idx = range(int(start // 2), int(end // 2) + 1)  # frames are every 2 s, f00001 = t 0
    paths = [(i * 2, frames_dir / f"f{i + 1:05d}.jpg") for i in idx]
    paths = [(t, p) for t, p in paths if p.exists()]
    if not paths:
        return False
    w0, h0 = Image.open(paths[0][1]).size
    w = 300
    h = int(h0 * w / w0)
    rows = (len(paths) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (w + 4), rows * (h + 4)), "white")
    font = ImageFont.truetype(str(FONT), 16)
    for k, (t, p) in enumerate(paths):
        im = Image.open(p).convert("RGB").resize((w, h))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 78, 22], fill="black")
        d.text((4, 2), fmt(t), font=font, fill="yellow")
        sheet.paste(im, ((k % cols) * (w + 4), (k // cols) * (h + 4)))
    sheet.save(out, quality=80)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--ranks", default="")
    ap.add_argument("--pad", type=float, default=10, help="seconds of context before/after")
    a = ap.parse_args()
    work = Path(a.work)
    data = json.loads((work / "candidates.json").read_text())
    words = json.loads((work / "words.json").read_text())
    sig = json.loads((work / "signals.json").read_text())
    want = {int(x) for x in a.ranks.split(",") if x}
    rev = work / "review"
    rev.mkdir(exist_ok=True)
    for c in data["candidates"]:
        if want and c["rank"] not in want:
            continue
        s, e = max(0, c["start"] - a.pad), c["end"] + a.pad
        grid(work / "frames", s, e, rev / f"cand_{c['rank']:02d}.jpg")
        lines = [f"Candidate #{c['rank']}  {fmt(c['start'])} -> {fmt(c['end'])}  ({c['length']} s)  score {c['score']}",
                 f"Reasons: {', '.join(c['reasons']) or '-'}", f"Context shown: {fmt(s)} -> {fmt(e)}", ""]
        line, line_t = [], None
        for w in words:
            if s <= w["s"] < e:
                if line_t is None:
                    line_t = w["s"]
                line.append(w["w"])
                if w["w"].endswith((".", "!", "?")) or len(line) >= 14:
                    mark = ">" if c["start"] <= line_t < c["end"] else " "
                    lines.append(f"{mark} [{line_t:8.2f}] {' '.join(line)}")
                    line, line_t = [], None
        if line:
            lines.append(f"  [{line_t:8.2f}] {' '.join(line)}")
        lines.append("")
        lines.append("sec   loud_dB  loud_z  motion_z  cuts  words")
        for t in range(int(s), min(int(e) + 1, len(sig["loud"]))):
            lines.append(f"{t:6d} {sig['loud'][t]:7.1f} {sig['loud_z'][t]:7.1f} {sig['motion_z'][t]:8.1f} "
                         f"{int(sig['cuts'][t]):5d} {int(sig['rate'][t]):6d}")
        (rev / f"cand_{c['rank']:02d}.txt").write_text("\n".join(lines))
    print(f"[review] pack written to {rev}")


if __name__ == "__main__":
    main()

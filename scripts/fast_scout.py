#!/usr/bin/env python3
"""Fast scout for very long streams (8+ hours) where full Whisper would take a day.

Usage: python3 scripts/fast_scout.py inbox/scout/<video>.mp4 [--top 30] [--pad 50]

Reuses pipeline/analyze.py helpers: extracts audio + per-second loudness (full + "yell" band) and the 2 s frame
strip, finds the loudest sustained spikes against a rolling baseline (yelling, laughing, screaming), and runs Whisper
ONLY on a ~100 s window around each. Writes work/<stem>/words.json (words from those windows, global times),
signals.json (per-second loud/hype), and scout.json (the windows, best first) so the normal review/spec steps work.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))
import analyze as A  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video"); ap.add_argument("--top", type=int, default=30); ap.add_argument("--pad", type=int, default=50)
    ap.add_argument("--model", default="base.en")
    a = ap.parse_args()
    src = Path(a.video).resolve()
    work = A.ROOT / "work" / src.stem
    work.mkdir(parents=True, exist_ok=True)
    info = A.probe(src)
    dur = float(info["duration"]) if isinstance(info, dict) else float(info[0])
    wav = work / "audio.wav"
    if not wav.exists():
        A.step("extracting audio"); A.extract_audio(src, work)
    A.step("loudness")
    loud = np.array(A.loudness_per_second(wav, work))
    yell = np.array(A.loudness_per_second(wav, work, band=True))
    if not (work / "frames").exists() or not any((work / "frames").iterdir()):
        A.step("frames + motion"); A.motion_and_frames(src, work, dur)
    n = min(len(loud), len(yell))
    loud, yell = loud[:n], yell[:n]
    z = 0.5 * A.rolling_z(loud, 300) + 0.8 * A.rolling_z(yell, 300)
    k = np.ones(8) / 8
    sm = np.convolve(z, k, mode="same")
    order = np.argsort(-sm)
    picks = []
    for t in order:
        if sm[t] <= 0 or len(picks) >= a.top:
            break
        if all(abs(t - p) > 2 * a.pad for p in picks):
            picks.append(int(t))
    picks.sort()
    A.step(f"transcribing {len(picks)} windows")
    m = A.WHISPER / "models" / f"ggml-{a.model}.bin"
    words, wins = [], []
    tmp = work / "win"; tmp.mkdir(exist_ok=True)
    for i, t in enumerate(picks):
        s0, s1 = max(0, t - a.pad), min(n, t + a.pad)
        seg = tmp / f"w{i:03d}.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(s0), "-t", str(s1 - s0), "-i", str(wav), str(seg)], check=True)
        pre = tmp / f"w{i:03d}"
        subprocess.run([str(A.WHISPER / "build/bin/whisper-cli"), "-m", str(m), "-f", str(seg), "-t", "4", "-ojf", "-of", str(pre),
                        "-np"], check=True, capture_output=True)
        js = json.load(open(str(pre) + ".json"))
        ws = []
        for seg_ in js.get("transcription", []):
            for tok in seg_.get("tokens", []):
                txt = tok.get("text", "")
                if not txt.strip() or txt.startswith("[_"):
                    continue
                off = tok.get("offsets", {})
                st, en = off.get("from", 0) / 1000 + s0, off.get("to", 0) / 1000 + s0
                if txt.startswith(" ") or not ws:
                    ws.append({"w": txt.strip(), "s": round(st, 2), "e": round(en, 2), "nonspeech": bool(A.NONSPEECH.match(txt.strip()))})
                else:
                    ws[-1]["w"] += txt; ws[-1]["e"] = round(en, 2)
        words += ws
        wins.append({"peak": t, "start": s0, "end": s1, "score": round(float(sm[t]), 2),
                     "text": " ".join(w["w"] for w in ws)[:600]})
        A.step(f"  window {i + 1}/{len(picks)} @ {A.fmt(t)}")
    json.dump(words, open(work / "words.json", "w"))
    json.dump({"loud": loud.tolist(), "yell": yell.tolist(), "hype": sm.tolist()}, open(work / "signals.json", "w"))
    json.dump(sorted(wins, key=lambda w: -w["score"]), open(work / "scout.json", "w"), indent=1)
    A.step(f"done: {len(wins)} windows -> {work / 'scout.json'}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Stage 1+2: scan a long video by sound AND picture, then rank clip candidates.

Usage:
    python3 pipeline/analyze.py inbox/stream.mp4 [--top 12] [--model base.en]

Writes to work/<video-stem>/:
    audio.wav            16 kHz mono audio
    words.json           every spoken word with start/end (Whisper)
    signals.json         per-second loudness, speech, motion, scene cuts
    frames/              one small frame every 2 s (for visual review)
    candidates.json      ranked moments with snapped start/end and reasons
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
WHISPER = Path.home() / "tools/whisper.cpp"
CHUNK = 600  # seconds of audio per Whisper run

HYPE_WORDS = {
    "oh", "no", "what", "wow", "yo", "bro", "god", "dude", "wait", "stop", "help", "run",
    "yes", "yeah", "lets", "go", "crazy", "insane", "hell", "damn", "holy", "omg", "why",
}
NONSPEECH = re.compile(r"[\[(][^\])]*[\])]")  # [laughter], (screaming), [MUSIC] ...
NONSPEECH_HOT = re.compile(r"laugh|scream|yell|shout|gasp|cheer|applause|crash|explosion|gunshot", re.I)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, text=True, capture_output=True, **kw)


def probe(src):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
               "-of", "json", str(src)]).stdout
    j = json.loads(out)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    num, den = v["r_frame_rate"].split("/")
    return {"duration": float(j["format"]["duration"]), "width": v["width"], "height": v["height"],
            "fps": float(num) / float(den)}


def step(msg):
    print(f"[analyze] {msg}", flush=True)


def extract_audio(src, work):
    wav = work / "audio.wav"
    if not wav.exists():
        step("extracting audio")
        run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
    return wav


def transcribe(wav, work, model):
    out = work / "words.json"
    if out.exists():
        return json.loads(out.read_text())
    step(f"transcribing with whisper ({model}); this is the slow part")
    m = WHISPER / f"models/ggml-{model}.bin"
    if not m.exists():
        sys.exit(f"missing whisper model {m}; run scripts/setup.sh")
    vad = WHISPER / "models/ggml-silero-v6.2.0.bin"
    # Long audio in one go makes Whisper loop ("Johnny! Johnny! ..."). Transcribe 10-minute chunks,
    # with no carried-over text context (-mc 0) and voice detection, then shift times back.
    chunks = work / "chunks"
    chunks.mkdir(exist_ok=True)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), "-f", "segment", "-segment_time", str(CHUNK),
         "-c", "copy", str(chunks / "c%03d.wav")])
    words = []
    parts = sorted(chunks.glob("c*.wav"))
    off = 0.0
    for k, part in enumerate(parts):
        step(f"  chunk {k + 1}/{len(parts)}")
        prefix = chunks / part.stem
        cmd = [str(WHISPER / "build/bin/whisper-cli"), "-m", str(m), "-f", str(part), "-t", str(os.cpu_count() or 4),
               "-ml", "1", "-sow", "-mc", "0", "-oj", "-of", str(prefix), "-np"]
        if vad.exists():
            cmd += ["--vad", "-vm", str(vad)]
        run(cmd)
        raw = json.loads(Path(str(prefix) + ".json").read_text(errors="replace"))
        for seg in raw.get("transcription", []):
            text = seg["text"].strip()
            if not text:
                continue
            s, e = off + seg["offsets"]["from"] / 1000, off + seg["offsets"]["to"] / 1000
            words.append({"w": text, "s": round(s, 3), "e": round(max(e, s + 0.05), 3),
                          "nonspeech": bool(NONSPEECH.fullmatch(text))})
        off += probe_audio_len(part)
    words = drop_loops(words)
    out.write_text(json.dumps(words))
    shutil.rmtree(chunks, ignore_errors=True)
    return words


def probe_audio_len(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]).stdout)


def drop_loops(words, limit=4):
    """Remove hallucinated repetition: the same word more than `limit` times in a row."""
    out, run_len = [], 0
    for i, w in enumerate(words):
        same = i and re.sub(r"\W", "", w["w"].lower()) == re.sub(r"\W", "", words[i - 1]["w"].lower())
        run_len = run_len + 1 if same else 1
        if run_len <= limit:
            out.append(w)
    return out


def loudness_per_second(wav, work, band=None):
    """RMS level per second. band='yell' keeps only 1.2-4 kHz, where screams and shouting live."""
    name = "rms_yell.txt" if band else "rms.txt"
    step("measuring " + ("yell/scream band" if band else "loudness"))
    f = work / name
    pre = "highpass=f=1200,lowpass=f=4000," if band else ""
    run(["ffmpeg", "-v", "error", "-i", str(wav), "-af",
         f"{pre}asetnsamples=16000,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file={f}",
         "-f", "null", "-"])
    vals = [float(x) if x not in ("-inf", "inf") else -90.0
            for x in re.findall(r"RMS_level=([-\w.]+)", f.read_text())]
    return np.clip(np.array(vals), -90, 0)


def motion_and_frames(src, work, duration):
    """One decode pass: per-frame scene score at 4 fps, plus a thumbnail every 2 s."""
    frames = work / "frames"
    frames.mkdir(exist_ok=True)
    f = work / "scene.txt"
    if not f.exists() or not any(frames.iterdir()):
        step("scanning picture (motion, cuts, thumbnails)")
        run(["ffmpeg", "-v", "error", "-i", str(src), "-an", "-filter_complex",
             "[0:v]fps=4,scale=320:-2,split[a][b];"
             f"[a]select='gte(scene,0)',metadata=print:key=lavfi.scene_score:file={f}[m];"
             "[b]fps=0.5[t]",
             "-map", "[m]", "-f", "null", "-",
             "-map", "[t]", "-q:v", "5", str(frames / "f%05d.jpg")])
    pts = [float(x) for x in re.findall(r"pts_time:([\d.]+)", f.read_text())]
    sc = [float(x) for x in re.findall(r"scene_score=([\d.]+)", f.read_text())]
    n = int(math.ceil(duration))
    motion, cuts = np.zeros(n), np.zeros(n)
    count = np.zeros(n)
    for t, s in zip(pts, sc):
        i = min(int(t), n - 1)
        if s > 0.3:
            cuts[i] += 1
        else:
            motion[i] += s
            count[i] += 1
    motion = np.divide(motion, np.maximum(count, 1))
    return motion, cuts


def rolling_z(x, win):
    """How far each second sits above its local neighbourhood (robust z-score)."""
    out = np.zeros_like(x, dtype=float)
    half = win // 2
    for i in range(len(x)):
        seg = x[max(0, i - half): i + half + 1]
        med = np.median(seg)
        mad = np.median(np.abs(seg - med)) * 1.4826 + 1e-6
        out[i] = (x[i] - med) / mad
    return out


def speech_signals(words, n):
    rate, hype, hot = np.zeros(n), np.zeros(n), np.zeros(n)
    for w in words:
        i = min(int(w["s"]), n - 1)
        if w["nonspeech"]:
            if NONSPEECH_HOT.search(w["w"]):
                hot[i] += 1
            continue
        rate[i] += 1
        token = re.sub(r"[^a-z']", "", w["w"].lower()).replace("'", "")
        if token in HYPE_WORDS:
            hype[i] += 0.5
        if w["w"].endswith(("!", "?")):
            hype[i] += 1
    return rate, hype, hot


def sentence_starts(words):
    """Times where a new sentence/thought begins: after punctuation or a pause > 0.7 s."""
    starts = [0.0]
    for a, b in zip(words, words[1:]):
        if a["w"].endswith((".", "!", "?")) or b["s"] - a["e"] > 0.7:
            starts.append(b["s"])
    return np.array(starts)


def sentence_ends(words):
    ends = []
    for a, b in zip(words, words[1:] + [None]):
        if b is None or a["w"].endswith((".", "!", "?")) or b["s"] - a["e"] > 0.7:
            ends.append(a["e"])
    return np.array(ends)


def rank(signals, words, duration, top, lengths=(15, 25, 35, 45)):
    n = len(signals["loud"])
    score_s = (
        1.0 * np.clip(signals["loud_z"], 0, 6)          # yelling / sudden loud moments
        + 0.6 * np.clip(signals["motion_z"], 0, 6)       # sudden on-screen action
        + 0.8 * signals["cuts"]                          # scene changes in the source
        + 0.7 * signals["hype"]                          # exclamations, "oh my god", "what"
        + 2.0 * signals["hot"]                           # [laughter], (screaming) ...
        + 0.15 * np.clip(signals["rate"], 0, 5)          # someone is talking
    )
    starts, ends = sentence_starts(words), sentence_ends(words)
    cands = []
    for L in lengths:
        if L > duration:
            continue
        csum = np.concatenate([[0], np.cumsum(score_s)])
        for s in range(0, n - L, 2):
            win = score_s[s:s + L]
            # mean intensity + reward a strong peak in the back half (setup -> payoff)
            peak_pos = int(np.argmax(win)) / L
            sc = (csum[s + L] - csum[s]) / L + 0.35 * win.max() * (0.6 + 0.4 * peak_pos)
            speech = signals["rate"][s:s + L].sum() / L
            if speech < 0.3 and signals["hot"][s:s + L].sum() == 0:
                sc *= 0.6  # nothing said and no non-speech event: weaker clip
            cands.append((sc, s, s + L))
    cands.sort(reverse=True)
    picked = []
    for sc, s, e in cands:
        if any(min(e, pe) - max(s, ps) > 0.3 * (e - s) for _, ps, pe in picked):
            continue  # overlaps a better window
        picked.append((sc, s, e))
        if len(picked) >= top:
            break
    out = []
    for rank_i, (sc, s, e) in enumerate(picked, 1):
        # snap: start on a sentence start a little before, end on a sentence end a little after
        ss = starts[(starts <= s + 1) & (starts >= s - 6)]
        es = ends[(ends >= e - 1) & (ends <= e + 6)]
        s2 = float(ss.max()) if len(ss) else float(s)
        e2 = float(es.min()) if len(es) else float(e)
        sl = slice(int(s2), int(math.ceil(e2)))
        reasons = []
        if signals["loud_z"][sl].max() > 3: reasons.append(f"loud spike at {fmt(s2 + int(np.argmax(signals['loud_z'][sl])))}")
        if signals["motion_z"][sl].max() > 3: reasons.append(f"burst of motion at {fmt(s2 + int(np.argmax(signals['motion_z'][sl])))}")
        if signals["hot"][sl].sum(): reasons.append("non-speech event (laugh/scream)")
        if signals["hype"][sl].sum() >= 3: reasons.append("exclamations")
        if signals["cuts"][sl].sum() >= 3: reasons.append(f"{int(signals['cuts'][sl].sum())} scene cuts")
        text = " ".join(w["w"] for w in words if s2 <= w["s"] < e2)
        out.append({"rank": rank_i, "score": round(float(sc), 2), "start": round(s2, 2), "end": round(e2, 2),
                    "length": round(e2 - s2, 1), "start_tc": fmt(s2), "reasons": reasons, "transcript": text})
    return out


def fmt(t):
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--model", default="base.en")
    a = ap.parse_args()
    src = Path(a.video).resolve()
    work = ROOT / "work" / src.stem
    work.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    step(f"{src.name}: {fmt(info['duration'])} long, {info['width']}x{info['height']} @ {info['fps']:.2f} fps")

    wav = extract_audio(src, work)
    motion, cuts = motion_and_frames(src, work, info["duration"])
    loud = loudness_per_second(wav, work)
    yell = loudness_per_second(wav, work, band="yell")
    words = transcribe(wav, work, a.model)
    n = min(len(loud), len(yell), len(motion))
    rate, hype, hot = speech_signals(words, n)
    signals = {
        "loud": loud[:n], "loud_z": np.maximum(rolling_z(loud[:n], 61), rolling_z(yell[:n], 61)),
        "motion": motion[:n], "motion_z": rolling_z(motion[:n], 61),
        "cuts": cuts[:n], "rate": rate, "hype": hype, "hot": hot,
    }
    (work / "signals.json").write_text(json.dumps({k: np.round(v, 3).tolist() for k, v in signals.items()}))
    cands = rank(signals, words, info["duration"], a.top)
    (work / "candidates.json").write_text(json.dumps({"source": str(src), "info": info, "candidates": cands}, indent=1))
    step(f"{len(words)} words transcribed; top {len(cands)} candidates:")
    for c in cands:
        print(f"  #{c['rank']:>2}  {c['start_tc']}  {c['length']:>5}s  score {c['score']:<6} {', '.join(c['reasons'])}")
    print(f"[analyze] done -> {work / 'candidates.json'}")


if __name__ == "__main__":
    main()

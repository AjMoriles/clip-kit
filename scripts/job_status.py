#!/usr/bin/env python3
"""Turn the background job logs into live progress for the home page's pipeline bar.

Usage: python3 scripts/job_status.py home/jobs.json [scratchpad_dir]

home/jobs.json is the job registry Claude keeps: {id: {title, kind: paid|unpaid, account, campaign, step, steps,
detail, clips_total, clips_done, logs: [log file names], paused}}. This script reads each job's logs, works out how far
the current step is (Whisper chunk n/m, fast-scout window n/m, render count, "exit" lines), and writes the rows back out
with pct + detail filled in, ready to save to the artifact store (data/app/jobs/<id>).
"""
import json
import re
import sys
from pathlib import Path


def progress(text):
    """Best guess of (pct, detail) from the tail of a log."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        return None, "starting"
    last = lines[-1]
    for pat, label in ((r"window (\d+)/(\d+)", "transcribing moment {a} of {b}"),
                       (r"chunk (\d+)/(\d+)", "transcribing part {a} of {b}")):
        m = None
        for l in reversed(lines):
            m = re.search(pat, l)
            if m:
                break
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            return round(100 * (a - 1) / b), label.format(a=a, b=b)
    if "scanning picture" in last or "frames + motion" in last:
        return 15, "scanning the video picture"
    if "measuring" in last or "loudness" in last:
        return 8, "measuring loudness"
    if "extracting audio" in last:
        return 4, "extracting audio"
    if last.startswith("exit 0") or "done:" in last:
        return 100, "done"
    if last.startswith("exit"):
        return None, "failed: " + last
    return None, last[:80]


def main():
    reg = Path(sys.argv[1])
    scratch = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("/tmp")
    jobs = json.loads(reg.read_text())
    for jid, j in jobs.items():
        logs = [scratch / l for l in j.get("logs", [])]
        text = "\n".join(p.read_text(errors="replace") for p in logs if p.exists())
        if text and j.get("step") in (0, 1):
            pct, detail = progress(text)
            if pct is not None:
                j["pct"] = pct
            if j.get("paused"):
                detail = "paused while a paid job runs · " + detail
            j["detail"] = detail
    reg.write_text(json.dumps(jobs, indent=1, ensure_ascii=False))
    print(json.dumps({k: (v.get("step"), v.get("pct"), v.get("detail")) for k, v in jobs.items()}, indent=1))


if __name__ == "__main__":
    main()

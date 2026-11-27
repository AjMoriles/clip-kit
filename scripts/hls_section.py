#!/usr/bin/env python3
"""Download one time range of an HLS video (e.g. a Twitch VOD) through the HTTPS proxy, then join it into an mp4.

Usage: python3 scripts/hls_section.py URL START END OUT.mp4 [--format 720p60]
START/END as H:MM:SS or seconds; END may be "end". yt-dlp finds the playlist; segments are fetched with
urllib (which honours HTTPS_PROXY), so it works where ffmpeg's own HTTP client can't resolve hosts.
"""
import argparse
import concurrent.futures as cf
import os
import subprocess
import sys
import tempfile
import urllib.request
from urllib.parse import urljoin


def secs(t):
    if t in ("end", "inf"):
        return float("inf")
    parts = [float(x) for x in str(t).split(":")]
    v = 0.0
    for p in parts:
        v = v * 60 + p
    return v


def fetch(url, path=None, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read()
            if path:
                with open(path, "wb") as f:
                    f.write(data)
            return data
        except Exception as e:  # noqa: BLE001
            if i == tries - 1:
                raise
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url"); ap.add_argument("start"); ap.add_argument("end"); ap.add_argument("out")
    ap.add_argument("--format", default="best[height<=720]")
    a = ap.parse_args()
    m3u8 = subprocess.run(["yt-dlp", "-q", "--no-warnings", "-f", a.format, "-g", a.url],
                          capture_output=True, text=True, check=True).stdout.strip().splitlines()[0]
    pl = fetch(m3u8).decode()
    t0, t1 = secs(a.start), secs(a.end)
    segs, t, dur, init = [], 0.0, None, None
    for line in pl.splitlines():
        if line.startswith("#EXT-X-MAP:"):
            init = urljoin(m3u8, line.split('URI="')[1].split('"')[0])
        elif line.startswith("#EXTINF:"):
            dur = float(line[8:].split(",")[0])
        elif line and not line.startswith("#") and dur is not None:
            if t + dur > t0 and t < t1:
                segs.append((t, urljoin(m3u8, line)))
            t += dur
            dur = None
    if not segs:
        sys.exit("no segments in range")
    first = segs[0][0]
    print(f"{len(segs)} segments, {segs[-1][0] - first:.0f}s", file=sys.stderr)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(os.path.abspath(a.out))) as td:
        paths = [os.path.join(td, f"{i:06d}.ts") for i in range(len(segs))]
        with cf.ThreadPoolExecutor(12) as ex:
            list(ex.map(lambda ip: fetch(ip[1][1], ip[0]), zip(paths, segs)))
        joined = os.path.join(td, "joined.mp4" if init else "joined.ts")
        with open(joined, "wb") as out:
            if init:
                out.write(fetch(init))
            for p in paths:
                with open(p, "rb") as f:
                    out.write(f.read())
                os.remove(p)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{max(0, t0 - first):.2f}", "-i", joined,
                        "-c", "copy", "-movflags", "+faststart", a.out], check=True)
    print(a.out, file=sys.stderr)


if __name__ == "__main__":
    main()

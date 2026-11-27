#!/usr/bin/env python3
"""cam_lag.py SOURCE x,y,w,h  -> how many seconds the webcam (cam crop) runs behind the mic.
Cross-correlates mouth/face motion in the cam box with speech loudness changes. Use a >= 2 min section
with talking. Output: top lags (corr, seconds). |lag| < 0.25 or corr < 0.1 = treat as in sync.
If the lag is clear (corr >= 0.12, lag >= 0.3 s), put "cam_lag": <lag> in the clip spec (render.py shifts only the cam box)."""
import subprocess, sys, numpy as np
def lagof(f, crop):
    x, y, w, h = crop
    v = np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-i', f, '-vf', f'crop={w}:{h}:{x}:{y},scale=64:36,format=gray,fps=30',
                                      '-f', 'rawvideo', '-'], capture_output=True).stdout, np.uint8).reshape(-1, 36, 64).astype(float)
    mot = np.abs(np.diff(v, axis=0)).mean(axis=(1, 2))
    a = np.frombuffer(subprocess.run(['ffmpeg', '-v', 'error', '-i', f, '-ac', '1', '-ar', '16000', '-af', 'highpass=f=200,lowpass=f=3000',
                                      '-f', 's16le', '-'], capture_output=True).stdout, np.int16).astype(float)
    hop = 16000 // 30; n = len(a) // hop
    env = np.abs(np.diff(np.array([np.sqrt((a[i * hop:(i + 1) * hop] ** 2).mean()) for i in range(n)])))
    m = min(len(env), len(mot)); z = lambda x: (x - x.mean()) / (x.std() + 1e-9); env = z(env[:m]); mot = z(mot[:m])
    res = []
    for lag in range(-15, 61):
        c = np.mean(env[:m - lag] * mot[lag:]) if lag >= 0 else np.mean(env[-lag:] * mot[:m + lag])
        res.append((round(float(c), 3), round(lag / 30, 2)))
    return sorted(res, reverse=True)[:3]
if __name__ == '__main__':
    print(lagof(sys.argv[1], [int(v) for v in sys.argv[2].split(',')]))

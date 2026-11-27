"""Auto-framing: per shot, find faces and place the crop on them.

Framing only changes at the source's own cuts (detected frame-accurately), so the
result has no camera moves, matching the brand sheet.
"""
import re
import subprocess
from pathlib import Path

import cv2
import numpy as np

MODEL = Path.home() / "tools/models/yunet.onnx"


def shot_cuts(src, t_in, t_out, threshold=0.3):
    """Frame-accurate cut times (source seconds) between t_in and t_out."""
    p = subprocess.run(["ffmpeg", "-v", "info", "-ss", f"{t_in:.3f}", "-i", str(src), "-t", f"{t_out - t_in:.3f}",
                        "-an", "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"],
                       text=True, capture_output=True)
    return [t_in + float(x) for x in re.findall(r"pts_time:([\d.]+)", p.stderr)]


def _faces(det, frame):
    h, w = frame.shape[:2]
    det.setInputSize((w, h))
    _, faces = det.detect(frame)
    if faces is None:
        return []
    return [(f[0], f[1], f[2], f[3], f[-1]) for f in faces]  # x, y, w, h, score


def _frame_at(cap, t):
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, frame = cap.read()
    return frame if ok else None


def auto_reframes(src, t_in, t_out, aspect, sw, sh, role="main", fill=None):
    """Return reframe entries [{"from","to",role:[x,y,w,h]}] for each shot in [t_in, t_out].

    aspect: target crop aspect (w/h). fill: if set (0-1), zoom so the face is about this
    fraction of the crop width (talking heads); None keeps the widest crop.
    """
    if not MODEL.exists():
        return []
    det = cv2.FaceDetectorYN.create(str(MODEL), "", (320, 320), score_threshold=0.55)
    cap = cv2.VideoCapture(str(src))
    bounds = [t_in] + shot_cuts(src, t_in, t_out) + [t_out]
    # widest crop of the target aspect
    if sw / sh > aspect:
        cw, ch = sh * aspect, sh
    else:
        cw, ch = sw, sw / aspect
    out = []
    for a, b in zip(bounds, bounds[1:]):
        if b - a < 0.2:
            continue
        centres, sizes = [], []
        for frac in (0.2, 0.4, 0.6, 0.8):
            frame = _frame_at(cap, a + (b - a) * frac)
            if frame is None:
                continue
            faces = _faces(det, frame)
            if faces:
                x, y, w, h, s = max(faces, key=lambda f: f[2] * f[3] * f[4])
                centres.append((x + w / 2, y + h / 2))
                sizes.append(w)
        if not centres:
            continue  # no face: keep the default crop for this shot
        cx, cy = np.median(np.array(centres), axis=0)
        w, h = cw, ch
        if fill and sizes:
            w = min(cw, max(np.median(sizes) / fill, cw * 0.55))
            h = w / aspect
        x = min(max(0, cx - w / 2), sw - w)
        y = min(max(0, cy - 0.40 * h), sh - h)  # eyes in the upper-middle of the frame
        out.append({"from": round(a, 3), "to": round(b, 3), role: [int(x), int(y), int(w), int(h)]})
    cap.release()
    return out

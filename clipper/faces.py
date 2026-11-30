"""Decode a clip once at low resolution and measure faces and mouth movement.

FFmpeg pipes 640-px-wide frames at ANALYSIS_FPS (multithreaded decode, no seeking).
YuNet runs on every DETECT_EVERY-th frame; for each face found, the frames up to
the next detection measure how much the mouth area changes compared with the
nose area (head movement), which says who is talking.
"""

import os
import subprocess
from pathlib import Path

from .speakers import FaceObs, FrameSample

YUNET_MODEL = Path(__file__).resolve().parent / "assets" / "face_detection_yunet_2023mar.onnx"
ANALYSIS_FPS = 10
ANALYSIS_WIDTH = 640
DETECT_EVERY = 4          # frames: one detection every 0.4 s
DETECT_SCORE = 0.55


def probe_size(video: Path) -> tuple[int, int] | None:
    """Displayed width and height of the first video stream (rotation applied)."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height:stream_side_data=rotation",
             "-of", "default=nw=1", str(video)],
            capture_output=True, text=True, errors="replace",
        )
        vals = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        w, h = int(vals["width"]), int(vals["height"])
        if abs(int(float(vals.get("rotation", "0") or 0))) % 180 == 90:
            w, h = h, w
        return (w, h) if w > 0 and h > 0 else None
    except (OSError, KeyError, ValueError):
        return None


def create_detector(model_path: Path = YUNET_MODEL):
    if not model_path.is_file():
        return None
    try:
        os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
        import cv2

        if hasattr(cv2, "utils") and hasattr(cv2.utils, "logging"):
            cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
        return cv2.FaceDetectorYN.create(str(model_path), "", (320, 320), DETECT_SCORE, 0.3, 50)
    except Exception:
        return None


def _rois(face_row, w: int, h: int):
    """Mouth and nose rectangles (pixel x0, y0, x1, y1) from a YuNet row."""
    fx, fy, fw, fh = (float(v) for v in face_row[:4])
    nose_x, nose_y = float(face_row[8]), float(face_row[9])
    rcm_x, rcm_y, lcm_x, lcm_y = (float(v) for v in face_row[10:14])
    mw = abs(lcm_x - rcm_x) or 0.4 * fw
    my = (rcm_y + lcm_y) / 2.0
    mouth = (min(rcm_x, lcm_x) - 0.25 * mw, my - 0.12 * fh, max(rcm_x, lcm_x) + 0.25 * mw, my + 0.22 * fh)
    nose = (fx + 0.2 * fw, nose_y - 0.10 * fh, fx + 0.8 * fw, nose_y + 0.04 * fh)

    def clip(r):
        x0, y0, x1, y1 = r
        x0, x1 = max(0, int(x0)), min(w, int(x1))
        y0, y1 = max(0, int(y0)), min(h, int(y1))
        return (x0, y0, x1, y1) if x1 - x0 >= 2 and y1 - y0 >= 2 else None

    return clip(mouth), clip(nose)


def _region_diff(a, b, r) -> float | None:
    if r is None:
        return None
    import numpy as np

    x0, y0, x1, y1 = r
    return float(np.mean(np.abs(a[y0:y1, x0:x1].astype(np.int16) - b[y0:y1, x0:x1].astype(np.int16))))


def _edge_profile(gray):
    """Per-column strength of the vertical edge between column x and x+1.

    Each column's mean horizontal step is divided by the local median around it,
    so a hard join between two side-by-side camera shots stands out (about 7x)
    while ordinary edges in one picture stay near 1-2x.
    """
    import numpy as np

    d = np.abs(np.diff(gray.astype(np.int16), axis=1)).mean(axis=0).astype(np.float32)
    k = 25
    padded = np.pad(d, k // 2, mode="edge")
    local = np.median(np.lib.stride_tricks.sliding_window_view(padded, k), axis=1)
    return d / (local + 0.5)


def sample_faces(
    video: Path,
    start: float,
    end: float,
    rel_cuts: list[float],
    crop_frac: float,
    saliency=None,
) -> tuple[list[FrameSample], tuple[int, int]] | None:
    """Faces with mouth-movement scores every 0.4 s over `[start, end]` of `video`.

    `saliency(frame_bgr, crop_frac) -> float` gives a fallback subject centre for
    frames with no face. Returns None if FFmpeg/OpenCV are unavailable.
    """
    duration = end - start
    size = probe_size(video)
    if duration <= 0 or size is None:
        return None
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None

    src_w, src_h = size
    aw = ANALYSIS_WIDTH if src_w >= ANALYSIS_WIDTH else src_w - src_w % 2
    ah = max(2, int(round(aw * src_h / src_w / 2.0)) * 2)
    frame_bytes = aw * ah * 3
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.3f}", "-i", str(video), "-t", f"{duration:.3f}",
        "-an", "-vf", f"fps={ANALYSIS_FPS},scale={aw}:{ah},setsar=1",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-",
    ]
    detector = create_detector()
    cuts = sorted(rel_cuts)
    samples: list[FrameSample] = []
    # Current detection: faces as (row, mouth_roi, nose_roi, [mouth diffs]).
    current: list[list] = []
    current_t = 0.0
    prev_gray = None
    prev_t = 0.0

    def flush():
        faces = []
        for row, _, _, diffs in current:
            mouth = float(np.mean(diffs)) if diffs else 0.0
            faces.append(FaceObs(
                t=round(current_t, 3),
                x=float(row[0]) / aw, y=float(row[1]) / ah,
                w=float(row[2]) / aw, h=float(row[3]) / ah,
                score=float(row[-1]), mouth=round(mouth, 3),
            ))
        samples[-1].faces = faces

    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return None
    try:
        index = 0
        while True:
            buf = proc.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            frame = np.frombuffer(buf, dtype=np.uint8).reshape((ah, aw, 3))
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            t = index / ANALYSIS_FPS
            crosses_cut = prev_gray is not None and any(prev_t < c <= t for c in cuts)

            if index % DETECT_EVERY == 0:
                if samples:
                    flush()
                current = []
                current_t = t
                rows = []
                if detector is not None:
                    try:
                        detector.setInputSize((aw, ah))
                        _, raw = detector.detect(frame)
                        rows = [] if raw is None else list(raw)
                    except Exception:
                        rows = []
                for row in rows:
                    m, n = _rois(row, aw, ah)
                    current.append([row, m, n, []])
                sal = saliency(frame, crop_frac) if (saliency and not rows) else 0.5
                samples.append(FrameSample(round(t, 3), [], sal, edges=_edge_profile(gray)))
            elif prev_gray is not None and not crosses_cut:
                for item in current:
                    _, m, n, diffs = item
                    dm = _region_diff(gray, prev_gray, m)
                    dn = _region_diff(gray, prev_gray, n)
                    if dm is not None:
                        diffs.append(max(0.0, dm - 0.8 * (dn or 0.0)))
            prev_gray, prev_t = gray, t
            index += 1
        if samples:
            flush()
    finally:
        try:
            proc.stdout.close()
        except Exception:
            pass
        proc.kill() if proc.poll() is None else None
        proc.wait()
    if not samples:
        return None
    return samples, (src_w, src_h)

# liam0gz
script kamera efek iphon. BETA
 """
Reaksi kamera ala FaceTime / iPhone
===================================
Gestur tangan -> efek di layar:
  * Jempol ke bawah (satu/dua tangan)         -> awan + hujan
  * Dua tangan membentuk hati                 -> hati-hati melayang
  * Tangan metal (telunjuk + kelingking naik) -> sinar laser / lampu panggung

Instal:
    pip install opencv-python mediapipe numpy
    (opsional, agar bisa dipakai di Zoom/Meet/Discord: pip install pyvirtualcam)

Jalankan:
    python reaksi_kamera.py
    python reaksi_kamera.py --camera 1          # kalau kamera bawaan bukan index 0
    python reaksi_kamera.py --virtual           # kirim ke virtual camera

Tombol:
    q / ESC : keluar
    1 / 2 / 3 : paksa efek hujan / hati / laser (untuk tes tanpa gestur)
    d : tampilkan/sembunyikan garis tangan (debug)
"""

import argparse
import math
import random
import time
from collections import deque

import cv2
import numpy as np


# ======================================================================
# 1. DETEKSI GESTUR
# ======================================================================
def to_px(hand, w, h):
    return np.array([[p.x * w, p.y * h] for p in hand.landmark], dtype=np.float32)


def dist(a, b):
    return float(np.linalg.norm(a - b))


def hand_size(pts):
    return max(dist(pts[0], pts[9]), 1.0)  # pergelangan -> pangkal jari tengah


def finger_ratio(pts, tip, pip):
    """>1.1 = jari lurus, <1.0 = jari menekuk (tidak bergantung arah tangan)."""
    return dist(pts[tip], pts[0]) / max(dist(pts[pip], pts[0]), 1.0)


def is_extended(pts, tip, pip):
    return finger_ratio(pts, tip, pip) > 1.1


def is_curled(pts, tip, pip):
    return finger_ratio(pts, tip, pip) < 1.0


def is_thumbs_down(pts):
    four_curled = (
        is_curled(pts, 8, 6) and is_curled(pts, 12, 10)
        and is_curled(pts, 16, 14) and is_curled(pts, 20, 18)
    )
    if not four_curled:
        return False
    size = hand_size(pts)
    dy = pts[4][1] - pts[2][1]           # + berarti ujung jempol di bawah pangkalnya
    dx = abs(pts[4][0] - pts[2][0])
    return dy > 0.6 * size and dy > dx


def is_rock(pts):
    return (
        is_extended(pts, 8, 6) and is_extended(pts, 20, 18)
        and is_curled(pts, 12, 10) and is_curled(pts, 16, 14)
    )


def is_heart(pts_a, pts_b):
    size = (hand_size(pts_a) + hand_size(pts_b)) / 2
    thumbs_close = dist(pts_a[4], pts_b[4]) < 0.8 * size
    index_close = dist(pts_a[8], pts_b[8]) < 0.8 * size
    index_above = (pts_a[8][1] + pts_b[8][1]) / 2 < (pts_a[4][1] + pts_b[4][1]) / 2 - 0.2 * size
    return thumbs_close and index_close and index_above


def detect_gesture(result, w, h):
    if not result.multi_hand_landmarks:
        return None
    hands = [to_px(hd, w, h) for hd in result.multi_hand_landmarks]
    if len(hands) == 2 and is_heart(hands[0], hands[1]):
        return "hearts"
    if any(is_rock(p) for p in hands):
        return "lasers"
    if any(is_thumbs_down(p) for p in hands):
        return "rain"
    return None


# ======================================================================
# 2. EFEK VISUAL
# ======================================================================
class Rain:
    def __init__(self, n=260):
        self.n = n
        self.size = None
        self.t = 0.0

    def _init(self, w, h):
        self.size = (w, h)
        self.x = np.random.rand(self.n) * w * 1.3
        self.y = np.random.rand(self.n) * h
        self.v = np.random.uniform(900, 1500, self.n)
        self.l = np.random.uniform(25, 60, self.n)

    def step(self, frame, dt, level, emit):
        h, w = frame.shape[:2]
        if self.size != (w, h):
            self._init(w, h)
        self.t += dt
        self.y += self.v * dt
        self.x -= self.v * dt * 0.15
        gone = (self.y > h + 60) | (self.x < -60)
        k = int(gone.sum())
        if k:
            self.y[gone] = -np.random.rand(k) * 80
            self.x[gone] = np.random.rand(k) * w * 1.3

        # redupkan + warna kebiruan
        f = frame.astype(np.float32)
        f *= 1.0 - 0.38 * level
        f[..., 0] *= 1.0 + 0.10 * level
        f[..., 2] *= 1.0 - 0.12 * level

        # garis hujan
        layer = np.zeros_like(frame)
        for x, y, l in zip(self.x, self.y, self.l):
            cv2.line(layer, (int(x), int(y)), (int(x + 0.15 * l), int(y - l)),
                     (240, 230, 220), 1 if l < 42 else 2, cv2.LINE_AA)
        f += layer.astype(np.float32) * 0.7 * level

        # awan di atas
        mask = np.zeros((h, w), np.float32)
        drift = math.sin(self.t * 0.6) * w * 0.02
        for i in range(8):
            cx = w * (0.22 + 0.56 * i / 7) + drift
            cy = h * (0.05 + 0.04 * math.sin(i * 1.7))
            r = h * (0.10 + 0.04 * math.sin(i * 2.3 + 1))
            cv2.circle(mask, (int(cx), int(cy)), int(r), 1.0, -1, cv2.LINE_AA)
        mask = cv2.GaussianBlur(mask, (0, 0), h * 0.025)[..., None] * min(1.0, level * 1.2)
        cloud = np.array([238, 236, 232], np.float32)
        f = f * (1 - mask) + cloud * mask
        return np.clip(f, 0, 255).astype(np.uint8)


def _heart_points():
    t = np.linspace(0, 2 * math.pi, 48)
    x = 16 * np.sin(t) ** 3
    y = -(13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t))
    return np.stack([x, y], 1).astype(np.float32) / 17.0


HEART = _heart_points()


class Hearts:
    def __init__(self):
        self.parts = []
        self.acc = 0.0

    def step(self, frame, dt, level, emit):
        h, w = frame.shape[:2]
        if emit:
            self.acc += dt * 9
            while self.acc >= 1:
                self.acc -= 1
                self.parts.append(dict(
                    x=random.uniform(0.05, 0.95) * w,
                    y=random.uniform(0.05, 0.95) * h,
                    vy=-random.uniform(30, 110), sway=random.uniform(10, 40),
                    ph=random.uniform(0, 6.28), size=random.uniform(0.02, 0.05) * h,
                    age=0.0, life=random.uniform(2.2, 3.8)))

        core = np.zeros_like(frame, dtype=np.float32)
        alpha = np.zeros((h, w), np.float32)
        color = np.array([105, 70, 255], np.float32)  # BGR merah-pink
        alive = []
        for p in self.parts:
            p["age"] += dt
            if p["age"] >= p["life"]:
                continue
            alive.append(p)
            p["y"] += p["vy"] * dt
            u = p["age"] / p["life"]
            a = math.sin(math.pi * u) ** 0.6
            grow = min(1.0, p["age"] / 0.35)
            s = p["size"] * grow
            ang = 0.25 * math.sin(p["age"] * 2 + p["ph"])
            R = np.array([[math.cos(ang), -math.sin(ang)], [math.sin(ang), math.cos(ang)]], np.float32)
            cx = p["x"] + p["sway"] * math.sin(p["age"] * 1.5 + p["ph"])
            poly = (HEART * s) @ R.T + np.array([cx, p["y"]], np.float32)
            poly = poly.astype(np.int32)
            cv2.fillPoly(core, [poly], (color * a).tolist(), cv2.LINE_AA)
            cv2.fillPoly(alpha, [poly], float(a), cv2.LINE_AA)
        self.parts = alive

        if not alive:
            return frame
        al = cv2.GaussianBlur(alpha, (0, 0), 1.2)[..., None] * level
        f = frame.astype(np.float32)
        f = f * (1 - al) + core * level
        f += cv2.GaussianBlur(core, (0, 0), 14) * 0.9 * level   # glow
        return np.clip(f, 0, 255).astype(np.uint8)


class Lasers:
    def __init__(self):
        self.t = 0.0

    @staticmethod
    def _bgr(hue, sat=210, val=255):
        return cv2.cvtColor(np.uint8([[[hue % 180, sat, val]]]), cv2.COLOR_HSV2BGR)[0, 0].astype(np.float32)

    def step(self, frame, dt, level, emit):
        self.t += dt
        t = self.t
        h, w = frame.shape[:2]
        base = frame.astype(np.float32) * (1.0 - 0.62 * level)

        layer = np.zeros_like(frame)
        n = 7
        for i in range(n):
            ox = w * (i + 0.5) / n
            oy = -0.05 * h
            ang = math.pi / 2 + 0.75 * math.sin(t * 1.2 + i * 1.7)
            length = h * 1.8
            end = (int(ox + math.cos(ang) * length), int(oy + math.sin(ang) * length))
            col = self._bgr(150 + (t * 12 + i * 8) % 60)    # ungu -> pink -> oranye -> kuning
            cv2.line(layer, (int(ox), int(oy)), end, col.tolist(), 4, cv2.LINE_AA)
        lf = layer.astype(np.float32)
        beams = lf + cv2.GaussianBlur(lf, (0, 0), 6) * 1.3 + cv2.GaussianBlur(lf, (0, 0), 24) * 2.0

        pulse = 0.75 + 0.25 * math.sin(t * 7)
        wash = self._bgr(150 + (t * 12) % 60) * 0.28 * pulse
        out = base + (beams * pulse + wash) * level
        return np.clip(out, 0, 255).astype(np.uint8)


# ======================================================================
# 3. PENGATUR EFEK (fade in / fade out)
# ======================================================================
class Reactions:
    def __init__(self, hold=2.5):
        self.fx = {"rain": Rain(), "hearts": Hearts(), "lasers": Lasers()}
        self.level = {k: 0.0 for k in self.fx}
        self.active = None
        self.until = 0.0
        self.hold = hold

    def trigger(self, name, now):
        self.active = name
        self.until = now + self.hold

    def render(self, frame, dt, now):
        for name, fx in self.fx.items():
            on = (name == self.active and now < self.until)
            target = 1.0 if on else 0.0
            lv = self.level[name]
            lv += max(-dt * 2.5, min(dt * 4.0, target - lv))
            self.level[name] = lv
            if lv > 0.01 or (name == "hearts" and fx.parts):
                frame = fx.step(frame, dt, max(lv, 0.0), on and lv > 0.2)
        return frame


# ======================================================================
# 4. PROGRAM UTAMA
# ======================================================================
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--virtual", action="store_true", help="kirim ke virtual camera (pyvirtualcam)")
    args = ap.parse_args()

    import mediapipe as mp
    mp_hands = mp.solutions.hands
    mp_draw = mp.solutions.drawing_utils
    hands = mp_hands.Hands(max_num_hands=2, model_complexity=0,
                           min_detection_confidence=0.6, min_tracking_confidence=0.5)

    cap = cv2.VideoCapture(args.camera)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    if not cap.isOpened():
        raise SystemExit("Kamera tidak bisa dibuka. Coba --camera 1")

    vcam = None
    if args.virtual:
        import pyvirtualcam
        ok, first = cap.read()
        hh, ww = first.shape[:2]
        vcam = pyvirtualcam.Camera(width=ww, height=hh, fps=30, fmt=pyvirtualcam.PixelFormat.BGR)
        print("Virtual camera aktif:", vcam.device)

    reactions = Reactions()
    history = deque(maxlen=6)
    debug = False
    last = time.perf_counter()

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        h, w = frame.shape[:2]
        now = time.perf_counter()
        dt = min(now - last, 0.1)
        last = now

        result = hands.process(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        history.append(detect_gesture(result, w, h))
        for g in ("hearts", "lasers", "rain"):
            if history.count(g) >= 3:        # harus stabil beberapa frame
                reactions.trigger(g, now)
                break

        out = reactions.render(frame, dt, now)

        if vcam is not None:
            vcam.send(out)

        preview = cv2.flip(out, 1)           # tampilan cermin di jendela
        if debug and result.multi_hand_landmarks:
            dbg = cv2.flip(frame, 1)
            for hd in result.multi_hand_landmarks:
                mp_draw.draw_landmarks(preview, hd, mp_hands.HAND_CONNECTIONS)
            cv2.putText(preview, f"gestur: {history[-1]}", (20, 40),
                        cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
        cv2.imshow("Reaksi Kamera  (q = keluar)", preview)

        key = cv2.waitKey(1) & 0xFF
        if key in (ord("q"), 27):
            break
        elif key == ord("d"):
            debug = not debug
        elif key in (ord("1"), ord("2"), ord("3")):
            reactions.trigger({ord("1"): "rain", ord("2"): "hearts", ord("3"): "lasers"}[key], now)

    cap.release()
    if vcam:
        vcam.close()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()

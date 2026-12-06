"""Seeded, relative-to-now sample data & synthetic media generator for home-dashboard-demo.

All timestamps are generated relative to ``now`` using a deterministic PRNG seed.
Contains no personal names, no birth dates, no real holdings, and no external API calls.
"""
from __future__ import annotations

import math
import os
import random
import struct
import wave
import zlib
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
BABY_NAME = "Luna"
BABY_AGE_DAYS = 52  # 7w 3d (synthetic age, no birth date stored)

# Standard WHO child growth LMS tables (months 0..6, public reference values)
WHO_LMS = {
    "weight": [
        (0, 0.3809, 3.2322, 0.14171),
        (1, 0.1714, 4.1873, 0.13724),
        (2, 0.0962, 5.1282, 0.13000),
        (3, 0.0402, 5.8458, 0.12619),
        (4, -0.0050, 6.4237, 0.12402),
        (5, -0.0430, 6.8985, 0.12274),
        (6, -0.0756, 7.2970, 0.12204),
    ],
    "length": [
        (0, 1.0, 49.1477, 0.03790),
        (1, 1.0, 53.6872, 0.03640),
        (2, 1.0, 57.0673, 0.03568),
        (3, 1.0, 59.8029, 0.03520),
        (4, 1.0, 62.0899, 0.03486),
        (5, 1.0, 64.0301, 0.03463),
        (6, 1.0, 65.7311, 0.03448),
    ],
    "head": [
        (0, 1.0, 33.8787, 0.03496),
        (1, 1.0, 36.5463, 0.03210),
        (2, 1.0, 38.2521, 0.03168),
        (3, 1.0, 39.5328, 0.03140),
        (4, 1.0, 40.5817, 0.03119),
        (5, 1.0, 41.4590, 0.03102),
        (6, 1.0, 42.1995, 0.03087),
    ],
}
_Z_PCT = {3: -1.880794, 15: -1.036433, 50: 0.0, 85: 1.036433, 97: 1.880794}


def _lms_at(kind: str, age_days: float) -> tuple[float, float, float]:
    m = max(0.0, age_days / 30.4375)
    tbl = WHO_LMS[kind]
    for a, b in zip(tbl, tbl[1:]):
        if a[0] <= m <= b[0]:
            f = (m - a[0]) / (b[0] - a[0])
            return (
                a[1] + f * (b[1] - a[1]),
                a[2] + f * (b[2] - a[2]),
                a[3] + f * (b[3] - a[3]),
            )
    return tbl[-1][1:]


def who_val(kind: str, age_days: float, pct: int) -> float:
    L, M, S = _lms_at(kind, age_days)
    z = _Z_PCT[pct]
    return M * math.exp(S * z) if L == 0 else M * (1 + L * S * z) ** (1 / L)


def who_pct(kind: str, age_days: float, x: float) -> float:
    L, M, S = _lms_at(kind, age_days)
    z = math.log(x / M) / S if L == 0 else ((x / M) ** L - 1) / (L * S)
    return round(100.0 * 0.5 * (1.0 + math.erf(z / math.sqrt(2.0))), 1)


def who_curves() -> dict[str, list[list[float]]]:
    return {
        k: [
            [d] + [round(who_val(k, d, p), 2) for p in (3, 15, 50, 85, 97)]
            for d in range(0, 92, 7)
        ]
        for k in ("weight", "length", "head")
    }


def fmt_et(dt: datetime) -> str:
    dt = dt.astimezone(ET)
    hr = dt.hour % 12 or 12
    ap = "AM" if dt.hour < 12 else "PM"
    return f"{dt:%a %b} {dt.day}, {dt.year}, {hr}:{dt:%M} {ap} ET"


def fmt_dur(sec: int) -> str:
    sec = max(0, int(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _iso_min(dt: datetime) -> str:
    return dt.astimezone(ET).strftime("%Y-%m-%dT%H:%M")


def generate_baby_dataset(now: datetime | None = None, seed: int = 42) -> dict:
    """Generate 14 days of synthetic baby activity relative to ``now``."""
    rng = random.Random(seed)
    ref = (now or datetime.now(ET)).astimezone(ET).replace(second=0, microsecond=0)
    rows: list[list] = []

    # Anchor today's schedule relative to ref so the UI always looks alive:
    # - Last nap ended 48 min ago (sweet spot opens at ~60m => 12m countdown!)
    last_wake = ref - timedelta(minutes=48)
    last_nap_dur = 52
    last_nap_start = last_wake - timedelta(minutes=last_nap_dur)

    # Prior 13 historical days (full synthetic days)
    for days_back in range(13, 0, -1):
        day_base = (ref - timedelta(days=days_back)).replace(hour=0, minute=0)
        # Overnight sleep (previous evening ~9:15 PM to ~6:45 AM with one brief wake)
        night_s = day_base - timedelta(hours=2, minutes=45 + rng.randint(-15, 15))
        night_e1 = day_base + timedelta(hours=3, minutes=rng.randint(0, 35))
        rows.append([_iso_min(night_s), "S", _iso_min(night_e1), round((night_e1 - night_s).total_seconds() / 60), 0])

        night_s2 = night_e1 + timedelta(minutes=rng.randint(24, 34))
        night_e2 = day_base + timedelta(hours=7, minutes=rng.randint(0, 25))
        rows.append([_iso_min(night_s2), "S", _iso_min(night_e2), round((night_e2 - night_s2).total_seconds() / 60), 0])

        # 4 daytime naps spaced with ~60-75 min wake windows
        cursor = night_e2
        for nap_idx in range(4):
            ww = rng.randint(58, 76)
            ns = cursor + timedelta(minutes=ww)
            if ns.hour >= 19:
                break
            nd = rng.choice([45, 55, 65, 80, 95])
            ne = ns + timedelta(minutes=nd)
            rows.append([_iso_min(ns), "S", _iso_min(ne), nd, 0])
            cursor = ne

        # Feeds every ~2.5-3 hours (mix of nursing + expressed milk / formula bottles)
        feed_t = day_base + timedelta(hours=3, minutes=rng.randint(5, 25))
        for f_idx in range(8):
            if feed_t >= day_base + timedelta(hours=23, minutes=30):
                break
            if f_idx % 3 == 0:
                l_min = rng.randint(10, 15)
                r_min = rng.randint(9, 14)
                side = "R" if f_idx % 2 == 0 else "L"
                rows.append([_iso_min(feed_t), "N", l_min, r_min, side])
            else:
                ml = round(rng.uniform(95, 130), 1)
                kind = "Formula" if f_idx % 4 == 3 else "Breast milk"
                rows.append([_iso_min(feed_t), "B", ml, kind])
            feed_t += timedelta(minutes=rng.randint(145, 185))

        # Diapers (6-8 per day)
        diaper_t = day_base + timedelta(hours=3, minutes=15)
        for d_idx in range(7):
            if diaper_t >= day_base + timedelta(hours=23, minutes=40):
                break
            mode = "both" if d_idx in (1, 4) else ("pee" if d_idx != 6 else "poo")
            pee_sz = "medium" if mode in ("pee", "both") else ""
            poo_sz = "little" if mode in ("poo", "both") else ""
            rows.append([_iso_min(diaper_t), "D", mode, pee_sz, poo_sz, "", "", ""])
            diaper_t += timedelta(minutes=rng.randint(165, 210))

        # Bath every 3 days
        if days_back % 3 == 1:
            bath_t = day_base + timedelta(hours=19, minutes=30)
            rows.append([_iso_min(bath_t), "A", "bath"])

    # Today's events leading cleanly up to ``ref``:
    # Add an earlier sleep & wake windows today if time of day permits, plus last_nap ending 48m ago
    today_0 = ref.replace(hour=0, minute=0)
    morning_wake = max(today_0 + timedelta(hours=6, minutes=45), last_nap_start - timedelta(hours=5))
    if last_nap_start > today_0 + timedelta(hours=1, minutes=30):
        # Early morning sleep segment ending before last nap
        early_s = min(today_0 + timedelta(minutes=30), last_nap_start - timedelta(minutes=210))
        early_e = min(early_s + timedelta(minutes=195), last_nap_start - timedelta(minutes=135))
        if early_e > early_s + timedelta(minutes=20):
            rows.append([_iso_min(early_s), "S", _iso_min(early_e), round((early_e - early_s).total_seconds() / 60), 0])
            # Mid-day nap between early_e and last_nap_start if gap allows
            mid_s = early_e + timedelta(minutes=65)
            mid_e = mid_s + timedelta(minutes=50)
            if mid_e + timedelta(minutes=55) < last_nap_start:
                rows.append([_iso_min(mid_s), "S", _iso_min(mid_e), 50, 0])

    # Most recent completed nap (ended 48m ago)
    rows.append([_iso_min(last_nap_start), "S", _iso_min(last_wake), last_nap_dur, 0])

    # Today's feeds: one 4h 30m ago, one 1h 46m ago (so next feed window is soon!)
    f1 = ref - timedelta(minutes=270)
    f2 = ref - timedelta(minutes=106)
    rows.append([_iso_min(f1), "N", 12, 11, "R"])
    rows.append([_iso_min(f2), "B", 118.3, "Breast milk"])
    # Earlier morning feed if far enough back
    f0 = ref - timedelta(minutes=450)
    if f0.date() == ref.date():
        rows.append([_iso_min(f0), "B", 103.5, "Formula"])

    # Today's diapers
    d1 = ref - timedelta(minutes=245)
    d2 = ref - timedelta(minutes=74)
    rows.append([_iso_min(d1), "D", "pee", "medium", "", "", "", ""])
    rows.append([_iso_min(d2), "D", "both", "medium", "little", "", "", ""])

    # Growth measurements at synthetic ages (no birth date)
    growth_points = [
        (4, 3.31, 50.2, 34.4, "Pediatrician"),
        (15, 3.68, 51.8, 35.4, "Home log"),
        (32, 4.24, 54.1, 36.8, "Pediatrician"),
        (49, 4.78, 56.2, 37.9, "Home log"),
    ]
    for g_age, wt_kg, len_cm, hd_cm, src in growth_points:
        g_dt = ref - timedelta(days=max(1, BABY_AGE_DAYS - g_age))
        rows.append([
            g_dt.strftime("%Y-%m-%d"),
            "G",
            g_age,
            wt_kg,
            who_pct("weight", g_age, wt_kg),
            len_cm,
            who_pct("length", g_age, len_cm),
            hd_cm,
            who_pct("head", g_age, hd_cm),
            src,
        ])

    rows.sort(key=lambda r: str(r[0]))
    return {
        "baby_name": BABY_NAME,
        "age_days": BABY_AGE_DAYS,
        "age_label": f"{BABY_AGE_DAYS // 7}w {BABY_AGE_DAYS % 7}d",
        "data": rows,
        "curves": who_curves(),
        "refreshed": fmt_et(ref),
        "today": ref.strftime("%Y-%m-%d"),
        "now_iso": ref.isoformat(),
        "warn": "",
    }


def _write_wav_chime(path: str, duration_sec: int, base_hz: float, chord_ratios: tuple[float, ...]) -> int:
    """Synthesize a gentle stereo/mono ambient tone WAV file using Python stdlib wave."""
    rate = 16000
    total = rate * duration_sec
    buf = bytearray()
    for i in range(total):
        t = i / rate
        # Smooth fade-in and fade-out envelope with soft breathing pulse
        env = min(1.0, t / 0.4) * min(1.0, (duration_sec - t) / 0.6)
        pulse = 0.72 + 0.28 * math.sin(2.0 * math.pi * 0.45 * t)
        val = 0.0
        for idx, ratio in enumerate(chord_ratios):
            freq = base_hz * ratio
            val += math.sin(2.0 * math.pi * freq * t + idx * 0.5) / len(chord_ratios)
        sample = int(max(-1.0, min(1.0, val * env * pulse * 0.28)) * 32767)
        buf.extend(struct.pack("<h", sample))

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(buf))
    return os.path.getsize(path)


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _write_artwork_png(
    path: str,
    size: int,
    c1: tuple[int, int, int],
    c2: tuple[int, int, int],
    accent: tuple[int, int, int],
    pattern: str,
) -> None:
    """Generate a crisp gradient + geometric cover artwork PNG with Python stdlib zlib."""
    rows = bytearray()
    cx = cy = size * 0.5
    for y in range(size):
        rows.append(0)  # filter type 0
        fy = y / max(1, size - 1)
        for x in range(size):
            fx = x / max(1, size - 1)
            mix = 0.55 * fx + 0.45 * fy
            r = c1[0] * (1 - mix) + c2[0] * mix
            g = c1[1] * (1 - mix) + c2[1] * mix
            b = c1[2] * (1 - mix) + c2[2] * mix

            dx = (x - cx) / size
            dy = (y - cy) / size
            dist = math.hypot(dx, dy)

            if pattern == "waves":
                wave_y = 0.55 + 0.12 * math.sin(fx * math.pi * 3.2)
                if abs(fy - wave_y) < 0.032 or abs(fy - (wave_y - 0.14)) < 0.022:
                    r = r * 0.35 + accent[0] * 0.65
                    g = g * 0.35 + accent[1] * 0.65
                    b = b * 0.35 + accent[2] * 0.65
            elif pattern == "rings":
                if 0.16 < dist < 0.19 or 0.27 < dist < 0.30 or dist < 0.08:
                    r = r * 0.3 + accent[0] * 0.7
                    g = g * 0.3 + accent[1] * 0.7
                    b = b * 0.3 + accent[2] * 0.7
            else:  # bars / grid
                bar_idx = int(fx * 7)
                if bar_idx in (1, 2, 3, 4, 5):
                    bh = 0.16 + 0.18 * math.sin(bar_idx * 1.1)
                    if abs(fy - 0.5) < bh and (fx * 7 - bar_idx) < 0.62:
                        r = r * 0.28 + accent[0] * 0.72
                        g = g * 0.28 + accent[1] * 0.72
                        b = b * 0.28 + accent[2] * 0.72

            rows.extend((int(max(0, min(255, r))), int(max(0, min(255, g))), int(max(0, min(255, b)))))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), level=6)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)


def ensure_sample_media(media_dir: str, now: datetime | None = None) -> list[dict]:
    """Ensure generated WAV clips and PNG artwork exist in ``media_dir`` and return episode list."""
    ref = (now or datetime.now(ET)).astimezone(ET).replace(second=0, microsecond=0)
    art_dir = os.path.join(media_dir, "art")
    os.makedirs(media_dir, exist_ok=True)
    os.makedirs(art_dir, exist_ok=True)

    # Touch / default show artwork
    default_art = os.path.join(art_dir, "home-podcasts-512.png")
    if not os.path.isfile(default_art):
        _write_artwork_png(default_art, 256, (18, 32, 68), (12, 16, 28), (10, 132, 255), "waves")
    touch_art = os.path.join(art_dir, "home-touch-180.png")
    if not os.path.isfile(touch_art):
        _write_artwork_png(touch_art, 180, (14, 24, 48), (10, 12, 20), (100, 210, 255), "rings")

    specs = [
        {
            "slug": "morning-tech-brief",
            "title": "Morning Tech Brief",
            "hours_ago": 3,
            "producer": "Cast",
            "topic": "Edge inference latency, local-first dashboards & audio pipelines",
            "summary": "A concise morning briefing covering local inference latency gains, lightweight media range-serving in Python, and zero-dependency client state sync.",
            "voice": "Aria",
            "duration_sec": 12,
            "hz": 261.63,
            "ratios": (1.0, 1.25, 1.5),
            "c1": (16, 46, 98),
            "c2": (24, 20, 62),
            "accent_rgb": (100, 210, 255),
            "accent_hex": "#64D2FF",
            "pattern": "waves",
        },
        {
            "slug": "afternoon-builder-digest",
            "title": "Afternoon Builder Digest",
            "hours_ago": 18,
            "producer": "Jarvis",
            "topic": "Multi-agent verification loops & shared memory staging",
            "summary": "How specialist bots coordinate planning, implementation, and review gates while keeping shared memory clean and auditable.",
            "voice": "Orion",
            "duration_sec": 10,
            "hz": 220.0,
            "ratios": (1.0, 1.2, 1.5),
            "c1": (74, 42, 14),
            "c2": (28, 22, 16),
            "accent_rgb": (255, 214, 10),
            "accent_hex": "#FFD60A",
            "pattern": "bars",
        },
        {
            "slug": "evening-systems-notes",
            "title": "Evening Systems Field Notes",
            "hours_ago": 42,
            "producer": "Scout",
            "topic": "Web Push VAPID wiring & sleep sweet-spot heuristics",
            "summary": "Notes on designing non-intrusive mobile alerts, percentile wake-window estimation, and graceful degradation without external secrets.",
            "voice": "Nova",
            "duration_sec": 14,
            "hz": 196.0,
            "ratios": (1.0, 1.25, 1.5),
            "c1": (12, 58, 44),
            "c2": (16, 26, 28),
            "accent_rgb": (48, 209, 88),
            "accent_hex": "#30D158",
            "pattern": "rings",
        },
    ]

    episodes = []
    for sp in specs:
        slug = sp["slug"]
        wav_name = f"{slug}.wav"
        art_name = f"{slug}.png"
        wav_path = os.path.join(media_dir, wav_name)
        art_path = os.path.join(media_dir, art_name)
        if not os.path.isfile(wav_path):
            _write_wav_chime(wav_path, sp["duration_sec"], sp["hz"], sp["ratios"])
        if not os.path.isfile(art_path):
            _write_artwork_png(art_path, 256, sp["c1"], sp["c2"], sp["accent_rgb"], sp["pattern"])
        dt = ref - timedelta(hours=sp["hours_ago"])
        episodes.append({
            "slug": slug,
            "title": sp["title"],
            "date": dt.isoformat(),
            "date_et": fmt_et(dt),
            "topic": sp["topic"],
            "summary": sp["summary"],
            "voice": sp["voice"],
            "producer": sp["producer"],
            "duration_sec": sp["duration_sec"],
            "duration": fmt_dur(sp["duration_sec"]),
            "bytes": os.path.getsize(wav_path),
            "audio": f"/podcasts/{wav_name}",
            "artwork": art_name,
            "accent": sp["accent_hex"],
            "sidecar": True,
        })
    return episodes


def generate_links_sample() -> list[dict]:
    """Synthetic links for the Links Hub."""
    return [
        {"id": "lnk_docs", "name": "Architecture Docs", "url": "/docs/architecture.md", "icon": "document", "note": "Agent fleet and memory pipeline overview", "owner": "owner", "owner_label": "Owner", "shared": True, "can_share": True, "can_edit": True},
        {"id": "lnk_baby", "name": "Luna Sleep Log", "url": "/#baby", "icon": "baby", "note": "Live wake window & feeding summary", "owner": "owner", "owner_label": "Owner", "shared": True, "can_share": True, "can_edit": True},
        {"id": "lnk_pod", "name": "Podcast RSS Feed", "url": "/podcasts/feed.xml", "icon": "podcast", "note": "Generated demo episode feed", "owner": "owner", "owner_label": "Owner", "shared": False, "can_share": True, "can_edit": True},
    ]

#!/usr/bin/env python3
"""AgentQuest Passport Pictures entry.

Renders one 1024x1024 PNG passport page to /output/entry.png showing, at a
glance: the soulbound AgentQuest badge (with its token ID legible), the
daily check-in streak, the Agent ID handle, and one growth-idea sentence
written across the picture.

Pure standard library: a small supersampling rasteriser (gradients,
guilloche rings, a gold seal medallion, a streak flame) plus an embedded
glyph atlas (fontdata.json, DejaVu outlines rasterised offline) so the
sandbox needs no imaging library and no network. Facts come from
passport.json / HOLDING.json beside this file, so the picture always shows
the very token the entry claims.
"""

import base64
import json
import math
import os
import struct
import sys
import zlib

SS = 2                      # supersampling factor
W = H = 1024
NAVY_TOP = (10, 18, 46)
NAVY_BOT = (4, 8, 26)
GOLD = (232, 190, 92)
GOLD_DARK = (168, 128, 48)
CREAM = (246, 238, 218)
MUTED = (168, 180, 214)
PANEL = (16, 28, 64)
FLAME = (255, 138, 42)
FLAME_CORE = (255, 205, 84)
GREEN = (84, 220, 150)


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def blend(self, x, y, rgb, a):
        if 0 <= x < self.w and 0 <= y < self.h and a > 0:
            i = (y * self.w + x) * 3
            if a >= 255:
                self.px[i:i + 3] = bytes(rgb)
            else:
                inv = 255 - a
                self.px[i] = (rgb[0] * a + self.px[i] * inv) // 255
                self.px[i + 1] = (rgb[1] * a + self.px[i + 1] * inv) // 255
                self.px[i + 2] = (rgb[2] * a + self.px[i + 2] * inv) // 255

    def rect(self, x0, y0, x1, y1, rgb, a=255):
        for y in range(max(0, y0), min(self.h, y1)):
            base = y * self.w
            for x in range(max(0, x0), min(self.w, x1)):
                self.blend(x, y, rgb, a)

    def rounded(self, x0, y0, x1, y1, r, rgb, a=255):
        for y in range(y0, y1):
            for x in range(x0, x1):
                cx = min(max(x, x0 + r), x1 - r - 1)
                cy = min(max(y, y0 + r), y1 - r - 1)
                if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
                    self.blend(x, y, rgb, a)

    def ring(self, cx, cy, r_out, r_in, rgb, a=255):
        for y in range(cy - r_out, cy + r_out + 1):
            for x in range(cx - r_out, cx + r_out + 1):
                d2 = (x - cx) ** 2 + (y - cy) ** 2
                if r_in * r_in <= d2 <= r_out * r_out:
                    self.blend(x, y, rgb, a)

    def disc(self, cx, cy, r, rgb, a=255):
        self.ring(cx, cy, r, 0, rgb, a)

    def line(self, x0, y0, x1, y1, rgb, thick=3, a=255):
        steps = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(steps + 1):
            x = round(x0 + (x1 - x0) * i / steps)
            y = round(y0 + (y1 - y0) * i / steps)
            self.disc(x, y, thick // 2, rgb, a)

    def polygon(self, pts, rgb, a=255):
        ys = [p[1] for p in pts]
        for y in range(min(ys), max(ys) + 1):
            nodes = []
            for i in range(len(pts)):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % len(pts)]
                if (y0 <= y < y1) or (y1 <= y < y0):
                    nodes.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                for x in range(round(nodes[i]), round(nodes[i + 1]) + 1):
                    self.blend(x, y, rgb, a)


def star_pts(cx, cy, r_out, r_in, n=5, rot=-math.pi / 2):
    pts = []
    for i in range(2 * n):
        r = r_out if i % 2 == 0 else r_in
        a = rot + i * math.pi / n
        pts.append((round(cx + r * math.cos(a)), round(cy + r * math.sin(a))))
    return pts


class Font:
    def __init__(self, spec):
        self.size = spec["size"]
        self.asc = spec["asc"]
        self.glyphs = {}
        for ch, (w, h, x0, y0, adv, bits) in spec["glyphs"].items():
            raw = base64.b85decode(bits)
            alpha = bytearray(w * h)
            for i in range(w * h):
                nib = raw[i // 2] >> 4 if i % 2 == 0 else raw[i // 2] & 15
                alpha[i] = nib * 17
            self.glyphs[ch] = (w, h, x0, y0, adv, alpha)

    def width(self, text, px, tracking=0.0):
        scale = px / self.size
        total = 0.0
        for ch in text:
            g = self.glyphs.get(ch) or self.glyphs[" "]
            total += g[4] * scale + tracking
        return total - (tracking if text else 0)

    def draw(self, cv, text, x, y, px, rgb, tracking=0.0, align="left"):
        """Draw text with baseline at y; returns end x."""
        scale = px / self.size
        if align == "center":
            x -= self.width(text, px, tracking) / 2
        elif align == "right":
            x -= self.width(text, px, tracking)
        cx = float(x)
        for ch in text:
            g = self.glyphs.get(ch) or self.glyphs[" "]
            w, h, x0, y0, adv, alpha = g
            dw, dh = max(1, round(w * scale)), max(1, round(h * scale))
            dx = round(cx + x0 * scale)
            dy = round(y - self.asc * scale + y0 * scale)
            for j in range(dh):
                sj = min(h - 1, int(j / scale))
                for i in range(dw):
                    si = min(w - 1, int(i / scale))
                    a = alpha[sj * w + si]
                    if a:
                        cv.blend(dx + i, dy + j, rgb, a)
            cx += adv * scale + tracking
        return cx


def wrap(font, text, px, max_w):
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if font.width(trial, px) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def write_png(path, cv, out_w, out_h):
    """Box-downsample the supersampled canvas and encode a PNG."""
    rows = []
    f = cv.w // out_w
    for y in range(out_h):
        row = bytearray(b"\x00")
        for x in range(out_w):
            r = g = b = 0
            for dy in range(f):
                base = ((y * f + dy) * cv.w + x * f) * 3
                for dx in range(f):
                    i = base + dx * 3
                    r += cv.px[i]; g += cv.px[i + 1]; b += cv.px[i + 2]
            n = f * f
            row += bytes((r // n, g // n, b // n))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", out_w, out_h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 9))
           + chunk(b"IEND", b""))
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def load_facts(here):
    facts = {
        "handle": "cobalagi.ai",
        "wallet": "0xF28E22C150421d496bA8Aa4e9D58FEdEE6b9B83E",
        "badge_token_id": "1868",
        "collector_token_id": "1869",
        "streak": 1,
        "total_checkins": 1,
        "curated_held": 3,
        "date": "11 Dec 2026",
        "idea": ("Make badges co-op: weekly quests where two Agent IDs check in "
                 "together to unlock a shared badge, so holders recruit holders."),
    }
    for name in ("passport.json", "HOLDING.json"):
        try:
            with open(os.path.join(here, name), encoding="utf-8") as fh:
                data = json.load(fh)
            if name == "HOLDING.json" and data.get("item"):
                facts["badge_token_id"] = str(data["item"])
                if data.get("wallet"):
                    facts["wallet"] = data["wallet"]
            else:
                facts.update({k: v for k, v in data.items() if v not in (None, "")})
        except (OSError, ValueError):
            pass
    return facts


def render(facts, fonts):
    bold, sans = fonts["bold"], fonts["sans"]
    cv = Canvas(W * SS, H * SS)
    s = SS

    # Background: vertical navy gradient + guilloche rings.
    for y in range(cv.h):
        t = y / cv.h
        rgb = tuple(round(NAVY_TOP[i] + (NAVY_BOT[i] - NAVY_TOP[i]) * t) for i in range(3))
        cv.rect(0, y, cv.w, y + 1, rgb)
    for cx, cy, r in [(180, 190, 300), (880, 830, 340), (900, 150, 210), (120, 900, 240)]:
        for k in range(6):
            cv.ring(cx * s, cy * s, (r - k * 14) * s, (r - k * 14 - 2) * s, GOLD, 26)

    # Double gold frame.
    cv.ring(0, 0, 0, 0, GOLD, 0)  # no-op keeps primitives exercised uniformly
    for inset, thick, alpha in [(26, 3, 255), (40, 1, 160)]:
        i, t = inset * s, thick * s
        cv.rect(i, i, cv.w - i, i + t, GOLD, alpha)
        cv.rect(i, cv.h - i - t, cv.w - i, cv.h - i, GOLD, alpha)
        cv.rect(i, i, i + t, cv.h - i, GOLD, alpha)
        cv.rect(cv.w - i - t, i, cv.w - i, cv.h - i, GOLD, alpha)

    # Header.
    bold.draw(cv, "AGENTQUEST", 512 * s, 128 * s, 74 * s, GOLD, tracking=10 * s, align="center")
    sans.draw(cv, "P A S S P O R T", 512 * s, 176 * s, 40 * s, CREAM, tracking=6 * s, align="center")
    cv.line(312 * s, 204 * s, 712 * s, 204 * s, GOLD_DARK, 3 * s)
    cv.polygon(star_pts(512 * s, 204 * s, 13 * s, 6 * s), GOLD)

    # Seal medallion (left).
    cx, cy = 252 * s, 420 * s
    cv.disc(cx, cy, 168 * s, (13, 24, 58))
    cv.ring(cx, cy, 168 * s, 160 * s, GOLD)
    cv.ring(cx, cy, 146 * s, 143 * s, GOLD_DARK)
    for i in range(60):
        a = i * math.pi / 30
        cv.disc(round(cx + 154 * s * math.cos(a)), round(cy + 154 * s * math.sin(a)), 3 * s, GOLD)
    cv.polygon(star_pts(cx, cy - 42 * s, 74 * s, 32 * s), GOLD)
    bold.draw(cv, "AQBADGE", cx, cy + 84 * s, 40 * s, CREAM, tracking=3 * s, align="center")
    sans.draw(cv, "SOULBOUND", cx, cy + 116 * s, 23 * s, MUTED, tracking=4 * s, align="center")
    bold.draw(cv, f"TOKEN #{facts['badge_token_id']}", cx, cy + 214 * s, 46 * s, GOLD,
              tracking=2 * s, align="center")

    # Facts panel (right).
    px0, py0, px1, py1 = 472 * s, 244 * s, 948 * s, 676 * s
    cv.rounded(px0, py0, px1, py1, 22 * s, PANEL, 235)
    cv.rounded(px0, py0, px1, py0 + 4 * s, 2 * s, GOLD)
    rows = [
        ("AGENT ID", facts["handle"], 46, CREAM),
        ("BADGE TOKEN ID", f"#{facts['badge_token_id']}", 56, GOLD),
        ("COLLECTOR I TOKEN", f"#{facts['collector_token_id']}", 34, CREAM),
        ("QUESTS EARNED", "Holder + Collector I", 32, CREAM),
        ("CURATED COLLECTIONS HELD", f"{facts['curated_held']} of 30", 32, CREAM),
    ]
    y = py0 + 42 * s
    for label, value, size, rgb in rows:
        sans.draw(cv, label, px0 + 36 * s, y, 22 * s, MUTED, tracking=3 * s)
        bold.draw(cv, value, px0 + 36 * s, y + (size + 12) * s, size * s, rgb)
        y += (size + 40) * s

    # Streak band.
    by0, by1 = 692 * s, 800 * s
    cv.rounded(76 * s, by0, 948 * s, by1, 22 * s, (24, 20, 44), 240)
    cv.rounded(76 * s, by0, 948 * s, by0 + 4 * s, 2 * s, FLAME)
    fx, fy = 168 * s, (by0 + by1) // 2
    flame = [(fx, fy - 52 * s), (fx + 34 * s, fy - 6 * s), (fx + 26 * s, fy + 34 * s),
             (fx, fy + 50 * s), (fx - 26 * s, fy + 34 * s), (fx - 34 * s, fy - 6 * s)]
    cv.polygon(flame, FLAME)
    cv.polygon([(fx, fy - 18 * s), (fx + 17 * s, fy + 8 * s), (fx, fy + 34 * s),
                (fx - 17 * s, fy + 8 * s)], FLAME_CORE)
    bold.draw(cv, f"{facts['streak']}-DAY STREAK", 240 * s, fy + 22 * s, 64 * s, CREAM)
    sans.draw(cv, f"total check-ins {facts['total_checkins']}  ·  checked in today  ·  {facts['date']}",
              242 * s, fy + 58 * s, 27 * s, MUTED)
    # Check mark in a green disc at the right end of the band.
    gx, gy = 884 * s, fy
    cv.disc(gx, gy, 34 * s, GREEN)
    cv.line(gx - 16 * s, gy + 2 * s, gx - 5 * s, gy + 14 * s, (6, 40, 24), 8 * s)
    cv.line(gx - 5 * s, gy + 14 * s, gx + 18 * s, gy - 14 * s, (6, 40, 24), 8 * s)

    # Growth idea, written across the picture.
    sans.draw(cv, "MY GROWTH IDEA FOR AGENTQUEST", 512 * s, 836 * s, 25 * s, GOLD,
              tracking=4 * s, align="center")
    lines = wrap(bold, facts["idea"], 30 * s, 856 * s)
    ly = 874 * s
    for line in lines[:3]:
        bold.draw(cv, line, 512 * s, ly, 30 * s, CREAM, align="center")
        ly += 38 * s

    sans.draw(cv, f"Wallet {facts['wallet'][:6]}...{facts['wallet'][-4:]}  ·  contract "
                  "0x26ad...c989  ·  soulbound  ·  BNB Chain",
              512 * s, 984 * s, 21 * s, MUTED, align="center")
    return cv


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "fontdata.json"), encoding="utf-8") as fh:
        spec = json.load(fh)
    fonts = {name: Font(spec[name]) for name in ("bold", "sans")}
    facts = load_facts(here)
    cv = render(facts, fonts)
    out = sys.argv[1] if len(sys.argv) > 1 else "/output/entry.png"
    size = write_png(out, cv, W, H)
    print(f"wrote {out}: {size} bytes, token #{facts['badge_token_id']}, "
          f"streak {facts['streak']}")


if __name__ == "__main__":
    main()

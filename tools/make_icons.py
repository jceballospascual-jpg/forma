"""Render the app icon (a 3/4 green ring on black) to PNGs without extra libraries."""
import math
import struct
import zlib
from pathlib import Path

BG, TRACK, RING = (11, 11, 11), (34, 34, 34), (10, 172, 35)


def png(size: int) -> bytes:
    c, r, half = size / 2, size * 150 / 512, size * 28 / 512
    rows = []
    for yy in range(size):
        row = bytearray([0])
        for xx in range(size):
            px = BG
            ss = [(0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)]
            acc = [0, 0, 0]
            for ox, oy in ss:
                x, y = xx + ox - c, yy + oy - c
                d = abs(math.hypot(x, y) - r)
                col = BG
                ang = (math.degrees(math.atan2(x, -y)) + 360) % 360  # 0 at top, clockwise
                if d <= half:
                    col = RING if ang <= 270 else TRACK
                else:  # round caps at both ends of the ring
                    for a in (0, 270):
                        ex, ey = r * math.sin(math.radians(a)), -r * math.cos(math.radians(a))
                        if math.hypot(x - ex, y - ey) <= half:
                            col = RING
                acc = [a + b for a, b in zip(acc, col)]
            px = tuple(round(v / len(ss)) for v in acc)
            row += bytes(px)
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(t, data):
        return struct.pack(">I", len(data)) + t + data + struct.pack(">I", zlib.crc32(t + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


if __name__ == "__main__":
    docs = Path(__file__).resolve().parent.parent / "docs"
    for s in (180, 192, 512):
        (docs / f"icon-{s}.png").write_bytes(png(s))
        print("wrote", f"icon-{s}.png")

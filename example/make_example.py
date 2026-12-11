"""Regenerate the tiny synthetic example outputs in example/{a,b,noise}.

Images are generated with the standard library only. The clip needs ffmpeg
(sine tone + solid colour); without ffmpeg only the images are written.
"""
import os
import shutil
import struct
import subprocess
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))


def png(path, w, h, base, accent):
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            inside = w // 4 < x < 3 * w // 4 and h // 4 < y < 3 * h // 4
            c = accent if inside else base
            shade = 40 * x // w
            row += bytes(min(255, v + shade) for v in c)
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


def clip(path, color, freq):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:s=320x240:d=2:r=24",
                    "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", path], check=True)


for d in ("a", "b", "noise"):
    os.makedirs(os.path.join(HERE, d), exist_ok=True)
images = {
    "scene_1": {"a": ((40, 60, 120), (200, 80, 60)), "b": ((44, 64, 124), (210, 90, 60)), "noise": ((42, 62, 121), (203, 82, 61))},
    "scene_2": {"a": ((30, 110, 70), (240, 220, 90)), "b": ((30, 120, 70), (240, 225, 100)), "noise": ((31, 112, 71), (241, 222, 92))},
}
for name, arms in images.items():
    for arm, (base, accent) in arms.items():
        png(os.path.join(HERE, arm, name + ".png"), 320, 240, base, accent)
if shutil.which("ffmpeg"):
    clip(os.path.join(HERE, "a", "clip_1.mp4"), "0x884422", 440)
    clip(os.path.join(HERE, "b", "clip_1.mp4"), "0x8a4a24", 660)
    clip(os.path.join(HERE, "noise", "clip_1.mp4"), "0x894623", 445)
else:
    print("ffmpeg not found: wrote images only")

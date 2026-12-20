"""Turns the recorder's PNG frames into a GIF: python -m demo.make_gif <frames folder> <out.gif>

The folder holds frames.json: [{"file": "0001.png", "ms": 120}, ...].
"""

import json
import sys
from pathlib import Path

from PIL import Image

WIDTH = 960
MIN_MS = 20   # GIF viewers slow down anything faster


def main(folder: str, out: str) -> None:
    frames: list[Image.Image] = []
    durations: list[int] = []
    for entry in json.loads((Path(folder) / "frames.json").read_text()):
        img = Image.open(Path(folder) / entry["file"]).convert("RGB")
        img = img.resize((WIDTH, round(img.height * WIDTH / img.width)), Image.Resampling.LANCZOS)
        ms = max(MIN_MS, round(entry["ms"] / 10) * 10)
        if frames and img.tobytes() == frames[-1].tobytes():
            durations[-1] += ms
        else:
            frames.append(img)
            durations.append(ms)
    # One palette for every frame, so colours don't flicker.
    sample = frames[:: max(1, len(frames) // 8)] + [frames[-1]]
    sheet = Image.new("RGB", (WIDTH, sum(f.height for f in sample)))
    y = 0
    for f in sample:
        sheet.paste(f, (0, y))
        y += f.height
    palette = sheet.quantize(128)
    paletted = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    paletted[0].save(out, save_all=True, append_images=paletted[1:], duration=durations, loop=0, optimize=True)
    print(f"{out}: {len(frames)} frames, {sum(durations) / 1000:.1f}s, {Path(out).stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(*sys.argv[1:])

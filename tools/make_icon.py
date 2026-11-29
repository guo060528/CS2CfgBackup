"""Generate the application icon used by the PyInstaller build."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

SCALE = 4
SIZE = 256 * SCALE
BG = "#0d1118"
ORANGE = "#f2a33a"
ORANGE_2 = "#ffc266"
WHITE = "#e8eef8"


def main() -> None:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    pad = 10 * SCALE
    draw.rounded_rectangle(
        (pad, pad, SIZE - pad, SIZE - pad),
        radius=54 * SCALE,
        fill=BG,
    )

    shield = [
        (128 * SCALE, 30 * SCALE),
        (211 * SCALE, 62 * SCALE),
        (211 * SCALE, 121 * SCALE),
        (201 * SCALE, 161 * SCALE),
        (174 * SCALE, 194 * SCALE),
        (128 * SCALE, 220 * SCALE),
        (82 * SCALE, 194 * SCALE),
        (55 * SCALE, 161 * SCALE),
        (45 * SCALE, 121 * SCALE),
        (45 * SCALE, 62 * SCALE),
    ]
    draw.polygon(shield, fill="#151d2a", outline=ORANGE, width=7 * SCALE)

    points = [
        (75 * SCALE, 133 * SCALE),
        (104 * SCALE, 133 * SCALE),
        (117 * SCALE, 103 * SCALE),
        (137 * SCALE, 161 * SCALE),
        (151 * SCALE, 133 * SCALE),
        (181 * SCALE, 133 * SCALE),
    ]
    draw.line(points, fill=WHITE, width=8 * SCALE, joint="curve")
    for x, y in ((points[0][0], points[0][1]), (points[-1][0], points[-1][1])):
        draw.ellipse(
            (x - 4 * SCALE, y - 4 * SCALE, x + 4 * SCALE, y + 4 * SCALE),
            fill=ORANGE_2,
        )

    image = image.resize((256, 256), Image.Resampling.LANCZOS)
    out = Path(__file__).resolve().parent.parent / "app.ico"
    image.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(out)


if __name__ == "__main__":
    main()

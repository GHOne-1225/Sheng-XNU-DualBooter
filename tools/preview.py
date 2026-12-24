#!/usr/bin/env python3
"""Render host previews matching firmware/selector/selector.c layout."""
from __future__ import annotations

from pathlib import Path
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_assets  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "out"

W, H = 3048, 2032
ICON_SIZE = 256
FRAME_PAD = 32
FRAME_W = ICON_SIZE + FRAME_PAD * 2 + 8
FRAME_H = ICON_SIZE + FRAME_PAD * 2 + 16
FRAME_RADIUS = 56
FRAME_BW = 4
COLUMN_SPACING = 500
ICON_Y = 832
FRAME_DROP_Y = 14
FRAME_Y = ICON_Y - FRAME_PAD + FRAME_DROP_Y
LABEL_SIZE = 28
LABEL_BOTTOM_Y = 1124
FOOTER_BOX_Y, FOOTER_BOX_H = 1820, 60
PROGRESS_X, PROGRESS_W, PROGRESS_Y, PROGRESS_H = 1124, 800, 1740, 10
BOOTING_BOX_Y, BOOTING_BOX_H = 1715, 60
WHITE = (255, 255, 255)
LABEL_GRAY = (138, 138, 138)
TRACK_GRAY = (58, 58, 58)
FOOTER_GRAY = (160, 160, 160)
BLACK = (0, 0, 0)

ITEMS = [
    ("icons/hyperos.png", "HyperOS"),
    ("icons/unixnu.png", "UniXNU"),
    ("icons/recovery.png", "Recovery"),
]
FOOTER = ("VOL +/-  SWITCH      POWER  CONFIRM", 40, "bold")


def paste_text_centered(img: Image.Image, spec, cx: int, box_y: int, box_h: int, fg):
    text, size, weight = spec
    tw, th, levels = gen_assets.render_sprite(text, size, weight)
    dx = cx - tw // 2
    dy = box_y + (box_h - th) // 2
    mask = Image.new("L", (tw, th))
    mask.putdata([min(255, v * 85) for v in levels])
    layer = Image.new("RGB", (tw, th), fg)
    img.paste(layer, (dx, dy), mask)


def paste_text_bottom_centered(img: Image.Image, spec, cx: int, bottom_y: int, fg):
    text, size, weight = spec
    tw, th, levels = gen_assets.render_sprite(text, size, weight)
    ink_rows = [y for y in range(th) if any(levels[y * tw + x] for x in range(tw))]
    dx = cx - tw // 2
    dy = bottom_y - ink_rows[-1]
    mask = Image.new("L", (tw, th))
    mask.putdata([min(255, v * 85) for v in levels])
    layer = Image.new("RGB", (tw, th), fg)
    img.paste(layer, (dx, dy), mask)


def column_center(idx: int) -> int:
    return W // 2 + (idx - 1) * COLUMN_SPACING


def render(sel: int, preview_path: Path, full_path: Path, booting: bool = False):
    img = Image.new("RGB", (W, H), BLACK)
    draw = ImageDraw.Draw(img)

    for idx, (filename, name) in enumerate(ITEMS):
        icon = Image.open(ROOT / filename).convert("RGB")
        cx = column_center(idx)
        ix = cx - ICON_SIZE // 2
        iy = ICON_Y
        fx = cx - FRAME_W // 2
        if sel == idx:
            draw.rounded_rectangle(
                [fx, FRAME_Y, fx + FRAME_W - 1, FRAME_Y + FRAME_H - 1],
                radius=FRAME_RADIUS,
                outline=LABEL_GRAY,
                width=FRAME_BW,
            )
        img.paste(icon, (ix, iy))
        paste_text_bottom_centered(img, (name, LABEL_SIZE, "medium"), cx, LABEL_BOTTOM_Y,
                                   WHITE if sel == idx else LABEL_GRAY)

    if booting:
        paste_text_centered(img, ("Booting...", 44, "bold"), W // 2,
                            BOOTING_BOX_Y, BOOTING_BOX_H, WHITE)
    else:
        paste_text_centered(img, FOOTER, W // 2, FOOTER_BOX_Y, FOOTER_BOX_H, FOOTER_GRAY)
        draw.rounded_rectangle(
            [PROGRESS_X, PROGRESS_Y, PROGRESS_X + PROGRESS_W - 1, PROGRESS_Y + PROGRESS_H - 1],
            radius=PROGRESS_H // 2,
            fill=TRACK_GRAY,
        )
        fill_w = PROGRESS_W * 72 // 100
        if fill_w > 0:
            draw.rounded_rectangle(
                [PROGRESS_X, PROGRESS_Y, PROGRESS_X + fill_w - 1, PROGRESS_Y + PROGRESS_H - 1],
                radius=min(PROGRESS_H // 2, fill_w // 2),
                fill=WHITE,
            )

    img.save(full_path)
    img.resize((1016, 677), Image.Resampling.LANCZOS).save(preview_path)
    print(f"wrote {full_path} and {preview_path}")


def main():
    OUT.mkdir(exist_ok=True)
    render(0, OUT / "menu-preview-hyperos.png", OUT / "menu-preview-hyperos-full.png")
    render(1, OUT / "menu-preview-unixnu.png", OUT / "menu-preview-unixnu-full.png")
    render(2, OUT / "menu-preview-recovery.png", OUT / "menu-preview-recovery-full.png")
    render(1, OUT / "menu-preview-booting.png", OUT / "menu-preview-booting-full.png", booting=True)


if __name__ == "__main__":
    main()

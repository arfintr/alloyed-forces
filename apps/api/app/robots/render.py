"""Render crisp, color-coded IRL visual annotations onto robot evidence photos.

Vendored from harness/render_annotations.py so the API image is self-contained.

Reads `viewer/photo_annotations.json` (normalized 0..1000 `[ymin, xmin, ymax, xmax]` boxes)
and outputs annotated JPEGs to `viewer/annotated/`.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps


PALETTE: dict[str, tuple[int, int, int]] = {
    "critical": (239, 68, 68),     # #ef4444
    "high": (249, 115, 22),        # #f97316
    "medium": (234, 179, 8),       # #eab308
    "low": (56, 189, 248),         # #38bdf8
    "cleared": (16, 185, 129),     # #10b981
    "info": (147, 197, 253),       # #93c5fd
}


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/calibrib.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/calibri.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _boxes_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int], pad: int = 6) -> bool:
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])


def _draw_arrow(draw: ImageDraw.ImageDraw, start: tuple[int, int], end: tuple[int, int], color: tuple[int, int, int], width: int = 6) -> None:
    # Dark outer halo for contrast
    draw.line([start, end], fill=(10, 12, 16, 220), width=width + 5)
    draw.line([start, end], fill=(*color, 255), width=width)
    # Arrowhead
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < 12:
        return
    ux, uy = dx / length, dy / length
    head_len = 22
    head_w = 13
    p1 = (end[0] - ux * head_len - uy * head_w, end[1] - uy * head_len + ux * head_w)
    p2 = (end[0] - ux * head_len + uy * head_w, end[1] - uy * head_len - ux * head_w)
    draw.polygon([end, p1, p2], fill=(*color, 255), outline=(10, 12, 16, 230))


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textlength(test, font=font) <= max_w or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render_annotated_photo(
    *,
    src_path: Path,
    dst_path: Path,
    header_badge: str,
    header_title: str,
    header_color_role: str,
    caption: str,
    callouts: list[dict[str, Any]],
) -> Path:
    """Render one annotated photo with crisp boxes, arrows, numbered pills, and header/caption bars."""
    im = ImageOps.exif_transpose(Image.open(src_path)).convert("RGBA")
    if max(im.size) < 1500:  # the layout's minimum font sizes assume a phone-photo-sized canvas
        k = 1500 / max(im.size)
        im = im.resize((round(im.width * k), round(im.height * k)), Image.LANCZOS)
    W, H = im.size

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay, "RGBA")

    font_hdr_b = _load_font(max(28, int(W * 0.022)), bold=True)
    font_hdr = _load_font(max(24, int(W * 0.019)), bold=False)
    font_lbl = _load_font(max(26, int(W * 0.020)), bold=True)
    font_cap = _load_font(max(24, int(W * 0.018)), bold=False)

    hdr_h = int(H * 0.048)
    hdr_col = PALETTE.get(header_color_role, PALETTE["high"])

    # 1. Top ribbon banner
    draw.rectangle([0, 0, W, hdr_h], fill=(12, 15, 22, 225))
    draw.rectangle([0, hdr_h - 5, W, hdr_h], fill=(*hdr_col, 255))

    badge_w = int(draw.textlength(header_badge, font=font_hdr_b)) + 28
    draw.rounded_rectangle([18, 12, 18 + badge_w, hdr_h - 14], radius=10, fill=(*hdr_col, 255))
    badge_txt_col = (15, 18, 24, 255) if header_color_role in ("medium", "low", "cleared", "info") else (255, 255, 255, 255)
    draw.text((32, 18), header_badge, font=font_hdr_b, fill=badge_txt_col)

    title_x = 18 + badge_w + 18
    # Truncate title if needed
    hdr_t = header_title
    while hdr_t and draw.textlength(hdr_t, font=font_hdr) > (W - title_x - 20):
        hdr_t = hdr_t[:-2] + "…"
    draw.text((title_x, 20), hdr_t, font=font_hdr, fill=(236, 240, 246, 255))

    # 2. Bottom caption bar (if provided)
    cap_h = 0
    cap_lines: list[str] = []
    if caption:
        cap_lines = _wrap_text(draw, caption, font_cap, W - 48)[:3]
        cap_h = 26 + len(cap_lines) * 34
        draw.rectangle([0, H - cap_h, W, H], fill=(12, 15, 22, 225))
        draw.rectangle([0, H - cap_h, W, H - cap_h + 4], fill=(*hdr_col, 220))
        y_cursor = H - cap_h + 14
        for ln in cap_lines:
            draw.text((24, y_cursor), ln, font=font_cap, fill=(228, 233, 242, 255))
            y_cursor += 34

    safe_top = hdr_h + 14
    safe_bot = H - cap_h - 14
    placed_pills: list[tuple[int, int, int, int]] = []
    parsed_callouts: list[dict[str, Any]] = []

    # 3a. Pass 1: parse geometry & draw all boxes/circles first so labels never get occluded
    for idx, c in enumerate(callouts, start=1):
        bbox = c.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        ymin, xmin, ymax, xmax = [float(v) for v in bbox]
        if max(ymin, xmin, ymax, xmax) <= 1.05:
            ymin, xmin, ymax, xmax = ymin * 1000, xmin * 1000, ymax * 1000, xmax * 1000

        x1 = int(_clamp(min(xmin, xmax) / 1000.0 * W, 8, W - 8))
        x2 = int(_clamp(max(xmin, xmax) / 1000.0 * W, 8, W - 8))
        y1 = int(_clamp(min(ymin, ymax) / 1000.0 * H, safe_top, safe_bot))
        y2 = int(_clamp(max(ymin, ymax) / 1000.0 * H, safe_top, safe_bot))
        if x2 - x1 < 24:
            cx = (x1 + x2) // 2
            x1, x2 = max(8, cx - 22), min(W - 8, cx + 22)
        if y2 - y1 < 24:
            cy = (y1 + y2) // 2
            y1, y2 = max(safe_top, cy - 22), min(safe_bot, cy + 22)

        role = str(c.get("color_role") or header_color_role).lower()
        col = PALETTE.get(role, hdr_col)
        shape = str(c.get("shape") or "box").lower()

        if shape == "circle":
            draw.ellipse([x1, y1, x2, y2], fill=(*col, 38), outline=(10, 12, 16, 235), width=11)
            draw.ellipse([x1, y1, x2, y2], outline=(*col, 255), width=6)
        else:
            draw.rounded_rectangle([x1, y1, x2, y2], radius=14, fill=(*col, 36), outline=(10, 12, 16, 235), width=11)
            draw.rounded_rectangle([x1, y1, x2, y2], radius=14, outline=(*col, 255), width=6)

        parsed_callouts.append({"idx": idx, "c": c, "box": (x1, y1, x2, y2), "col": col})

    all_boxes = [p["box"] for p in parsed_callouts]

    # 3b. Pass 2: place and draw all leader arrows & label pills cleanly on top
    for item in parsed_callouts:
        idx, c, (x1, y1, x2, y2), col = item["idx"], item["c"], item["box"], item["col"]
        label_txt = f"{idx}. {c.get('label', '').strip()}"
        tw = int(draw.textlength(label_txt, font=font_lbl))
        pw = tw + 28
        ph = 44

        candidates = [
            (int(_clamp(x1, 14, W - pw - 14)), y1 - ph - 14),
            (int(_clamp(x1, 14, W - pw - 14)), y2 + 14),
            (int(_clamp(x2 + 16, 14, W - pw - 14)), int(_clamp((y1 + y2 - ph) // 2, safe_top, safe_bot - ph))),
            (int(_clamp(x1 - pw - 16, 14, W - pw - 14)), int(_clamp((y1 + y2 - ph) // 2, safe_top, safe_bot - ph))),
            (int(_clamp(x2 - pw, 14, W - pw - 14)), y1 - ph - 14),
            (int(_clamp(x2 - pw, 14, W - pw - 14)), y2 + 14),
        ]
        chosen = None
        # First pass: avoid BOTH existing pills AND other callout boxes
        for lx, ly in candidates:
            ly = int(_clamp(ly, safe_top, safe_bot - ph))
            rect = (lx, ly, lx + pw, ly + ph)
            if not any(_boxes_overlap(rect, p) for p in placed_pills) and not any(_boxes_overlap(rect, b, pad=2) for b in all_boxes):
                chosen = rect
                break
        # Second pass: at least avoid existing pills
        if chosen is None:
            for lx, ly in candidates:
                ly = int(_clamp(ly, safe_top, safe_bot - ph))
                rect = (lx, ly, lx + pw, ly + ph)
                if not any(_boxes_overlap(rect, p) for p in placed_pills):
                    chosen = rect
                    break
        if chosen is None:
            lx = int(_clamp(x1, 14, W - pw - 14))
            ly = int(_clamp(y1 - ph - 14, safe_top, safe_bot - ph))
            while any(_boxes_overlap((lx, ly, lx + pw, ly + ph), p) for p in placed_pills) and ly + ph + 54 < safe_bot:
                ly += 52
            chosen = (lx, ly, lx + pw, ly + ph)
        placed_pills.append(chosen)

        # Leader arrow from nearest edge of pill to nearest point on box
        px_c = (chosen[0] + chosen[2]) // 2
        py_c = (chosen[1] + chosen[3]) // 2
        target_x = int(_clamp(px_c, x1, x2))
        target_y = int(_clamp(py_c, y1, y2))
        start_x = int(_clamp(target_x, chosen[0] + 10, chosen[2] - 10))
        start_y = chosen[3] if chosen[3] < y1 else chosen[1] if chosen[1] > y2 else py_c
        if math.hypot(target_x - start_x, target_y - start_y) > 10:
            _draw_arrow(draw, (start_x, start_y), (target_x, target_y), col, width=5)

        draw.rounded_rectangle(chosen, radius=10, fill=(14, 17, 24, 244), outline=(*col, 255), width=3)
        draw.text((chosen[0] + 14, chosen[1] + 7), label_txt, font=font_lbl, fill=(255, 255, 255, 255))

    out = Image.alpha_composite(im, overlay).convert("RGB")
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    out.save(dst_path, format="JPEG", quality=90, optimize=True)
    return dst_path

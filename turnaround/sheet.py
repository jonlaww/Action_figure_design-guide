"""Typeset a self-contained vector reference sheet from RGBA renders."""

import argparse
import base64
import json
from pathlib import Path
from xml.sax.saxutils import escape
from PIL import Image

from check import audit


def draw(folder, title):
    meta = json.loads((folder / "camera.json").read_text())
    mm = meta["mm_per_pixel"]
    report = audit(folder, mm)
    sx, sy, sz = meta["xyz_mm"]
    # All views share one physical scale. Reserve space for headings and labels.
    scale = min(405 / max(sx, sy), 795 / sz, 357 / sy)
    grid = 10 * scale
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="2400" height="1240" viewBox="0 0 2400 1240">',
        '<rect width="2400" height="1240" fill="#f2f4f7"/>',
    ]

    def label(x, y, s, size=24, color="#192f41", weight=400):
        svg.append(
            f'<text x="{x}" y="{y}" font-family="DejaVu Sans, sans-serif" font-size="{size}" font-weight="{weight}" fill="{color}">{escape(s)}</text>'
        )

    label(54, 76, title, 50, weight=700)
    label(
        55,
        127,
        "ORTHOGRAPHIC PROJECTIONS     /     10 mm GRID     /     Z UP",
        24,
        "#487071",
        700,
    )
    label(1720, 68, "ASSEMBLY EXTENTS     /     X  ×  Y  ×  Z", 22, "#487071", 700)
    label(1720, 123, f"{sx:.2f}  ×  {sy:.2f}  ×  {sz:.2f} mm", 36, weight=700)
    views = [
        ("front", "+Y"),
        ("left", "−X"),
        ("rear", "−Y"),
        ("right", "+X"),
        ("top", "+Z"),
        ("bottom", "−Z"),
    ]
    for i, (v, axis) in enumerate(views):
        x, y = 54 + min(i, 4) * 462, 174 + (464 if i == 5 else 0)
        w, h = 444, 446 if i >= 4 else 910
        cx, cy = x + w / 2, y + 51 + (h - 51) / 2
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#fff"/>')
        svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="51" fill="#213b50"/>')
        label(x + 19, y + 35, f"0{i+1}    {v.upper()}", 23, "#ffffff", 700)
        label(x + w - 64, y + 35, axis, 23, "#aee9d4", 700)
        for j in range(-int(w / (2 * grid)), int(w / (2 * grid)) + 1):
            svg.append(f'<path d="M{cx+j*grid} {y+51}v{h-51}" stroke="#e4eaef"/>')
        for j in range(-int((h - 51) / (2 * grid)), int((h - 51) / (2 * grid)) + 1):
            svg.append(f'<path d="M{x} {cy+j*grid}h{w}" stroke="#e4eaef"/>')
        path = folder / (v + ".png")
        with Image.open(path) as im:
            iw, ih = im.size
            l, t, r, b = im.getchannel("A").getbbox()
        # Center the projected bounds without rescaling each axis independently.
        k = mm * scale
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        svg.append(
            f'<image x="{cx-(l+r)*k/2}" y="{cy-(t+b)*k/2}" width="{iw*k}" height="{ih*k}" xlink:href="data:image/png;base64,{data}"/>'
        )
    label(54, 1149, "GEOMETRY REVIEW", 23, "#487071", 700)
    label(54, 1192, "One model  /  Six cameras  /  Dimensions in millimetres", 26)
    label(1230, 1149, "OPPOSING SILHOUETTES", 23, "#487071", 700)
    label(
        1230,
        1192,
        "Minimum overlap  {:.2%}".format(min(report["opposing_iou"].values())),
        26,
    )
    bar = 50 * scale
    label(2346 - bar, 1149, "50 mm", 21, weight=700)
    svg.append(
        f'<path d="M{2346-bar} 1167v20h{bar}v-20" stroke="#213b50" fill="none" stroke-width="5"/>'
    )
    svg.append("</svg>")
    with (folder / "sheet.svg").open("x", encoding="utf-8") as f:
        f.write("\n".join(svg))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--title", default="Character study")
    a = p.parse_args()
    draw(a.folder, a.title)

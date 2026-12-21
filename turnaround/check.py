"""Audit opaque orthographic renders for common scale, clipping and silhouette drift."""

import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image


def audit(folder, scale, tolerance=2):
    if not np.isfinite(scale) or scale <= 0:
        raise ValueError("Invalid scale")
    masks = {}
    spans = {"x": [], "y": [], "z": []}
    shape = None
    for name, axes in zip(
        ("front", "rear", "left", "right", "top", "bottom"), "xz xz yz yz xy xy".split()
    ):
        with Image.open(folder / (name + ".png")) as im:
            m = np.asarray(im.getchannel("A")) >= 128
        if not m.any() or shape not in (None, m.shape):
            raise ValueError(f"{name} is empty or has a different frame size")
        shape = m.shape
        y, x = np.nonzero(m)
        if (
            0 in (x.min(), y.min())
            or x.max() == shape[1] - 1
            or y.max() == shape[0] - 1
        ):
            raise ValueError(f"{name} touches the frame edge")
        for k, idx in zip(axes, (x, y)):
            spans[k].append(int(np.ptp(idx) + 1))
        masks[name] = m
    iou = {}
    for a, b, axis in [
        ("front", "rear", 1),
        ("left", "right", 1),
        ("top", "bottom", 0),
    ]:
        x, y = masks[a], np.flip(masks[b], axis)
        iou[a + "_" + b] = float((x & y).sum() / (x | y).sum())
    spread = {k: int(np.ptp(v)) for k, v in spans.items()}
    status = (
        "PASS"
        if max(spread.values()) <= tolerance and min(iou.values()) >= 0.98
        else "REVIEW"
    )
    return dict(
        status=status,
        span_mm={k: round(float(np.median(v)) * scale, 3) for k, v in spans.items()},
        spread_px=spread,
        opposing_iou=iou,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("--mm-per-pixel", type=float)
    args = p.parse_args()
    scale = args.mm_per_pixel
    if scale is None:
        scale = json.loads((args.folder / "camera.json").read_text())["mm_per_pixel"]
    report = audit(args.folder, scale)
    print(json.dumps(report, indent=2))
    if report["status"] != "PASS":
        raise SystemExit(1)

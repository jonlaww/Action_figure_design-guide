"""Measure a model against an orthographic character sheet. Blender only.

  blender -b --factory-startup --python-exit-code 1 -P figure/sheet.py -- \\
      hero.blend private/hero/sheet --view front=front.png --view right=right.png

Each view is a drawing of the whole figure on a plain, light background, seen
straight on. The outline of the drawing is found by filling the background in
from the edges, so light areas inside dark line work stay part of the figure.
The model is drawn the same way at the same scale and the two are laid over
each other. sheet.json reports, per view:

  overlap    shared area over total area, 1 is a perfect match
  outline    how far the model's outline is from the drawing's, in mm: typical and p95
  covered    share of the drawing the model covers

and writes a picture of the two together: grey where they agree, red where the
drawing has something the model lacks, blue where the model sticks out.
"""

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

# Camera direction, and which way is right in the picture, for a figure facing -Y.
VIEWS = {
    "front": ((0, 1, 0), (1, 0, 0)),
    "rear": ((0, -1, 0), (-1, 0, 0)),
    "right": ((1, 0, 0), (0, -1, 0)),
    "left": ((-1, 0, 0), (0, 1, 0)),
}


def fill(free, seeds):
    """Everything reachable from the seeds through free cells."""
    reached = seeds & free
    while True:
        before = int(reached.sum())
        for axis in (0, 1):
            for flip in (False, True):
                f = np.moveaxis(free, axis, 0)
                r = np.moveaxis(reached, axis, 0)
                if flip:
                    f, r = f[::-1], r[::-1]
                for i in range(1, len(f)):
                    r[i] |= r[i - 1] & f[i]
        if int(reached.sum()) == before:
            return reached


def thin_out(mask, radius):
    """Drop marks narrower than 2 radius + 1 and give the rest its size back."""
    def spread(m):
        out = m.copy()
        for axis in (0, 1):
            src, new = np.moveaxis(out, axis, 0), None
            new = src.copy()
            for k in range(1, radius + 1):
                new[k:] |= src[:-k]
                new[:-k] |= src[k:]
            out = np.moveaxis(new, 0, axis)
        return out

    return spread(~spread(~mask))


def largest(mask):
    """The largest connected area of a mask."""
    left, best = mask.copy(), None
    while left.any():
        seed = np.zeros_like(mask)
        seed[tuple(np.argwhere(left)[len(np.argwhere(left)) // 2])] = True
        area = fill(left, seed)
        if best is None or area.sum() > best.sum():
            best = area
        left &= ~area
        if left.sum() < best.sum():
            return best
    return mask


def outline(rgb, light=0.53, grey=0.133, speck=2):
    """The figure in a drawing on a plain light background, as a mask."""
    free = (rgb.min(2) > light) & (np.ptp(rgb, axis=2) < grey)
    edge = np.zeros(free.shape, bool)
    edge[0], edge[-1], edge[:, 0], edge[:, -1] = True, True, True, True
    return largest(thin_out(~fill(free, edge), speck))


def edges(mask):
    inner = mask.copy()
    inner[1:] &= mask[:-1]
    inner[:-1] &= mask[1:]
    inner[:, 1:] &= mask[:, :-1]
    inner[:, :-1] &= mask[:, 1:]
    return np.argwhere(mask & ~inner)


def compare(drawing, model, mm):
    """Scores for two masks on the same grid. mm is the size of a cell."""
    both, either = (drawing & model).sum(), (drawing | model).sum()
    a, b = edges(model).astype(np.float32), edges(drawing).astype(np.float32)
    a = a[:: max(1, len(a) // 1500)]
    b = b[:: max(1, len(b) // 6000)]
    away = np.array([np.sqrt(((b - q) ** 2).sum(1).min()) for q in a]) * mm
    return dict(
        overlap=round(float(both / max(either, 1)), 4),
        outline_typical_mm=round(float(np.median(away)), 3),
        outline_p95_mm=round(float(np.percentile(away, 95)), 3),
        covered=round(float(both / max(drawing.sum(), 1)), 4),
    )


def read_picture(path):
    import bpy

    img = bpy.data.images.load(str(path))
    w, h = img.size
    px = np.empty(w * h * 4, np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    return px.reshape(h, w, 4)[::-1, :, :3]


def write_picture(path, rgb):
    import bpy

    h, w = rgb.shape[:2]
    img = bpy.data.images.new("out", w, h)
    px = np.ones((h, w, 4), np.float32)
    px[..., :3] = rgb
    img.pixels.foreach_set(px[::-1].ravel())
    img.filepath_raw, img.file_format = str(path), "PNG"
    img.save()
    bpy.data.images.remove(img)


def project(objects, view, mm, top, bottom, centre, shape):
    """Mask of the meshes seen from one side. centre is the column of the origin."""
    look, right = (np.array(k, float) for k in VIEWS[view])
    mask = np.zeros(shape, bool)
    for o in objects:
        me = o.data
        me.calc_loop_triangles()
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        world = np.array(o.matrix_world)
        co = co.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
        tri = np.empty(len(me.loop_triangles) * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", tri)
        col = co @ right / mm + centre
        row = bottom - co[:, 2] / mm
        p = np.stack([row, col], 1)[tri.reshape(-1, 3)]
        # Sample each triangle densely enough that no cell it covers is missed.
        size = np.abs(p - np.roll(p, 1, axis=1)).max((1, 2))
        for n in np.unique(np.ceil(size).astype(int)):
            n = max(int(n), 0)
            q = p[np.ceil(size).astype(int) == n]
            k = n + 1
            for i in range(k + 1):
                for j in range(k + 1 - i):
                    s = (q[:, 0] * i + q[:, 1] * j + q[:, 2] * (k - i - j)) / k
                    r, c = np.floor(s[:, 0]).astype(int), np.floor(s[:, 1]).astype(int)
                    ok = (r >= 0) & (r < shape[0]) & (c >= 0) & (c < shape[1])
                    mask[r[ok], c[ok]] = True
    return mask


def main():
    import bpy

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("model", type=Path, help="A .blend in millimetres, Z up, feet at Z = 0, facing -Y")
    p.add_argument("output", type=Path)
    p.add_argument("--view", action="append", required=True, metavar="SIDE=PICTURE")
    p.add_argument("--hide", action="append", default=[], help="Objects to leave out")
    args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(args.model.resolve()))
    objects = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.name not in args.hide]
    height = max((o.matrix_world @ v.co).z for o in objects for v in o.data.vertices)
    report = {}
    for item in args.view:
        side, _, path = item.partition("=")
        if side not in VIEWS:
            p.error(f"A view is one of {sorted(VIEWS)}")
        drawing = outline(read_picture(Path(path).resolve()))
        rows = np.where(drawing.any(1))[0]
        top, bottom = int(rows[0]), int(rows[-1]) + 1
        mm = height / (bottom - top)
        # Slide the model sideways to where it fits best: a sheet has no origin.
        model = project(objects, side, mm, top, bottom, drawing.shape[1] / 2, drawing.shape)
        best = max(range(-160, 161), key=lambda k: (np.roll(model, k, 1) & drawing).sum())
        model = np.roll(model, best, 1)
        report[side] = dict(compare(drawing, model, mm), mm_per_pixel=round(mm, 5), moved_mm=round(best * mm, 2))
        both = np.full((*drawing.shape, 3), 1.0, np.float32)
        both[drawing & model] = (0.72, 0.72, 0.74)
        both[drawing & ~model] = (0.85, 0.25, 0.2)
        both[model & ~drawing] = (0.2, 0.4, 0.85)
        write_picture(out / f"{side}.png", both)
        print(side, report[side], flush=True)
    summary = dict(
        height_mm=round(height, 3),
        overlap=round(math.fsum(v["overlap"] for v in report.values()) / len(report), 4),
        views=report,
    )
    (out / "sheet.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()

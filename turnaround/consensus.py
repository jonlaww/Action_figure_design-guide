"""Build an orthographic visual hull from upright, isolated silhouettes."""

import argparse
import json
from pathlib import Path
import numpy as np
from PIL import Image
from scipy import ndimage as ndi
from skimage.measure import marching_cubes


def mask(path):
    with Image.open(path) as im:
        if "A" in im.getbands():
            m = np.asarray(im.getchannel("A")) >= 128
        elif im.mode in ("1", "L"):
            m = np.asarray(im.convert("L")) >= 128
        else:
            raise ValueError(
                f"{path.name} needs transparent RGBA or a white-on-black mask"
            )
    if not m.any() or m[0].any() or m[-1].any() or m[:, 0].any() or m[:, -1].any():
        raise ValueError(
            f"{path.name} needs foreground with an empty margin on every edge"
        )
    return m


def register(m, n, anchor=None):
    y, x = np.nonzero(m)
    origin = (x.min() + x.max()) / 2 if anchor is None else float(anchor)
    scale = (y.max() - y.min() + 1) / n
    offsets = [y.min() + (scale - 1) / 2, origin - scale * (n - 1) / 2]
    result = ndi.affine_transform(
        m, np.diag([scale, scale]), offset=offsets, output_shape=(n, n), order=0
    )
    if not result.any() or result[:, 0].any() or result[:, -1].any():
        raise ValueError(
            "Foreground must be narrower than tall and centered on its anchor"
        )
    return result


def distance(m):
    return ndi.distance_transform_edt(m) - ndi.distance_transform_edt(~m)


def overlap(a, b):
    return float(np.count_nonzero(a & b) / max(1, np.count_nonzero(a | b)))


def fuse(frames):
    return np.median(np.stack([distance(m) for m in frames]), axis=0).astype("f")


def build(folder, out, height, n):
    if not 48 <= n <= 384 or not 0 < height < 10000:
        raise ValueError("Use a positive height under 10000 mm and 48 to 384 rows")
    spec = folder / "anchors.json"
    centers = json.loads(spec.read_text()) if spec.exists() else {}
    axes = [[], []]
    for i, v in enumerate(("front", "rear", "right", "left")):
        for p in sorted((folder / v).glob("*.png")):
            rel = p.relative_to(folder).as_posix()
            m = register(mask(p), n, centers.get(rel))
            # +Y front has screen right along -X. -X left has screen right along -Y.
            axes[i // 2].append((rel, np.fliplr(m) if v in ("front", "left") else m))
    if not all(axes):
        raise ValueError("Supply at least one front/rear and one left/right mask")
    fx, fy = [fuse([m for _, m in axis]) for axis in axes]
    field = np.minimum(fx[::-1, None, :], fy[::-1, :, None])
    if field.max() <= 0:
        raise ValueError("The masks have no common volume")
    occupied = field > 0
    scores = {}
    for i, axis in enumerate(axes):
        projection = occupied.any(axis=i + 1)[::-1]
        for name, m in axis:
            scores[name] = round(overlap(m, projection), 4)
    vertices, faces, _, _ = marching_cubes(
        np.pad(field, 1, constant_values=-1), level=0, allow_degenerate=False
    )
    vertices = vertices[:, ::-1].astype(float) - [0.5 + n / 2, 0.5 + n / 2, 0.5]
    vertices[:, 2] -= vertices[:, 2].min()
    extent = np.ptp(vertices[:, 2])
    if extent <= 0:
        raise ValueError("Degenerate surface")
    vertices *= height / extent
    # Correct winding in XYZ after the array-axis permutation.
    a, b, c = vertices[faces].transpose(1, 0, 2)
    if (a * np.cross(b, c)).sum() < 0:
        faces = faces[:, ::-1]
    out.mkdir(parents=True, exist_ok=False)
    with (out / "hull.obj").open("w") as f:
        f.write("# Visual hull. Z up, +Y front, millimetres.\n")
        np.savetxt(f, vertices, fmt="v %.6f %.6f %.6f")
        np.savetxt(f, faces + 1, fmt="f %d %d %d")
    report = dict(
        height_mm=height,
        rows=n,
        xyz_mm=np.ptp(vertices, axis=0).tolist(),
        mask_iou=scores,
        triangles=len(faces),
    )
    (out / "fit.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--height", required=True, type=float)
    p.add_argument("--rows", type=int, default=192)
    args = p.parse_args()
    print(build(args.folder, args.output, args.height, args.rows))

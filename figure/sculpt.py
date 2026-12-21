"""Sculpt solid shapes from distance fields, in millimetres.

A Field is a block of samples holding the signed distance to a surface,
negative inside. Shapes are added, blended, carved and stamped into it, then it
is turned into one closed mesh. Everything but Field.mesh() is plain NumPy, so
it can be tested without Blender. mesh() uses the OpenVDB that ships with it.

Shapes are functions of points: they take X, Y, Z arrays and return distance.
Each also says which box it can matter in, so a small detail costs little on a
large, fine field.
"""

import numpy as np


class Shape:
    """A distance function and the box that holds it."""

    def __init__(self, distance, lo, hi):
        self.distance = distance
        self.lo, self.hi = np.array(lo, float), np.array(hi, float)

    def mirrored(self):
        """The same shape on the other side of X = 0."""
        return Shape(
            lambda x, y, z: self.distance(-x, y, z),
            (-self.hi[0], self.lo[1], self.lo[2]),
            (-self.lo[0], self.hi[1], self.hi[2]),
        )

    def shell(self, thickness):
        """The skin of this shape, from its surface inwards."""
        return Shape(
            lambda x, y, z: np.abs(self.distance(x, y, z) + thickness / 2) - thickness / 2, self.lo, self.hi
        )

    def grown(self, by):
        return Shape(lambda x, y, z: self.distance(x, y, z) - by, self.lo - max(by, 0), self.hi + max(by, 0))

    def minus(self, other):
        return Shape(
            lambda x, y, z: np.maximum(self.distance(x, y, z), -other.distance(x, y, z)), self.lo, self.hi
        )

    def within(self, other):
        return Shape(
            lambda x, y, z: np.maximum(self.distance(x, y, z), other.distance(x, y, z)),
            np.maximum(self.lo, other.lo), np.minimum(self.hi, other.hi),
        )


def _axes(z, x=None):
    """Unit axes with the third along z and the first near x."""
    z = np.array(z, float) / np.linalg.norm(z)
    x = np.array((1.0, 0, 0) if x is None else x, float)
    if np.linalg.norm(np.cross(z, x)) < 1e-6:
        x = np.array((0, 1.0, 0))
    x = x - z * (x @ z)
    x /= np.linalg.norm(x)
    return x, np.cross(z, x), z


def _local(x, y, z, centre, axes):
    dx, dy, dz = x - centre[0], y - centre[1], z - centre[2]
    return [dx * a[0] + dy * a[1] + dz * a[2] for a in axes]


def ellipsoid(centre, radii, up=(0, 0, 1), side=None):
    """radii are along side, across, and up."""
    axes, r = _axes(up, side), np.array(radii, float)
    reach = np.sqrt(sum((np.array(a) * k) ** 2 for a, k in zip(axes, r)))

    def distance(x, y, z):
        q = _local(x, y, z, centre, axes)
        k0 = np.sqrt(sum((a / b) ** 2 for a, b in zip(q, r)))
        k1 = np.sqrt(sum((a / b**2) ** 2 for a, b in zip(q, r)))
        return np.where(k1 > 1e-9, k0 * (k0 - 1) / np.maximum(k1, 1e-9), -r.min())

    return Shape(distance, np.array(centre) - reach, np.array(centre) + reach)


def box(centre, half, up=(0, 0, 1), side=None, round=0.0):
    axes, h = _axes(up, side), np.array(half, float) - round
    reach = sum(np.abs(a) * k for a, k in zip(axes, np.array(half, float)))

    def distance(x, y, z):
        q = [np.abs(a) - b for a, b in zip(_local(x, y, z, centre, axes), h)]
        out = np.sqrt(sum(np.maximum(a, 0) ** 2 for a in q))
        return out + np.minimum(np.maximum.reduce(q), 0) - round

    return Shape(distance, np.array(centre) - reach, np.array(centre) + reach)


def octahedron(centre, radius, up=(0, 0, 1), side=None):
    axes = _axes(up, side)

    def distance(x, y, z):
        return (sum(np.abs(a) for a in _local(x, y, z, centre, axes)) - radius) * 0.57735

    return Shape(distance, np.array(centre) - radius, np.array(centre) + radius)


def spline(points, count=24):
    """Smooth curve through points of any dimension (Catmull-Rom)."""
    p = np.array(points, float)
    if len(p) == 2:
        t = np.linspace(0, 1, count)[:, None]
        return p[0] * (1 - t) + p[1] * t
    q = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    out = []
    for i in range(len(p) - 1):
        a, b, c, d = q[i : i + 4]
        t = np.linspace(0, 1, count, endpoint=i == len(p) - 2)[:, None]
        out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t**2 + (3 * b - a - 3 * c + d) * t**3))
    return np.vstack(out)


def tube(points, radii, smooth=8, flat=False):
    """A round limb through points, with its radius at each. flat cuts the ends square."""
    path = np.column_stack([np.array(points, float), np.broadcast_to(np.array(radii, float), len(points))])
    path = spline(path, smooth) if len(path) > 2 else path
    p, r = path[:, :3], np.maximum(path[:, 3], 0.02)

    def distance(x, y, z):
        best = None
        for i in range(len(p) - 1):
            a, d = p[i], p[i + 1] - p[i]
            n = max(d @ d, 1e-9)
            t = ((x - a[0]) * d[0] + (y - a[1]) * d[1] + (z - a[2]) * d[2]) / n
            c = np.clip(t, 0, 1)
            e = np.sqrt((x - a[0] - c * d[0]) ** 2 + (y - a[1] - c * d[1]) ** 2 + (z - a[2] - c * d[2]) ** 2)
            e = e - (r[i] + c * (r[i + 1] - r[i]))
            if flat and i == 0:
                e = np.maximum(e, -t * np.sqrt(n))
            if flat and i == len(p) - 2:
                e = np.maximum(e, (t - 1) * np.sqrt(n))
            best = e if best is None else np.minimum(best, e)
        return best

    return Shape(distance, (p - r[:, None]).min(0), (p + r[:, None]).max(0))


def loft(sections, power=2.0, caps=True):
    """A body through level sections: rows of z, centre x, centre y, half width, half depth.

    Distance is measured level, so it runs long where the sides lean, as on the
    top of a head. Field.settle() puts that right before detail goes on.

    An optional sixth and seventh column give the half depth of the back when it
    differs from the front, and the squareness (2 is an ellipse, 3 is boxier).
    """
    s = np.array([list(k) + [np.nan] * (7 - len(k)) for k in sections], float)
    s = s[np.argsort(s[:, 0])]
    s[:, 5] = np.where(np.isnan(s[:, 5]), s[:, 4], s[:, 5])
    s[:, 6] = np.where(np.isnan(s[:, 6]), power, s[:, 6])
    fine = spline(s, 12)
    order = np.argsort(fine[:, 0])
    fine = fine[order]
    lo = np.array([(s[:, 1] - s[:, 3]).min(), (s[:, 2] - s[:, 4:6].max(1)).min(), s[0, 0]])
    hi = np.array([(s[:, 1] + s[:, 3]).max(), (s[:, 2] + s[:, 4:6].max(1)).max(), s[-1, 0]])
    slack = 0.08 * (hi - lo)[:2].max()

    def at(z):
        return [np.interp(z, fine[:, 0], fine[:, i]) for i in range(1, 7)]

    def level(x, y, z):
        """Distance within a level slice."""
        cx, cy, w, front, back, n = at(z)
        w = np.maximum(w, 0.05)
        dx, dy = np.abs(x - cx), y - cy
        d = np.maximum(np.where(dy < 0, front, back), 0.05)
        e = ((dx / w) ** n + (np.abs(dy) / d) ** n) ** (1 / n)
        # Divide by the slope of e, so the value is close to a true distance.
        gx = (dx / w) ** (n - 1) / w
        gy = (np.abs(dy) / d) ** (n - 1) / d
        slope = np.sqrt(gx**2 + gy**2) * np.maximum(e, 1e-6) ** (1 - n)
        return np.where(e > 1e-3, (e - 1) / np.maximum(slope, 1e-6), -np.minimum(w, d))

    def distance(x, y, z):
        out = level(x, y, z)
        return np.maximum(out, np.maximum(s[0, 0] - z, z - s[-1, 0])) if caps else out

    shape = Shape(distance, lo - (slack, slack, 0), hi + (slack, slack, 0))
    shape.at = at
    return shape


def half_space(point, normal, span=400.0):
    """Everything behind a plane."""
    n = np.array(normal, float) / np.linalg.norm(normal)
    p = np.array(point, float)
    return Shape(
        lambda x, y, z: (x - p[0]) * n[0] + (y - p[1]) * n[1] + (z - p[2]) * n[2], p - span, p + span
    )


class Field:
    """Signed distance samples over a box, at one spacing."""

    def __init__(self, lo, hi, voxel):
        self.voxel = float(voxel)
        self.lo = np.floor(np.array(lo, float) / voxel) * voxel
        self.size = np.ceil((np.array(hi, float) - self.lo) / voxel).astype(int) + 1
        self.d = np.full(tuple(self.size), 10.0, np.float32)

    def _block(self, shape, margin):
        a = np.floor((shape.lo - margin - self.lo) / self.voxel).astype(int)
        b = np.ceil((shape.hi + margin - self.lo) / self.voxel).astype(int) + 1
        a, b = np.clip(a, 0, self.size), np.clip(b, 0, self.size)
        if (b <= a).any():
            return None, None
        axes = [(self.lo[i] + self.voxel * np.arange(a[i], b[i])).astype(np.float32) for i in range(3)]
        grid = (axes[0][:, None, None], axes[1][None, :, None], axes[2][None, None, :])
        return tuple(slice(i, j) for i, j in zip(a, b)), grid

    def add(self, shape, blend=0.0):
        """Join a shape on. blend is the width of the fillet, in mm."""
        where, grid = self._block(shape, 1.0 + blend)
        if where is None:
            return self
        new, old = np.asarray(shape.distance(*grid), np.float32), self.d[where]
        out = np.minimum(old, new)
        if blend > 0:
            h = np.maximum(blend - np.abs(old - new), 0) / blend
            out = out - h**3 * blend / 6
        self.d[where] = out
        return self

    def cut(self, shape, blend=0.0):
        """Carve a shape away."""
        where, grid = self._block(shape, 1.0 + blend)
        if where is None:
            return self
        new, old = -np.asarray(shape.distance(*grid), np.float32), self.d[where]
        new = np.broadcast_to(new, old.shape)
        out = np.maximum(old, new)
        if blend > 0:
            h = np.maximum(blend - np.abs(old - new), 0) / blend
            out = out + h**3 * blend / 6
        self.d[where] = out
        return self

    def raise_by(self, height, lo, hi, near=2.0):
        """Raise or sink the surface. height(x, y, z) is in mm, up is positive."""
        where, grid = self._block(Shape(None, lo, hi), 0.0)
        if where is None:
            return self
        old = self.d[where]
        change = np.asarray(height(*grid), np.float32)
        self.d[where] = np.where(np.abs(old) < near, old - change, old)
        return self

    def keep_clear(self, other, gap):
        """Carve away another field of the same spacing, grown by gap."""
        shift = np.round((other.lo - self.lo) / self.voxel).astype(int)
        a = np.maximum(shift, 0)
        b = np.minimum(shift + other.size, self.size)
        if (b > a).all():
            mine = tuple(slice(i, j) for i, j in zip(a, b))
            theirs = tuple(slice(i - k, j - k) for i, j, k in zip(a, b, shift))
            self.d[mine] = np.maximum(self.d[mine], gap - other.d[theirs])
        return self

    def smooth(self, times=1):
        """Average each sample with its neighbours, to soften creases."""
        for _ in range(times):
            for axis in range(3):
                d = np.moveaxis(self.d, axis, 0)
                d[1:-1] = 0.25 * d[:-2] + 0.5 * d[1:-1] + 0.25 * d[2:]
        return self

    def settle(self, band=3.0):
        """Measure every sample's distance to the surface again, out to band mm.

        Adding, blending and averaging leave the samples only roughly right.
        Relief and even walls need true distances. Runs inside Blender only.
        """
        import openvdb

        points, triangles, quads = self._polygons()
        grid = openvdb.FloatGrid.createLevelSetFromPolygons(
            ((points - self.lo) / self.voxel).astype(np.float32),
            triangles=np.ascontiguousarray(triangles, np.uint32), quads=np.ascontiguousarray(quads, np.uint32),
            transform=openvdb.createLinearTransform(1.0), halfWidth=float(np.ceil(band / self.voxel)),
        )
        out = np.empty(self.d.shape, np.float32)
        grid.copyToArray(out)
        self.d = out * self.voxel
        return self

    def shape(self):
        """A copy of this field as a shape. Beyond its box it repeats the value at the edge."""
        samples = self.d.copy()

        def distance(x, y, z):
            where, part = [], []
            for i, k in enumerate((x, y, z)):
                at = (np.ravel(k) - self.lo[i]) / self.voxel
                low = np.clip(np.floor(at).astype(int), 0, self.size[i] - 2)
                where.append(low)
                part.append(np.clip(at - low, 0, 1).astype(np.float32))
            out = 0.0
            for corner in np.ndindex(2, 2, 2):
                w = [p if c else 1 - p for c, p in zip(corner, part)]
                out = out + samples[np.ix_(*[a + c for a, c in zip(where, corner)])] * (
                    w[0][:, None, None] * w[1][None, :, None] * w[2][None, None, :]
                )
            return out

        return Shape(distance, self.lo, self.lo + (self.size - 1) * self.voxel)

    def volume(self):
        return float((self.d < 0).sum()) * self.voxel**3

    def _polygons(self, adaptivity=0.0):
        import openvdb

        # A border of outside samples closes shapes that touch the edge.
        d = np.pad(self.d, 1, constant_values=self.voxel * 3)
        band = 3 * self.voxel
        grid = openvdb.FloatGrid(band)
        grid.copyFromArray(np.clip(d, -band, band).astype(np.float32))
        points, triangles, quads = grid.convertToPolygons(isovalue=0.0, adaptivity=adaptivity)
        return np.asarray(points) * self.voxel + self.lo - self.voxel, triangles, quads

    def mesh(self, adaptivity=0.0):
        """Closed surface as (points, faces). Runs inside Blender only.

        adaptivity uses larger triangles where the surface is flat. 0.02 about
        halves the count and moves the surface a few microns.
        """
        points, triangles, quads = self._polygons(adaptivity)
        return points, [tuple(f) for f in quads.tolist()] + [tuple(f) for f in triangles.tolist()]


def wave(u, period, width=0.5):
    """1 in the middle of each stripe falling to 0 at its edges, for ribs and pleats."""
    t = np.abs((u / period) % 1.0 - 0.5) * 2
    return np.clip((t - (1 - width)) / max(width, 1e-6), 0, 1) ** 0.5


def stamp(image, origin, right, up, width):
    """Read a picture as height over a plane: 1 on the drawing, 0 off it.

    image is rows from top to bottom. origin is the middle of the picture,
    which is projected straight along right x up.
    """
    img = np.asarray(image, np.float32)
    rows, cols = img.shape
    height = width * rows / cols
    o, r, u = (np.array(k, float) for k in (origin, right, up))

    def height_at(x, y, z):
        a = ((x - o[0]) * r[0] + (y - o[1]) * r[1] + (z - o[2]) * r[2]) / width + 0.5
        b = 0.5 - ((x - o[0]) * u[0] + (y - o[1]) * u[1] + (z - o[2]) * u[2]) / height
        a, b = np.broadcast_arrays(a, b)
        i, j = b * rows - 0.5, a * cols - 0.5
        i0, j0 = np.floor(i).astype(int), np.floor(j).astype(int)
        fi, fj = i - i0, j - j0
        padded = np.pad(img, 1)
        i0, j0 = np.clip(i0 + 1, 0, rows), np.clip(j0 + 1, 0, cols)
        v = (padded[i0, j0] * (1 - fj) + padded[i0, j0 + 1] * fj) * (1 - fi)
        v = v + (padded[i0 + 1, j0] * (1 - fj) + padded[i0 + 1, j0 + 1] * fj) * fi
        return np.where((a > 0) & (a < 1) & (b > 0) & (b < 1), v, 0)

    return height_at

"""Fit a rigid add-on to the parts that carry it. Shared by hair.py and clothes.py.

Blender only. An add-on is tried coming off in one piece along each way it is
given and as two halves, and the way that hooks behind its carrier least wins.
What still catches is trimmed, pegs go where the carrier is thick enough, and
every result is measured.
"""

from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from meshkit import (  # noqa: E402
    boolean, copy, cyl, discard, drop_slivers, fat, frame, grow, half, inside, islands, measure, points, room, tree, volume,
)

SCRAP = 5.0  # mm3, too little to print and glue on its own
PEG_WALL = 0.7  # least material around a peg hole, mm
THIN = 0.8  # an add-on thinner than this is hard to print
STEP = 0.25  # travel between checks when a piece is pulled off, mm


def thickness(piece):
    """Wall thickness of the piece at a spread of points: the thin tenth and the median."""
    own, polys = tree(piece), piece.data.polygons
    found = []
    for i in range(0, len(polys), max(1, len(polys) // 1500)):
        q, nor = polys[i].center, polys[i].normal
        hit = own.ray_cast(q - nor * 0.02, -nor)
        if hit[0] is not None:
            found.append(hit[3] + 0.02)
    return (round(float(np.percentile(found, 10)), 2), round(float(np.median(found)), 2)) if found else (0.0, 0.0)


class Fitter:
    """Fits add-on pieces onto carriers, which are changed in place by peg holes.

    around holds other parts of the figure a piece must also clear on its way off.
    """

    def __init__(self, carriers, around=None):
        self.carriers = carriers
        self.around = dict(around or {})
        self.changed = set()
        self.refresh()

    def refresh(self):
        self.skull = {k: tree(o) for k, o in self.carriers.items()}
        self.way_out = {k: (tree(o), o) for k, o in list(self.carriers.items()) + list(self.around.items())}

    def caught(self, points, d):
        """How many of these points on the add-on have something behind them along d."""
        count = 0
        for q in points:
            for bvh, _ in self.way_out.values():
                hit = bvh.ray_cast(q + d * 0.05, d)
                if hit[0] is not None and inside(bvh, hit[0] + d * 0.3):
                    count += 1
                    break
        return count

    def travel(self, v, d):
        return max((points(o) @ d).max() for o in self.carriers.values()) - (v @ d).min()

    def slides(self, piece, d):
        """True when the piece can be pulled along d without catching.

        Contact shallower than 0.1 mm is below what a printer holds and is let pass.
        """
        v = points(piece)
        faces = piece.data.polygons
        d = np.array(d)
        steps = int(max(self.travel(v, d), 0) / STEP) + 2
        # Every position trim() cuts between for the first 4 mm, then every fourth.
        for i in [i for i in range(1, steps) if i <= 16 or i % 4 == 0]:
            at = v + d * ((i - 0.5) * STEP)
            moved = tree(piece, Matrix.Translation(Vector(d * ((i - 0.5) * STEP))))
            for bvh, o in self.way_out.values():
                pairs = moved.overlap(bvh)
                if not pairs:
                    continue
                if len(pairs) > 2000:
                    return False  # far more than a graze
                for q in {x for a, _ in pairs for x in faces[a].vertices}:
                    if inside(bvh, at[q]) and bvh.find_nearest(at[q].tolist())[3] > 0.1:
                        return False
                polys, verts = o.data.polygons, o.data.vertices
                for q in {x for _, b in pairs for x in polys[b].vertices}:
                    if inside(moved, verts[q].co) and moved.find_nearest(verts[q].co)[3] > 0.1:
                        return False
        return True

    def trim(self, piece, d):
        """Cut away whatever hooks behind the carrier along d. Returns mm3 removed."""
        before = abs(volume(piece))
        d = np.array(d)
        for i in range(1, int(max(self.travel(points(piece), d), 0) / STEP) + 2):
            for o in self.carriers.values():
                # A touch fatter than the carrier, to cover the travel between two cuts.
                boolean(piece, fat(o, 0.1, Matrix.Translation(Vector(-d * (i * STEP)))), "DIFFERENCE")
        return before - abs(volume(piece))

    def peg_sites(self, piece, d):
        """Places where a peg along d fits in a carrier under this piece."""
        own = tree(piece)
        a, b = frame((0, 0, 0), d).col[0].to_3d(), frame((0, 0, 0), d).col[1].to_3d()
        v = points(piece)
        lo_a, hi_a = (v @ np.array(a)).min(), (v @ np.array(a)).max()
        lo_b, hi_b = (v @ np.array(b)).min(), (v @ np.array(b)).max()
        far = float((v @ np.array(d)).max()) + 5

        def entry(i, j):
            start = a * i + b * j + d * far
            hits = [(bvh.ray_cast(start, -d), k) for k, bvh in self.skull.items()]
            hits = [(h, k) for h, k in hits if h[0] is not None]
            return min(hits, key=lambda x: x[0][3]) if hits else None

        for wide, deep in ((2.0, 2.5), (2.0, 1.8), (1.5, 2.5), (1.5, 1.8)):
            hole, found = wide / 2 + 0.05, []
            for i in np.arange(lo_a, hi_a, 0.5):
                for j in np.arange(lo_b, hi_b, 0.5):
                    e = entry(i, j)
                    if e is None or e[0][1].dot(d) < 0.8:
                        continue
                    (at, _, _, dist), k = e
                    # The add-on often floats a little off the surface: the peg may bridge 2.5 mm.
                    gap = 0.3
                    if not inside(own, at + d * gap):
                        under = own.ray_cast(at + d * 0.01, d)
                        if under[0] is None or under[3] > 2.5:
                            continue
                        gap = under[3] + 0.06
                    # Thick enough above the spot to hold the root of the peg.
                    roof = own.ray_cast(at + d * gap, d)
                    if roof[0] is None or roof[3] < 0.4:
                        continue
                    root = gap + min(0.7, roof[3] - 0.2)
                    # The same part, about level, all round the mouth of the hole.
                    rim = [entry(i + x, j + y) for x, y in ((hole + PEG_WALL, 0), (-hole - PEG_WALL, 0), (0, hole + PEG_WALL), (0, -hole - PEG_WALL))]
                    if any(r is None or r[1] != k or abs(r[0][3] - dist) > 1.0 for r in rim):
                        continue
                    # Material beside the hole, half way down and at the bottom, and under it.
                    probes = [at - d * (deep + 0.3)] + [
                        at - d * t + (a * x + b * y) * hole
                        for t in (deep / 2, deep) for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1))
                    ]
                    wall = min(room(self.skull[k], q) for q in probes)
                    if wall >= PEG_WALL:
                        found.append((wall, at, k, root, gap))
            if found:
                found.sort(key=lambda x: -x[0])
                sites = [found[0]]
                # A second peg as far from the first as the carrier allows.
                apart = [x for x in found if (x[1] - found[0][1]).length >= 4.0]
                if apart:
                    sites.append(max(apart, key=lambda x: (x[1] - found[0][1]).length))
                return wide, deep, sites
        return None, None, []

    def fit(self, blank, ways, splits, prefix, clear_of=()):
        """Turn one add-on solid into pegged pieces.

        ways maps a name to the direction a piece is pulled off. splits lists
        (way, opposite way, point): the add-on cut in two through the point.
        Returns the pieces, the ways scored, the way chosen, strands joined to
        a carrier and the volume left off.
        """
        v = points(blank)
        sample = [Vector(q) for q in v[:: max(1, len(v) // 3000)]]
        schemes = [dict(pieces=[w], caught=round(self.caught(sample, d) / len(sample), 4)) for w, d in ways.items()]
        for a, b, point in splits:
            side = [(q - point).dot(ways[a]) > 0 for q in sample]
            both = self.caught([q for q, x in zip(sample, side) if x], ways[a])
            both += self.caught([q for q, x in zip(sample, side) if not x], ways[b])
            schemes.append(dict(pieces=[a, b], caught=round(both / len(sample), 4), through=point))
        # A second piece has to earn its place: it must free 2% more of the add-on.
        scheme = min(schemes, key=lambda s: s["caught"] + 0.02 * (len(s["pieces"]) - 1))
        if len(scheme["pieces"]) == 1:
            blanks = [(blank, scheme["pieces"][0])]
        else:
            a, b = scheme["pieces"]
            cutter = half(frame(scheme["through"], ways[a]))
            first = boolean(copy(blank, "half"), cutter, "INTERSECT", keep=True)
            blanks = [(first, a), (boolean(blank, cutter, "DIFFERENCE"), b)]
        for s in schemes:
            s.pop("through", None)

        pieces, strands, fused, left_off = [], [], [], 0.0
        whole = sum(abs(volume(o)) for o, _ in blanks)
        for part, way in blanks:
            d = ways[way]
            trimmed = 0.0
            if len(part.data.polygons) and not self.slides(part, d):
                trimmed = self.trim(part, d)
            first = True
            for bit in islands(part):
                size = abs(volume(bit)) if len(bit.data.polygons) else 0.0
                if size < 0.5:
                    left_off += size
                    discard(bit)
                    continue
                wide, deep, sites = self.peg_sites(bit, d)
                if not sites and size < max(0.1 * whole, SCRAP):
                    strands.append((bit, size))
                    continue
                for _, at, k, root, _ in sites:
                    m = frame(at, -d)  # local Z runs into the carrier
                    boolean(bit, cyl(m, wide / 2, -root, deep, segments=32), "UNION")
                    # The hole starts outside the carrier, so a curved surface leaves no lip in the peg's way.
                    boolean(self.carriers[k], cyl(m, wide / 2 + 0.05, -root, deep + 0.3, segments=32), "DIFFERENCE")
                    self.changed.add(k)
                bit.name = bit.data.name = f"{prefix}_{len(pieces) + 1}"
                pieces.append(dict(
                    name=bit.name, object=bit, comes_off=way, direction=[round(x, 5) for x in d],
                    trimmed_mm3=round(trimmed, 2) if first else 0.0,
                    peg_mm=wide, peg_length_mm=deep,
                    pegs=[dict(at_mm=[round(x, 3) for x in at], into=k, wall_mm=round(w, 2), bridges_mm=round(max(g - 0.3, 0), 2)) for w, at, k, _, g in sites],
                ))
                first = False

        # A strand too slight to hold a peg is thickened into the carrier it
        # touches, and kept clear of the rest of the figure and of the pieces.
        for bit, size in strands:
            grow(bit, 0.3)
            for o in list(clear_of) + list(self.around.values()) + [x["object"] for x in pieces]:
                if tree(o).overlap(tree(bit)):
                    boolean(bit, fat(o, 0.2), "DIFFERENCE")
            touching = next((k for k, o in self.carriers.items() if tree(o).overlap(tree(bit))), None)
            if touching:
                boolean(self.carriers[touching], bit, "UNION")
                self.changed.add(touching)
                fused.append(dict(to=touching, volume_mm3=round(size, 2)))
            else:
                left_off += size
                discard(bit)
        for k in self.changed:
            drop_slivers(self.carriers[k])
        self.refresh()
        return pieces, schemes, scheme["pieces"], fused, left_off

    def finish(self, pieces, others, flags):
        """Measure the finished pieces. flags gathers what the maker should know."""
        self.refresh()
        for piece in pieces:
            o = piece["object"]
            drop_slivers(o)
            piece.update(measure(o))
            piece["slides_off"] = self.slides(o, Vector(piece["direction"]))
            piece["thin_tenth_mm"], piece["typical_mm"] = thickness(o)
            mine = tree(o)
            piece["clear_of_body"] = not any(mine.overlap(b) for b in others)
            if not piece["pegs"]:
                flags.setdefault("glue", []).append(o.name)
            elif len(piece["pegs"]) == 1 and piece["pegs"][0]["bridges_mm"] > 0.5:
                flags.setdefault("turn", []).append(o.name)
            if not piece["slides_off"]:
                flags.setdefault("catch", []).append(o.name)
            if piece["thin_tenth_mm"] < THIN:
                flags.setdefault("thin", []).append(f"{o.name} ({piece['thin_tenth_mm']} mm)")
            if piece["trimmed_mm3"] > 0.05 * piece["volume_mm3"]:
                flags.setdefault("trim", []).append(f"{o.name} ({piece['trimmed_mm3']} mm3)")


def say(flags, notes, what="carrier"):
    """Turn the flags gathered by finish() into one note per kind."""
    said = dict(
        glue="No room for a peg under these. They need glue or a friction fit: ",
        turn=f"These stand off the {what} on one peg and may turn on it: ",
        catch="These still catch when pulled off: ",
        thin="Thin in places. Thicken them or print them finely: ",
        trim=f"These lost material that hooked behind the {what}: ",
    )
    notes.extend(said[k] + ", ".join(v) for k, v in flags.items())

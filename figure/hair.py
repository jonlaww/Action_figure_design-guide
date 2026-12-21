"""Turn a character's hair into snap-on pieces for the head. Blender only.

  blender -b --factory-startup --python-exit-code 1 -P figure/hair.py -- private/hero

Run ingest.py with --addon and the name of the hair mesh or material first.
cut.py then keeps the hair apart from the body, and head.py builds a bare head.
This step reads head/head.blend (or cut/figure.blend when there is no head
step) and writes a new hair/ folder with the STLs, hair.blend and hair.json.

Nothing about the hairstyle is assumed. The step tries pulling the hair off
the back, the top and the front in one piece, and as a front and a back, and
takes the way that hooks behind the head least. Hair that would still catch is
trimmed until the piece slides off, pegs go where this head is thick enough
under this hair, and the head is tilted with the hair on to see what it costs.
"""

import argparse
import json
import math
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import numpy as np

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("folder", type=Path, help="Folder holding rig.json and cut/")
p.add_argument("--addon", help="Which add-on is the hair, when there are several")
p.add_argument("--bone", default="head", help="Bone that carries the head")
p.add_argument("--step", type=float, default=5.0, help="Sweep step in degrees")
args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
if not 1 <= args.step <= 30:
    p.error("Use a step of 1 to 30 degrees")
folder = args.folder.resolve()
rig = json.loads((folder / "rig.json").read_text())
joint = next((j for j in rig["joints"] if j["bone"] == args.bone), None)
if joint is None or not joint.get("cut"):
    raise ValueError(f"rig.json has no measured joint for the bone {args.bone}")
names = rig.get("addons", [])
if not names:
    raise ValueError("rig.json lists no add-ons. Run ingest.py with --addon and the hair's name")
name = args.addon or (names[0] if len(names) == 1 else next((k for k in names if "hair" in k.lower()), None))
if name not in names:
    raise ValueError(f"Say which add-on is the hair with --addon. This figure has: {names}")
out = folder / "hair"
if out.exists():
    raise FileExistsError(f"{out} already exists. Use a new folder or remove it")
head_json = folder / "head" / "head.json"
made_head = json.loads(head_json.read_text()) if head_json.exists() else None

PEG_WALL = 0.7  # least material around a peg hole, mm
THIN = 0.8  # hair thinner than this is hard to print
STEP = 0.25  # travel between checks when a piece is pulled off, mm
notes = []

bpy.ops.wm.open_mainfile(
    filepath=str(folder / ("head/head.blend" if made_head else "cut/figure.blend"))
)
scene = bpy.context.scene
every = {o.name: o for o in scene.objects if o.type == "MESH"}
if "addon_" + name not in every:
    raise ValueError(f"The cut figure has no add-on called {name}. Run cut.py again")
hair = every.pop("addon_" + name)
parts = {k: o for k, o in every.items() if not k.startswith("addon_")}
if made_head:
    carriers = {k: parts.pop(k) for k in ("head_back", "face")}
elif args.bone in parts:
    carriers = {args.bone: parts.pop(args.bone)}
else:
    raise ValueError(f"No part carries the hair. Run head.py, or cut a joint at {args.bone}")


def activate(o):
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o


def boolean(o, cutter, op, keep=False):
    activate(o)
    mod = o.modifiers.new("cut", "BOOLEAN")
    mod.operation, mod.object = op, cutter
    try:
        mod.solver = "MANIFOLD"
    except TypeError:
        mod.solver = "EXACT"
    bpy.ops.object.modifier_apply(modifier=mod.name)
    if not keep:
        bpy.data.objects.remove(cutter, do_unlink=True)
    return o


def solid(build, matrix):
    bm = bmesh.new()
    build(bm)
    bm.transform(matrix)
    me = bpy.data.meshes.new("tool")
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new("tool", me)
    scene.collection.objects.link(o)
    return o


def cyl(m, radius, z0, z1):
    return solid(
        lambda bm: bmesh.ops.create_cone(
            bm, cap_ends=True, segments=32, radius1=radius, radius2=radius, depth=z1 - z0
        ),
        m @ Matrix.Translation((0, 0, (z0 + z1) / 2)),
    )


def half(m):
    """Everything on the +Z side of a frame."""
    return solid(
        lambda bm: bmesh.ops.create_cube(bm, size=1),
        m @ Matrix.Translation((0, 0, 500)) @ Matrix.Diagonal((1000, 1000, 1000, 1)),
    )


def frame(origin, z):
    z = Vector(z).normalized()
    x = z.orthogonal().normalized()
    m = Matrix((x, z.cross(x), z)).transposed().to_4x4()
    m.translation = origin
    return m


def islands(o):
    """Split an object into its loose pieces, largest first."""
    before = set(scene.objects)
    activate(o)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="LOOSE")
    bpy.ops.object.mode_set(mode="OBJECT")
    bits = [o] + [x for x in scene.objects if x not in before]
    return sorted(bits, key=lambda x: -abs(volume(x)))


def copy(o, name):
    c = o.copy()
    c.data = o.data.copy()
    c.name = c.data.name = name
    scene.collection.objects.link(c)
    return c


def shape(o):
    return np.array([v.co for v in o.data.vertices]), [tuple(q.vertices) for q in o.data.polygons]


def tree(o, shift=None):
    v, faces = shape(o)
    return BVHTree.FromPolygons((v if shift is None else v + np.array(shift)).tolist(), faces)


def inside(bvh, q):
    """Ray parity test. True when q is inside the closed surface."""
    q, d, n = Vector(q), Vector((0.5377, 0.2691, 0.7990)), 0
    while True:
        hit = bvh.ray_cast(q, d)
        if hit[0] is None:
            return n % 2 == 1
        n += 1
        q = hit[0] + d * 1e-4


def room(bvh, q):
    """Distance from q to the surface, or 0 when q is outside."""
    return bvh.find_nearest(q)[3] if inside(bvh, q) else 0.0


def volume(o):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    v = bm.calc_volume(signed=True)
    bm.free()
    return v


def drop_slivers(o):
    """Remove shavings a cut leaves behind, under 0.5 mm3."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    seen, groups = set(), []
    for v in bm.verts:
        if v in seen:
            continue
        group, stack = set(), [v]
        while stack:
            x = stack.pop()
            if x not in group:
                group.add(x)
                stack.extend(e.other_vert(x) for e in x.link_edges)
        seen |= group
        groups.append(group)
    if len(groups) > 1:
        for group in groups:
            faces = {f for v in group for f in v.link_faces}
            if abs(sum(f.calc_center_median().dot(f.normal) * f.calc_area() for f in faces) / 3) < 0.5:
                bmesh.ops.delete(bm, geom=list(group), context="VERTS")
        bm.to_mesh(o.data)
    bm.free()


def measure(o):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    seen, loose = set(), 0
    for v in bm.verts:
        if v in seen:
            continue
        loose += 1
        stack = [v]
        while stack:
            x = stack.pop()
            if x not in seen:
                seen.add(x)
                stack.extend(e.other_vert(x) for e in x.link_edges)
    co = [v.co for v in bm.verts]
    result = dict(
        volume_mm3=round(bm.calc_volume(signed=True), 2),
        open_or_nonmanifold_edges=sum(not e.is_manifold for e in bm.edges),
        loose_parts=loose,
        size_mm=[round(max(c[i] for c in co) - min(c[i] for c in co), 2) for i in range(3)],
    )
    bm.free()
    return result


# The head's own directions: up the neck, the way the face looks, and across.
n = Vector(joint["cut"]["normal"]).normalized()
f = Vector(rig["forward"])
f = (f - n * f.dot(n)).normalized()
u = n.cross(f).normalized()
if made_head:
    pivot = Vector(made_head["pivot_mm"])
    split = pivot + f * 0.35 * made_head["ball_mm"] / 2
else:
    pivot = Vector(joint["position_mm"])
    split = pivot + n * 0.5 * joint["bone_length_mm"]
WAYS = {"back": -f, "top": n, "front": f}


def caught(points, d):
    """How many of these points on the hair have head behind them along d."""
    count = 0
    for q in points:
        for bvh in skull.values():
            hit = bvh.ray_cast(q + d * 0.05, d)
            if hit[0] is not None and inside(bvh, hit[0] + d * 0.3):
                count += 1
                break
    return count


def slides(piece, d):
    """True when the piece can be pulled along d without catching on the head.

    Contact shallower than 0.1 mm is below what a printer holds and is let pass.
    """
    v, faces = shape(piece)
    d = np.array(d)
    travel = max(max(c[0] @ d) for c in map(shape, carriers.values())) - (v @ d).min()
    for i in range(1, int(max(travel, 0) / STEP) + 2):
        # Half way between the positions trim() cuts at.
        at = v + d * ((i - 0.5) * STEP)
        moved = BVHTree.FromPolygons(at.tolist(), faces)
        for k, bvh in skull.items():
            pairs = moved.overlap(bvh)
            if not pairs:
                continue
            for q in {x for a, _ in pairs for x in faces[a]}:
                if inside(bvh, at[q]) and bvh.find_nearest(at[q].tolist())[3] > 0.1:
                    return False
            polys, verts = carriers[k].data.polygons, carriers[k].data.vertices
            for q in {x for _, b in pairs for x in polys[b].vertices}:
                if inside(moved, verts[q].co) and moved.find_nearest(verts[q].co)[3] > 0.1:
                    return False
    return True


def trim(piece, d):
    """Cut away whatever hooks behind the head along d. Returns mm3 removed."""
    before = abs(volume(piece))
    d = np.array(d)
    travel = max(max(c[0] @ d) for c in map(shape, carriers.values())) - (shape(piece)[0] @ d).min()
    for i in range(1, int(max(travel, 0) / STEP) + 2):
        for o in carriers.values():
            # A touch fatter than the head, to cover the travel between two cuts.
            ghost = copy(o, "ghost")
            for x in ghost.data.vertices:
                x.co = x.co + x.normal * 0.1 - Vector(d * (i * STEP))
            boolean(piece, ghost, "DIFFERENCE")
    return before - abs(volume(piece))


def peg_sites(piece, d):
    """Places where a peg along d fits in the head under this piece of hair."""
    own = tree(piece)
    a, b = frame((0, 0, 0), d).col[0].to_3d(), frame((0, 0, 0), d).col[1].to_3d()
    v = shape(piece)[0]
    lo_a, hi_a = (v @ np.array(a)).min(), (v @ np.array(a)).max()
    lo_b, hi_b = (v @ np.array(b)).min(), (v @ np.array(b)).max()
    far = float((v @ np.array(d)).max()) + 5

    def entry(i, j):
        start = a * i + b * j + d * far
        hits = [(bvh.ray_cast(start, -d), k) for k, bvh in skull.items()]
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
                # Hair over the spot, thick enough to hold the root of the peg.
                # Hair often floats a little off the scalp: the peg may bridge 2.5 mm.
                gap = 0.3
                if not inside(own, at + d * gap):
                    under = own.ray_cast(at + d * 0.01, d)
                    if under[0] is None or under[3] > 2.5:
                        continue
                    gap = under[3] + 0.06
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
                wall = min(room(skull[k], q) for q in probes)
                if wall >= PEG_WALL:
                    found.append((wall, at, k, root, gap))
        if found:
            found.sort(key=lambda x: -x[0])
            sites = [found[0]]
            # A second peg as far from the first as the head allows.
            apart = [x for x in found if (x[1] - found[0][1]).length >= 4.0]
            if apart:
                sites.append(max(apart, key=lambda x: (x[1] - found[0][1]).length))
            return wide, deep, sites
    return None, None, []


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


def swing(moving):
    """How far the head turns each way about its pivot before meeting the body."""
    shapes = [shape(o) for o in moving]
    centre = np.array(pivot)

    def touches(axis, degrees):
        rot = np.array(Matrix.Rotation(math.radians(degrees), 3, axis))
        for v, faces in shapes:
            moved = BVHTree.FromPolygons(((v - centre) @ rot.T + centre).tolist(), faces)
            if any(moved.overlap(b) for b in others.values()):
                return True
        return False

    if touches(u, 0):
        return None
    found = {}
    for label, axis, cap in (("nod", u, 90), ("tilt", f, 90), ("turn", n, 180)):
        reached = []
        for sign in (1, -1):
            angle = 0.0
            while angle + args.step <= cap and not touches(axis, sign * (angle + args.step)):
                angle += args.step
            reached.append(angle)
        found[label] = reached
    return found


others = {k: tree(o) for k, o in parts.items()}
bare = swing(list(carriers.values())) if others else None

# Score each way of taking the hair off by how much of it hooks behind the head.
skull = {k: tree(o) for k, o in carriers.items()}
v = shape(hair)[0]
sample = [Vector(q) for q in v[:: max(1, len(v) // 4000)]]
is_front = [(q - split).dot(f) > 0 for q in sample]
schemes = []
for way, d in WAYS.items():
    schemes.append(dict(pieces=[way], caught=round(caught(sample, d) / len(sample), 4)))
both = caught([q for q, x in zip(sample, is_front) if x], f) + caught([q for q, x in zip(sample, is_front) if not x], -f)
schemes.append(dict(pieces=["front", "back"], caught=round(both / len(sample), 4)))
# A second piece has to earn its place: it must free 2% more of the hair.
scheme = min(schemes, key=lambda s: s["caught"] + 0.02 * (len(s["pieces"]) - 1))
print("schemes", schemes, "->", scheme["pieces"], flush=True)

if len(scheme["pieces"]) == 1:
    blanks = [(hair, scheme["pieces"][0])]
else:
    cutter = half(frame(split, f))
    front = boolean(copy(hair, "front"), cutter, "INTERSECT", keep=True)
    blanks = [(front, "front"), (boolean(hair, cutter, "DIFFERENCE"), "back")]

pieces, strands, fused, left_off, changed = [], [], [], 0.0, set()
whole = sum(abs(volume(o)) for o, _ in blanks)
for blank, way in blanks:
    d = WAYS[way]
    trimmed = 0.0
    if len(blank.data.polygons) and not slides(blank, d):
        trimmed = trim(blank, d)
    first = True
    for bit in islands(blank):
        size = abs(volume(bit)) if len(bit.data.polygons) else 0.0
        if size < 0.5:
            left_off += size
            bpy.data.objects.remove(bit, do_unlink=True)
            continue
        wide, deep, sites = peg_sites(bit, d)
        if not sites and size < 0.1 * whole:
            strands.append((bit, size))
            continue
        for _, at, k, root, _ in sites:
            m = frame(at, -d)  # local Z runs into the head
            boolean(bit, cyl(m, wide / 2, -root, deep), "UNION")
            # The hole starts outside the head, so a curved scalp leaves no lip in the peg's way.
            boolean(carriers[k], cyl(m, wide / 2 + 0.05, -root, deep + 0.3), "DIFFERENCE")
            changed.add(k)
        bit.name = bit.data.name = f"hair_{len(pieces) + 1}"
        pieces.append(dict(
            name=bit.name, object=bit, comes_off=way, direction=[round(x, 5) for x in d],
            trimmed_mm3=round(trimmed, 2) if first else 0.0,
            peg_mm=wide, peg_length_mm=deep,
            pegs=[dict(at_mm=[round(x, 3) for x in at], into=k, wall_mm=round(w, 2), bridges_mm=round(max(g - 0.3, 0), 2)) for w, at, k, _, g in sites],
        ))
        first = False
if not pieces:
    raise ValueError("Nothing was left of the hair after it was fitted to the head")


def fat(o, by):
    ghost = copy(o, "ghost")
    for x in ghost.data.vertices:
        x.co = x.co + x.normal * by
    return ghost


# A strand too slight to hold a peg is thickened into the head it touches,
# and kept clear of the rest of the body and of the hair pieces.
for bit, size in strands:
    for x in bit.data.vertices:
        x.co = x.co + x.normal * 0.3
    for o in list(parts.values()) + [x["object"] for x in pieces]:
        if tree(o).overlap(tree(bit)):
            boolean(bit, fat(o, 0.2), "DIFFERENCE")
    touching = next((k for k, o in carriers.items() if tree(o).overlap(tree(bit))), None)
    if touching:
        boolean(carriers[touching], bit, "UNION")
        changed.add(touching)
        fused.append(dict(to=touching, volume_mm3=round(size, 2)))
    else:
        left_off += size
        bpy.data.objects.remove(bit, do_unlink=True)
if fused:
    notes.append(f"{len(fused)} strand(s) too slight for a peg were joined to the head")
if left_off >= 0.5:
    notes.append(f"{left_off:.1f} mm3 of loose hair that touches nothing was left off")

for k in changed:
    drop_slivers(carriers[k])
skull = {k: tree(o) for k, o in carriers.items()}
for piece in pieces:
    o = piece.pop("object")
    drop_slivers(o)
    piece["object_name"] = o.name
    piece.update(measure(o))
    piece["slides_off"] = slides(o, WAYS[piece["comes_off"]])
    piece["thin_tenth_mm"], piece["typical_mm"] = thickness(o)
    mine = tree(o)
    piece["clear_of_body"] = not any(mine.overlap(b) for b in others.values())
    if not piece["pegs"]:
        notes.append(f"{o.name} has no room for a peg under it. It needs glue")
    elif len(piece["pegs"]) == 1 and piece["pegs"][0]["bridges_mm"] > 0.5:
        notes.append(f"{o.name} stands off the head on one peg and may turn on it")
    if not piece["slides_off"]:
        notes.append(f"{o.name} still catches on the head when pulled off the {piece['comes_off']}")
    if piece["thin_tenth_mm"] < THIN:
        notes.append(f"{o.name} is {piece['thin_tenth_mm']} mm thick in places. Thicken the hair or print it finely")
    if piece["trimmed_mm3"] > 0.05 * piece["volume_mm3"]:
        notes.append(f"{o.name} lost {piece['trimmed_mm3']} mm3 that hooked behind the head")
objects = {x["object_name"]: scene.objects[x["object_name"]] for x in pieces}
if len(scheme["pieces"]) == 1 and len(carriers) == 2:
    notes.append("The hair spans the face and the back of the head. Take it off before the face")


dressed = swing(list(carriers.values()) + list(objects.values())) if others else None
lost = None
if bare and dressed:
    lost = {k: [a - b for a, b in zip(bare[k], dressed[k])] for k in bare}
    if not any(x for v in dressed.values() for x in v):
        notes.append("The hair rests against the body and holds the head still. Shorten it, lift it off the body or leave it off for posing")
    elif any(x > 0 for v in lost.values() for x in v):
        notes.append("The hair meets the body before the bare head would. See motion_lost_deg")
elif others and bare and not dressed:
    notes.append("The hair touches the body at rest")

head_report = {k: measure(o) for k, o in carriers.items()}
(out / "STL").mkdir(parents=True)
for k, o in list(objects.items()) + [(k, carriers[k]) for k in sorted(changed)]:
    activate(o)
    bpy.ops.wm.stl_export(filepath=str(out / "STL" / (k + ".stl")), export_selected_objects=True)
bpy.data.objects.remove(scene.objects["addon_" + name], do_unlink=True) if "addon_" + name in scene.objects else None
bpy.ops.wm.save_as_mainfile(filepath=str(out / "hair.blend"), compress=True)

for piece in pieces:
    del piece["object_name"]
summary = dict(
    source=rig["source"],
    addon=name,
    carried_by=sorted(carriers),
    ways_scored=schemes,
    way_chosen=scheme["pieces"],
    pieces=pieces,
    head_parts_changed=sorted(changed),
    strands_joined_to_head=fused,
    left_off_mm3=round(left_off, 2),
    closed=all(x["open_or_nonmanifold_edges"] == 0 for x in pieces + list(head_report.values())),
    single_piece=all(x["loose_parts"] == 1 for x in pieces + list(head_report.values())),
    all_slide_off=all(x["slides_off"] for x in pieces),
    clear_of_body=all(x["clear_of_body"] for x in pieces),
    swing_bare_deg=bare,
    swing_with_hair_deg=dressed,
    motion_lost_deg=lost,
    head_parts=head_report,
    notes=notes,
)
(out / "hair.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps({k: v for k, v in summary.items() if k != "head_parts"}, indent=2))

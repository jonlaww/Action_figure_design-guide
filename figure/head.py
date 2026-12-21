"""Turn the head of a cut figure into a snap-together assembly. Blender only.

  blender -b --factory-startup --python-exit-code 1 -P figure/head.py -- private/hero

Reads rig.json and cut/figure.blend from the folder and writes a new head/
folder with three STLs, head.blend and head.json:

  neck post   the part below the head, with a stalk and ball on top
  head back   the rear of the head, with the socket the ball snaps into
  face        the front of the head, on two pegs, so it can be swapped

Nothing about the head is assumed. The ball is sized from the room inside this
head, the split follows the way this character faces, and the pegs go wherever
this head is thick enough to hold them. Hair that is part of the character
stays with the half it sits on. Run cut.py with --skip head first, so the neck
keeps the head for this step to work on.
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import joints as lib  # noqa: E402

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("folder", type=Path, help="Folder holding rig.json and cut/")
p.add_argument("--bone", default="head", help="Bone that carries the head")
p.add_argument("--swing", type=float, default=30.0, help="Head tilt wanted each way, degrees")
p.add_argument("--step", type=float, default=5.0, help="Sweep step in degrees")
args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
if not 5 <= args.swing <= 60 or not 1 <= args.step <= 30:
    p.error("Use a swing of 5 to 60 degrees and a step of 1 to 30 degrees")
folder = args.folder.resolve()
rig = json.loads((folder / "rig.json").read_text())
joint = next((j for j in rig["joints"] if j["bone"] == args.bone), None)
if joint is None or not joint.get("cut"):
    raise ValueError(f"rig.json has no measured joint for the bone {args.bone}")
out = folder / "head"
if out.exists():
    raise FileExistsError(f"{out} already exists. Use a new folder or remove it")
BALLS = next(j for j in lib.LIBRARY if j.key == "ball").sizes

CLEAR = 0.1  # ball to socket, mm
GAP = 0.2  # between the underside of the head and the neck
WALL = 1.2  # least material left around the socket
PEG_WALL = 0.8  # least material around a peg
SNAP = 0.35  # the socket wraps this fraction of the ball radius past its middle
BIG = 1000.0
notes = []

bpy.ops.wm.open_mainfile(filepath=str(folder / "cut" / "figure.blend"))
scene = bpy.context.scene
parts = {o.name: o for o in scene.objects if o.type == "MESH" and not o.name.startswith("addon_")}
if args.bone in parts:
    raise ValueError(
        f"cut.py already built a joint at {args.bone}. Run it again with --skip {args.bone}"
    )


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


def cyl(m, radius, z0, z1, top=None, segments=64):
    """Cylinder or frustum along local Z. radius at z0, top radius at z1."""
    return solid(
        lambda bm: bmesh.ops.create_cone(
            bm, cap_ends=True, segments=segments, radius1=radius,
            radius2=radius if top is None else top, depth=z1 - z0,
        ),
        m @ Matrix.Translation((0, 0, (z0 + z1) / 2)),
    )


def ball(m, radius):
    return solid(
        lambda bm: bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=radius), m
    )


def half(m):
    """Everything on the +Z side of a frame."""
    return solid(
        lambda bm: bmesh.ops.create_cube(bm, size=1),
        m @ Matrix.Translation((0, 0, BIG / 2)) @ Matrix.Diagonal((BIG, BIG, BIG, 1)),
    )


def frame(origin, z, x=None):
    z = Vector(z).normalized()
    x = z.orthogonal() if x is None else Vector(x)
    x = (x - z * z.dot(x)).normalized()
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
    return sorted(bits, key=lambda x: -len(x.data.vertices))


def copy(o, name):
    c = o.copy()
    c.data = o.data.copy()
    c.name = c.data.name = name
    scene.collection.objects.link(c)
    return c


def tree(o):
    me = o.data
    return BVHTree.FromPolygons([v.co for v in me.vertices], [tuple(f.vertices) for f in me.polygons])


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


def drop_slivers(o):
    """Remove shavings under 0.5 mm3 and return the volume removed."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    seen, lost, groups = set(), 0.0, []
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
            vol = abs(sum(f.calc_center_median().dot(f.normal) * f.calc_area() for f in faces) / 3)
            if vol < 0.5:
                lost += vol
                bmesh.ops.delete(bm, geom=list(group), context="VERTS")
        bm.to_mesh(o.data)
    bm.free()
    return lost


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


# Where the head starts, which way is up the neck and which way the face looks.
cut = joint["cut"]
c, n = Vector(cut["centre_mm"]), Vector(cut["normal"]).normalized()
f = Vector(rig["forward"])
f = (f - n * f.dot(n)).normalized()
u = n.cross(f).normalized()
probe = Vector(joint["position_mm"]) + n * 0.5 * joint["bone_length_mm"]
host = next((k for k, o in parts.items() if inside(tree(o), probe)), None)
if host is None:
    raise ValueError("No cut part contains the head")

head = boolean(copy(parts[host], "head"), half(frame(c, n)), "INTERSECT")
below = islands(boolean(parts[host], half(frame(c, n)), "DIFFERENCE"))
neck = next((o for o in below if inside(tree(o), c - n * 0.3)), below[0])
# Hair that hangs below the neckline without touching the body goes with the head.
hanging = [o for o in below if o is not neck]
if hanging:
    notes.append(f"{len(hanging)} piece(s) hanging below the neckline kept with the head")
skull = tree(head)
for o in hanging:
    boolean(head, o, "UNION")
top = max((Vector(v.co) - c).dot(n) for v in head.data.vertices)

# The biggest library ball this head has room for, seated as low as it fits.
heights = [0.25 * i for i in range(1, int(top / 0.25))]
rooms = [room(skull, c + n * h) for h in heights]
best = max(rooms, default=0.0)
sizes = [d for d in sorted(BALLS, reverse=True) if d / 2 + CLEAR + WALL <= 0.8 * best]
if not sizes:
    raise ValueError(
        f"The head has {best:.1f} mm of room around its centre line, too little for a "
        f"{min(BALLS)} mm ball with a {WALL} mm wall"
    )
whole_head, whole_neck, base_notes = head, neck, notes
want = args.swing - args.step


def build(size):
    """Make the three parts around one ball size and measure the tilt."""
    head, neck = copy(whole_head, "head"), copy(whole_neck, "neck")
    notes = list(base_notes)
    r = size / 2
    lift = next(h for h, x in zip(heights, rooms) if x >= r + CLEAR + WALL)
    pivot = c + n * lift
    stalk = min(r / 2, cut["inscribed_mm"] / 2)
    if stalk < r / 2:
        notes.append(f"Stalk thinned to {2 * stalk:.1f} mm to stay inside the neck")
    if 2 * stalk < 2.0:
        notes.append(f"A {2 * stalk:.1f} mm stalk is fragile. Print it solid, lying down")

    # The head and neck meet on a sphere about the pivot, so the underside of the
    # head slides over a shallow dish in the neck instead of digging into it.
    down = frame(pivot, -n)
    dish = math.hypot(lift, 0.525 * cut["overall_mm"] + 0.2)
    boolean(head, boolean(copy(neck, "lens"), ball(down, dish - GAP), "INTERSECT"), "UNION")
    boolean(neck, ball(down, dish), "DIFFERENCE")

    # Seen from the pivot the top of the neck fills a cone. Tilting sweeps that
    # cone wider by the tilt angle, so clear that much from under the head,
    # whatever the shape of the jaw or hair there.
    wide = math.atan2(0.525 * cut["overall_mm"] + 0.2, lift) + math.radians(args.swing + 2)
    deep = 2 * dish
    relief = cyl(down, 0.01, 0, deep, top=deep * math.tan(min(wide, math.radians(80))))
    boolean(head, boolean(relief, ball(down, dish - GAP), "DIFFERENCE"), "DIFFERENCE")

    # Neck post: the stalk reaches down into the neck and carries the ball.
    depth = lift + min(3.0, 0.5 * cut["inscribed_mm"])
    boolean(neck, boolean(cyl(down, stalk, 0, depth), ball(down, r), "UNION"), "UNION")

    # Space in the head for the ball, and a cone so the stalk can swing.
    reach = dish + 1
    void = ball(down, r + CLEAR)
    flare = stalk + 0.25 + reach * math.tan(math.radians(args.swing))
    boolean(void, cyl(down, stalk + 0.25, 0, reach, top=flare), "UNION")
    boolean(head, void, "DIFFERENCE")

    # Split a little in front of the ball's middle: the back grips the ball and
    # the face comes away without letting go of it.
    split = pivot + f * SNAP * r
    front = frame(split, f, u)
    face = boolean(copy(head, "face"), half(front), "INTERSECT")
    back = boolean(head, half(front), "DIFFERENCE")
    # A strand cut loose by the split joins the half it still touches.
    (face, *loose_front), (back, *loose_back) = islands(face), islands(back)
    for bit in loose_front:
        boolean(back, bit, "UNION")
    for bit in loose_back:
        boolean(face, bit, "UNION")
    face.name = face.data.name = "face"
    back.name = back.data.name = "head_back"
    grip = r - math.sqrt(r * r - (SNAP * r) ** 2)


    def peg_sites(d, length):
        """Best place on each side of the ball for a peg across the split."""
        need = d / 2 + PEG_WALL
        found = {}
        span = int(2 * top)
        for i in range(-span, span + 1):
            for j in range(-span, span + 1):
                a, b = 0.5 * i, 0.5 * j
                q = split + u * a + n * b
                if abs(a) < 1.0 or (q - pivot).length < r + CLEAR + need:
                    continue
                # Clear of the cone the stalk swings through.
                below = (pivot - q).dot(n)
                if below > 0 and math.hypot(a, SNAP * r) < stalk + 0.25 + below * math.tan(math.radians(args.swing)) + need:
                    continue
                free = min(room(skull, q + f * t) for t in (-length - 0.3, -length / 2, 0, length / 2, length))
                if free < need:
                    continue
                side = 1 if a > 0 else -1
                # Prefer pegs far apart, then thick material.
                score = (abs(a), free)
                if side not in found or score > found[side][0]:
                    found[side] = (score, q)
        return [found[s][1] for s in sorted(found)]


    pegs, peg = [], None
    for d in (2.0, 1.5):
        pegs = peg_sites(d, 2.5)
        if len(pegs) == 2:
            peg = d
            break
    if peg is None:
        pegs = []
        notes.append("No room for two pegs across the split. The face needs glue or a clip")
    for q in pegs:
        m = frame(q, -f)  # local Z runs back into the head
        boolean(face, cyl(m, peg / 2, -0.5, 2.5, segments=32), "UNION")
        boolean(back, cyl(m, peg / 2 + 0.05, -0.1, 2.8, segments=32), "DIFFERENCE")

    neck.name = neck.data.name = host
    made = {"neck_post": neck, "head_back": back, "face": face}
    lost = {k: round(drop_slivers(o), 3) for k, o in made.items()}

    # Tilt the head on the ball until it meets the neck post.
    shape = {k: (np.array([v.co for v in o.data.vertices]), [tuple(q.vertices) for q in o.data.polygons]) for k, o in made.items()}
    post = BVHTree.FromPolygons(shape["neck_post"][0].tolist(), shape["neck_post"][1])


    def touches(axis, degrees):
        rot = np.array(Matrix.Rotation(math.radians(degrees), 3, axis))
        centre = np.array(pivot)
        for k in ("head_back", "face"):
            v, faces = shape[k]
            moved = (v - centre) @ rot.T + centre
            if BVHTree.FromPolygons(moved.tolist(), faces).overlap(post):
                return True
        return False


    swing = {}
    neutral = not touches(u, 0)
    if neutral:
        for name, axis, cap in (("nod", u, 90), ("tilt", f, 90), ("turn", n, 180)):
            reached = []
            for sign in (1, -1):
                angle = 0.0
                while angle + args.step <= cap and not touches(axis, sign * (angle + args.step)):
                    angle += args.step
                reached.append(angle)
            swing[name] = reached
    else:
        notes.append("The head touches the neck post at rest")
    tilt = min(swing["nod"] + swing["tilt"]) if swing else -1.0
    return locals()


# A big ball is stronger but sits higher in the head, which can cost tilt.
# Take the biggest ball that reaches the tilt wanted, else the best tilt.
chosen, tried = None, []
for d in sizes:
    trial = build(d)
    tried.append(dict(ball_mm=d, least_tilt_deg=trial["tilt"]))
    if chosen is None or trial["tilt"] > chosen["tilt"]:
        chosen, trial = trial, chosen
    for o in (trial or {}).get("made", {}).values():
        bpy.data.objects.remove(o, do_unlink=True)
    if chosen["tilt"] >= want:
        break
globals().update(chosen)
for o in (whole_head, whole_neck):
    bpy.data.objects.remove(o, do_unlink=True)
neck.name = neck.data.name = host
face.name = face.data.name = "face"
back.name = back.data.name = "head_back"

report = {k: measure(o) for k, o in made.items()}
(out / "STL").mkdir(parents=True)
for k, o in made.items():
    activate(o)
    bpy.ops.wm.stl_export(filepath=str(out / "STL" / (k + ".stl")), export_selected_objects=True)
bpy.ops.wm.save_as_mainfile(filepath=str(out / "head.blend"), compress=True)

summary = dict(
    source=rig["source"],
    replaces_part=host,
    ball_mm=size,
    stalk_mm=round(2 * stalk, 2),
    pivot_mm=[round(x, 3) for x in pivot],
    pivot_above_neck_cut_mm=round(lift, 2),
    room_at_pivot_mm=round(room(skull, pivot), 2),
    socket_wall_mm=round(room(skull, pivot) - r - CLEAR, 2),
    snap_interference_mm=round(grip, 3),
    split_normal=[round(x, 5) for x in f],
    peg_mm=peg,
    pegs_mm=[[round(x, 3) for x in q] for q in pegs],
    ball_sizes_tried=tried,
    design_swing_deg=args.swing,
    neutral_clear=neutral,
    measured_swing_deg=swing,
    meets_design=bool(swing) and all(min(swing[k]) >= want for k in ("nod", "tilt")),
    closed=all(v["open_or_nonmanifold_edges"] == 0 for v in report.values()),
    single_piece=all(v["loose_parts"] == 1 for v in report.values()),
    slivers_removed_mm3=lost,
    parts=report,
    notes=notes,
)
(out / "head.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps({k: v for k, v in summary.items() if k != "parts"}, indent=2))

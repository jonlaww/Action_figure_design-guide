"""Cut a planned character into jointed parts and measure the motion. Blender only.

  blender -b --factory-startup --python-exit-code 1 -P figure/cut.py -- \
      character.fbx private/hero

Reads rig.json and plan.json from the folder and writes a new cut/ folder with
one STL per part, figure.blend and cut.json. Never saves over the input.

Every interface is a surface of revolution about the pivot: a sphere for ball
joints, a cylinder for hinges and a plane for swivels. The parts slide on it,
so the surface is unchanged in the neutral pose apart from a clearance seam.
"""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from character import Character  # noqa: E402
import joints as lib  # noqa: E402

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("source", type=Path)
p.add_argument("folder", type=Path, help="Folder holding rig.json and plan.json")
p.add_argument("--voxel", type=float, default=0.4, help="Remesh size in mm")
p.add_argument("--step", type=float, default=5.0, help="Sweep step in degrees")
p.add_argument("--armature")
args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
if not 0.1 <= args.voxel <= 2 or not 1 <= args.step <= 30:
    p.error("Use a voxel of 0.1 to 2 mm and a step of 1 to 30 degrees")
folder = args.folder.resolve()
rig_data = json.loads((folder / "rig.json").read_text())
plan = {r["bone"]: r for r in json.loads((folder / "plan.json").read_text())["joints"]}
out = folder / "cut"
out.mkdir(exist_ok=False)
(out / "STL").mkdir()

ch = Character(args.source, rig_data["height_mm"], args.armature)
if ch.source.name != rig_data["source"]:
    raise ValueError("rig.json was made from " + rig_data["source"])
rig_joints = {j["bone"]: j for j in rig_data["joints"]}
forward = Vector(rig_data["forward"])

GAP = 0.2  # clearance between sliding surfaces, mm
WALL = 1.2
FAMILY = {
    "ball": "ball",
    "barbell": "ball",
    "hinge": "hinge",
    "double_hinge": "hinge",
    "swivel_hinge": "hinge",
    "swivel": "swivel",
}

scene = bpy.context.scene
kd = KDTree(len(ch.points))
for i, q in enumerate(ch.points):
    kd.insert(q, i)
kd.balance()

# One watertight solid at figure scale. Voxel remeshing unions overlapping
# shells and closes small holes, at the cost of detail below the voxel size.
mesh = bpy.data.meshes.new("body")
mesh.from_pydata(ch.points.tolist(), [], ch.faces)
mesh.update()
body = bpy.data.objects.new("body", mesh)
scene.collection.objects.link(body)
for o in list(scene.objects):
    if o is not body:
        bpy.data.objects.remove(o, do_unlink=True)


def activate(o):
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o


def boolean(o, cutter, op, keep=False):
    activate(o)
    mod = o.modifiers.new("cut", "BOOLEAN")
    mod.operation, mod.object = op, cutter
    try:
        # Guarantees closed output for closed input. Blender 4.5 and later.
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
            bm,
            cap_ends=True,
            segments=segments,
            radius1=radius,
            radius2=radius if top is None else top,
            depth=z1 - z0,
        ),
        m @ Matrix.Translation((0, 0, (z0 + z1) / 2)),
    )


def ball(m, radius):
    return solid(
        lambda bm: bmesh.ops.create_uvsphere(
            bm, u_segments=64, v_segments=32, radius=radius
        ),
        m,
    )


def box(m, lo, hi):
    lo, hi = Vector(lo), Vector(hi)
    size = hi - lo
    return solid(
        lambda bm: bmesh.ops.create_cube(bm, size=1),
        m @ Matrix.Translation((lo + hi) / 2) @ Matrix.Diagonal((*size, 1)),
    )


def frame(origin, z, x=None):
    z = Vector(z).normalized()
    x = z.orthogonal() if x is None else Vector(x)
    x = (x - z * z.dot(x)).normalized()
    m = Matrix((x, z.cross(x), z)).transposed().to_4x4()
    m.translation = origin
    return m


def islands(o):
    """Split an object into its loose parts and return them all."""
    before = set(scene.objects)
    activate(o)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="LOOSE")
    bpy.ops.object.mode_set(mode="OBJECT")
    return [o] + [x for x in scene.objects if x not in before]


def join(parts):
    if len(parts) > 1:
        bpy.ops.object.select_all(action="DESELECT")
        for o in parts:
            o.select_set(True)
        bpy.context.view_layer.objects.active = parts[0]
        bpy.ops.object.join()
    return parts[0]


def owner(o):
    """Segment that most of an island's surface came from."""
    verts = o.data.vertices
    votes = Counter(
        int(ch.labels[kd.find(verts[i].co)[1]])
        for i in range(0, len(verts), max(1, len(verts) // 300))
    )
    return ch.names[votes.most_common(1)[0][0]]


def measure(o):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    seen, loose = set(), 0
    for v in bm.verts:
        if v.index in seen:
            continue
        loose += 1
        stack = [v]
        seen.add(v.index)
        while stack:
            here = stack.pop()
            for e in here.link_edges:
                u = e.other_vert(here)
                if u.index not in seen:
                    seen.add(u.index)
                    stack.append(u)
    result = dict(
        volume_mm3=round(bm.calc_volume(signed=True), 2),
        open_or_nonmanifold_edges=sum(not e.is_manifold for e in bm.edges),
        loose_parts=loose,
        triangles=sum(len(f.verts) - 2 for f in bm.faces),
    )
    bm.free()
    return result


activate(body)
remesh = body.modifiers.new("solid", "REMESH")
remesh.mode, remesh.voxel_size, remesh.adaptivity = "VOXEL", args.voxel, 0
bpy.ops.object.modifier_apply(modifier=remesh.name)
whole = measure(body)
print("solid", whole, flush=True)


def depth(joint):
    d = 0
    while joint in ch.roles:
        joint = ch.parent_segment(joint)
        d += 1
    return d


order = sorted(ch.roles, key=lambda j: (depth(j), j))
kind_of = {
    j: FAMILY.get(plan[j]["joint"]) if j in plan and rig_joints[j]["cut"] else None
    for j in order
}
holder = {name: body for name in ch.names}  # segment -> object that contains it
built = {}  # joint -> dict(centre, reach, ...)
part_name = {body: "body"}
report = []


def adjacent(a, b):
    pa, pb = ch.parent_segment(a), ch.parent_segment(b)
    return pa == pb or pa == b or pb == a


def room(joint, centre):
    """Largest interface radius that keeps clear of neighbouring joints."""
    limit = 1e9
    if rig_joints[joint]["cut"]["side"] == "child":
        # Hinge ears reach this far into the child's own bone.
        limit = 0.8 * rig_joints[joint]["bone_length_mm"]
    for k in order:
        if k == joint or not adjacent(joint, k):
            continue
        if k in built:
            limit = min(limit, (centre - built[k]["centre"]).length - built[k]["reach"] - 1)
        elif kind_of[k] and order.index(k) > order.index(joint):
            other = Vector(rig_joints[k]["cut"]["centre_mm"])
            limit = min(limit, 0.5 * (centre - other).length)
    return limit


def hinge_axis(n):
    a = n.cross(forward)
    if a.length < 0.3:
        a = n.cross(Vector((0, 0, 1)))
    if a.length < 0.3:
        a = n.orthogonal()
    return a.normalized()


for joint in order:
    row = plan.get(joint, {})
    kind = kind_of[joint]
    entry = dict(bone=joint, role=ch.roles[joint], planned=row.get("joint", "none"))
    report.append(entry)
    if kind is None:
        entry.update(built="none", note="No joint planned or no outline")
        continue
    cut = rig_joints[joint]["cut"]
    c, n = Vector(cut["centre_mm"]), Vector(cut["normal"]).normalized()
    radius = cut["overall_mm"] / 2
    size = row["size_mm"]
    mz = frame(c, n)
    fallback = False
    if kind != "swivel":
        want = min(row["swing_deg"], row["target_deg"] or row["swing_deg"])
        # The limbs meet a little early: allow for the seam and remesh growth.
        thick = radius + GAP + args.voxel / 2
        rho = max(1.06 * radius, thick / math.cos(math.radians(want) / 2))
        rho = min(rho, room(joint, c))
        if rho < 1.06 * radius and "twist" in lib.ROLES[ch.roles[joint]].needs:
            # A flat swivel needs no room along the limb.
            kind, size = "swivel", max(d for d in (3, 4, 5) if d <= max(3, size))
            fallback = True
        elif rho < 1.06 * radius:
            entry.update(built="none", note="A neighbouring joint is too close")
            kind_of[joint] = None
            continue
        else:
            reach = rho + GAP
            design = math.degrees(2 * math.acos(min(1, thick / rho)))
    if kind == "swivel":
        reach, design = 1.5 * size + 0.4, 180.0
        tool = cyl(mz, 1.25 * radius + 0.5, -GAP / 2, GAP / 2)
    else:
        far = rho + GAP + 1
        if kind == "ball":
            # Half a spherical shell on the parent side. The child keeps the dome.
            tool = boolean(ball(mz, rho + GAP), ball(mz, rho), "DIFFERENCE")
            boolean(tool, box(mz, (-far, -far, -far), (far, far, 0.013)), "INTERSECT")
        else:
            a = hinge_axis(n)
            mh = frame(c, a, n)  # local Z is the pin, local X points to the child
            width = min(max(0.34 * cut["inscribed_mm"], 1.6), cut["inscribed_mm"] - 2 * (WALL + GAP))
            half, span = width / 2, radius + 2

            def tube(z0, z1, x0, x1):
                t = boolean(
                    cyl(mh, rho + GAP, z0, z1), cyl(mh, rho, z0 - 1, z1 + 1), "DIFFERENCE"
                )
                return boolean(t, box(mh, (x0, -far, z0 - 2), (x1, far, z1 + 2)), "INTERSECT")

            # Tongue for the child inside the slab, ears for the parent outside it,
            # thin walls between them. Overlaps avoid coincident faces.
            tool = tube(-half - 0.6 * GAP, half + 0.6 * GAP, -far, 0.05)
            for s in (1, -1):
                z = sorted((s * (half + 0.4 * GAP), s * span))
                boolean(tool, tube(z[0], z[1], -0.05, far), "UNION")
                z = sorted((s * half, s * (half + GAP)))
                boolean(tool, cyl(mh, rho + GAP / 2, z[0], z[1]), "UNION")

    source = holder[ch.parent_segment(joint)]
    trial = source.copy()
    trial.data = source.data.copy()
    scene.collection.objects.link(trial)
    boolean(trial, tool, "DIFFERENCE")
    sub = ch.subtree(joint)
    pieces = islands(trial)
    child = [o for o in pieces if owner(o) in sub]
    parent = [o for o in pieces if o not in child]
    if not child or not parent:
        for o in pieces:
            bpy.data.objects.remove(o, do_unlink=True)
        entry.update(built="none", note="The cut did not separate the limb")
        kind_of[joint] = None
        continue
    child, parent = join(child), join(parent)
    for name, o in list(holder.items()):
        if o is source:
            holder[name] = child if name in sub else parent
    part_name[child], part_name[parent] = joint, part_name.pop(source)
    bpy.data.objects.remove(source, do_unlink=True)

    if kind == "swivel":
        length = 1.5 * size
        boolean(child, cyl(mz, size / 2, -length, 1.0), "UNION")
        boolean(parent, cyl(mz, size / 2 + 0.1, -length - 0.4, 0.5), "DIFFERENCE")
        axes = [n]
        entry.update(peg_mm=size, peg_length_mm=length)
    elif kind == "ball":
        rb, rs = size / 2, size / 4
        stalk = boolean(cyl(mz, rs, -(rho + GAP + 1), 0.37 * rb), ball(mz, rb), "UNION")
        boolean(parent, stalk, "UNION")
        # Socket in the dome, a flared opening for the stalk, and two hidden
        # slits so the dome can spread over the ball.
        tip = rs + 0.25
        void = ball(mz, rb + 0.05)
        flare = tip + (rho + 1) * math.tan(math.radians(design))
        boolean(void, cyl(mz, flare, -(rho + 1), 0.017, top=tip), "UNION")
        for k, (lo, hi) in enumerate((((-0.4, -far), (0.4, far)), ((-far, -0.4), (far, 0.4)))):
            boolean(void, box(mz, (*lo, -far - k), (*hi, 0.031 + 0.01 * k)), "UNION")
        boolean(child, void, "DIFFERENCE")
        axes = [hinge_axis(n), n.cross(hinge_axis(n)).normalized()]
        entry.update(ball_mm=size, dome_wall_mm=round(rho - rb, 2))
    else:
        reach_z = span + 1
        boolean(child, cyl(mh, (size + 0.2) / 2, -reach_z, reach_z, segments=32), "DIFFERENCE")
        boolean(parent, cyl(mh, (size + 0.05) / 2, -reach_z, reach_z, segments=32), "DIFFERENCE")
        axes = [a]
        entry.update(pin_mm=size, tongue_mm=round(width, 2))
    built[joint] = dict(centre=c, reach=reach, axes=axes, design=design, kind=kind)
    entry.update(
        built=kind,
        centre_mm=[round(x, 3) for x in c],
        axes=[[round(x, 5) for x in v] for v in axes],
        design_swing_deg=round(design, 1),
        note=(
            f"{row['joint']} built as swivel: a neighbouring joint is too close"
            if fallback
            else "" if row["joint"] == kind else f"{row['joint']} built as {kind}"
        ),
    )
    print(joint, kind, round(design, 1), flush=True)

for o, name in part_name.items():
    o.name = o.data.name = name
parts = {name: o for o, name in part_name.items()}
part_of = {seg: part_name[o] for seg, o in holder.items()}  # segment -> part name

# Sweep each joint until a moving part touches a fixed one.
shape = {}
for name, o in parts.items():
    me = o.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    shape[name] = (co.reshape(-1, 3), [tuple(f.vertices) for f in me.polygons])
static = {k: BVHTree.FromPolygons(v.tolist(), f) for k, (v, f) in shape.items()}


def blocker(moving, fixed, c, axis, degrees):
    """Name of the first fixed part a rotated moving part touches, or None."""
    rot = np.array(Matrix.Rotation(math.radians(degrees), 3, axis))
    c = np.array(c)
    for m in moving:
        v, f = shape[m]
        tree = BVHTree.FromPolygons(((v - c) @ rot.T + c).tolist(), f)
        for k in fixed:
            if tree.overlap(static[k]):
                return k
    return None


for entry in report:
    j = built.get(entry["bone"])
    if not j:
        continue
    moving = sorted(k for k in ch.subtree(entry["bone"]) if k in parts)
    fixed = [k for k in parts if k not in moving]
    entry["neutral_clear"] = blocker(moving, fixed, j["centre"], j["axes"][0], 0) is None
    if not entry["neutral_clear"]:
        entry["measured_swing_deg"] = None
        continue
    step = 15 if j["kind"] == "swivel" else args.step
    cap = 180 if j["kind"] == "swivel" else min(180, j["design"] + 30)
    need = min(cap, entry["design_swing_deg"]) - step
    mate = part_of[ch.parent_segment(entry["bone"])]
    reached, stops, meets = [], [], True
    for axis in j["axes"]:
        for sign in (1, -1):
            angle, hit = 0.0, None
            while angle + step <= cap:
                hit = blocker(moving, fixed, j["centre"], axis, sign * (angle + step))
                if hit:
                    break
                angle += step
            reached.append(angle)
            stops.append(hit)
            # Running into another limb is a limit of the body, not of the joint.
            meets = meets and (angle >= need or hit not in (None, mate))
    entry.update(measured_swing_deg=reached, stopped_by=stops, meets_design=meets)
    print(entry["bone"], reached, stops, flush=True)

part_report = {}
for name, o in sorted(parts.items()):
    part_report[name] = measure(o)
    activate(o)
    bpy.ops.wm.stl_export(
        filepath=str(out / "STL" / (name + ".stl")), export_selected_objects=True
    )
bpy.ops.wm.save_as_mainfile(filepath=str(out / "figure.blend"), compress=True)

made = [e for e in report if e["built"] != "none"]
summary = dict(
    source=ch.source.name,
    height_mm=ch.height,
    voxel_mm=args.voxel,
    joints_planned=sum(r["joint"] in FAMILY for r in plan.values()),
    joints_built=len(made),
    joints_meeting_design=sum(bool(e.get("meets_design")) for e in made),
    neutral_collisions=sum(not e["neutral_clear"] for e in made),
    parts=len(parts),
    parts_expected=len(made) + 1,
    open_parts=[k for k, v in part_report.items() if v["open_or_nonmanifold_edges"]],
    parts_with_loose_pieces=[k for k, v in part_report.items() if v["loose_parts"] > 1],
    volume_retained=round(
        sum(v["volume_mm3"] for v in part_report.values()) / whole["volume_mm3"], 4
    ),
)
(out / "cut.json").write_text(
    json.dumps(dict(summary=summary, joints=report, parts=part_report), indent=2) + "\n"
)
print(json.dumps(summary, indent=2))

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
p.add_argument("--skip", action="append", default=[], metavar="BONE",
               help="Leave this joint uncut, for example --skip head before head.py")
args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
if not 0.1 <= args.voxel <= 2 or not 1 <= args.step <= 30:
    p.error("Use a voxel of 0.1 to 2 mm and a step of 1 to 30 degrees")
folder = args.folder.resolve()
rig_data = json.loads((folder / "rig.json").read_text())
plan = {r["bone"]: r for r in json.loads((folder / "plan.json").read_text())["joints"]}
out = folder / "cut"
out.mkdir(exist_ok=False)
(out / "STL").mkdir()

ch = Character(args.source, rig_data["height_mm"], args.armature, rig_data.get("addons", []))
if ch.source.name != rig_data["source"]:
    raise ValueError("rig.json was made from " + rig_data["source"])
rig_joints = {j["bone"]: j for j in rig_data["joints"]}
forward = Vector(rig_data["forward"])

GAP = 0.2  # clearance between sliding surfaces, mm
FIT = 0.2  # clearance between the body and a snap-on part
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
# The original surface, with the segment each face belongs to.
# Fanned into triangles so that a hit index maps straight to a label.
triangles = [(f[0], f[i], f[i + 1]) for f in ch.faces for i in range(1, len(f) - 1)]
surface = BVHTree.FromPolygons(ch.points.tolist(), triangles, all_triangles=True)
face_label = [Counter(int(ch.labels[i]) for i in t).most_common(1)[0][0] for t in triangles]

# One watertight solid at figure scale. Voxel remeshing unions overlapping
# shells and closes small holes, at the cost of detail below the voxel size.
def raw(name, faces):
    """Object made from some faces of the character, without unused points."""
    used = sorted({i for f in faces for i in f})
    slot = {v: i for i, v in enumerate(used)}
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(ch.points[used].tolist(), [], [[slot[i] for i in f] for f in faces])
    mesh.update()
    o = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(o)
    return o


for o in list(scene.objects):
    bpy.data.objects.remove(o, do_unlink=True)
body = raw("body", ch.faces)
holes_filled = 0
if ch.addons:
    # Characters often have no skin under the hair or clothes. Close the holes
    # an add-on covers, so the body is solid without it.
    cover = BVHTree.FromPolygons(ch.points.tolist(), [f for v in ch.addon_faces.values() for f in v])
    bm = bmesh.new()
    bm.from_mesh(body.data)
    todo = {e for e in bm.edges if e.is_boundary}
    while todo:
        loop, stack = set(), [todo.pop()]
        while stack:
            e = stack.pop()
            loop.add(e)
            for v in e.verts:
                for x in v.link_edges:
                    if x in todo:
                        todo.discard(x)
                        stack.append(x)
        if all(cover.find_nearest(v.co, 3.0)[0] is not None for e in loop for v in e.verts):
            holes_filled += len(bmesh.ops.holes_fill(bm, edges=list(loop), sides=0)["faces"]) > 0
    bm.to_mesh(body.data)
    bm.free()
shell = body.data.copy()  # the body surface before it is made solid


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


def in_subtree(o, sub):
    """True when most of an island's outer surface belongs to these segments.

    Each face votes with its area for the segment of the nearest original
    face. Faces made by a cut lie away from the original surface and do not
    vote, so dense joint geometry cannot outweigh the limb it sits in.
    """
    polys = o.data.polygons
    inside = outside = 0.0
    for i in range(0, len(polys), max(1, len(polys) // 3000)):
        hit = surface.find_nearest(polys[i].center, 2 * args.voxel)
        if hit[2] is None:
            continue
        if ch.names[face_label[hit[2]]] in sub:
            inside += polys[i].area
        else:
            outside += polys[i].area
    return inside > outside


def volume(o):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    v = bm.calc_volume(signed=True)
    bm.free()
    return v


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

# Each add-on is what it adds to the solid, held FIT clear of the body.
addons = {}
if ch.addons:
    grown = body.copy()
    grown.data = body.data.copy()
    scene.collection.objects.link(grown)
    for v in grown.data.vertices:
        v.co = v.co + v.normal * FIT
    for name in ch.addons:
        skin = bpy.data.objects.new("skin", shell.copy())
        scene.collection.objects.link(skin)
        extra = join([skin, raw("extra", ch.addon_faces[name])])
        activate(extra)
        mod = extra.modifiers.new("solid", "REMESH")
        mod.mode, mod.voxel_size, mod.adaptivity = "VOXEL", args.voxel, 0
        bpy.ops.object.modifier_apply(modifier=mod.name)
        boolean(extra, grown, "DIFFERENCE", keep=True)
        bits = islands(extra)
        keep = [o for o in bits if abs(volume(o)) >= 0.5]
        for o in bits:
            if o not in keep:
                bpy.data.objects.remove(o, do_unlink=True)
        if not keep:
            raise ValueError(f"The add-on {name} adds nothing outside the body")
        extra = join(keep)
        extra.name = extra.data.name = "addon_" + name
        addons[name] = extra
        print("addon", name, measure(extra), flush=True)
    bpy.data.objects.remove(grown, do_unlink=True)


def depth(joint):
    d = 0
    while joint in ch.roles:
        joint = ch.parent_segment(joint)
        d += 1
    return d


order = sorted(ch.roles, key=lambda j: (depth(j), j))
kind_of = {
    j: FAMILY.get(plan[j]["joint"])
    if j in plan and rig_joints[j]["cut"] and j not in args.skip
    else None
    for j in order
}
holder = {name: body for name in ch.names}  # segment -> object that contains it
built = {}  # joint -> dict(centre, reach, ...)
part_name = {body: "body"}
report = []


def adjacent(a, b):
    pa, pb = ch.parent_segment(a), ch.parent_segment(b)
    return pa == pb or pa == b or pb == a


def twin(joint):
    """The mirrored joint beside this one, such as the other hip, or None."""
    for k in order:
        if (
            k != joint
            and kind_of[k]
            and ch.roles[k] == ch.roles[joint]
            and ch.parent_segment(k) == ch.parent_segment(joint)
        ):
            return k
    return None


def room(joint, centre, ignore=None):
    """Space around a joint: (radius free on all sides, depth free in the parent)."""
    around = toward_parent = 1e9
    if rig_joints[joint]["cut"]["side"] == "child":
        # Hinge ears reach this far into the child's own bone.
        around = 0.8 * rig_joints[joint]["bone_length_mm"]
    mine = ch.parent_segment(joint)
    for k in order:
        if k == joint or k == ignore or not adjacent(joint, k):
            continue
        below = k == mine  # this joint sits on k's child side
        beside = ch.parent_segment(k) == mine
        if k in built:
            other = built[k]
            gap = (centre - other["centre"]).length - 0.25
            free = gap - other["reach_child" if below else "reach_parent"]
            if beside and ch.roles[k] == ch.roles[joint]:
                free = min(free, 0.5 * gap - GAP)  # mirror pairs share evenly
        elif kind_of[k] and order.index(k) > order.index(joint):
            # Share the space evenly with a neighbour that is still to be cut.
            other = Vector(rig_joints[k]["cut"]["centre_mm"])
            free = 0.5 * ((centre - other).length - 0.25) - GAP
        else:
            continue
        around = min(around, free)
        if below or beside:
            toward_parent = min(toward_parent, free)
    return around, toward_parent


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
        entry.update(
            built="none",
            note="Skipped on request" if joint in args.skip else "No joint planned or no outline",
        )
        continue
    cut = rig_joints[joint]["cut"]
    c, n = Vector(cut["centre_mm"]), Vector(cut["normal"]).normalized()
    radius = cut["overall_mm"] / 2
    size = row["size_mm"]
    mz = frame(c, n)
    planned_kind = kind
    attempts = [kind]
    if kind != "swivel" and "twist" in lib.ROLES[ch.roles[joint]].needs:
        attempts.append("swivel")  # a flat swivel needs no room along the limb
    tool = None
    for kind in attempts:
        if kind == "swivel":
            if kind != planned_kind:
                size = max(d for d in (3, 4, 5) if d <= max(3, size))
            # The peg may not reach into a neighbouring joint.
            length = min(1.5 * size, room(joint, c)[1] - 0.9)
            if length < 1.5:
                continue
            reach, design = (1.25, length + 0.4), 180.0
            tool = cyl(mz, 1.25 * radius + 0.5, -GAP / 2, GAP / 2)
            break
        want = min(row["swing_deg"], row["target_deg"] or row["swing_deg"])
        # The limbs meet a little early: allow for the seam and remesh growth.
        thick = radius + GAP + args.voxel / 2
        rho = max(1.06 * radius, thick / math.cos(math.radians(want) / 2))
        ignore, span = None, radius + 2
        if kind == "hinge":
            a = hinge_axis(n)
            other = twin(joint)
            if other:
                # Two hinges on one pin line, like the hips, only need to stay
                # out of each other along the pin.
                d = Vector(rig_joints[other]["cut"]["centre_mm"]) - c
                along = abs(d.dot(a))
                ear = 0.5 * 0.34 * cut["inscribed_mm"] + GAP + WALL  # tongue, gap, one wall
                if along > 0.9 * d.length and 0.5 * along - 0.1 >= ear:
                    span, ignore = min(span, 0.5 * along - 0.1), other
        rho = min(rho, room(joint, c, ignore)[0])
        if rho < 1.06 * radius:
            continue
        reach = (rho + GAP, rho + GAP)
        design = math.degrees(2 * math.acos(min(1, thick / rho)))
        far = rho + GAP + 1
        if kind == "ball":
            # Half a spherical shell on the parent side. The child keeps the dome.
            tool = boolean(ball(mz, rho + GAP), ball(mz, rho), "DIFFERENCE")
            boolean(tool, box(mz, (-far, -far, -far), (far, far, 0.013)), "INTERSECT")
        else:
            mh = frame(c, a, n)  # local Z is the pin, local X points to the child
            width = min(max(0.34 * cut["inscribed_mm"], 1.6), cut["inscribed_mm"] - 2 * (WALL + GAP))
            half = width / 2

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
        break
    if tool is None:
        entry.update(built="none", note="A neighbouring joint is too close")
        kind_of[joint] = None
        continue

    source = holder[ch.parent_segment(joint)]
    trial = source.copy()
    trial.data = source.data.copy()
    scene.collection.objects.link(trial)
    boolean(trial, tool, "DIFFERENCE")
    sub = ch.subtree(joint)
    pieces = islands(trial)
    # Slivers shaved off by a cut are waste, not parts.
    for o in [o for o in pieces if abs(volume(o)) < 0.5]:
        pieces.remove(o)
        bpy.data.objects.remove(o, do_unlink=True)
    child = [o for o in pieces if in_subtree(o, sub)]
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
        boolean(child, cyl(mz, size / 2, -length, 1.0), "UNION")
        boolean(parent, cyl(mz, size / 2 + 0.1, -length - 0.4, 0.5), "DIFFERENCE")
        axes = [n]
        entry.update(peg_mm=size, peg_length_mm=round(length, 2))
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
    built[joint] = dict(
        centre=c, reach_child=reach[0], reach_parent=reach[1], axes=axes, design=design, kind=kind
    )
    entry.update(
        built=kind,
        centre_mm=[round(x, 3) for x in c],
        axes=[[round(x, 5) for x in v] for v in axes],
        design_swing_deg=round(design, 1),
        note=(
            f"{row['joint']} built as swivel: a neighbouring joint is too close"
            if kind != planned_kind
            else "" if row["joint"] == kind else f"{row['joint']} built as {kind}"
        ),
    )
    print(joint, kind, round(design, 1), flush=True)

# Joint features can shave off slivers too. Drop them and say how much went.
for o in list(part_name):
    bits = islands(o)
    keep = [x for x in bits if abs(volume(x)) >= 0.5]
    for x in bits:
        if x not in keep:
            print("sliver", part_name[o], round(abs(volume(x)), 3), "mm3", flush=True)
            bpy.data.objects.remove(x, do_unlink=True)
    part_name[join(keep)] = part_name.pop(o)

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
addon_report = {}
for name, o in addons.items():
    addon_report[name] = measure(o)
    activate(o)
    bpy.ops.wm.stl_export(
        filepath=str(out / "STL" / (o.name + "_raw.stl")), export_selected_objects=True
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
    addons=addon_report,
    holes_closed_under_addons=holes_filled,
)
(out / "cut.json").write_text(
    json.dumps(dict(summary=summary, joints=report, parts=part_report), indent=2) + "\n"
)
print(json.dumps(summary, indent=2))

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
from meshkit import (  # noqa: E402
    activate, ball, boolean, box, copy, cyl, discard, frame, grow, islands, join, measure, open_edges, union_shells, volume,
)

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("source", type=Path)
p.add_argument("folder", type=Path, help="Folder holding rig.json and plan.json")
p.add_argument("--voxel", type=float, default=0.4, help="Remesh size in mm, when a remesh is needed")
p.add_argument("--surface", choices=("auto", "exact", "voxel"), default="auto",
               help="exact keeps the source surface and needs closed shells. voxel rebuilds it. "
                    "auto takes exact when it can")
p.add_argument("--step", type=float, default=5.0, help="Sweep step in degrees")
p.add_argument("--armature")
p.add_argument("--sheet", type=float, default=1.0,
               help="Thickness in mm given to an add-on modelled as a sheet with no inside")
p.add_argument("--skip", action="append", default=[], metavar="BONE",
               help="Leave this joint uncut, for example --skip head before head.py")
args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
if not 0.1 <= args.voxel <= 2 or not 1 <= args.step <= 30 or not 0.4 <= args.sheet <= 5:
    p.error("Use a voxel of 0.1 to 2 mm, a step of 1 to 30 degrees and a sheet of 0.4 to 5 mm")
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


def surface_of(o, sub):
    """Outer surface of a piece in mm2: (in these segments, in the others).

    Each face votes with its area for the segment of the nearest original
    face. Faces made by a cut lie away from the original surface and do not
    vote, so dense joint geometry cannot outweigh the limb it sits in.
    """
    polys = o.data.polygons
    inside = outside = 0.0
    step = max(1, len(polys) // 3000)
    for i in range(0, len(polys), step):
        hit = surface.find_nearest(polys[i].center, 2 * args.voxel)
        if hit[2] is None:
            continue
        if ch.names[face_label[hit[2]]] in sub:
            inside += step * polys[i].area
        else:
            outside += step * polys[i].area
    return inside, outside


def solidify(o, what):
    """One watertight solid from whatever the character is made of.

    Closed shells are joined as they are, so the printed surface is the source
    surface. Anything else is rebuilt from voxels, which closes small holes at
    the cost of detail, and then drawn back onto the source where it is near.
    """
    if args.surface != "voxel":
        found = union_shells(o)
        if found:
            discard(o)
            how[what] = "exact"
            return found
        if args.surface == "exact":
            raise ValueError(f"The {what} is not made of closed shells that overlap, so --surface exact cannot be used")
    how[what] = "voxel"
    source = BVHTree.FromPolygons([v.co for v in o.data.vertices], [tuple(f.vertices) for f in o.data.polygons])
    activate(o)
    mod = o.modifiers.new("solid", "REMESH")
    mod.mode, mod.voxel_size, mod.adaptivity = "VOXEL", args.voxel, 0
    bpy.ops.object.modifier_apply(modifier=mod.name)
    normals = [v.normal.copy() for v in o.data.vertices]
    for v, n in zip(o.data.vertices, normals):
        at, facing, _, _ = source.find_nearest(v.co, args.voxel)
        if at is not None and abs(facing.dot(n)) > 0.7:
            v.co = at
    o.data.update()
    return o


def deviation(o):
    """How far the source surface lies from the solid made of it, in mm."""
    solid = BVHTree.FromPolygons([v.co for v in o.data.vertices], [tuple(f.vertices) for f in o.data.polygons])
    found = []
    for i in range(0, len(shell.polygons), max(1, len(shell.polygons) // 20000)):
        q = shell.polygons[i].center
        at, facing, _, away = solid.find_nearest(q)
        # Shells buried inside others are not surface.
        if away < 1.0 or (q - at).dot(facing) > 0:
            found.append(away)
    return dict(zip(("typical", "p95", "worst"), (round(float(x), 4) for x in np.percentile(found, (50, 95, 100)))))


how = {}
body = solidify(body, "body")
off_source = deviation(body)
print("surface", how["body"], off_source, flush=True)
whole = measure(body)
print("solid", whole, flush=True)

# Each add-on is what it adds to the solid, held FIT clear of the body.
addons, thickened = {}, []
if ch.addons:
    grown = body.copy()
    grown.data = body.data.copy()
    scene.collection.objects.link(grown)
    grow(grown, FIT)
    for name in ch.addons:
        skin = bpy.data.objects.new("skin", shell.copy())
        scene.collection.objects.link(skin)
        sheet = raw("extra", ch.addon_faces[name])
        if open_edges(sheet):
            # Clothing is usually a surface with nothing behind it. Thicken it
            # towards the body so there is something to print.
            activate(sheet)
            mod = sheet.modifiers.new("thick", "SOLIDIFY")
            mod.thickness, mod.offset = args.sheet, -1
            bpy.ops.object.modifier_apply(modifier=mod.name)
            thickened.append(name)
        extra = join([skin, sheet])
        extra = solidify(extra, name)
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
body.name = body.data.name = "body"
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


def split(source, tool, sub):
    """Cut a copy of source. Returns the pieces of the child side and of the parent side.

    Both are empty when the cut did not free the limb: the parent may not keep
    much of the limb's surface.
    """
    trial = copy(source, source.name)
    boolean(trial, tool, "DIFFERENCE")
    sides, limb = ([], []), [0.0, 0.0]
    for o in islands(trial):
        if abs(volume(o)) < 0.5:
            discard(o)  # slivers shaved off by a cut are waste, not parts
        else:
            mine, other = surface_of(o, sub)
            side = 0 if mine > other else 1
            sides[side].append(o)
            limb[side] += mine
    if not sides[0] or not sides[1] or limb[1] > 0.3 * sum(limb):
        for o in sides[0] + sides[1]:
            discard(o)
        return [], []
    return sides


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
    attempts = [(kind, None, ())]
    if kind == "hinge":
        # The parent normally holds the tongue between two ears. On a sloping
        # shoulder that cuts the outer ear free, so try leaving it on the limb
        # with one ear on the body, then the pin turned a quarter, front to back.
        usual = hinge_axis(n)
        attempts = [(kind, usual, (1, -1)), (kind, usual, (1,)), (kind, usual, (-1,)),
                    (kind, n.cross(usual).normalized(), (1, -1))]
    if kind != "swivel" and "twist" in lib.ROLES[ch.roles[joint]].needs:
        attempts.append(("swivel", None, ()))  # a flat swivel needs no room along the limb
    source, sub = holder[ch.parent_segment(joint)], ch.subtree(joint)
    best, roomy, roomy_hinge = None, False, False
    for kind, a, ears in attempts:
        if kind == "swivel":
            if kind != planned_kind:
                size = max(d for d in (3, 4, 5) if d <= max(3, size))
            # The peg may not reach into a neighbouring joint.
            length = min(1.5 * size, room(joint, c)[1] - 0.9)
            if length < 1.5:
                continue
            reach, design = (1.25, length + 0.4), 180.0
            tool = cyl(mz, 1.25 * radius + 0.5, -GAP / 2, GAP / 2)
            mh = width = span = rho = None
        else:
            want = min(row["swing_deg"], row["target_deg"] or row["swing_deg"])
            # The limbs meet a little early: allow for the seam and remesh growth.
            thick = radius + GAP + (args.voxel / 2 if how["body"] == "voxel" else 0.05)
            rho = max(1.06 * radius, thick / math.cos(math.radians(want) / 2))
            ignore, span = None, radius + 2
            if kind == "hinge":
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
                tool = tube(
                    -half - 0.6 * GAP if -1 in ears else -span, half + 0.6 * GAP if 1 in ears else span, -far, 0.05
                )
                for s in ears:
                    z = sorted((s * (half + 0.4 * GAP), s * span))
                    boolean(tool, tube(z[0], z[1], -0.05, far), "UNION")
                    z = sorted((s * half, s * (half + GAP)))
                    boolean(tool, cyl(mh, rho + GAP / 2, z[0], z[1]), "UNION")
        roomy = True
        roomy_hinge = roomy_hinge or kind != "swivel"
        child, parent = split(source, tool, sub)
        if not child:
            continue
        loose = len(child) + len(parent) - 2
        if best and loose >= best["loose"]:
            for o in child + parent:
                discard(o)
            continue
        if best:
            for o in best["child"] + best["parent"]:
                discard(o)
        best = dict(kind=kind, a=a, ears=ears, mh=mh, width=width, span=span, rho=rho, size=size, reach=reach,
                    design=design, child=child, parent=parent, loose=loose)
        if kind == "swivel":
            best["length"] = length
        if not loose:
            break
    if best is None:
        entry.update(built="none", note="The cut did not separate the limb" if roomy
                     else "A neighbouring joint is too close")
        kind_of[joint] = None
        continue
    kind, a, ears, mh, width, span, rho, size, reach, design = (
        best[k] for k in ("kind", "a", "ears", "mh", "width", "span", "rho", "size", "reach", "design")
    )
    length = best.get("length")
    child, parent = best["child"], best["parent"]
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
            f"{row['joint']} built as swivel: " + (
                "a hinge there would cut a piece loose" if roomy_hinge else "a neighbouring joint is too close")
            if kind != planned_kind
            else "The pin runs front to back: the usual way cuts a piece loose"
            if kind == "hinge" and a.dot(usual) < 0.9
            else "Held from one side: a second ear would be cut loose"
            if len(ears) == 1
            else "" if row["joint"] == kind else f"{row['joint']} built as {kind}"
        ),
    )
    print(joint, kind, round(design, 1), flush=True)

# Joint features can shave off slivers too. Drop them and say how much went.
parts = {}  # part name -> object
part_of = {seg: part_name[o] for seg, o in holder.items()}  # segment -> part name
for o, name in part_name.items():
    bits = islands(o)
    keep = [x for x in bits if abs(volume(x)) >= 0.5]
    for x in [x for x in bits if x not in keep]:
        print("sliver", name, round(abs(volume(x)), 3), "mm3", flush=True)
        discard(x)
    parts[name] = join(keep)
for name, o in parts.items():
    o.name = o.data.name = name

# Sweep each joint until a moving part touches a fixed one.
shape = {}
for name, o in parts.items():
    me = o.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    shape[name] = (co.reshape(-1, 3), [tuple(f.vertices) for f in me.polygons])
reach_of = {k: (v.min(0), v.max(0)) for k, (v, f) in shape.items()}
static = {k: BVHTree.FromPolygons(v.tolist(), f) for k, (v, f) in shape.items()}


def blocker(moving, fixed, c, axis, degrees):
    """Name of the first fixed part a rotated moving part touches, or None."""
    rot = np.array(Matrix.Rotation(math.radians(degrees), 3, axis))
    c = np.array(c)
    for m in moving:
        v, f = shape[m]
        v = (v - c) @ rot.T + c
        lo, hi, tree = v.min(0), v.max(0), None
        for k in fixed:
            if (lo > reach_of[k][1]).any() or (hi < reach_of[k][0]).any():
                continue
            tree = tree or BVHTree.FromPolygons(v.tolist(), f)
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
    surface=how,
    surface_off_source_mm=off_source,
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
    addons_thickened_from_sheets=thickened,
)
(out / "cut.json").write_text(
    json.dumps(dict(summary=summary, joints=report, parts=part_report), indent=2) + "\n"
)
print(json.dumps(summary, indent=2))

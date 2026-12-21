"""Read a rigged character in Blender and write rig.json. Never saves the input.

Run inside Blender:
  blender -b --factory-startup --python-exit-code 1 -P figure/ingest.py -- \
      character.fbx private/hero --height 152

Accepts .blend, .fbx, .glb and .gltf. Uses the rest pose and the base meshes
before modifiers. Section diameters are estimates from one planar cut per joint.
"""

import argparse
import json
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roles  # noqa: E402

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("source", type=Path)
p.add_argument("output", type=Path)
p.add_argument("--height", type=float, default=152.0, help="Figure height in mm")
p.add_argument("--armature", help="Armature object name when the file has several")
p.add_argument("--inset", type=float, default=0.12, help="Cut position along bone")
args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
if not 20 <= args.height <= 2000 or not 0 <= args.inset <= 0.5:
    p.error("Use a height of 20 to 2000 mm and an inset of 0 to 0.5")
source = args.source.resolve()
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)

kind = source.suffix.lower()
if kind == ".blend":
    bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
else:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if kind == ".fbx":
        try:
            bpy.ops.import_scene.fbx(filepath=str(source))
        except (AttributeError, RuntimeError):
            bpy.ops.wm.fbx_import(filepath=str(source))
    elif kind in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(source))
    else:
        raise ValueError("Use a .blend, .fbx, .glb or .gltf file")
bpy.context.view_layer.update()

rigs = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
if args.armature:
    rigs = [o for o in rigs if o.name == args.armature]
if not rigs:
    raise ValueError("No armature found. This step needs a rigged character")
rig = max(rigs, key=lambda o: len(o.data.bones))
rig.data.pose_position = "REST"
bpy.context.view_layer.update()


def skinned(o):
    return o.type == "MESH" and (
        o.parent == rig
        or any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)
    )


meshes = [o for o in bpy.context.scene.objects if skinned(o)]
if not meshes:
    raise ValueError("No mesh is skinned to " + rig.name)

parents = {b.name: b.parent.name if b.parent else None for b in rig.data.bones}
joint_roles = roles.assign(parents)


def segment(bone):
    # Geometry follows the nearest ancestor that carries a joint.
    while bone is not None and bone not in joint_roles:
        bone = parents[bone]
    return bone or "body"


segment_of = {b: segment(b) for b in parents}
names = ["body"] + sorted(joint_roles)
index = {n: i for i, n in enumerate(names)}

points, labels, edges, mesh_report = [], [], [], []
offset = 0
for o in meshes:
    me = o.data
    world = np.array(o.matrix_world)
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
    groups = {g.index: g.name for g in o.vertex_groups if g.name in parents}
    lab = np.zeros(len(me.vertices), int)
    unweighted = 0
    for v in me.vertices:
        best, top = None, 0.0
        for g in v.groups:
            if g.group in groups and g.weight > top:
                best, top = groups[g.group], g.weight
        if best is None:
            unweighted += 1
        else:
            lab[v.index] = index[segment_of[best]]
    ed = np.empty(len(me.edges) * 2, int)
    me.edges.foreach_get("vertices", ed)
    # An edge used by other than two faces marks an open or non-manifold mesh.
    uses = np.zeros(len(me.edges), int)
    loops = np.empty(len(me.loops), int)
    me.loops.foreach_get("edge_index", loops)
    np.add.at(uses, loops, 1)
    points.append(co)
    labels.append(lab)
    edges.append(ed.reshape(-1, 2) + offset)
    offset += len(co)
    mesh_report.append(
        dict(
            name=o.name,
            vertices=len(co),
            unweighted_vertices=unweighted,
            open_or_nonmanifold_edges=int((uses != 2).sum()),
        )
    )
points = np.concatenate(points)
labels = np.concatenate(labels)
edges = np.concatenate(edges)

lo, hi = points.min(0), points.max(0)
if hi[2] - lo[2] <= 0:
    raise ValueError("Character has no height along Z")
scale = args.height / (hi[2] - lo[2])
origin = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
points = (points - origin) * scale
rig_world = np.array(rig.matrix_world)


def to_mm(v):
    return ((rig_world[:3, :3] @ np.array(v) + rig_world[:3, 3]) - origin) * scale


def section(point, normal, label):
    """Inscribed and overall diameter of one segment's outline on a plane."""
    d = (points - point) @ normal
    a, b = edges[:, 0], edges[:, 1]
    cut = (d[a] * d[b] < 0) & ((labels[a] == label) | (labels[b] == label))
    if cut.sum() < 3:
        return None
    a, b = a[cut], b[cut]
    t = d[a] / (d[a] - d[b])
    hit = points[a] + (points[b] - points[a]) * t[:, None]
    # Any two unit vectors perpendicular to the normal.
    e1 = np.cross(normal, [0, 0, 1] if abs(normal[2]) < 0.9 else [1, 0, 0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(normal, e1)
    uv = np.c_[(hit - point) @ e1, (hit - point) @ e2]
    centre = (uv.min(0) + uv.max(0)) / 2
    uv = uv - centre
    order = np.argsort(np.arctan2(uv[:, 1], uv[:, 0]))
    uv = uv[order]
    nxt = np.roll(uv, -1, axis=0)
    gap = np.arctan2(
        uv[:, 0] * nxt[:, 1] - uv[:, 1] * nxt[:, 0], (uv * nxt).sum(1)
    )
    if gap.max() >= np.pi * 0.95:
        # The outline does not wrap around the centre, so no diameter is defined.
        return None
    # Distance from the centre to each outline segment.
    seg = nxt - uv
    length = np.maximum((seg**2).sum(1), 1e-12)
    s = np.clip(-(uv * seg).sum(1) / length, 0, 1)
    near = np.linalg.norm(uv + seg * s[:, None], axis=1)
    return dict(
        inscribed_mm=round(float(2 * near.min()), 3),
        overall_mm=round(float(2 * np.linalg.norm(uv, axis=1).max()), 3),
        points=int(len(uv)),
    )


def limits(name):
    """Rotation limits in degrees from the rig, when the rigger set any."""
    pb = rig.pose.bones[name]
    found = {}
    for c in pb.constraints:
        if c.type == "LIMIT_ROTATION" and not c.mute:
            for k in "xyz":
                if getattr(c, "use_limit_" + k):
                    found[k] = [
                        round(float(np.degrees(getattr(c, "min_" + k))), 1),
                        round(float(np.degrees(getattr(c, "max_" + k))), 1),
                    ]
    for k in "xyz":
        if k not in found and getattr(pb, "use_ik_limit_" + k):
            found[k] = [
                round(float(np.degrees(getattr(pb, "ik_min_" + k))), 1),
                round(float(np.degrees(getattr(pb, "ik_max_" + k))), 1),
            ]
    return found


joints = []
for name in sorted(joint_roles):
    bone = rig.data.bones[name]
    head, tail = to_mm(bone.head_local), to_mm(bone.tail_local)
    length = float(np.linalg.norm(tail - head))
    if length <= 0:
        continue
    axis = (tail - head) / length
    cut = section(head + axis * length * args.inset, axis, index[name])
    joints.append(
        dict(
            bone=name,
            role=joint_roles[name],
            side=roles.side(name),
            parent_segment=segment(parents[name]),
            position_mm=[round(float(x), 3) for x in head],
            axis=[round(float(x), 5) for x in axis],
            bone_length_mm=round(length, 3),
            section=cut,
            rig_limits_deg=limits(name),
        )
    )

counts = np.bincount(labels, minlength=len(names))
report = dict(
    source=source.name,
    armature=rig.name,
    height_mm=args.height,
    mm_per_source_unit=round(float(scale), 6),
    extent_mm=[round(float(x), 3) for x in (hi - lo) * scale],
    meshes=mesh_report,
    segments={n: int(c) for n, c in zip(names, counts)},
    unmapped_bones=sorted(b for b in parents if b not in joint_roles),
    joints=joints,
)
(out / "rig.json").write_text(json.dumps(report, indent=2) + "\n")
print(f"{len(joints)} joints, {len(points)} vertices -> {out / 'rig.json'}")

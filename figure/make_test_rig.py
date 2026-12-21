"""Build a small rigged test character from cylinders. Blender only.

  blender -b --factory-startup --python-exit-code 1 -P figure/make_test_rig.py -- out.blend

Unreal-style bone names, metres, T-pose, 1.8 m tall. Each cylinder is weighted
fully to one bone, so every section diameter is known in advance. Add --hair
for a separate, lopsided hair mesh on the head: a cap, a fringe and a ponytail.
Add --open-scalp to leave the top of the head open under the hair, as many
game characters are. Add --coat for a separate coat modelled as open sheets:
a body that runs from the shoulders down over the hips, and two sleeves that
run past the elbows. Add --slope to let the arms slope down from the shoulders,
as in a relaxed A-pose.
"""

from pathlib import Path
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1 :]
out = Path(argv[0]).resolve()
bpy.ops.wm.read_factory_settings(use_empty=True)

# name, parent, head, tail, cylinder radius (None for no geometry)
BONES = [
    ("pelvis", None, (0, 0, 0.90), (0, 0, 1.05), 0.15),
    ("spine_01", "pelvis", (0, 0, 1.05), (0, 0, 1.25), 0.14),
    ("spine_02", "spine_01", (0, 0, 1.25), (0, 0, 1.50), 0.15),
    ("neck_01", "spine_02", (0, 0, 1.50), (0, 0, 1.58), 0.04),
    ("head", "neck_01", (0, 0, 1.58), (0, 0, 1.80), 0.10),
]
for s, k in (("l", 1), ("r", -1)):
    BONES += [
        ("clavicle_" + s, "spine_02", (0.03 * k, 0, 1.45), (0.2 * k, 0, 1.45), 0.05),
        ("upperarm_" + s, "clavicle_" + s, (0.2 * k, 0, 1.45), (0.48 * k, 0, 1.45), 0.045),
        ("lowerarm_" + s, "upperarm_" + s, (0.48 * k, 0, 1.45), (0.74 * k, 0, 1.45), 0.035),
        ("hand_" + s, "lowerarm_" + s, (0.74 * k, 0, 1.45), (0.84 * k, 0, 1.45), 0.03),
        ("thigh_" + s, "pelvis", (0.09 * k, 0, 0.90), (0.09 * k, 0, 0.50), 0.07),
        ("calf_" + s, "thigh_" + s, (0.09 * k, 0, 0.50), (0.09 * k, 0, 0.08), 0.05),
        ("foot_" + s, "calf_" + s, (0.09 * k, 0, 0.08), (0.09 * k, 0, 0.0), 0.04),
        ("ball_" + s, "foot_" + s, (0.09 * k, -0.1, 0.0), (0.09 * k, -0.18, 0.0), None),
    ]

if "--slope" in argv:
    # Turn both arms 60 degrees down about the shoulder.
    def lower(p):
        side = 1 if p[0] > 0 else -1
        reach = abs(p[0]) - 0.2
        return (side * (0.2 + 0.5 * reach), p[1], p[2] - 0.866 * reach)

    BONES = [
        (n, p, lower(h), lower(t), r) if n.split("_")[0] in ("upperarm", "lowerarm", "hand") else (n, p, h, t, r)
        for n, p, h, t, r in BONES
    ]

arm = bpy.data.armatures.new("Rig")
rig = bpy.data.objects.new("Rig", arm)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for name, parent, head, tail, _ in BONES:
    b = arm.edit_bones.new(name)
    b.head, b.tail = head, tail
    if parent:
        b.parent = arm.edit_bones[parent]
bpy.ops.object.mode_set(mode="OBJECT")
# A rig limit on the hips, so the planner has a requirement to read.
for s in "lr":
    limit = rig.pose.bones["thigh_" + s].constraints.new("LIMIT_ROTATION")
    limit.use_limit_x = limit.use_limit_z = True
    limit.min_x = limit.min_z = -0.5236
    limit.max_x = limit.max_z = 0.5236

parts = []
for name, _, head, tail, radius in BONES:
    if radius is None:
        continue
    a, b = Vector(head), Vector(tail)
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=32, radius=radius, depth=(b - a).length, location=(a + b) / 2
    )
    o = bpy.context.object
    o.rotation_euler = (b - a).to_track_quat("Z", "Y").to_euler()
    o.vertex_groups.new(name=name).add(range(len(o.data.vertices)), 1.0, "REPLACE")
    parts.append(o)
bpy.ops.object.select_all(action="DESELECT")
for o in parts:
    o.select_set(True)
bpy.context.view_layer.objects.active = parts[0]
bpy.ops.object.join()
body = bpy.context.object
body.name = "Body"
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
body.parent = rig
body.modifiers.new("Armature", "ARMATURE").object = rig
if "--open-scalp" in argv:
    top = [f.index for f in body.data.polygons if all(body.data.vertices[i].co.z > 1.799 for i in f.vertices)]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_mode(type="FACE")
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.object.mode_set(mode="OBJECT")
    for i in top:
        body.data.polygons[i].select = True
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.delete(type="ONLY_FACE")
    bpy.ops.object.mode_set(mode="OBJECT")
if "--hair" in argv:
    bits = []
    for kind, loc, scale in (
        ("sphere", (0, 0.02, 1.74), (0.125, 0.14, 0.10)),  # cap
        ("cube", (0.03, -0.10, 1.76), (0.07, 0.03, 0.035)),  # fringe, off centre
        ("sphere", (-0.02, 0.20, 1.66), (0.05, 0.06, 0.12)),  # ponytail, hangs below the chin
    ):
        if kind == "sphere":
            bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=1, location=loc)
        else:
            bpy.ops.mesh.primitive_cube_add(size=2, location=loc)
        bpy.context.object.scale = scale
        bits.append(bpy.context.object)
    bpy.ops.object.select_all(action="DESELECT")
    for o in bits:
        o.select_set(True)
    bpy.context.view_layer.objects.active = bits[0]
    bpy.ops.object.join()
    hair = bpy.context.object
    hair.name = "Hair"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    hair.vertex_groups.new(name="head").add(range(len(hair.data.vertices)), 1.0, "REPLACE")
    hair.parent = rig
    hair.modifiers.new("Armature", "ARMATURE").object = rig
if "--coat" in argv:
    bits = []
    for a, b, radius in (
        ((0, 0, 0.78), (0, 0, 1.49), 0.175),  # body of the coat, down over the hips
        ((0.16, 0, 1.45), (0.62, 0, 1.45), 0.06),  # sleeves, past the elbows at 0.48
        ((-0.16, 0, 1.45), (-0.62, 0, 1.45), 0.06),
    ):
        a, b = Vector(a), Vector(lower(b) if "--slope" in argv and b[0] else b)
        bpy.ops.mesh.primitive_cylinder_add(
            vertices=32, radius=radius, depth=(b - a).length, location=(a + b) / 2, end_fill_type="NOTHING"
        )
        bpy.context.object.rotation_euler = (b - a).to_track_quat("Z", "Y").to_euler()
        bits.append(bpy.context.object)
    bpy.ops.object.select_all(action="DESELECT")
    for o in bits:
        o.select_set(True)
    bpy.context.view_layer.objects.active = bits[0]
    bpy.ops.object.join()
    coat = bpy.context.object
    coat.name = "Coat"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    coat.vertex_groups.new(name="spine_02").add(range(len(coat.data.vertices)), 1.0, "REPLACE")
    coat.parent = rig
    coat.modifiers.new("Armature", "ARMATURE").object = rig
bpy.ops.wm.save_as_mainfile(filepath=str(out))

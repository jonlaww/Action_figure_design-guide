"""Build a rigged character from spec.json. Blender only.

  blender -b --factory-startup --python-exit-code 1 -P figure/make_body.py -- \
      private/hero/spec.json private/hero/body.blend

One Blender unit is one millimetre. Each segment is a loft of elliptical rings
weighted to one bone, with Unreal-style bone names, so the result goes straight
into ingest.py. The shapes are smooth placeholders for sculpting over.
"""

import json
import math
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from body import ring_axes  # noqa: E402

source, out = (Path(x).resolve() for x in sys.argv[sys.argv.index("--") + 1 :][:2])
if out.exists():
    raise FileExistsError(out)
spec = json.loads(source.read_text())
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 0.001
scene.unit_settings.length_unit = "MILLIMETERS"

arm = bpy.data.armatures.new("Rig")
rig = bpy.data.objects.new("Rig", arm)
scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for b in spec["bones"]:
    e = arm.edit_bones.new(b["name"])
    e.head, e.tail = b["head"], b["tail"]
    if b["parent"]:
        e.parent = arm.edit_bones[b["parent"]]
bpy.ops.object.mode_set(mode="OBJECT")

SIDES = 32
verts, faces, groups = [], [], {}
for seg in spec["segments"]:
    a, u, v = ring_axes(seg["start"], seg["end"])
    first = len(verts)
    for t, w, d in seg["rings"]:
        c = [p + (q - p) * t for p, q in zip(seg["start"], seg["end"])]
        for i in range(SIDES):
            ang = math.tau * i / SIDES
            x, y = math.cos(ang) * w / 2, math.sin(ang) * d / 2
            verts.append([c[k] + u[k] * x + v[k] * y for k in range(3)])
    n = len(seg["rings"])
    for r in range(n - 1):
        for i in range(SIDES):
            p, q = first + r * SIDES + i, first + r * SIDES + (i + 1) % SIDES
            faces.append((p, q, q + SIDES, p + SIDES))
    faces.append(tuple(reversed(range(first, first + SIDES))))
    faces.append(tuple(range(first + (n - 1) * SIDES, first + n * SIDES)))
    groups.setdefault(seg["bone"], []).extend(range(first, len(verts)))

mesh = bpy.data.meshes.new("Body")
mesh.from_pydata(verts, [], faces)
mesh.update()
body = bpy.data.objects.new("Body", mesh)
scene.collection.objects.link(body)
for bone, index in groups.items():
    body.vertex_groups.new(name=bone).add(index, 1.0, "REPLACE")
body.parent = rig
body.modifiers.new("Armature", "ARMATURE").object = rig
body["figure_spec"] = json.dumps(dict(body_type=spec["body_type"], reference=spec["reference"]))
bpy.ops.wm.save_as_mainfile(filepath=str(out))
print(f"{len(spec['bones'])} bones, {len(verts)} vertices -> {out}")

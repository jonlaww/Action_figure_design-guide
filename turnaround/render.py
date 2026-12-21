"""Render one scene from seven fixed directions. Never save over the input."""

import argparse
import json
from math import pi
from pathlib import Path
import sys

import bpy
from mathutils import Vector

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("output", type=Path)
p.add_argument("--obj", type=Path, help="Consensus OBJ in millimetres, Z up")
p.add_argument("--pixels", type=int, default=1200)
p.add_argument("--samples", type=int, default=8)
p.add_argument("--exclude", action="append", default=[], help="Mesh name prefix")
args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
if args.pixels < 128 or args.samples < 1:
    p.error("Use at least 128 pixels and one sample")
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)
if args.obj:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(
        filepath=str(args.obj.resolve()), forward_axis="NEGATIVE_Y", up_axis="Z"
    )
    bpy.context.scene.unit_settings.scale_length = 0.001
    world = bpy.data.worlds.new("Diffuse environment")
    world.color = (0.8, 0.8, 0.8)
    bpy.context.scene.world = world
scene = bpy.context.scene
mm = scene.unit_settings.scale_length * 1000
prefixes = tuple(args.exclude)
for obj in scene.objects:
    if obj.type == "MESH" and obj.name.startswith(prefixes):
        obj.hide_render = True
bpy.context.view_layer.update()
graph = bpy.context.evaluated_depsgraph_get()
lo = Vector((1e20,) * 3)
hi = -lo
count = 0
for obj in bpy.context.view_layer.objects:
    if obj.type != "MESH" or obj.hide_render or not obj.visible_get():
        continue
    evaluated = obj.evaluated_get(graph)
    for v in evaluated.data.vertices:
        q = evaluated.matrix_world @ v.co
        for k in range(3):
            lo[k] = min(lo[k], q[k])
            hi[k] = max(hi[k], q[k])
        count += 1
if not count or (hi - lo).length <= 0:
    raise ValueError("No visible mesh with nonzero extent")
center = (hi + lo) / 2
span = 1.06 * (hi - lo).length
scene.render.engine = "CYCLES"
scene.cycles.samples = args.samples
scene.cycles.use_denoising = False
scene.render.resolution_x = scene.render.resolution_y = args.pixels
scene.render.resolution_percentage = 100
scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1
scene.render.film_transparent = True
scene.render.use_border = False
scene.render.use_compositing = False
scene.render.use_sequencer = False
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.use_file_extension = True
directions = {
    "front": (0, 1, 0),
    "rear": (0, -1, 0),
    "left": (-1, 0, 0),
    "right": (1, 0, 0),
    "top": (0, 0, 1),
    "bottom": (0, 0, -1),
    "iso": (-1, 1, 1),
}
for name, v in directions.items():
    data = bpy.data.cameras.new(name)
    data.type = "ORTHO"
    data.ortho_scale = span
    data.clip_start = span / 1000
    data.clip_end = span * 6
    cam = bpy.data.objects.new(name, data)
    scene.collection.objects.link(cam)
    cam.location = center + Vector(v).normalized() * 2 * span
    cam.rotation_euler = (-Vector(v)).to_track_quat("-Z", "Y").to_euler()
    if name == "top":
        cam.rotation_euler = (0, 0, pi)
    if name == "bottom":
        cam.rotation_euler = (pi, 0, pi)
    scene.camera = cam
    scene.render.filepath = str(out / (name + ".png"))
    bpy.ops.render.render(write_still=True)
metadata = dict(
    mm_per_pixel=span * mm / args.pixels,
    xyz_mm=list((hi - lo) * mm),
    center_mm=list(center * mm),
    camera_vectors=directions,
)
(out / "camera.json").write_text(json.dumps(metadata, indent=2) + "\n")

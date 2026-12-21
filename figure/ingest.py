"""Read a rigged character in Blender and write rig.json. Never saves the input.

Run inside Blender:
  blender -b --factory-startup --python-exit-code 1 -P figure/ingest.py -- \\
      character.fbx private/hero --height 152

Accepts .blend, .fbx, .glb and .gltf. Uses the rest pose and the base meshes
before modifiers. Section diameters are estimates from planar cuts.
"""

import argparse
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from character import Character  # noqa: E402
import roles  # noqa: E402

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("source", type=Path)
p.add_argument("output", type=Path)
p.add_argument("--height", type=float, default=152.0, help="Figure height in mm")
p.add_argument("--armature", help="Armature object name when the file has several")
p.add_argument("--addon", action="append", default=[], metavar="NAME",
               help="Mesh object or material to set aside as a snap-on part, such as the hair")
p.add_argument("--inset", type=float, default=0.12, help="Cut position along bone")
args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
if not 20 <= args.height <= 2000 or not 0 <= args.inset <= 0.5:
    p.error("Use a height of 20 to 2000 mm and an inset of 0 to 0.5")
out = args.output.resolve()
out.mkdir(parents=True, exist_ok=False)
ch = Character(args.source, args.height, args.armature, args.addon)
rig = ch.rig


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
for name in sorted(ch.roles):
    head, axis, length = ch.bone(name)
    if length <= 0:
        continue
    child, cut = ch.joint_cut(name, args.inset)
    joints.append(
        dict(
            bone=name,
            role=ch.roles[name],
            side=roles.side(name),
            parent_segment=ch.parent_segment(name),
            position_mm=[round(float(x), 3) for x in head],
            axis=[round(float(x), 5) for x in axis],
            bone_length_mm=round(length, 3),
            section=child,
            cut=cut,
            rig_limits_deg=limits(name),
        )
    )

counts = np.bincount(ch.labels, minlength=len(ch.names))
report = dict(
    source=ch.source.name,
    armature=rig.name,
    height_mm=args.height,
    inset=args.inset,
    addons=args.addon,
    mm_per_source_unit=round(float(ch.scale), 6),
    extent_mm=[round(float(x), 3) for x in ch.extent],
    forward=[round(float(x), 5) for x in ch.forward()],
    meshes=ch.mesh_report,
    segments={n: int(c) for n, c in zip(ch.names, counts)},
    unmapped_bones=sorted(b for b in ch.parents if b not in ch.roles),
    joints=joints,
)
(out / "rig.json").write_text(json.dumps(report, indent=2) + "\n")
print(f"{len(joints)} joints, {len(ch.points)} vertices -> {out / 'rig.json'}")

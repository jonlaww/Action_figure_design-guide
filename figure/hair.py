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

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import snap  # noqa: E402
from meshkit import activate, measure, rotation, tree  # noqa: E402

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


def swing(moving):
    """How far the head turns each way about its pivot before meeting the body."""

    def touches(axis, degrees):
        there = rotation(pivot, axis, degrees)
        for o in moving:
            moved = tree(o, there)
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


fitter = snap.Fitter(carriers)
pieces, schemes, chosen, fused, left_off = fitter.fit(
    hair, WAYS, [("front", "back", split)], "hair", clear_of=parts.values()
)
print("ways", schemes, "->", chosen, flush=True)
if not pieces:
    raise ValueError("Nothing was left of the hair after it was fitted to the head")
if fused:
    notes.append(f"{len(fused)} strand(s) too slight for a peg were joined to the head")
if left_off >= 0.5:
    notes.append(f"{left_off:.1f} mm3 of loose hair that touches nothing was left off")
flags = {}
fitter.finish(pieces, others.values(), flags)
snap.say(flags, notes, "head")
objects = {x["name"]: x.pop("object") for x in pieces}
changed = fitter.changed
if len(chosen) == 1 and len(carriers) == 2:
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
bpy.ops.wm.save_as_mainfile(filepath=str(out / "hair.blend"), compress=True)

summary = dict(
    source=rig["source"],
    addon=name,
    carried_by=sorted(carriers),
    ways_scored=schemes,
    way_chosen=chosen,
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

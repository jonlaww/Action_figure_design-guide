# Plan joints for your own rigged character

Give the tools a rigged character from Blender or Unreal. They scale it to figure height, read the skeleton and skin weights, measure the limb at every joint, and choose a joint that fits. The character's surface is the fixed input. This step plans and reports. It does not cut the mesh yet.

## Try it

Run from the repository root with Blender 4.3 or later. No Python packages are needed outside Blender. Keep your own characters and outputs under the ignored `private/` directory, and use a new output folder for each run.

~~~bash
export BLENDER_BIN=/Applications/Blender.app/Contents/MacOS/Blender
python3 figure/test_figure.py
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/make_test_rig.py -- private/test_rig.blend
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/ingest.py -- private/test_rig.blend private/hero --height 152
python3 figure/plan.py private/hero --material PETG
~~~

The last command prints one line per joint and writes `plan.json` and `plan.csv` beside `rig.json`.

## Bring your own character

Export a skeletal mesh as `.fbx`, `.glb` or `.gltf`, or pass a `.blend` directly. From Unreal, export the Skeletal Mesh asset as FBX. The character needs an armature, skin weights, a rest pose standing along +Z, and limbs that are separate in the rest pose (T-pose or A-pose).

Bone names decide which bones become joints. Unreal mannequin, Rigify and Mixamo names are recognised. Twist, IK, clavicle and toe bones get no joint, and their geometry joins the nearest parent that has one. Check `unmapped_bones` in `rig.json` if a joint you expected is missing.

## Read the plan

| Status | Meaning |
|---|---|
| OK | A pose-holding joint with the full motion and target swing fits |
| LIMITED | A joint fits but lacks a motion, falls short of the swing, or springs back |
| FUSED | Nothing in the library fits. The limb stays in one piece |
| UNKNOWN | No closed outline was found at the joint. Check the weights and mesh |

`articulation_score` is the share of joints that are OK. `height_for_all_ok_mm` is the figure height at which every measured joint would be OK, so scale is a result you can act on. Left and right limbs get the same joint, sized for the thinner side. `--fit` sets how much of the measured diameter a joint may fill, 0.9 by default.

Targets come from the role table in `joints.py`. A Limit Rotation constraint or IK limit on a bone overrides the default, so the rig's own range becomes the requirement.

## The joint library

`joints.py` holds seven joint types: ball and split socket, double ball link, swivel with hinge, double pin hinge, single pin hinge, swivel peg and living hinge. Each entry states its motions, sizes, swing, wall and clearance. To add a joint, append one entry and print a coupon for it.

The living hinge is the compliant option. Its swing is computed from strip thickness, length and a screening strain limit for the material, so the same hinge that reaches about 23° in PETG is far more useful in TPU. It never scores OK because it springs back. Use `flexure_return_torque`, `gravity_torque` and `holds` to check a pose with a measured breakaway torque.

## Limits

Diameters come from one planar cut per joint, 12% along the bone, through the base mesh before modifiers. The value is the largest circle centred in the outline. Overlapping clothing meshes, loose weights and limbs that touch in the rest pose can mislead it. Open or non-manifold meshes are listed in `open_meshes` because the later cutting step will need them closed.

Envelope sizes, swing angles and strain limits are nominal design values. No joint here has been qualified by a print. Tested on a synthetic cylinder character whose diameters are known, loaded from `.blend`, `.fbx` and `.glb` with Blender 5.3.1. No real game character has been run yet.

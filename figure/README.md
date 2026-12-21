# Turn your own rigged character into jointed parts

Give the tools a rigged character from Blender or Unreal. They scale it to figure height, read the skeleton and skin weights, measure the limb at every joint, choose a joint that fits, cut the body into parts and measure how far each joint really moves. The character's surface is the fixed input.

## Try it

Run from the repository root with Blender 4.5 or later. No Python packages are needed outside Blender. Keep your own characters and outputs under the ignored `private/` directory, and use a new output folder for each run.

~~~bash
export BLENDER_BIN=/Applications/Blender.app/Contents/MacOS/Blender
python3 figure/test_figure.py
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/make_test_rig.py -- private/test_rig.blend
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/ingest.py -- private/test_rig.blend private/hero --height 152
python3 figure/plan.py private/hero --material PETG
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/cut.py -- private/test_rig.blend private/hero
~~~

`plan.py` prints one line per joint and writes `plan.json` and `plan.csv` beside `rig.json`. `cut.py` writes `private/hero/cut/` with one STL per part, `figure.blend` for inspection and `cut.json`.

## Start from a generated body

No character yet? `body.py` makes one from a single reference: torso length, measured from the hip joints to the shoulder line. Every other dimension is a ratio of it. Everything is in millimetres.

~~~bash
python3 figure/studio.py --open
~~~

The studio runs on your machine only, at `http://127.0.0.1:8765`. Pick one of nine body types from the carousel (average, athletic, slender, stocky, heroic, long-limbed, compact, curvy, youth), then set the torso length, the height, or both. Type a new value into any dimension and the rest recalculate. The page shows each joint's type, size, clearance, wall, swing, length and position, flags dimensions outside the typical range, and downloads the result as `spec.json`.

The same solver runs from the command line, and the generated body goes through the same ingest, plan and cut steps as any other character:

~~~bash
python3 figure/body.py --type heroic --torso 44 --height 170 --set thigh_length=50 --out private/hero/spec.json
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/make_body.py -- private/hero/spec.json private/hero/body.blend
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/ingest.py -- private/hero/body.blend private/hero/run --height 170
python3 figure/plan.py private/hero/run
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/cut.py -- private/hero/body.blend private/hero/run
~~~

How the solver fills in the numbers:

| You give | What happens |
|---|---|
| Torso length | Every dimension is its ratio times the torso. Height follows. |
| Height | The torso is solved so head, neck, torso, thigh, shin and ankle add up to the height. |
| Torso and height | Lengths and girths follow the torso. Thigh and shin stretch to reach the height and are marked `fitted`. |
| `--set NAME=MM` | That dimension is kept as typed and marked `user`. The others still follow the torso. A value more than 15% from the type's ratio gets a warning, not a refusal. |

`--nozzle`, `--tolerance` and `--material` feed the joints: tolerance is added to every joint clearance, joint walls are at least two nozzle widths, and any limb thinner than two body walls (a body wall is three nozzle widths, at least 1.2 mm) is listed as fragile. `spec.json` also carries the smallest wall, the seam gap, an articulation score and the scale at which every joint would fit.

Segment length ratios start from Drillis and Contini's published fractions of stature, converted to fractions of torso length. Girths, depths and the body-type multipliers are estimates chosen to look right, not survey data. Edit `BASE` and `TYPES` in `body.py` to change them.

## Bring your own character

Export a skeletal mesh as `.fbx`, `.glb` or `.gltf`, or pass a `.blend` directly. From Unreal, export the Skeletal Mesh asset as FBX. The character needs an armature, skin weights, a rest pose standing along +Z, and limbs that are separate in the rest pose (T-pose or A-pose).

Bone names decide which bones become joints. Unreal mannequin, Rigify and Mixamo names are recognised. Twist, IK, clavicle and toe bones get no joint, and their geometry joins the nearest parent that has one. Check `unmapped_bones` in `rig.json` if a joint you expected is missing.

## Sculpt a character from drawings

No model, only a character sheet? `sculpt.py` is a small sculpting kit you script in Blender's Python. Shapes are blended, carved and stamped in a block of distance samples, then turned into one closed mesh, so what you sculpt is always a printable solid.

~~~python
import sculpt
f = sculpt.Field((-12, -12, 0), (12, 12, 30), voxel=0.1)          # a block of space, in mm
f.add(sculpt.ellipsoid((0, 0, 20), (8, 9, 10)))                   # a head
f.add(sculpt.tube([(0, 0, 0), (0, 0, 14)], [4, 3.5]), blend=1.5)  # a neck, with a fillet
f.settle()                                                        # true distances before fine detail
f.raise_by(lambda x, y, z: 0.4 * (abs(z - 24) < 0.3) * (y < 0), (-6, -12, 23), (6, 0, 25))
points, faces = f.mesh()
~~~

`loft` builds a body from level sections, `box`, `octahedron` and `half_space` do hard parts, `wave` makes ribs and pleats, and `stamp` turns a picture into relief for lettering and patterns. Build each layer (body, face, hair, each garment) as its own object with its own sample size. A face at 0.1 mm costs little, a whole figure at 0.1 mm does not fit in most computers. Then add an armature and vertex groups as for any other character.

`sheet.py` tells you how close the model is to the drawings:

~~~bash
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/sheet.py -- private/hero.blend private/hero_sheet --view front=private/front.png --view right=private/right.png
~~~

For each view it reports the overlap of the two outlines and their distance in mm, and writes a picture: grey where they agree, red where the drawing has something the model lacks, blue where the model sticks out. Drawings need a plain light background and the whole figure in view, and the model needs its feet at Z = 0, facing -Y. It compares outlines only, so a wrong face scores the same as a right one. Drawn views rarely agree with each other exactly, so do not expect a perfect score.

## Read the plan

| Status | Meaning |
|---|---|
| OK | A pose-holding joint with the full motion and target swing fits |
| LIMITED | A joint fits but lacks a motion, falls short of the swing, or springs back |
| FUSED | Nothing in the library fits. The limb stays in one piece |
| UNKNOWN | No closed outline was found at the joint. Check the weights and mesh |

`articulation_score` is the share of joints that are OK. `height_for_all_ok_mm` is the figure height at which every measured joint would be OK, so scale is a result you can act on. Left and right limbs get the same joint, sized for the thinner side. `--fit` sets how much of the measured diameter a joint may fill, 0.9 by default.

Targets come from the role table in `joints.py`. A Limit Rotation constraint or IK limit on a bone overrides the default, so the rig's own range becomes the requirement.

## Cut the parts

`cut.py` first remeshes the character into one closed solid at figure scale, then separates it at each planned joint. Every interface is a surface of revolution about the pivot, so the two parts slide on it and the outside of the figure is unchanged in the neutral pose apart from a 0.2 mm seam.

| Built joint | Interface | Retention |
|---|---|---|
| Ball | Sphere. The child keeps a dome that turns inside a cup in the parent | A ball on a stalk from the parent snaps into a slitted socket in the dome |
| Hinge | Cylinder about the pin. A centre tongue on the child, two ears on the parent | A pin you supply through both. The hole is a running fit in the tongue |
| Swivel | Flat plane | A peg on the child in a hole in the parent. Friction only |

A hinge normally sits between two ears on the parent. Where that would cut an ear loose, as on a sloping shoulder, the limb keeps the outer ear and the body holds the pin from one side. If that fails too, the pin is turned front to back. The `note` says so.

The interface radius sets the range. A limb of half-thickness R cut on a radius ρ can swing 2·acos(R/ρ) before the limbs meet, so a deeper bend needs a longer knuckle. The tool picks ρ for the target and shortens it when a neighbouring joint is in the way. Mirrored hinges on one pin line, such as the hips, share the space between them. A ball with no room left is built as a flat swivel when the joint needs twist. Shavings under 0.5 mm³ left by a cut are dropped.

`cut.json` then reports what a collision sweep measured. For each joint it rotates the moving parts in steps until they touch a fixed part, in both directions on each axis, and records the angle reached and the part that stopped it. `joints_meeting_design` counts joints whose own interface delivers the designed swing. Running into a different limb, such as one thigh against the other, is reported in `stopped_by` and does not count against the joint.

### Keep the detail

When the character is made of closed, overlapping shells, `cut.py` joins them as they are and the printed surface is the source surface. Otherwise it rebuilds the surface from 0.4 mm voxels, which closes holes but softens anything finer, and draws the result back onto the source where it can. `cut.json` says which happened under `surface`, and how far the source lies from the solid under `surface_off_source_mm`.

For fine detail, give it closed shells: no open edges, and parts that overlap a little rather than only touch. `--surface exact` stops with an error instead of falling back to voxels. When a rebuild cannot be avoided, a smaller `--voxel` keeps more and takes longer.

Check these before printing anything: `open_parts` and `parts_with_loose_pieces` should be empty, `parts` should equal `parts_expected`, `neutral_collisions` should be 0, and `volume_retained` shows how much of the solid survived the cuts.

## Build the head

The neck is often too thin to hold a joint, and a face is the part people most want to swap. `head.py` moves the joint into the head and splits the head in two:

~~~bash
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/cut.py -- private/test_rig.blend private/hero --skip head
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/head.py -- private/hero
~~~

It writes `private/hero/head/` with three STLs, `head.blend` and `head.json`. The neck post replaces the cut part that held the head and carries a stalk and ball. The back of the head holds the socket and grips the ball a little past its middle, so the ball snaps in from the front. The face sits on two pegs and pulls straight off without releasing the ball.

Nothing about the head is assumed, so it works on whatever head your character has:

| Decided from your mesh | How |
|---|---|
| Ball size and pivot | The largest library ball with a 1.2 mm wall inside this head, seated as low as it fits. A smaller ball is tried if the tilt comes up short. |
| Split | A plane across the direction the character faces, just in front of the ball. |
| Pegs | Two 2 mm pegs, or 1.5 mm, as far apart as the head is thick enough to hold them. |
| Clearance under the head | A shallow dish in the neck and a cone cleared from under the head, sized for `--swing`, 30° by default. |
| Hair left on the body | Hair that was not set aside stays with the half of the head it sits on. Hair hanging below the neckline goes with the head if it does not touch the body. |

`head.json` reports the tilt measured by sweeping the finished parts, the wall around the socket, the snap interference and anything that did not fit, such as a head with no room for pegs.

The snap and peg fits are nominal and unprinted.

## Snap on the hair

Hair prints better as its own part: it can take another colour, and it can be swapped. Tell `ingest.py` which mesh object or material is the hair, then run the usual steps and `hair.py` last:

~~~bash
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/make_test_rig.py -- private/hair_rig.blend --hair --open-scalp
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/ingest.py -- private/hair_rig.blend private/hairy --addon Hair
python3 figure/plan.py private/hairy
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/cut.py -- private/hair_rig.blend private/hairy --skip head
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/head.py -- private/hairy
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/hair.py -- private/hairy
~~~

With `--addon`, the body is measured, cut and given its head without the hair. `cut.py` keeps the hair as whatever it adds outside the body, 0.2 mm clear of it, and closes any hole the hair covers, since many characters have no scalp under it. `hair.py` then writes `private/hairy/hair/` with one STL per hair piece, new STLs for the head parts that gained peg holes, `hair.blend` and `hair.json`.

No hairstyle is assumed:

| Decided from your mesh | How |
|---|---|
| How the hair comes off | Off the back, the top or the front in one piece, or as a front and a back split where the face splits. The step takes the way that hooks behind the head least. A second piece is used only when it frees at least 2% more of the hair. |
| Undercuts | Hair that would still catch is trimmed until the piece slides off, and the volume removed is reported. |
| Pegs | One or two pegs along the pull direction, 2 mm or 1.5 mm, where the head has 0.7 mm of wall around the hole and hair above it. A peg may bridge up to 2.5 mm where the hair floats off the scalp. |
| Loose strands | A strand under a tenth of the hair that has no room for a peg is thickened into the head part it touches. Loose hair that touches nothing is left off. |

`hair.json` reports, for each piece, whether it slides off, its thin spots, its pegs and whether it clears the body, and for the head the tilt and turn measured with and without the hair. Long rigid hair that rests on the back or shoulders will hold the head still, and the report says so.

## Snap on the clothes

Clothing crosses joints, so it cannot stay in one piece. Name each garment at `ingest.py` with its own `--addon`, run the steps above, and run `clothes.py` last:

~~~bash
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/make_test_rig.py -- private/coat_rig.blend --coat
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/ingest.py -- private/coat_rig.blend private/dressed --addon Coat
python3 figure/plan.py private/dressed
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/cut.py -- private/coat_rig.blend private/dressed
"$BLENDER_BIN" -b --factory-startup --python-exit-code 1 -P figure/clothes.py -- private/dressed
~~~

It reads the newest of `hair/`, `head/` and `cut/` and writes `private/dressed/clothes/` with one STL per clothing piece, new STLs for the body parts that gained peg holes, `clothes.blend` and `clothes.json`. A garment modelled as a sheet with nothing behind it is thickened towards the body first, 1 mm by default (`cut.py --sheet`).

No garment is assumed:

| Decided from your mesh | How |
|---|---|
| Where the clothing parts | A 0.4 mm slit at each built joint, only through cloth that hugs the limb there. When a slit square to the limb frees nothing, as at a sloping shoulder, it is tilted until the sleeve comes away. Cloth that hangs loose past a joint, like a skirt over the hips, is left whole, and so is a cuff that ends just past one. |
| Which part wears each piece | The part most of its surface lies nearest, corrected by which side of each joint the whole piece is on. |
| Room to move | Each joint is swung through a share of its bare range, half by default (`--motion`), and cloth in the way is cut back. `--motion-at spine_01=0` holds one joint: the cloth over it is not slit and may be pegged on both sides of it. |
| How each piece comes off | Tried off the front, back, either side and either end of its part in one piece, and as front and back or left and right halves, cut through its middle or through the armholes. It must also clear the neighbouring parts on the way. Hair is not counted, so put the clothes on first. |
| Pegs, undercuts, strands | The same rules as the hair. A scrap under 5 mm³ with no room for a peg is joined to the body. |

`clothes.json` lists, for every joint, the swing measured bare and with the clothes on, the share kept and the cloth volume cut back for it, and for every garment the share of its volume that is left. Use those two numbers to trade looks against motion. A long coat on a figure whose hips swing freely will be mostly cut away, and the report says so.

The body must exist under the clothes. If your character has no skin under a garment, leave that garment out of `--addon` and it is cut as part of the body, as before.

## The joint library

`joints.py` holds seven joint types: ball and split socket, double ball link, swivel with hinge, double pin hinge, single pin hinge, swivel peg and living hinge. Each entry states its motions, sizes, swing, wall and clearance. To add a joint, append one entry and print a coupon for it.

The living hinge is the compliant option. Its swing is computed from strip thickness, length and a screening strain limit for the material, so the same hinge that reaches about 23° in PETG is far more useful in TPU. It never scores OK because it springs back. Use `flexure_return_torque`, `gravity_torque` and `holds` to check a pose with a measured breakaway torque.

## Limits

Diameters come from planar cuts 12% along the bone on the child side and 12% back on the parent side, through the base mesh before modifiers. The joint goes at the narrower of the two, and its pivot sits at the centre of that outline, not at the bone head. The value is the largest circle centred in the outline. Overlapping clothing meshes, loose weights and limbs that touch in the rest pose can mislead it. Open or non-manifold meshes are listed in `open_meshes` because the later cutting step will need them closed.

Only three joint geometries are cut. A double ball link is built as a ball, and a double hinge or swivel with hinge is built as a single hinge, so the side-to-side motion the plan promised for those is not delivered yet. Living hinges are planned but not cut. Each case is named in the `note` field. The hinge axis is assumed perpendicular to the limb and to the direction the feet point.

Remeshing loses detail smaller than `--voxel`, 0.4 mm by default, and removes internal cavities. The sweep moves one joint at a time and ignores pins, friction and flex. A measured angle shows the shapes clear each other. It says nothing about holding a pose, snapping together without cracking, or printing without supports.

Envelope sizes, swing angles, clearances and strain limits are nominal design values. No joint here has been qualified by a print. Tested with Blender 5.3.1 on a synthetic cylinder character whose diameters are known (ingest from `.blend`, `.fbx` and `.glb`, cutting from `.blend`) and on the nine generated body types at 152 mm, each of which cut into 14 closed parts with all 13 planned joints built. On those bodies the shoulders and hips come out as single hinges and the neck, head and waist mostly as swivels, for the reasons above. The head step was run on five heads: the cylinder character with and without a separate hair mesh, and three generated bodies. All gave closed single-piece parts and at least 25° of tilt. The hair step was run on six: the cylinder character with an open scalp, and generated bodies with a bob, long hair and a ponytail made from simple shapes. All gave closed pieces that slide off, with at least one peg each. The clothing step was run on the cylinder character in a coat modelled as open sheets, alone and with hair: every piece was closed and slid off, and every joint kept the share of motion asked. Sleeves on arms under about 8 mm had no room for pegs and need glue, and cloth cut back around elbows and shoulders is left with thin edges. No real garment has been run. The hair and clothes are cut from the voxel solid, so strands thinner than about 0.8 mm come out fragile or are lost, and hair made of flat cards has no thickness to print. A coat takes about two minutes to fit at the default `--voxel`. At 0.6 mm the cloth and body solids no longer match closely and the same coat took over ten minutes, so keep the default when there are add-ons. No real game character has been run yet. The generated bodies are smooth lofted mannequins with no face, fingers or surface detail. Cutting needs the Manifold boolean solver in Blender 4.5 or later. The older exact solver left open parts in testing.

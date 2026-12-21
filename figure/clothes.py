"""Turn a character's clothing into snap-on pieces that let the joints move. Blender only.

  blender -b --factory-startup --python-exit-code 1 -P figure/clothes.py -- private/hero

Run ingest.py with --addon and the name of each clothing mesh or material
first, then cut.py, and head.py and hair.py if you use them. This step reads
the newest of those results and writes a new clothes/ folder with the STLs,
clothes.blend and clothes.json.

No garment is assumed. Clothing is slit where it crosses a joint and each piece
goes to the body part it covers. Every joint is then swung through a share of
its bare range, and clothing in the way is cut back until that share is free.
Each piece is fitted like the hair: it comes off the way that hooks behind its
part least, in one piece or two, on pegs. Last, every joint is swung again with
the clothes on and the result is reported beside the bare figure.
"""

import argparse
import json
import math
from pathlib import Path
import sys
import time

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import snap  # noqa: E402
from meshkit import activate, apart, boolean, bounds, copy, discard, fat, islands, join, measure, points, rotation, tree, volume  # noqa: E402

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("folder", type=Path, help="Folder holding rig.json and cut/")
p.add_argument("--addon", action="append", default=[], help="Clothing to fit. Default: every add-on left")
p.add_argument("--motion", type=float, default=0.5,
               help="Share of each joint's bare swing to keep free under the clothes, 0 to 1")
p.add_argument("--motion-at", action="append", default=[], metavar="BONE=SHARE",
               help="A different share at one joint, such as thigh_l=0 to keep a skirt whole")
p.add_argument("--head-bone", default="head")
p.add_argument("--step", type=float, default=5.0, help="Sweep step in degrees")
args = p.parse_args(sys.argv[sys.argv.index("--") + 1 :])
if not 0 <= args.motion <= 1 or not 1 <= args.step <= 30:
    p.error("Use a motion of 0 to 1 and a step of 1 to 30 degrees")
share_at = {}
for item in args.motion_at:
    bone, _, value = item.partition("=")
    try:
        share_at[bone] = float(value)
    except ValueError:
        p.error(f"Write --motion-at as BONE=SHARE, not {item}")
    if not 0 <= share_at[bone] <= 1:
        p.error("A share is 0 to 1")
folder = args.folder.resolve()
rig = json.loads((folder / "rig.json").read_text())
cut = json.loads((folder / "cut" / "cut.json").read_text())
out = folder / "clothes"
if out.exists():
    raise FileExistsError(f"{out} already exists. Use a new folder or remove it")
head_json = folder / "head" / "head.json"
made_head = json.loads(head_json.read_text()) if head_json.exists() else None
source = next(x for x in ("hair/hair.blend", "head/head.blend", "cut/figure.blend") if (folder / x).exists())

SEAM = 0.4  # width of the slit where clothing crosses a joint, mm
notes = []
began = time.time()


def log(*what):
    print(f"{time.time() - began:6.0f} s", *what, flush=True)


bpy.ops.wm.open_mainfile(filepath=str(folder / source))
scene = bpy.context.scene
every = {o.name: o for o in scene.objects if o.type == "MESH"}
left = sorted(k[6:] for k in every if k.startswith("addon_"))
names = args.addon or left
missing = [k for k in names if k not in left]
if missing or not names:
    raise ValueError(f"No add-on to fit called {missing}. This figure has: {left}. Name them at ingest.py with --addon")
parts = {k: o for k, o in every.items() if not k.startswith("addon_")}
rig_joint = {j["bone"]: j for j in rig["joints"]}
forward = Vector(rig["forward"])
unknown = [b for b in share_at if b not in rig_joint]
if unknown:
    raise ValueError(f"--motion-at names no joint: {unknown}")


def chain(part):
    """The joints between a part and the root, nearest first."""
    bone = args.head_bone if part in ("head_back", "face") or part.startswith("hair_") else part
    found = []
    while bone in rig_joint:
        found.append(bone)
        bone = rig_joint[bone]["parent_segment"]
    return found


# Every joint that moves: where it turns, about what, and how far when bare.
joints = []
for e in cut["joints"]:
    if e["built"] != "none" and e.get("measured_swing_deg"):
        turns = [(Vector(a), s, e["measured_swing_deg"][2 * i + (s < 0)]) for i, a in enumerate(e["axes"]) for s in (1, -1)]
        joints.append(dict(bone=e["bone"], kind=e["built"], centre=Vector(e["centre_mm"]), turns=turns))
if made_head and made_head["measured_swing_deg"]:
    n = Vector(rig_joint[args.head_bone]["cut"]["normal"]).normalized()
    f = (forward - n * forward.dot(n)).normalized()
    axes = dict(nod=n.cross(f).normalized(), tilt=f, turn=n)
    turns = [(axes[k], s, made_head["measured_swing_deg"][k][s < 0]) for k in axes for s in (1, -1)]
    joints.append(dict(bone=args.head_bone, kind="ball", centre=Vector(made_head["pivot_mm"]), turns=turns))
for j in joints:
    j["moving"] = sorted(k for k in parts if j["bone"] in chain(k))
    j["share"] = share_at.get(j["bone"], args.motion)


# Slits to try at a joint: tilt in degrees about the front-back line, and how
# many limb radii further out. A sleeve meets a coat along a line from the top
# of the shoulder to the armpit, which is seldom square to the arm.
TILTS = [(0, 0)] + [(sign * t, out) for out in (0, 0.4) for t in (15, 30, 45, 60) for sign in (1, -1)]
# Share of the way round a limb that cloth must lie close to count as worn there.
# At a shoulder the side towards the chest is always open.
HUGS = 0.5
CUFF = 0.01  # cloth past a joint under this share of the garment stays on the piece it came from


def slit(bone, tilt=0, out=0.0):
    """A thin plate across a joint, reaching through clothing that hugs the limb there.

    Returns the plate and the share of the way round where clothing hugs the limb.
    """
    section = rig_joint[bone]["cut"]
    c, n = Vector(section["centre_mm"]), Vector(section["normal"]).normalized()
    c, limb_axis = c + n * (out * section["overall_mm"] / 2), n
    if tilt:
        about = forward - n * forward.dot(n)
        if about.length < 0.3:
            about = n.orthogonal()
        n = Matrix.Rotation(math.radians(tilt), 3, about.normalized()) @ n
    a = n.orthogonal().normalized()
    b = n.cross(a)
    limb = section["overall_mm"] / 2
    near = limb + max(1.5, limb)  # clothing further out than this hangs loose
    rim, hugs = [], 0
    for i in range(64):
        d = a * np.cos(i * np.pi / 32) + b * np.sin(i * np.pi / 32)
        # Distances are judged square to the limb, so a tilted plate reaches further along its slant.
        slant = 1 / max((d - limb_axis * d.dot(limb_axis)).length, 0.35)
        reach = limb * slant + 0.5
        inner = cloth_tree.ray_cast(c, d)
        if inner[0] is not None and inner[3] <= near * slant:
            hugs += 1
            outer = cloth_tree.ray_cast(inner[0] + d * 0.01, d)
            if outer[0] is not None:
                reach = min(inner[3] + outer[3] + 0.5, (near + limb) * slant)
        rim.append((d, reach))
    # A ray can slip through the mesh along an edge. Let each direction reach
    # as far as its neighbours, so no thread of cloth is left across the slit.
    rim = [c + d * max(rim[(i + k) % 64][1] for k in (-2, -1, 0, 1, 2)) for i, (d, _) in enumerate(rim)]
    bm = bmesh.new()
    top = [bm.verts.new(q + n * SEAM / 2) for q in rim]
    low = [bm.verts.new(q - n * SEAM / 2) for q in rim]
    bm.faces.new(top)
    bm.faces.new(low[::-1])
    for i in range(64):
        bm.faces.new((top[i], low[i], low[(i + 1) % 64], top[(i + 1) % 64]))
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new("slit")
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new("slit", me)
    scene.collection.objects.link(o)
    return o, hugs / 64


def solid_bits(o):
    """Loose pieces worth keeping. Shavings are removed."""
    keep = []
    for bit in islands(o):
        if len(bit.data.polygons) and abs(volume(bit)) >= 0.5:
            keep.append(bit)
        else:
            discard(bit)
    return keep


def parent_part(bone):
    bone = rig_joint[bone]["parent_segment"]
    while bone in rig_joint and bone not in parts:
        bone = rig_joint[bone]["parent_segment"]
    if bone == args.head_bone and made_head:
        return "head_back"
    return bone if bone in parts else root


def wearer(bit):
    """The body part this piece of clothing belongs to.

    Most of its surface lies nearest that part. Joints interlock, so the vote
    is then corrected by which side of each joint the whole piece lies on.
    """
    votes, sample = {}, []
    polys = bit.data.polygons
    for i in range(0, len(polys), max(1, len(polys) // 1500)):
        best = min(body_tree, key=lambda k: body_tree[k].find_nearest(polys[i].center)[3])
        votes[best] = votes.get(best, 0.0) + polys[i].area
        sample.append(polys[i].center)
    part = max(votes, key=votes.get)

    def beyond(bone):
        """Share of the piece on the far side of a joint."""
        c, a = pivot[bone], Vector(rig_joint[bone]["axis"])
        return sum((q - c).dot(a) > 0 for q in sample) / len(sample)

    for _ in range(10):
        bone = args.head_bone if part in ("head_back", "face") else part
        if bone in pivot and beyond(bone) < 0.05:
            part = parent_part(bone)
            continue
        further = [b for b in pivot if b != bone and parent_part(b) == part and beyond(b) > 0.95]
        if not further:
            break
        bone = max(further, key=lambda b: votes.get(b, 0.0))
        part = "head_back" if bone == args.head_bone and made_head else bone
    return part


pivot = {j["bone"]: j["centre"] for j in joints}
root = next(k for k in parts if not chain(k))
# Slit each garment at the joints it hugs, and give each piece to the part under it.
body_tree = {k: tree(o) for k, o in parts.items() if not k.startswith("hair_")}
cloth = {}  # (garment, part) -> object
whole_volume = {}
parted = {}  # garment -> joints it was slit at
held = {}  # garment -> joints held still that it hugs
for name in names:
    garment = every["addon_" + name]
    whole_volume[name] = abs(volume(garment))
    for j in joints:
        if not rig_joint[j["bone"]].get("cut"):
            continue
        cloth_tree = tree(garment)
        if j["share"] == 0:
            # A held joint needs no slit, and the cloth may pin to both sides of it.
            plate, hugs = slit(j["bone"])
            discard(plate)
            if hugs >= HUGS:
                held.setdefault(name, []).append(j["bone"])
            continue
        least = CUFF * whole_volume[name]
        before = [abs(volume(o)) for o in solid_bits(copy(garment, "count"))]
        for o in [x for x in scene.objects if x.name.startswith("count")]:
            discard(o)
        for tilt, out_by in TILTS:
            plate, hugs = slit(j["bone"], tilt, out_by)
            bits = solid_bits(boolean(copy(garment, "trial"), plate, "DIFFERENCE"))
            after = [abs(volume(o)) for o in bits]
            log("slit", name, j["bone"], tilt, out_by, f"{hugs:.0%}", [round(x) for x in after])
            if sum(x >= least for x in after) > sum(x >= least for x in before):
                discard(garment)
                garment = join(bits)
                parted.setdefault(name, []).append(j["bone"])
                break
            # The slit did not part anything of use: leave the cloth unscarred.
            for o in bits:
                discard(o)
            if len(after) > len(before):
                break  # only a cuff came away
            if not (tilt or out_by) and hugs < HUGS:
                break  # loose cloth, like a skirt: nothing here to part
    groups = {}
    for bit in solid_bits(garment):
        groups.setdefault(wearer(bit), []).append(bit)
    for part, bits in groups.items():
        o = join(bits)
        o.name = o.data.name = f"{name}_{part}".lower()
        cloth[(name, part)] = o
log("pieces", sorted(f"{a}/{b}" for a, b in cloth))


still = {}  # search trees of things at rest, dropped when the thing is cut


def at_rest(o):
    if o.name not in still:
        still[o.name] = (tree(o), bounds(o))
    return still[o.name]


class Moved:
    """A part turned to one step of a swing. Its search tree is built only if needed."""

    def __init__(self, o, there):
        self.o, self.there, self.box, self.tree = o, there, bounds(o, there), None

    def meets(self, other):
        bvh, box = other
        if apart(self.box, box):
            return False
        self.tree = self.tree or tree(self.o, self.there)
        return bool(self.tree.overlap(bvh))


def cut_back(k, tool):
    before = abs(volume(cloth[k]))
    boolean(cloth[k], tool, "DIFFERENCE")
    still.pop(cloth[k].name, None)
    return before - abs(volume(cloth[k]))


def carve(j):
    """Swing one joint through its share and cut back the clothing in the way."""
    moving = set(j["moving"])
    removed = 0.0
    fixed_body = [o for k, o in parts.items() if k not in moving]
    moving_body = [o for k, o in parts.items() if k in moving]
    mine = [k for k in cloth if k[1] in moving]
    rest = [k for k in cloth if k[1] not in moving]
    half_step = args.step / 2
    for axis, sign, bare in j["turns"]:
        if j["kind"] == "swivel":
            continue  # a swivel turns in the plane of its own slit, so nothing meets
        target = j["share"] * bare
        for i in range(1, int(target / half_step + 1e-6) + 1):
            there = rotation(j["centre"], axis, sign * i * half_step)
            back = there.inverted()
            for k in mine:
                # Clothing that moves, against the body and clothing that stay.
                if not len(cloth[k].data.polygons):
                    continue
                moved = Moved(cloth[k], there)
                for o in fixed_body + [cloth[r] for r in rest]:
                    if len(o.data.polygons) and len(cloth[k].data.polygons) and moved.meets(at_rest(o)):
                        removed += cut_back(k, fat(o, 0.15, back))
                        if len(cloth[k].data.polygons):
                            moved = Moved(cloth[k], there)
            for o in moving_body:
                # The body that moves, against clothing that stays.
                moved = Moved(o, there)
                for k in rest:
                    if len(cloth[k].data.polygons) and moved.meets(at_rest(cloth[k])):
                        removed += cut_back(k, fat(o, 0.15, there))
    return removed


for j in joints:
    j["cut_back_mm3"] = round(carve(j), 2) if j["share"] > 0 and cloth else 0.0
    log("carve", j["bone"], j["cut_back_mm3"])
for k in list(cloth):
    bits = solid_bits(cloth[k])
    if bits:
        cloth[k] = join(bits)
        cloth[k].name = cloth[k].data.name = f"{k[0]}_{k[1]}".lower()
    else:
        del cloth[k]
        notes.append(f"Nothing of {k[0]} was left on {k[1]} once the joints were freed")
if not cloth:
    raise ValueError("No clothing was left once the joints were freed. Lower --motion")


def ways_for(name, part, blank):
    """Directions a piece can leave this part: along the limb, and across it.

    It may also come off in halves, cut through its middle or through the limbs
    that pass out of it, such as arms through armholes.
    """
    bone = chain(part)[0] if chain(part) else None
    a = Vector(rig_joint[bone]["axis"]) if bone else Vector((0, 0, 1))
    f = forward - a * forward.dot(a)
    if f.length < 0.3:  # a foot points the way the figure faces
        f = Vector((0, 0, 1)) - a * a.z
    f.normalize()
    s = a.cross(f).normalized()
    ways = dict(front=f, back=-f, left=s, right=-s, end=a, start=-a)
    middle = Vector(points(blank).mean(0))
    splits = [("front", "back", middle), ("left", "right", middle)]
    holes = [pivot[b] for b in parted.get(name, []) if part in worn_over(name, parent_part(b))]
    if holes:
        splits.append(("front", "back", sum(holes, Vector()) / len(holes)))
    return ways, splits


def worn_over(name, part):
    """The part a piece sits on, and those joined to it by joints the garment holds still."""
    found = {part}
    for _ in range(len(parts)):
        for bone in held.get(name, []):
            sides = {bone, parent_part(bone)}
            if bone in parts and sides & found:
                found |= sides
    return found


# Fit each piece to the part it sits on.
body_only = {k: o for k, o in parts.items() if not k.startswith("hair_")}
hair_worn = [o for k, o in parts.items() if k.startswith("hair_")]
pieces, fitters, report = [], {}, []
for (name, part), blank in sorted(cloth.items()):
    if part in ("head_back", "face") and made_head:
        carriers = {k: parts[k] for k in ("head_back", "face")}
    else:
        carriers = {k: parts[k] for k in sorted(worn_over(name, part))}
    key = tuple(sorted(carriers))
    if key not in fitters:
        # The clothes go on before the hair, so hair is not in their way.
        fitters[key] = snap.Fitter(carriers, {k: o for k, o in body_only.items() if k not in carriers})
    fitter = fitters[key]
    ways, splits = ways_for(name, part, blank)
    size = abs(volume(blank))
    obstacles = [o for k, o in cloth.items() if o is not None and k != (name, part)] + [x["object"] for x in pieces] + hair_worn
    made, schemes, chosen, fused, left_off = fitter.fit(blank, ways, splits, f"{name}_{part}".lower(), clear_of=obstacles)
    for x in made:
        x.update(garment=name, on=part, fitter=key)
    pieces += made
    cloth[(name, part)] = None
    report.append(dict(
        garment=name, on=part, ways_scored=schemes, way_chosen=chosen, volume_mm3=round(size, 2),
        pieces=[x["name"] for x in made], joined_to_body=fused, left_off_mm3=round(left_off, 2),
    ))
    if not made:
        notes.append(f"{name} on {part} was too slight to stand as a piece")
    log("fit", name, part, chosen, [x["name"] for x in made])
cloth = {k: v for k, v in cloth.items() if v is not None}
if not pieces:
    raise ValueError("No clothing piece could be made")
changed, flags = set(), {}
for key, fitter in fitters.items():
    mine = [x for x in pieces if x["fitter"] == key]
    fitter.around = {k: o for k, o in body_only.items() if k not in fitter.carriers}
    fitter.finish(mine, [tree(o) for k, o in parts.items() if k not in fitter.carriers], flags)
    changed |= fitter.changed
snap.say(flags, notes, "body")
objects = {x["name"]: x.pop("object") for x in pieces}
for x in pieces:
    del x["fitter"]
if hair_worn:
    notes.append("Put the clothes on before the hair")


def reach(j, dressed):
    """How far each way a joint swings before something meets."""
    moving = set(j["moving"])
    mine = [o for k, o in parts.items() if k in moving]
    rest = [o for k, o in parts.items() if k not in moving]
    if dressed:
        mine += [objects[x["name"]] for x in pieces if x["on"] in moving]
        rest += [objects[x["name"]] for x in pieces if x["on"] not in moving]
    step = 15 if j["kind"] == "swivel" else args.step
    found = []
    for axis, sign, bare in j["turns"]:
        angle = 0.0
        while angle + step <= bare:
            there = rotation(j["centre"], axis, sign * (angle + step))
            if any(m.meets(at_rest(o)) for m in [Moved(o, there) for o in mine] for o in rest):
                break
            angle += step
        found.append(angle)
    return found


still.clear()  # the fitted pieces and drilled parts are new shapes
motion = []
for j in joints:
    bare = reach(j, False)
    worn = reach(j, True)
    want = [j["share"] * b for b in bare]
    motion.append(dict(
        bone=j["bone"], share_asked=j["share"], bare_deg=bare, with_clothes_deg=worn,
        kept=round(sum(worn) / sum(bare), 3) if sum(bare) else 1.0,
        meets_share=all(w >= x - (15 if j["kind"] == "swivel" else args.step) for w, x in zip(worn, want)),
        clothing_cut_back_mm3=j["cut_back_mm3"],
    ))
    log("motion", j["bone"], bare, worn)
short = [m["bone"] for m in motion if not m["meets_share"]]
if short:
    notes.append(f"Clothing still holds these joints below the share asked: {short}")

kept = {}
for name in names:
    now = sum(x["volume_mm3"] for x in pieces if x["garment"] == name)
    kept[name] = round(now / whole_volume[name], 3)
    if kept[name] < 0.6:
        notes.append(f"Only {kept[name]:.0%} of {name} is left. Lower --motion, or hold a joint with --motion-at")

body_report = {k: measure(parts[k]) for k in sorted(changed)}
(out / "STL").mkdir(parents=True)
for k, o in list(objects.items()) + [(k, parts[k]) for k in sorted(changed)]:
    activate(o)
    bpy.ops.wm.stl_export(filepath=str(out / "STL" / (k + ".stl")), export_selected_objects=True)
bpy.ops.wm.save_as_mainfile(filepath=str(out / "clothes.blend"), compress=True)

summary = dict(
    source=rig["source"],
    read_from=source,
    garments=names,
    share_of_motion_asked=args.motion,
    share_at=share_at,
    garment_volume_kept=kept,
    fitted=report,
    pieces=pieces,
    body_parts_changed=sorted(changed),
    closed=all(x["open_or_nonmanifold_edges"] == 0 for x in pieces + list(body_report.values())),
    single_piece=all(x["loose_parts"] == 1 for x in pieces + list(body_report.values())),
    all_slide_off=all(x["slides_off"] for x in pieces),
    clear_of_body=all(x["clear_of_body"] for x in pieces),
    motion=motion,
    body_parts=body_report,
    notes=notes,
)
(out / "clothes.json").write_text(json.dumps(summary, indent=2) + "\n")
print(json.dumps({k: v for k, v in summary.items() if k not in ("body_parts", "pieces", "fitted")}, indent=2))

"""Parametric body proportions keyed on torso length. Millimetres throughout.

  python3 figure/body.py --type athletic --height 152 --out private/hero/spec.json
  python3 figure/body.py --type average --torso 44 --set thigh_length=40

Pure Python. Torso length is the distance from the hip joints up to the
shoulder line, and every other dimension is a dimensionless ratio of it.
Segment lengths follow Drillis and Contini's proportions of stature. Girths
and the body-type multipliers are stylisation estimates, not survey data.
"""

import argparse
import dataclasses
import json
import math
from pathlib import Path

import joints as lib

# name: (ratio to torso length, multiplier group, plain label)
BASE = {
    "head_height": (0.451, "head", "Head height"),
    "neck_length": (0.181, "neck", "Neck length"),
    "torso_length": (1.0, None, "Torso length"),
    "thigh_length": (0.851, "legs", "Thigh length"),
    "shin_length": (0.854, "legs", "Shin length"),
    "foot_height": (0.135, None, "Ankle height"),
    "upper_arm_length": (0.646, "arms", "Upper arm length"),
    "forearm_length": (0.507, "arms", "Forearm length"),
    "hand_length": (0.375, "arms", "Hand length"),
    "foot_length": (0.528, None, "Foot length"),
    "shoulder_width": (0.80, "shoulders", "Shoulder width, joint to joint"),
    "hip_width": (0.38, "hips", "Hip width, joint to joint"),
    "head_width": (0.31, "head", "Head width"),
    "head_depth": (0.39, "head", "Head depth"),
    "neck_diameter": (0.23, "muscle", "Neck diameter"),
    "chest_width": (0.635, "shoulders", "Chest width"),
    "chest_depth": (0.44, "build", "Chest depth"),
    "waist_width": (0.555, "waist", "Waist width"),
    "waist_depth": (0.40, "waist", "Waist depth"),
    "pelvis_width": (0.675, "hips", "Pelvis width"),
    "pelvis_depth": (0.44, "build", "Pelvis depth"),
    "upper_arm_diameter": (0.19, "muscle", "Upper arm diameter"),
    "elbow_diameter": (0.16, "muscle", "Elbow diameter"),
    "wrist_diameter": (0.11, "muscle", "Wrist diameter"),
    "hand_width": (0.17, None, "Hand width"),
    "hand_thickness": (0.07, None, "Hand thickness"),
    "thigh_diameter": (0.32, "thigh", "Thigh diameter"),
    "knee_diameter": (0.22, "muscle", "Knee diameter"),
    "calf_diameter": (0.23, "muscle", "Calf diameter"),
    "ankle_diameter": (0.14, "muscle", "Ankle diameter"),
    "foot_width": (0.19, None, "Foot width"),
}
STACK = (
    "foot_height",
    "shin_length",
    "thigh_length",
    "torso_length",
    "neck_length",
    "head_height",
)
SPREAD = 0.15  # a dimension this far from its type's ratio is flagged

# Multipliers on the base ratios, by group. Anything not listed is 1.
TYPES = {
    "average": dict(label="Average", blurb="Baseline adult proportions, about 7.7 heads tall."),
    "athletic": dict(
        label="Athletic",
        blurb="Broad shoulders, narrow waist, fuller limbs.",
        shoulders=1.08, hips=0.97, waist=0.92, muscle=1.15, thigh=1.1,
    ),
    "slender": dict(
        label="Slender",
        blurb="Light build with slightly longer legs.",
        build=0.88, waist=0.88, muscle=0.85, thigh=0.86, shoulders=0.95, legs=1.03,
    ),
    "stocky": dict(
        label="Stocky",
        blurb="Heavy build, shorter legs, thick neck and limbs.",
        build=1.2, waist=1.22, muscle=1.14, thigh=1.18, hips=1.06, legs=0.94,
    ),
    "heroic": dict(
        label="Heroic",
        blurb="Comic-book ideal: small head, long legs, wide shoulders.",
        head=0.9, legs=1.1, shoulders=1.16, waist=0.9, muscle=1.25, thigh=1.18,
    ),
    "long_limbed": dict(
        label="Long-limbed",
        blurb="Lanky, with long arms and legs on a narrow frame.",
        arms=1.08, legs=1.1, build=0.92, waist=0.92, muscle=0.92, thigh=0.92,
    ),
    "compact": dict(
        label="Compact",
        blurb="Short limbs and a slightly larger head.",
        legs=0.9, arms=0.95, head=1.05, neck=0.9,
    ),
    "curvy": dict(
        label="Curvy",
        blurb="Wider hips and thighs, narrower shoulders and waist.",
        hips=1.12, thigh=1.12, shoulders=0.94, waist=0.88, muscle=0.92,
    ),
    "youth": dict(
        label="Youth",
        blurb="Stylised child proportions, about 6 heads tall.",
        head=1.3, legs=0.85, arms=0.9, muscle=0.86, thigh=0.9, shoulders=0.92,
    ),
}
DEFAULT_HEIGHT = 152.0
PRINTER = dict(nozzle_mm=0.4, layer_mm=0.2, tolerance_mm=0.0, fit=0.9, material="PETG")
LEG_GAP_MM = 1.0  # space kept between the thighs so the legs print apart
ARM_DROP_DEG = 30.0  # rest pose: arms this far below horizontal


def ratios(body_type):
    t = TYPES[body_type]
    return {k: r * t.get(group, 1.0) for k, (r, group, _) in BASE.items()}


def tuned_library(printer):
    """The joint library with walls and clearances widened for this printer."""
    return tuple(
        dataclasses.replace(
            j,
            wall_mm=max(j.wall_mm, 2 * printer["nozzle_mm"]),
            clearance_mm=j.clearance_mm + printer["tolerance_mm"],
        )
        for j in lib.LIBRARY
    )


def solve(body_type="average", torso_mm=None, height_mm=None, overrides=None, printer=None):
    """Every dimension in mm from a body type and one or two reference sizes.

    Torso length is the reference. Given a height instead, the torso that
    produces it is solved for. Given both, the legs absorb the difference.
    overrides pins individual dimensions, and everything else follows.
    """
    if body_type not in TYPES:
        raise ValueError("Unknown body type " + str(body_type))
    printer = {**PRINTER, **(printer or {})}
    if printer["material"] not in lib.STRAIN_LIMIT:
        raise ValueError("Material must be one of " + ", ".join(lib.STRAIN_LIMIT))
    if not (0.1 <= printer["nozzle_mm"] <= 1.2 and 0 <= printer["tolerance_mm"] <= 0.5):
        raise ValueError("Use a nozzle of 0.1 to 1.2 mm and a tolerance of 0 to 0.5 mm")
    if not 0.5 <= printer["fit"] <= 1:
        raise ValueError("fit must be 0.5 to 1")
    overrides = dict(overrides or {})
    for k, v in overrides.items():
        if k not in BASE:
            raise ValueError("Unknown dimension " + k)
        if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
            raise ValueError(k + " must be a positive number of millimetres")
    if "torso_length" in overrides:
        torso_mm = overrides.pop("torso_length")
    for name, v in (("torso", torso_mm), ("height", height_mm)):
        if v is not None and not (math.isfinite(v) and 5 <= v <= 3000):
            raise ValueError(f"{name} must be 5 to 3000 mm")
    r = ratios(body_type)
    warnings = []
    fitted = set()
    free = [k for k in STACK if k not in overrides and k != "torso_length"]
    pinned = sum(overrides[k] for k in STACK if k in overrides)
    if torso_mm is None:
        # Solve the torso that gives the requested height.
        target = DEFAULT_HEIGHT if height_mm is None else height_mm
        torso = (target - pinned) / (1 + sum(r[k] for k in free))
        if torso <= 0:
            raise ValueError("The pinned lengths already exceed the height")
        height_mm = None
    else:
        torso = torso_mm
    mm = {k: overrides.get(k, r[k] * torso) for k in BASE}
    mm["torso_length"] = torso
    if height_mm is not None:
        # Torso and height both fixed: the free leg segments make up the rest.
        legs = [k for k in ("thigh_length", "shin_length") if k not in overrides]
        rest = height_mm - sum(mm[k] for k in STACK if k not in legs)
        if not legs or rest <= 0:
            warnings.append(
                f"Height {height_mm:g} mm cannot be reached with this torso and the pinned lengths"
            )
        else:
            scale = rest / sum(mm[k] for k in legs)
            for k in legs:
                mm[k] *= scale
                fitted.add(k)
    dims = {}
    for k, (_, _, label) in BASE.items():
        lo, hi = r[k] * torso * (1 - SPREAD), r[k] * torso * (1 + SPREAD)
        source = (
            "reference" if k == "torso_length"
            else "user" if k in overrides
            else "fitted" if k in fitted
            else "derived"
        )
        typical = lo - 1e-9 <= mm[k] <= hi + 1e-9
        dims[k] = dict(
            label=label,
            mm=round(mm[k], 2),
            ratio=round(mm[k] / torso, 4),
            type_ratio=round(r[k], 4),
            source=source,
            typical_mm=[round(lo, 2), round(hi, 2)],
            typical=typical,
        )
        if not typical:
            warnings.append(
                f"{label} {mm[k]:.1f} mm is outside the typical {lo:.1f} to {hi:.1f} mm for this body type"
            )
    height = sum(mm[k] for k in STACK)
    arm = mm["upper_arm_length"] + mm["forearm_length"] + mm["hand_length"]
    leg = mm["thigh_length"] + mm["shin_length"] + mm["foot_height"]
    spec = dict(
        units="mm",
        body_type=body_type,
        label=TYPES[body_type]["label"],
        reference=dict(torso_length_mm=round(torso, 2)),
        dimensions=dims,
        derived=dict(
            height_mm=round(height, 2),
            heads_tall=round(height / mm["head_height"], 2),
            arm_length_mm=round(arm, 2),
            leg_length_mm=round(leg, 2),
            arm_span_mm=round(mm["shoulder_width"] + 2 * arm, 2),
            leg_to_torso=round(leg / torso, 3),
            arm_to_torso=round(arm / torso, 3),
            shoulder_to_hip=round(mm["shoulder_width"] / mm["hip_width"], 3),
        ),
        printer=printer,
    )
    spec["bones"], spec["segments"] = _build(mm)
    spec["joints"] = _joints(mm, spec["bones"], printer, warnings)
    spec["outline"] = _outline(spec["segments"])
    spec["manufacturing"] = _manufacturing(mm, printer, spec["joints"], warnings)
    spec["warnings"] = warnings
    return spec


def _build(mm):
    """Skeleton and loft rings. Z up, feet at Z = 0, facing -Y, left is +X."""
    t = mm["torso_length"]
    z_ankle = mm["foot_height"]
    z_knee = z_ankle + mm["shin_length"]
    z_hip = z_knee + mm["thigh_length"]
    z_waist = z_hip + 0.4 * t
    z_sh = z_hip + t
    z_head = z_sh + mm["neck_length"]
    z_top = z_head + mm["head_height"]
    drop = math.radians(ARM_DROP_DEG)
    bones = [
        ("pelvis", None, (0, 0, z_hip), (0, 0, z_waist)),
        ("spine_01", "pelvis", (0, 0, z_waist), (0, 0, z_sh)),
        ("neck_01", "spine_01", (0, 0, z_sh), (0, 0, z_head)),
        ("head", "neck_01", (0, 0, z_head), (0, 0, z_top)),
    ]
    segs = [
        dict(bone="pelvis", start=(0, 0, z_hip - 0.1 * t), end=(0, 0, z_waist), rings=[
            (0, 0.55 * mm["pelvis_width"], 0.6 * mm["pelvis_depth"]),
            (0.3, mm["pelvis_width"], mm["pelvis_depth"]),
            (1, mm["waist_width"], mm["waist_depth"]),
        ]),
        dict(bone="spine_01", start=(0, 0, z_waist), end=(0, 0, z_sh), rings=[
            (0, mm["waist_width"], mm["waist_depth"]),
            (0.55, mm["chest_width"], mm["chest_depth"]),
            (0.9, 0.97 * mm["chest_width"], 0.9 * mm["chest_depth"]),
            (1, 0.75 * mm["chest_width"], 0.6 * mm["chest_depth"]),
        ]),
        dict(bone="neck_01", start=(0, 0, z_sh - 0.05 * t), end=(0, 0, z_head + 0.03 * t), rings=[
            (0, mm["neck_diameter"], mm["neck_diameter"]),
            (1, mm["neck_diameter"], mm["neck_diameter"]),
        ]),
        dict(bone="head", start=(0, 0, z_head), end=(0, 0, z_top), rings=[
            (u, mm["head_width"] * s, mm["head_depth"] * s)
            for u, s in ((0, 0.5), (0.12, 0.78), (0.3, 0.95), (0.5, 1), (0.7, 0.95), (0.86, 0.78), (0.96, 0.5), (1, 0.25))
        ]),
    ]

    def limb(bone, a, b, rings, caps=True):
        length = math.dist(a, b)
        if caps:
            # Rounded-off ends that overlap the neighbouring segment.
            (t0, w0, d0), (t1, w1, d1) = rings[0], rings[-1]
            rings = [(t0 - 0.35 * max(w0, d0) / length, 0.75 * w0, 0.75 * d0)] + rings
            rings += [(t1 + 0.35 * max(w1, d1) / length, 0.75 * w1, 0.75 * d1)]
        segs.append(dict(bone=bone, start=a, end=b, rings=rings))

    for s, k in (("l", 1), ("r", -1)):
        d = (k * math.cos(drop), 0, -math.sin(drop))
        sh = (k * mm["shoulder_width"] / 2, 0, z_sh - mm["upper_arm_diameter"] / 2)
        el = tuple(p + q * mm["upper_arm_length"] for p, q in zip(sh, d))
        wr = tuple(p + q * mm["forearm_length"] for p, q in zip(el, d))
        tip = tuple(p + q * mm["hand_length"] for p, q in zip(wr, d))
        hip = (k * mm["hip_width"] / 2, 0, z_hip)
        knee, ankle = (hip[0], 0, z_knee), (hip[0], 0, z_ankle)
        toe = (hip[0], -0.75 * mm["foot_length"], 0)
        bones += [
            ("clavicle_" + s, "spine_01", (0, 0, sh[2]), sh),
            ("upperarm_" + s, "clavicle_" + s, sh, el),
            ("lowerarm_" + s, "upperarm_" + s, el, wr),
            ("hand_" + s, "lowerarm_" + s, wr, tip),
            ("thigh_" + s, "pelvis", hip, knee),
            ("calf_" + s, "thigh_" + s, knee, ankle),
            ("foot_" + s, "calf_" + s, ankle, toe),
        ]
        ua, eb, wd = mm["upper_arm_diameter"], mm["elbow_diameter"], mm["wrist_diameter"]
        # Shoulder mass on the torso side, so the arm root is seated in the
        # body and a shoulder joint has material to hold on to.
        cap = 1.15 * ua
        limb("clavicle_" + s, (k * 0.25 * mm["chest_width"], 0, sh[2]), sh, [(0, cap, cap), (1, cap, cap)])
        limb("upperarm_" + s, sh, el, [(0, ua, ua), (0.35, ua, ua), (1, eb, eb)])
        limb("lowerarm_" + s, el, wr, [(0, eb, eb), (0.25, 1.05 * eb, 1.05 * eb), (1, wd, wd)])
        hw, ht = mm["hand_width"], mm["hand_thickness"]
        limb("hand_" + s, wr, tip, [(0, max(ht, 0.9 * wd), 0.7 * hw), (0.4, ht, hw), (1, 0.7 * ht, 0.7 * hw)])
        th, kn, ca, an = (mm[x + "_diameter"] for x in ("thigh", "knee", "calf", "ankle"))
        # Thighs flatten against each other rather than merge: keep a gap.
        tw = min(th, mm["hip_width"] - LEG_GAP_MM)
        limb("thigh_" + s, hip, knee, [(0, tw, th), (0.2, tw, th), (1, min(kn, tw), kn)])
        limb("calf_" + s, knee, ankle, [(0, kn, kn), (0.3, ca, ca), (1, an, an)])
        fw, fh, fl = mm["foot_width"], mm["foot_height"], mm["foot_length"]
        limb(
            "foot_" + s,
            (hip[0], 0.25 * fl, 0.5 * fh),
            (hip[0], -0.75 * fl, 0.3 * fh),
            [(0, 0.8 * fw, fh), (0.3, fw, fh), (1, 0.9 * fw, 0.6 * fh)],
            caps=False,
        )
    bones = [
        dict(name=n, parent=p, head=[round(x, 3) for x in h], tail=[round(x, 3) for x in tl])
        for n, p, h, tl in bones
    ]
    for s in segs:
        s["start"] = [round(x, 3) for x in s["start"]]
        s["end"] = [round(x, 3) for x in s["end"]]
        s["rings"] = [[round(x, 4) for x in ring] for ring in s["rings"]]
    return bones, segs


def ring_axes(start, end):
    """Unit axis, width direction and depth direction of a segment's rings."""
    a = [q - p for p, q in zip(start, end)]
    n = math.sqrt(sum(x * x for x in a))
    a = [x / n for x in a]
    ref = (0, 1, 0) if abs(a[1]) < 0.9 else (0, 0, 1)
    u = _cross(ref, a)
    n = math.sqrt(sum(x * x for x in u))
    u = [x / n for x in u]
    return a, u, _cross(a, u)


def _cross(p, q):
    return [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]]


def _outline(segments):
    """Front-view polygon per segment as [x, z] pairs, for drawing only."""
    shapes = []
    for s in segments:
        a, u, v = ring_axes(s["start"], s["end"])
        side = u if abs(u[1]) < 0.5 else v
        left, right = [], []
        for t, w, d in s["rings"]:
            c = [p + (q - p) * t for p, q in zip(s["start"], s["end"])]
            half = (w if side is u else d) / 2
            left.append([round(c[0] + side[0] * half, 2), round(c[2] + side[2] * half, 2)])
            right.append([round(c[0] - side[0] * half, 2), round(c[2] - side[2] * half, 2)])
        if abs(a[1]) > 0.9:
            # Seen end-on: draw the widest ring as a box.
            w = max(r[1] for r in s["rings"])
            h = max(r[2] for r in s["rings"])
            x, z = s["start"][0], s["start"][2]
            left = [[round(x - w / 2, 2), round(z - h / 2, 2)], [round(x + w / 2, 2), round(z - h / 2, 2)]]
            right = [[round(x - w / 2, 2), round(z + h / 2, 2)], [round(x + w / 2, 2), round(z + h / 2, 2)]]
        shapes.append(dict(bone=s["bone"], points=left + right[::-1]))
    return shapes


# bone stem, role, dimension that limits the joint
JOINTS = (
    ("spine_01", "waist", ("waist_width", "waist_depth")),
    ("neck_01", "neck", ("neck_diameter",)),
    ("head", "head", ("neck_diameter",)),
    ("upperarm", "shoulder", ("upper_arm_diameter",)),
    ("lowerarm", "elbow", ("elbow_diameter",)),
    ("hand", "wrist", ("wrist_diameter",)),
    ("thigh", "hip", ("thigh_diameter",)),
    ("calf", "knee", ("knee_diameter",)),
    ("foot", "ankle", ("ankle_diameter",)),
)


def _joints(mm, bones, printer, warnings):
    library = tuned_library(printer)
    by_key = {j.key: j for j in library}
    heads = {b["name"]: b["head"] for b in bones}
    rows = []
    for stem, role, limits in JOINTS:
        for name in [stem] if stem in heads else [stem + "_l", stem + "_r"]:
            limb = min(mm[k] for k in limits)
            usable = limb * printer["fit"]
            c = lib.select(role, usable, material=printer["material"], library=library)
            j = by_key.get(c.joint)
            row = dict(
                bone=name,
                role=role,
                position_mm=heads[name],
                limb_diameter_mm=round(limb, 2),
                usable_diameter_mm=round(usable, 2),
                status=c.status,
                joint=c.joint,
                label=j.label if j else "Fused, no joint",
                size_mm=c.size_mm,
                envelope_mm=c.envelope_mm,
                clearance_mm=round(j.clearance_mm, 3) if j else 0,
                wall_mm=round(j.wall_mm, 2) if j else 0,
                swing_deg=c.swing_deg,
                target_deg=lib.ROLES[role].target_deg,
                length_mm=_hardware_length(c, limb),
                reason=c.reason,
            )
            rows.append(row)
            if c.status != "OK":
                warnings.append(f"{name} {role}: {row['label'].lower()}. {c.reason}")
    return rows


def _hardware_length(choice, limb):
    """Pin, peg or stalk length in mm for the chosen joint."""
    if choice.joint in ("hinge", "double_hinge", "swivel_hinge"):
        return round(limb, 1)  # the pin spans the limb
    if choice.joint == "swivel":
        return round(1.5 * choice.size_mm, 1)
    if choice.joint in ("ball", "barbell"):
        return round(choice.size_mm, 1)  # stalk from cup floor to ball centre, nominal
    if choice.joint == "flexure":
        return 4.0
    return 0


def _manufacturing(mm, printer, joints, warnings):
    wall = max(1.2, 3 * printer["nozzle_mm"])
    thin = [
        k for k in BASE
        if k.endswith(("_diameter", "_thickness")) and mm[k] < 2 * wall
    ]
    for k in thin:
        warnings.append(
            f"{BASE[k][2]} {mm[k]:.1f} mm is under two walls ({2 * wall:.1f} mm) and will be fragile"
        )
    if mm["thigh_diameter"] > mm["hip_width"] - LEG_GAP_MM:
        warnings.append(
            f"Thigh diameter {mm['thigh_diameter']:.1f} mm is wider than the hip spacing allows: "
            f"the thighs are flattened to {mm['hip_width'] - LEG_GAP_MM:.1f} mm across to keep a "
            f"{LEG_GAP_MM:.0f} mm gap between the legs"
        )
    ok = [j for j in joints if j["status"] == "OK"]
    need = [
        lib.required_diameter(j["role"], material=printer["material"], library=tuned_library(printer))
        / j["usable_diameter_mm"]
        for j in joints
        if j["status"] != "OK"
    ]
    return dict(
        min_wall_mm=round(wall, 2),
        seam_gap_mm=0.2,
        layer_mm=printer["layer_mm"],
        thin_dimensions=thin,
        articulation_score=round(len(ok) / len(joints), 3),
        # Scaling the whole figure by this factor makes every joint OK.
        scale_for_all_ok=round(max([1.0] + need), 3),
    )


def catalogue():
    """Every body type at the default height, for a chooser."""
    out = []
    for key, t in TYPES.items():
        s = solve(key)
        out.append(dict(
            key=key,
            label=t["label"],
            blurb=t["blurb"],
            height_mm=s["derived"]["height_mm"],
            torso_mm=s["reference"]["torso_length_mm"],
            heads_tall=s["derived"]["heads_tall"],
            outline=s["outline"],
        ))
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--type", default="average", choices=sorted(TYPES))
    p.add_argument("--torso", type=float, help="Torso length in mm, the reference")
    p.add_argument("--height", type=float, help="Overall height in mm")
    p.add_argument("--set", action="append", default=[], metavar="NAME=MM")
    p.add_argument("--nozzle", type=float, default=PRINTER["nozzle_mm"])
    p.add_argument("--tolerance", type=float, default=PRINTER["tolerance_mm"])
    p.add_argument("--material", default=PRINTER["material"])
    p.add_argument("--out", type=Path, help="Write spec.json here")
    a = p.parse_args()
    pins = {}
    for item in a.set:
        name, _, value = item.partition("=")
        pins[name] = float(value)
    spec = solve(
        a.type, a.torso, a.height, pins,
        dict(nozzle_mm=a.nozzle, tolerance_mm=a.tolerance, material=a.material),
    )
    if a.out:
        with a.out.open("x") as f:
            f.write(json.dumps(spec, indent=2) + "\n")
    print(f"{spec['label']}: torso {spec['reference']['torso_length_mm']} mm, "
          f"height {spec['derived']['height_mm']} mm, {spec['derived']['heads_tall']} heads")
    for k, d in spec["dimensions"].items():
        print(f"  {d['label']:32}{d['mm']:8.2f} mm   x{d['ratio']:<7} {d['source']}")
    for j in spec["joints"]:
        print(f"  {j['status']:8}{j['bone']:12}{j['label']:24}{j['size_mm']:>5} mm  swing {j['swing_deg']}")
    for w in spec["warnings"]:
        print("  !", w)

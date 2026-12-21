"""Choose a joint for every rig joint from rig.json. Writes plan.json and plan.csv.

  python figure/plan.py private/hero --material PETG

Pure Python. A plan is a screening result, not a qualified design.
"""

import argparse
import csv
import json
from pathlib import Path

import joints as lib
import roles


def rig_target(limits):
    """Swing each side of neutral implied by rig limits, or None."""
    spans = [max(abs(a), abs(b)) for a, b in limits.values()]
    return max(spans) if spans else None


def plan(rig, material="PETG", fit=0.9):
    """fit is the share of the inscribed diameter a joint may occupy."""
    if material not in lib.STRAIN_LIMIT:
        raise ValueError("Material must be one of " + ", ".join(lib.STRAIN_LIMIT))
    if not 0.5 <= fit <= 1:
        raise ValueError("fit must be 0.5 to 1")
    found = rig["joints"]
    # Left and right share one choice, sized for the thinner of the two.
    paired = {}
    for j in found:
        if j["section"]:
            key = roles.pair_key(j["bone"])
            paired[key] = min(paired.get(key, 1e9), j["section"]["inscribed_mm"])
    rows = []
    scale = 1.0
    for j in found:
        target = rig_target(j["rig_limits_deg"])
        row = dict(
            bone=j["bone"],
            role=j["role"],
            side=j["side"],
            available_mm=None,
            status="UNKNOWN",
            joint="none",
            size_mm=0,
            envelope_mm=0,
            swing_deg=0,
            target_deg=lib.ROLES[j["role"]].target_deg if target is None else target,
            reason="No closed outline at this joint. Check weights and mesh",
        )
        if j["section"]:
            usable = paired[roles.pair_key(j["bone"])] * fit
            c = lib.select(j["role"], usable, target, material)
            row.update(
                available_mm=round(usable, 2),
                status=c.status,
                joint=c.joint,
                size_mm=c.size_mm,
                envelope_mm=c.envelope_mm,
                swing_deg=c.swing_deg,
                reason=c.reason,
            )
            need = lib.required_diameter(j["role"], target, material)
            if c.status != "OK" and need:
                scale = max(scale, need / usable)
        rows.append(row)
    n = len(rows)
    ok = sum(r["status"] == "OK" for r in rows)
    summary = dict(
        source=rig["source"],
        height_mm=rig["height_mm"],
        material=material,
        joints=n,
        ok=ok,
        limited=sum(r["status"] == "LIMITED" for r in rows),
        fused=sum(r["status"] == "FUSED" for r in rows),
        unknown=sum(r["status"] == "UNKNOWN" for r in rows),
        articulation_score=round(ok / n, 3) if n else None,
        # Height at which every measured joint would get an OK choice.
        height_for_all_ok_mm=round(rig["height_mm"] * scale, 1),
        open_meshes=[
            m["name"] for m in rig["meshes"] if m["open_or_nonmanifold_edges"]
        ],
    )
    return dict(summary=summary, joints=rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path, help="Folder holding rig.json")
    p.add_argument("--material", default="PETG", choices=sorted(lib.STRAIN_LIMIT))
    p.add_argument("--fit", type=float, default=0.9)
    a = p.parse_args()
    result = plan(json.loads((a.folder / "rig.json").read_text()), a.material, a.fit)
    with (a.folder / "plan.json").open("x") as f:
        f.write(json.dumps(result, indent=2) + "\n")
    with (a.folder / "plan.csv").open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(result["joints"][0]))
        w.writeheader()
        w.writerows(result["joints"])
    for r in result["joints"]:
        print(
            f"{r['status']:8}{r['bone']:18}{r['role']:10}"
            f"{r['joint']:>13} {r['size_mm']:<5} in {r['available_mm']} mm  {r['reason']}"
        )
    print(json.dumps(result["summary"], indent=2))

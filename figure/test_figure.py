import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import joints
import roles
from plan import plan

HERE = Path(__file__).resolve().parent
BLENDER = (
    os.getenv("BLENDER_BIN")
    or shutil.which("blender")
    or "/Applications/Blender.app/Contents/MacOS/Blender"
)


class TestRoles(unittest.TestCase):
    def test_naming_schemes(self):
        for name, want, side in [
            ("upperarm_l", "shoulder", "L"),
            ("lowerarm_twist_01_r", None, "R"),
            ("DEF-forearm.L.001", "elbow", "L"),
            ("mixamorig:LeftArm", "shoulder", "L"),
            ("mixamorig:RightForeArm", "elbow", "R"),
            ("mixamorig:LeftHandIndex1", "finger", "L"),
            ("mixamorig:RightUpLeg", "hip", "R"),
            ("mixamorig:LeftLeg", "knee", "L"),
            ("mixamorig:HeadTop_End", None, ""),
            ("calf_r", "knee", "R"),
            ("ball_l", None, "L"),
            ("spine_01", "waist", ""),
            ("pelvis", None, ""),
        ]:
            self.assertEqual(roles.role(name), want, name)
            self.assertEqual(roles.side(name), side, name)

    def test_chains_give_one_joint(self):
        parents = {
            "spine": None,
            "spine.001": "spine",
            "spine.002": "spine.001",
            "upper_arm.L": "spine.002",
            "upper_arm.L.001": "upper_arm.L",
            "forearm.L": "upper_arm.L.001",
        }
        self.assertEqual(
            roles.assign(parents),
            {"spine.001": "waist", "upper_arm.L": "shoulder", "forearm.L": "elbow"},
        )

    def test_pairs(self):
        self.assertEqual(roles.pair_key("thigh_l"), roles.pair_key("thigh_r"))
        self.assertEqual(
            roles.pair_key("mixamorig:LeftLeg"), roles.pair_key("mixamorig:RightLeg")
        )


class TestJoints(unittest.TestCase):
    def test_fit_drives_choice(self):
        self.assertEqual(joints.select("elbow", 6).status, "OK")
        self.assertEqual(joints.select("elbow", 6).joint, "hinge")
        thin = joints.select("elbow", 3)
        self.assertEqual((thin.status, thin.joint), ("LIMITED", "flexure"))
        self.assertEqual(joints.select("elbow", 1.5).status, "FUSED")
        for role in joints.ROLES:
            for d in (2, 4, 6, 9, 14):
                c = joints.select(role, d)
                self.assertLessEqual(c.envelope_mm, d)

    def test_bigger_limb_never_worse(self):
        order = {"FUSED": 0, "LIMITED": 1, "OK": 2}
        for role in joints.ROLES:
            last = 0
            for d in range(2, 20):
                now = order[joints.select(role, d).status]
                self.assertGreaterEqual(now, last, (role, d))
                last = now

    def test_required_diameter_is_the_threshold(self):
        for role in joints.ROLES:
            need = joints.required_diameter(role)
            self.assertEqual(joints.select(role, need).status, "OK")
            self.assertNotEqual(joints.select(role, need - 0.01).status, "OK")

    def test_rig_limit_overrides_target(self):
        self.assertEqual(joints.select("hip", 8).joint, "swivel_hinge")
        self.assertEqual(joints.select("hip", 7.5, target_deg=30).joint, "ball")

    def test_compliance(self):
        angle = joints.flexure_max_angle(0.4, 4, joints.STRAIN_LIMIT["PETG"])
        self.assertAlmostEqual(joints.flexure_strain(0.4, 4, angle), 0.02)
        self.assertGreater(
            joints.select("finger", 3, material="TPU").swing_deg,
            joints.select("finger", 3, material="PETG").swing_deg,
        )
        g = joints.gravity_torque([(2.0, 30)])
        self.assertAlmostEqual(g, 0.5886)
        self.assertTrue(joints.holds(1.0, g))
        self.assertFalse(joints.holds(1.0, g, return_nmm=0.2))


class TestPlan(unittest.TestCase):
    def rig(self, left, right):
        def j(bone, side, d):
            return dict(
                bone=bone,
                role="elbow",
                side=side,
                bone_length_mm=20,
                parent_segment="body",
                section=d and dict(inscribed_mm=d),
                rig_limits_deg={},
            )

        return dict(
            source="t",
            height_mm=100,
            meshes=[],
            joints=[j("lowerarm_l", "L", left), j("lowerarm_r", "R", right)],
        )

    def test_sides_match_and_scale(self):
        r = plan(self.rig(8, 5), fit=1)
        self.assertEqual(len({(x["joint"], x["size_mm"]) for x in r["joints"]}), 1)
        self.assertEqual(r["summary"]["height_for_all_ok_mm"], 100)
        thin = plan(self.rig(2.175, 2.175), fit=1)["summary"]
        self.assertEqual(thin["ok"], 0)
        self.assertEqual(thin["height_for_all_ok_mm"], 200)

    def test_missing_outline_is_unknown(self):
        r = plan(self.rig(None, 6))
        self.assertEqual([x["status"] for x in r["joints"]], ["UNKNOWN", "OK"])


@unittest.skipUnless(Path(BLENDER).exists(), "Blender not found")
class TestIngest(unittest.TestCase):
    def test_known_cylinders(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for script, rest in [
                ("make_test_rig.py", [tmp / "rig.blend"]),
                ("ingest.py", [tmp / "rig.blend", tmp / "out", "--height", "152"]),
            ]:
                subprocess.run(
                    [BLENDER, "-b", "--factory-startup", "--python-exit-code", "1"]
                    + ["-P", str(HERE / script), "--"]
                    + [str(x) for x in rest],
                    check=True,
                    capture_output=True,
                    timeout=240,
                )
            rig = json.loads((tmp / "out/rig.json").read_text())
        self.assertEqual(len(rig["joints"]), 15)
        self.assertIn("clavicle_l", rig["unmapped_bones"])
        mm = 152 / 1.8
        radius = dict(upperarm=0.045, lowerarm=0.035, thigh=0.07, calf=0.05, head=0.1)
        for j in rig["joints"]:
            key = j["bone"].split("_")[0]
            if key in radius:
                want = 2 * radius[key] * mm
                self.assertAlmostEqual(j["section"]["inscribed_mm"], want, delta=want * 0.01)
        self.assertEqual(plan(rig)["summary"]["unknown"], 0)


if __name__ == "__main__":
    unittest.main()

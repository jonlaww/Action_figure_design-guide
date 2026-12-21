import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import body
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
                cut=d and dict(inscribed_mm=d),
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


class TestBody(unittest.TestCase):
    def test_height_solves_the_torso(self):
        s = body.solve("average", height_mm=152)
        mm = {k: v["mm"] for k, v in s["dimensions"].items()}
        self.assertAlmostEqual(s["reference"]["torso_length_mm"], 43.78, places=2)
        self.assertAlmostEqual(sum(mm[k] for k in body.STACK), 152, delta=0.05)
        self.assertAlmostEqual(s["derived"]["heads_tall"], 7.7, delta=0.05)

    def test_torso_drives_every_dimension(self):
        s = body.solve("athletic", torso_mm=50)
        r = body.ratios("athletic")
        for k, v in s["dimensions"].items():
            self.assertAlmostEqual(v["mm"], r[k] * 50, places=2, msg=k)
            self.assertTrue(v["typical"])
        self.assertEqual(s["dimensions"]["torso_length"]["source"], "reference")

    def test_pinned_dimension_is_kept_and_rest_follow(self):
        s = body.solve("average", height_mm=152, overrides={"thigh_length": 50})
        d = s["dimensions"]
        self.assertEqual((d["thigh_length"]["mm"], d["thigh_length"]["source"]), (50, "user"))
        self.assertFalse(d["thigh_length"]["typical"])
        self.assertAlmostEqual(s["derived"]["height_mm"], 152, delta=0.05)
        self.assertLess(s["reference"]["torso_length_mm"], 43.78)
        self.assertTrue(any("Thigh length" in w for w in s["warnings"]))

    def test_torso_and_height_fit_the_legs(self):
        s = body.solve("average", torso_mm=40, height_mm=152)
        d = s["dimensions"]
        self.assertEqual(s["reference"]["torso_length_mm"], 40)
        self.assertAlmostEqual(s["derived"]["height_mm"], 152, delta=0.05)
        self.assertEqual(d["shin_length"]["source"], "fitted")
        self.assertAlmostEqual(d["head_height"]["mm"], 0.451 * 40, places=2)

    def test_every_type_is_a_plausible_body(self):
        for key in body.TYPES:
            s = body.solve(key)
            d = s["derived"]
            self.assertAlmostEqual(d["height_mm"], 152, delta=0.05, msg=key)
            self.assertTrue(5 < d["heads_tall"] < 9.5, key)
            self.assertGreater(d["shoulder_to_hip"], 1.4, key)
            self.assertEqual(len(s["joints"]), 15)
            left = {j["bone"][:-2]: j for j in s["joints"] if j["bone"].endswith("_l")}
            for j in s["joints"]:
                if j["bone"].endswith("_r"):
                    twin = left[j["bone"][:-2]]
                    self.assertEqual((j["joint"], j["size_mm"]), (twin["joint"], twin["size_mm"]))
                    self.assertAlmostEqual(j["position_mm"][0], -twin["position_mm"][0])

    def test_printer_settings_reach_the_joints(self):
        loose = body.solve(printer=dict(tolerance_mm=0.1, nozzle_mm=0.8))
        tight = body.solve()
        pick = lambda s: next(j for j in s["joints"] if j["bone"] == "calf_l")
        self.assertAlmostEqual(pick(loose)["clearance_mm"], pick(tight)["clearance_mm"] + 0.1)
        self.assertGreaterEqual(pick(loose)["wall_mm"], 1.6)
        self.assertGreaterEqual(loose["manufacturing"]["min_wall_mm"], 2.4)

    def test_bigger_figure_articulates_better(self):
        small, big = body.solve(height_mm=90), body.solve(height_mm=300)
        self.assertLess(
            small["manufacturing"]["articulation_score"], big["manufacturing"]["articulation_score"]
        )
        self.assertEqual(big["manufacturing"]["scale_for_all_ok"], 1.0)

    def test_bad_input_is_refused(self):
        for kw in (
            dict(body_type="giant"),
            dict(torso_mm=-4),
            dict(overrides={"tail_length": 9}),
            dict(overrides={"thigh_length": 0}),
            dict(printer=dict(material="STEEL")),
            dict(height_mm=20, overrides={"thigh_length": 40}),
        ):
            with self.assertRaises(ValueError, msg=kw):
                body.solve(**kw)


class TestStudio(unittest.TestCase):
    def test_endpoints(self):
        import threading
        import urllib.error
        import urllib.request
        import studio

        server = studio.ThreadingHTTPServer(("127.0.0.1", 0), studio.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}"

        def post(payload):
            req = urllib.request.Request(url + "/solve", json.dumps(payload).encode())
            return json.load(urllib.request.urlopen(req))

        self.assertIn(b"Body studio", urllib.request.urlopen(url + "/").read())
        types = json.load(urllib.request.urlopen(url + "/types"))["types"]
        self.assertEqual({t["key"] for t in types}, set(body.TYPES))
        self.assertEqual(post(dict(body_type="heroic", torso_mm=44)), body.solve("heroic", 44))
        for bad in (dict(body_type="giant"), dict(shell="ls")):
            with self.assertRaises(urllib.error.HTTPError) as e:
                post(bad)
            self.assertEqual(e.exception.code, 400)


def blender(script, *rest):
    run = subprocess.run(
        [BLENDER, "-b", "--factory-startup", "--python-exit-code", "1"]
        + ["-P", str(HERE / script), "--"]
        + [str(x) for x in rest],
        capture_output=True,
        timeout=600,
    )
    if run.returncode:
        # Say what went wrong inside Blender, not only that it did.
        print(script, "failed:\n" + run.stderr.decode()[-1500:], file=sys.stderr)
        run.check_returncode()


@unittest.skipUnless(Path(BLENDER).exists(), "Blender not found")
class TestBlender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.out = out = Path(tmp.name) / "out"
        source = Path(tmp.name) / "rig.blend"
        blender("make_test_rig.py", source)
        blender("ingest.py", source, out, "--height", "152")
        cls.rig = json.loads((out / "rig.json").read_text())
        (out / "plan.json").write_text(json.dumps(plan(cls.rig)))
        blender("cut.py", source, out)
        cls.cut = json.loads((out / "cut/cut.json").read_text())
        cls.stl = sorted(f.stem for f in (out / "cut/STL").glob("*.stl"))

    def test_known_cylinders(self):
        rig = self.rig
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

    def test_cut_moves_to_the_narrow_side(self):
        cut = {j["bone"]: j["cut"] for j in self.rig["joints"]}
        self.assertEqual(cut["head"]["side"], "parent")
        self.assertEqual(cut["thigh_l"]["side"], "child")

    def test_rig_limit_becomes_the_target(self):
        row = {r["bone"]: r for r in plan(self.rig)["joints"]}["thigh_l"]
        self.assertEqual((row["target_deg"], row["joint"]), (30, "ball"))

    def test_parts_are_closed_and_separate(self):
        s = self.cut["summary"]
        self.assertEqual(s["joints_built"], 13)
        self.assertEqual((s["parts"], s["parts_expected"]), (14, 14))
        self.assertEqual(len(self.stl), 14)
        self.assertEqual(s["open_parts"] + s["parts_with_loose_pieces"], [])
        self.assertEqual(s["neutral_collisions"], 0)
        self.assertTrue(0.9 < s["volume_retained"] < 1.02)
        self.assertEqual(
            {j["built"] for j in self.cut["joints"]}, {"ball", "hinge", "swivel", "none"}
        )

    def test_measured_motion_matches_design(self):
        s = self.cut["summary"]
        self.assertEqual(s["joints_meeting_design"], s["joints_built"])
        knee = {j["bone"]: j for j in self.cut["joints"]}["calf_l"]
        self.assertGreaterEqual(min(knee["measured_swing_deg"]), 125)
        self.assertEqual(set(knee["stopped_by"]), {"thigh_l"})


SCULPT = """
import json, sys
sys.path.insert(0, {here!r})
import bpy, numpy as np
import meshkit, sculpt
out = {out!r}

f = sculpt.Field((-12, -12, -1), (12, 12, 41), 0.25)
f.add(sculpt.ellipsoid((0, 0, 10), (10, 10, 10)))
ball = f.volume()
f.add(sculpt.tube([(0, 0, 18), (0, 0, 37)], [3, 3]), 1.0)
f.settle()
probe = f.shape().distance(*(np.array([[[k]]]) for k in (12.0, 0.0, 10.0)))
skin = f.shape()
f.cut(skin.grown(-1.5))
wall = f.volume()

def build(field, name):
    points, faces = field.mesh()
    me = bpy.data.meshes.new(name)
    me.from_pydata(points.tolist(), [], faces)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o

bpy.ops.wm.read_factory_settings(use_empty=True)
hollow = meshkit.measure(build(f, "Hollow"))
bpy.data.objects.remove(bpy.data.objects["Hollow"])
g = sculpt.Field((-12, -12, -1), (12, 12, 41), 0.25)
g.add(skin)
before = g.volume()
g.raise_by(lambda x, y, z: 0.5 * (y < 0) * (np.abs(z - 10) < 4), (-12, -12, 0), (12, 12, 20))
solid = meshkit.measure(build(g, "Doll"))
bpy.ops.wm.save_as_mainfile(filepath=out + "/doll.blend")

# The same shape as line art: light inside, dark outline, light paper.
import sheet
y, x = np.mgrid[0:500, 0:400]
def drawing(path, reach):
    inside = lambda r: (np.hypot(x - 200, y - 350) < 100 * reach - r) | ((np.abs(x - 200) < 30 - r) & (y > 50 + r) & (y < 300))
    rgb = np.full((500, 400, 3), 0.9, np.float32)
    rgb[inside(0)] = 0.05
    rgb[inside(6)] = 0.9
    sheet.write_picture(path, rgb)
drawing(out + "/right_size.png", 1.0)
drawing(out + "/too_wide.png", 1.4)
json.dump(dict(ball=ball, wall=wall, probe=float(probe.item()), hollow=hollow, before=before, solid=solid), open(out + "/sculpt.json", "w"))
"""


@unittest.skipUnless(Path(BLENDER).exists(), "Blender not found")
class TestSculpt(unittest.TestCase):
    def test_sculpt_and_measure_against_a_drawing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "make.py").write_text(SCULPT.format(here=str(HERE), out=str(tmp)))
            blender(tmp / "make.py")
            made = json.loads((tmp / "sculpt.json").read_text())
            self.assertAlmostEqual(made["ball"], 4188.8, delta=25)
            self.assertAlmostEqual(made["probe"], 2.0, delta=0.05)
            for part in (made["solid"], made["hollow"]):
                self.assertEqual(part["open_or_nonmanifold_edges"], 0)
            self.assertEqual(made["solid"]["loose_parts"], 1)
            # Faces look outwards, so the volume is positive and agrees with the samples.
            self.assertGreater(made["solid"]["volume_mm3"], made["before"])
            self.assertAlmostEqual(made["hollow"]["volume_mm3"], made["wall"], delta=made["wall"] * 0.02)
            # A 1.5 mm wall all round a 10 mm ball and a 3 mm rod.
            self.assertAlmostEqual(made["wall"], 1930, delta=80)

            blender("sheet.py", tmp / "doll.blend", tmp / "sheet",
                    "--view", f"front={tmp / 'right_size.png'}", "--view", f"left={tmp / 'too_wide.png'}")
            views = json.loads((tmp / "sheet/sheet.json").read_text())["views"]
            self.assertGreater(views["front"]["overlap"], 0.96)
            self.assertLess(views["front"]["outline_typical_mm"], 0.3)
            self.assertLess(views["left"]["overlap"], 0.8)
            self.assertTrue((tmp / "sheet/front.png").exists())


@unittest.skipUnless(Path(BLENDER).exists(), "Blender not found")
class TestSlopingArms(unittest.TestCase):
    def test_shoulders_stay_in_one_piece(self):
        with tempfile.TemporaryDirectory() as tmp:
            rig, out = Path(tmp) / "rig.blend", Path(tmp) / "out"
            blender("make_test_rig.py", rig, "--slope")
            blender("ingest.py", rig, out, "--height", "152")
            (out / "plan.json").write_text(json.dumps(plan(json.loads((out / "rig.json").read_text()))))
            blender("cut.py", rig, out)
            cut = json.loads((out / "cut/cut.json").read_text())
            self.assertEqual(cut["summary"]["parts_with_loose_pieces"], [])
            self.assertEqual(cut["summary"]["open_parts"], [])
            shoulders = [j for j in cut["joints"] if j["role"] == "shoulder"]
            self.assertEqual(len(shoulders), 2)
            for j in shoulders:
                self.assertNotEqual(j["built"], "none")


@unittest.skipUnless(Path(BLENDER).exists(), "Blender not found")
class TestGeneratedBody(unittest.TestCase):
    def test_spec_to_cut_parts(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        spec = body.solve("athletic", height_mm=152)
        (root / "spec.json").write_text(json.dumps(spec))
        blender("make_body.py", root / "spec.json", root / "body.blend")
        blender("ingest.py", root / "body.blend", root / "run", "--height", "152")
        rig = json.loads((root / "run/rig.json").read_text())
        # The mesh comes out at the size the spec asked for.
        self.assertAlmostEqual(rig["extent_mm"][2], 152, delta=0.01)
        self.assertAlmostEqual(rig["mm_per_source_unit"], 1, delta=0.01)
        cut = {j["bone"]: j["cut"] for j in rig["joints"]}
        mm = {k: v["mm"] for k, v in spec["dimensions"].items()}
        self.assertAlmostEqual(cut["upperarm_l"]["inscribed_mm"], mm["upper_arm_diameter"], delta=0.5)
        self.assertAlmostEqual(cut["thigh_l"]["inscribed_mm"], mm["thigh_diameter"], delta=0.5)
        (root / "run/plan.json").write_text(json.dumps(plan(rig)))
        blender("cut.py", root / "body.blend", root / "run")
        s = json.loads((root / "run/cut/cut.json").read_text())["summary"]
        self.assertEqual(s["joints_built"], s["joints_planned"])
        self.assertEqual(s["joints_meeting_design"], s["joints_built"])
        self.assertEqual(s["parts"], s["parts_expected"])
        self.assertEqual(s["open_parts"] + s["parts_with_loose_pieces"], [])
        self.assertEqual(s["neutral_collisions"], 0)


@unittest.skipUnless(Path(BLENDER).exists(), "Blender not found")
class TestHead(unittest.TestCase):
    """The head step works from the shape it is given, with or without hair."""

    def build(self, *rig_options):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        blender("make_test_rig.py", root / "rig.blend", *rig_options)
        blender("ingest.py", root / "rig.blend", root / "run", "--height", "152")
        (root / "run/plan.json").write_text(json.dumps(plan(json.loads((root / "run/rig.json").read_text()))))
        blender("cut.py", root / "rig.blend", root / "run", "--skip", "head")
        cut = json.loads((root / "run/cut/cut.json").read_text())
        self.assertNotIn("head", cut["parts"])
        blender("head.py", root / "run")
        return json.loads((root / "run/head/head.json").read_text())

    def check(self, h):
        self.assertTrue(h["closed"] and h["single_piece"] and h["neutral_clear"])
        self.assertEqual(set(h["parts"]), {"neck_post", "head_back", "face"})
        self.assertEqual(len(h["pegs_mm"]), 2)
        self.assertTrue(h["meets_design"])
        self.assertGreaterEqual(min(h["measured_swing_deg"]["nod"] + h["measured_swing_deg"]["tilt"]), 25)
        self.assertEqual(h["measured_swing_deg"]["turn"], [180, 180])
        self.assertGreaterEqual(h["socket_wall_mm"], 1.2)
        self.assertEqual(h["stalk_mm"], h["ball_mm"] / 2)

    def test_plain_head(self):
        h = self.build()
        self.check(h)
        self.assertEqual(h["notes"], [])
        # A bare cylinder head splits into two halves of the same height.
        self.assertAlmostEqual(h["parts"]["face"]["size_mm"][2], h["parts"]["head_back"]["size_mm"][2], delta=0.1)

    def test_head_with_hair(self):
        h = self.build("--hair")
        self.check(h)
        back, face = h["parts"]["head_back"]["size_mm"], h["parts"]["face"]["size_mm"]
        # The ponytail stays on the back, including the part below the neckline.
        self.assertGreater(back[1], 1.5 * face[1])
        self.assertGreater(back[2], face[2] + 2)
        self.assertTrue(any("below the neckline" in n for n in h["notes"]))


@unittest.skipUnless(Path(BLENDER).exists(), "Blender not found")
class TestHair(unittest.TestCase):
    """Hair set aside as an add-on comes back as snap-on pieces."""

    def test_unknown_addon_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            blender("make_test_rig.py", root / "rig.blend")
            with self.assertRaises(subprocess.CalledProcessError) as e:
                blender("ingest.py", root / "rig.blend", root / "run", "--addon", "Wig")
            self.assertIn("No mesh or material is named", e.exception.stderr.decode())

    def test_hair_over_an_open_scalp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        blender("make_test_rig.py", root / "rig.blend", "--hair", "--open-scalp")
        blender("ingest.py", root / "rig.blend", root / "run", "--height", "152", "--addon", "Hair")
        rig = json.loads((root / "run/rig.json").read_text())
        self.assertEqual(rig["addons"], ["Hair"])
        # The body is measured without the hair, and the hole under it shows.
        body = next(m for m in rig["meshes"] if m["name"] == "Body")
        self.assertGreater(body["open_or_nonmanifold_edges"], 0)
        (root / "run/plan.json").write_text(json.dumps(plan(rig)))
        blender("cut.py", root / "rig.blend", root / "run", "--skip", "head")
        cut = json.loads((root / "run/cut/cut.json").read_text())["summary"]
        self.assertEqual(cut["holes_closed_under_addons"], 1)
        self.assertEqual(cut["open_parts"] + cut["parts_with_loose_pieces"], [])
        self.assertEqual(cut["addons"]["Hair"]["open_or_nonmanifold_edges"], 0)
        blender("head.py", root / "run")
        head = json.loads((root / "run/head/head.json").read_text())
        # A bald head again: both halves are the same height and nothing hangs below.
        self.assertTrue(head["closed"] and head["single_piece"] and head["meets_design"])
        self.assertAlmostEqual(head["parts"]["face"]["size_mm"][2], head["parts"]["head_back"]["size_mm"][2], delta=0.1)
        self.assertEqual(head["notes"], [])
        blender("hair.py", root / "run")
        h = json.loads((root / "run/hair/hair.json").read_text())
        self.assertTrue(h["closed"] and h["single_piece"] and h["all_slide_off"] and h["clear_of_body"])
        # This head is a plain cylinder, so the hair lifts off the top in one piece.
        self.assertEqual(h["way_chosen"], ["top"])
        self.assertEqual(len(h["pieces"]), 1)
        self.assertGreaterEqual(len(h["pieces"][0]["pegs"]), 1)
        self.assertGreater(h["pieces"][0]["volume_mm3"], 0.9 * cut["addons"]["Hair"]["volume_mm3"])
        for name in ["hair_1"] + h["head_parts_changed"]:
            self.assertTrue((root / "run/hair/STL" / (name + ".stl")).exists())
        # The ponytail meets the back when the head nods, and nowhere else.
        self.assertEqual(h["swing_bare_deg"], head["measured_swing_deg"])
        self.assertLess(min(h["swing_with_hair_deg"]["nod"]), min(h["swing_bare_deg"]["nod"]))
        self.assertEqual(h["swing_with_hair_deg"]["tilt"], h["swing_bare_deg"]["tilt"])


@unittest.skipUnless(Path(BLENDER).exists(), "Blender not found")
class TestClothes(unittest.TestCase):
    """A coat modelled as open sheets becomes pieces that let the joints move."""

    def test_coat(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        blender("make_test_rig.py", root / "rig.blend", "--coat")
        blender("ingest.py", root / "rig.blend", root / "run", "--height", "152", "--addon", "Coat")
        rig = json.loads((root / "run/rig.json").read_text())
        (root / "run/plan.json").write_text(json.dumps(plan(rig)))
        blender("cut.py", root / "rig.blend", root / "run")
        cut = json.loads((root / "run/cut/cut.json").read_text())
        self.assertEqual(cut["summary"]["addons_thickened_from_sheets"], ["Coat"])
        self.assertEqual(cut["summary"]["open_parts"] + cut["summary"]["parts_with_loose_pieces"], [])
        blender("clothes.py", root / "run", "--motion-at", "thigh_l=0")
        c = json.loads((root / "run/clothes/clothes.json").read_text())
        self.assertTrue(c["closed"] and c["single_piece"] and c["all_slide_off"] and c["clear_of_body"])
        # The coat is slit at the waist, shoulders and elbows, and nowhere else.
        self.assertEqual(
            {x["on"] for x in c["pieces"]},
            {"body", "spine_01", "upperarm_l", "upperarm_r", "lowerarm_l", "lowerarm_r"},
        )
        self.assertGreater(c["garment_volume_kept"]["Coat"], 0.8)
        for name in [x["name"] for x in c["pieces"]] + c["body_parts_changed"]:
            self.assertTrue((root / "run/clothes/STL" / (name + ".stl")).exists())
        motion = {m["bone"]: m for m in c["motion"]}
        bare = {j["bone"]: j["measured_swing_deg"] for j in cut["joints"] if j.get("measured_swing_deg")}
        for bone, m in motion.items():
            # The bare sweep here agrees with the one the cut step made.
            self.assertEqual(m["bare_deg"], bare[bone])
            self.assertTrue(m["meets_share"], bone)
            self.assertTrue(all(w <= b for w, b in zip(m["with_clothes_deg"], m["bare_deg"])))
        # Joints the coat does not reach keep all their motion.
        for bone in ("calf_l", "foot_r", "neck_01"):
            self.assertEqual(motion[bone]["kept"], 1.0)
        # Sleeves cost the arms some swing, but half is kept as asked.
        for bone in ("upperarm_l", "lowerarm_r"):
            self.assertGreater(motion[bone]["clothing_cut_back_mm3"], 0)
            self.assertLess(motion[bone]["kept"], 1.0)
            self.assertGreaterEqual(motion[bone]["kept"], 0.4)
        # A joint held at 0 has no clothing cut for it.
        self.assertEqual(motion["thigh_l"]["clothing_cut_back_mm3"], 0.0)
        self.assertGreater(motion["thigh_r"]["clothing_cut_back_mm3"], 0)


@unittest.skipUnless(Path(BLENDER).exists(), "Blender not found")
class TestSlopingSleeves(unittest.TestCase):
    """Sleeves that meet the coat at a slant still come away at the shoulder."""

    def test_sleeves_are_parted_and_waist_is_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            rig, out = Path(tmp) / "rig.blend", Path(tmp) / "run"
            blender("make_test_rig.py", rig, "--coat", "--slope")
            blender("ingest.py", rig, out, "--height", "152", "--addon", "Coat")
            (out / "plan.json").write_text(json.dumps(plan(json.loads((out / "rig.json").read_text()))))
            blender("cut.py", rig, out)
            hold = [x for b in ("thigh_l", "thigh_r", "spine_01") for x in ("--motion-at", b + "=0")]
            blender("clothes.py", out, "--motion", "0.25", *hold)
            c = json.loads((out / "clothes/clothes.json").read_text())
            self.assertTrue(c["closed"] and c["single_piece"] and c["clear_of_body"])
            worn = {x["on"] for x in c["pieces"]}
            self.assertLessEqual({"upperarm_l", "upperarm_r"}, worn)
            # Held at the waist, the coat's body is not slit there.
            self.assertEqual(len(worn & {"body", "spine_01"}), 1)
            self.assertGreater(c["garment_volume_kept"]["Coat"], 0.9)


if __name__ == "__main__":
    unittest.main()

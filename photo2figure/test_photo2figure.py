"""python -m unittest test_photo2figure   (no slicer needed)"""
import copy, json, tempfile, unittest
from pathlib import Path
from PIL import Image, ImageDraw
import build, check_print, example, plates, slice as sl, trace
CFG = json.loads((Path(__file__).resolve().parent/'settings.json').read_text())


class Pipeline(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.t = tempfile.TemporaryDirectory(); c.d = Path(c.t.name); example.draw(c.d); c.spec, _ = trace.trace(c.d/'front.png', c.d/'side.png'); c.B, c.pins, c.info, c.J, _ = build.assemble(c.spec, CFG)
    @classmethod
    def tearDownClass(c): c.t.cleanup()
    def test_joints_land_where_the_drawing_has_them(s):
        k = 270/1384                                                        # drawn figure: 60 to 1444 px
        for n, (x, y) in dict(R_elbow=(205, 580), R_knee=(88, 1080)).items(): j = s.spec['joints'][n]; s.assertAlmostEqual(j[0], x*k, delta=6); s.assertAlmostEqual(j[2], (1444-y)*k, delta=8)
        s.assertEqual(s.spec['notes'], [])
    def test_every_check_passes(s): s.assertEqual(build.check(s.B, s.pins, s.info, s.J, CFG)[0], [])
    def test_overlap_is_caught(s):
        B = dict(s.B); B['head'] = B['head'].translate((0, 0, -4)); s.assertTrue(any('overlap' in p for p in build.check(B, s.pins, s.info, s.J, CFG)[0]))
    def test_wrong_gap_is_caught(s): s.assertTrue(any('gap' in p for p in build.check(s.B, s.pins, s.info, s.J, CFG | {'ball_gap_mm': .3})[0]))
    def test_corrected_joints_are_kept(s):
        J = copy.deepcopy(s.spec['joints']); J['R_knee'][2] += 5; q, _ = trace.trace(s.d/'front.png', s.d/'side.png', joints=J); s.assertEqual(q['joints'], J); s.assertNotEqual(q['parts']['R_shin'], s.spec['parts']['R_shin'])
    def test_long_coat_is_reported(s):
        im = Image.open(s.d/'front.png'); d = ImageDraw.Draw(im); d.polygon([(410, 600), (590, 600), (680, 1130), (320, 1130)], fill=(90, 110, 60)); im.save(s.d/'coat.png'); q, _ = trace.trace(s.d/'coat.png'); s.assertTrue(any('Clothing hides' in n for n in q['notes'])); s.assertGreater(q['joints']['R_fingertip'][2], 100)
    def test_busy_background_is_refused(s):
        im = Image.effect_noise((600, 900), 90).convert('RGB'); im.save(s.d/'noise.png')
        with s.assertRaises(SystemExit): trace.mask(s.d/'noise.png')
    def test_plates_keep_rafts_apart(s):
        o = s.d/'out'; made = plates.make(s.B, s.info, 270, CFG['bed_mm'], o); s.assertEqual(sum(len([n for n in v if not n.startswith('pin_')]) for v in made.values()), len(s.B)); s.assertGreaterEqual(plates.GAP, 21)
    def test_details_and_extras(s):
        B, p, i, J, _ = build.assemble(s.spec, CFG, Path(__file__).resolve().parent/'example_details.py'); s.assertGreater(B['head'].volume(), s.B['head'].volume()); s.assertIn('stand', B); s.assertEqual(build.check(B, p, i, J, CFG)[0], [])
    def test_supports_off_is_caught(s):
        want = dict(enable_support='1', raft_layers='2', layer_height='0.12', wall_loops='5'); good = dict(layers=1105, support_mm=900., raft_mm=900., model_mm=20000., minutes=355, grams=64., settings=dict(want)); plan = dict(settings=want, plates={'1': good}); s.assertEqual(check_print.compare(plan, good)[1], [])
        bad = good | dict(support_mm=0., settings=want | {'enable_support': '0'}); s.assertIn('supports are turned OFF', check_print.compare(plan, bad)[1]); s.assertTrue(check_print.compare(plan, good | dict(minutes=270))[1])
if __name__ == '__main__': unittest.main()

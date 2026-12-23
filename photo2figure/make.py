"""Photo to printable, posable figure.

  python make.py trace build_folder --front front.png [--side side.png] [--height 270] [--joints spec.json]
  python make.py build build_folder [--details my_details.py] [--no-slice]

trace writes spec.json and spec_check.png. Look at the picture. If a joint is off, correct it in
spec.json and trace again into a new folder with --joints old_folder/spec.json. Then run build."""
import argparse, json, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); sub = a.add_subparsers(dest='step', required=True)
    t = sub.add_parser('trace'); t.add_argument('out'); t.add_argument('--front', required=True); t.add_argument('--side'); t.add_argument('--height', type=float); t.add_argument('--joints', help='a corrected spec.json: keep its joints and measure the parts again around them'); t.add_argument('--side-faces', choices=('right', 'left'), default='right', help='which way the figure looks in the side picture')
    b = sub.add_parser('build'); b.add_argument('out'); b.add_argument('--details'); b.add_argument('--settings', default=HERE/'settings.json'); b.add_argument('--no-slice', action='store_true'); v = a.parse_args(); out = Path(v.out)
    if v.step == 'trace':
        import trace as tr
        if (out/'spec.json').exists(): sys.exit(f'{out/"spec.json"} already exists. Choose a new folder so your corrections are not lost.')
        spec, F = tr.trace(v.front, v.side, v.height or json.loads((HERE/'settings.json').read_text())['height_mm'], v.side_faces, json.loads(Path(v.joints).read_text())['joints'] if v.joints else None); out.mkdir(parents=True, exist_ok=True); (out/'spec.json').write_text(json.dumps(spec, indent=1)); tr.picture(spec, F, out/'spec_check.png')
        [print('NOTE:', n) for n in spec['notes']]; print(f'Now open {out/"spec_check.png"}. If a joint is off, edit its [x, y, z] in {out/"spec.json"} and trace again into a new folder with --joints {out/"spec.json"}. Then run: python make.py build {out}'); return
    import build, plates, preview, slice as sl
    T = time.time(); cfg = json.loads(Path(v.settings).read_text()); spec = json.loads((out/'spec.json').read_text()); B, pins, info, J, notes = build.assemble(spec, cfg, v.details); bad, rep = build.check(B, pins, info, J, cfg)
    [print('NOTE:', n) for n in spec['notes']+notes]; (out/'fit_report.json').write_text(json.dumps(dict(problems=bad, joints=rep), indent=1)); preview.draw(B, pins, spec['height_mm'], out/'preview.png')
    if bad: print('STOPPED. No plates were made:'); [print('  -', q) for q in bad]; sys.exit(1)
    print(f'{len(B)} parts, {len(info)} joints: closed solids, no overlaps, gaps right, all joints move. See {out/"preview.png"} ({time.time()-T:.0f} s)')
    made = plates.make(B, info, spec['height_mm'], cfg['bed_mm'], out)
    if v.no_slice: print(f'Unsliced layouts are in {out/"raw"}. They hold no print settings and no supports.'); return
    if not sl.APP.exists(): sys.exit(f'Bambu Studio not found at {sl.APP}. Set BAMBU_STUDIO, or use --no-slice.')
    res, want = sl.plates(list(made), out, cfg); fail = False
    for k, (r, q) in res.items():
        if r: print(f'{k}: {r["minutes"]//60} h {r["minutes"]%60} min, {r["grams"]:.0f} g, supports {"on" if r["settings"].get("enable_support") == "1" else "OFF"}, {r["layers"]} layers'); [print('  warning:', w) for w in r['warnings']]
        if q: fail = True; [print('  STOP:', x) for x in q]; (out/'plates'/f'{k}.3mf').unlink(missing_ok=True)
    if fail: sys.exit(1)
    (out/'prints.json').write_text(json.dumps(dict(settings=want, plates={k: r | dict(parts=made[k]) for k, (r, _) in res.items()}), indent=1)); print(f'Ready: {out/"plates"} ({time.time()-T:.0f} s). Print plate 1 and test its joints before the others.')
if __name__ == '__main__': main()

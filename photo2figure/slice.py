"""Step 4. Slice with Bambu Studio, store the settings inside each plate file, then slice that file again on its own settings and inspect the result."""
import json, os, re, subprocess, sys, zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
APP = Path(os.getenv('BAMBU_STUDIO', '/Applications/BambuStudio.app/Contents/MacOS/BambuStudio'))


def profile(kind, name):
    """A Bambu system preset with everything it inherits filled in."""
    root = next((p for p in (APP.parent.parent/'Resources/profiles/BBL', APP.parent/'resources/profiles/BBL') if p.exists()), None)
    if not root: raise SystemExit('Bambu Studio presets not found. Set BAMBU_STUDIO to the full path of the program.')
    def load(n):
        d = json.loads((root/kind/f'{n}.json').read_text()); o = load(d['inherits']) if d.get('inherits') else {}
        for i in d.get('include', []): o.update({k: v for k, v in load(i).items() if k not in ('name', 'type', 'from', 'instantiation')})
        o.update(d); return o
    d = load(name); [d.pop(k, None) for k in ('inherits', 'include')]; d['from'] = 'system'; return d
def run(args, log, limit=420):
    with open(log, 'w') as f: return subprocess.run([str(APP), *map(str, args)], stdout=f, stderr=subprocess.STDOUT, timeout=limit).returncode
def inspect(path):
    """Facts read from the toolpaths themselves, not from the settings screen."""
    z = zipfile.ZipFile(path) if str(path).endswith('.3mf') else None; g = [n for n in z.namelist() if n.endswith('.gcode')] if z else [path]
    if not g: raise SystemExit(f'{path} has not been sliced. In Bambu Studio choose Slice plate, then File > Export > Export plate sliced file.')
    r = dict(layers=0, support_mm=0., raft_mm=0., model_mm=0.); feat = ''; h = 0.; key = {}
    for l in (z.open(g[0]) if z else open(path, 'rb')):
        if l[:2] == b'G1' or l[:2] in (b'G2', b'G3'):
            m = re.search(rb' E(\.?\d[\d.]*)', l)
            if m and (b' X' in l or b' Y' in l): e = float(m[1]); r['support_mm' if 'upport' in feat and h > 1.2 else 'raft_mm' if 'upport' in feat else 'model_mm'] += e
        elif l[:1] == b';':
            t = l.decode('utf8', 'ignore').strip()
            if t.startswith('; FEATURE:'): feat = t[11:]
            elif t.startswith('; Z_HEIGHT:'): h = float(t[11:])
            elif t.startswith('; CHANGE_LAYER'): r['layers'] += 1
            elif 'total estimated time:' in t: q = {u: int(n) for n, u in re.findall(r'(\d+)([dhms])', t.split('total estimated time:')[1])}; r['minutes'] = q.get('d', 0)*1440+q.get('h', 0)*60+q.get('m', 0)
            elif 'total filament weight' in t: r['grams'] = float(t.split(':')[1].split(',')[0])
            else:
                m = re.match(r'; (enable_support|raft_layers|layer_height|wall_loops|curr_bed_type|printer_settings_id|filament_type) = (.*)', t)
                if m: key[m[1]] = m[2]
    return {k: round(v, 1) if isinstance(v, float) else v for k, v in r.items()} | dict(settings=key)
def problems(r, want):
    """want: process settings the plate was designed with."""
    bad = []; s = r['settings']
    if want.get('enable_support') == '1' and s.get('enable_support') != '1': bad.append('supports are turned OFF')
    if int(want.get('raft_layers', 0)) and (s.get('raft_layers') != want['raft_layers'] or r['raft_mm'] < 50): bad.append('the raft is missing')
    if s.get('wall_loops') != want.get('wall_loops', s.get('wall_loops')): bad.append(f'walls are {s.get("wall_loops")}, not {want["wall_loops"]}')
    if 'layer_height' in want and abs(float(s.get('layer_height', 0))-float(want['layer_height'])) > .001: bad.append(f'layers are {s.get("layer_height")} mm, not {want["layer_height"]}')
    return bad
def plates(names, out, cfg):
    out = Path(out); T = out/'work'; T.mkdir(exist_ok=True); (out/'plates').mkdir(exist_ok=True); P0 = profile('process', cfg['process']); F0 = profile('filament', cfg['filament']); P = P0 | cfg['process_changes'] | dict(curr_bed_type=cfg['bed_type']); Fl = F0 | cfg['filament_changes']
    for n, d in (('machine', profile('machine', cfg['printer'])), ('process', P), ('filament', Fl)): (T/f'{n}.json').write_text(json.dumps(d))
    def one(k):
        o = (T/k).resolve(); o.mkdir(exist_ok=True); W = T.resolve()
        code = run(['--datadir', o/'data', '--debug', 2, '--arrange', 0, '--orient', 0, '--load-settings', f'{W/"machine.json"};{W/"process.json"}', '--load-filaments', W/'filament.json', '--curr-bed-type', cfg['bed_type'], '--slice', 0, '--outputdir', o, '--export-3mf', 'first.3mf', (out/'raw'/f'{k}.3mf').resolve()], o/'first.log')
        if code or not (o/'first.3mf').exists(): return k, None, [f'Bambu Studio could not slice it (code {code}). See {o/"first.log"}']
        a = zipfile.ZipFile(o/'first.3mf'); final = out/'plates'/f'{k}.3mf'
        with zipfile.ZipFile(final, 'w', zipfile.ZIP_DEFLATED) as b:
            for i in a.namelist():
                if 'gcode' in i or i == 'Metadata/slice_info.config': continue
                d = a.read(i)
                if i == 'Metadata/project_settings.config':
                    c = json.loads(d); c.update(print_settings_id='Photo2Figure supports', filament_settings_id=['Photo2Figure PLA'], inherits_group=[cfg['process'], cfg['filament'], ''], curr_bed_type=cfg['bed_type'], different_settings_to_system=[';'.join(sorted(q for q, v in cfg['process_changes'].items() if P0.get(q) != v)), ';'.join(sorted(q for q, v in cfg['filament_changes'].items() if F0.get(q) != v)), '']); d = json.dumps(c, indent=1).encode()
                if i.endswith('model_settings.config'): d = re.sub(rb'\s*<metadata key="gcode_file"[^>]*/>', b'', d)
                b.writestr(i, d)
        code = run(['--datadir', o/'data2', '--debug', 2, '--slice', 0, '--outputdir', o, '--export-3mf', 'second.3mf', final.resolve()], o/'second.log')
        if code or not (o/'second.3mf').exists(): return k, None, [f'the finished file does not slice on its own (code {code}). See {o/"second.log"}']
        r = inspect(o/'second.3mf'); bad = problems(r, P); w = re.findall(r'slicing warnings?: (.*)', (o/'second.log').read_text(errors='ignore')); r['warnings'] = sorted(set(w)); return k, r, bad
    with ThreadPoolExecutor(3) as ex: return {k: (r, b) for k, r, b in ex.map(one, names)}, {k: P[k] for k in ('enable_support', 'raft_layers', 'layer_height', 'wall_loops')}

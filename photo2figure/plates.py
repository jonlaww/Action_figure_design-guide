"""Step 3. Turn each part so its ball stem lies flat (layers then run along the stem, not across it), and lay out single-colour plates."""
import zipfile
from pathlib import Path
import numpy as np, manifold3d as m3, trimesh
import joints as jt
GAP, MARGIN = 24, 16           # millimetres. A raft spreads about 10.4 mm past its part on every side, so anything under 21 makes neighbours fuse


def mesh(M, tol=.006): q = M.simplify(tol).to_mesh(); return np.asarray(q.vert_properties)[:, :3].astype(float), np.asarray(q.tri_verts)
def orient(M, stems):
    v, f = mesh(M); m = trimesh.Trimesh(v, f, process=False); N, A, C = m.face_normals, m.area_faces, m.triangles_center; D = [np.array(d)-1. for d in np.ndindex(3, 3, 3) if d != (1, 1, 1)]; best = None
    for ax in stems:
        e = np.cross(ax, [0, 0, 1.] if abs(ax[2]) < .9 else [0, 1., 0]); e /= np.linalg.norm(e); g = np.cross(ax, e); D += [e*np.cos(t)+g*np.sin(t) for t in np.arange(16)*np.pi/8]
    for d in D:
        d = d/np.linalg.norm(d); h = C@d; lo = (v@d).max(); down = N@d; bed = A[(h > lo-.35) & (down > .9)].sum(); over = A[(down > .72) & (h < lo-.35)].sum(); s = over-1.5*min(bed, 250)+1.2*np.ptp(v@d)+sum(900*max(0, abs(np.dot(a, d))-.35) for a in stems)
        if best is None or s < best[0]: best = (s, d)
    R = trimesh.geometry.align_vectors(best[1], [0, 0, -1])[:3, :3]; w = v@R.T; lo, hi = w.min(0), w.max(0); return w-[(lo[0]+hi[0])/2, (lo[1]+hi[1])/2, lo[2]], f
def pack(items, bed):
    """Rows of parts, centred on the bed. Returns None if they do not fit."""
    names = sorted(items, key=lambda n: -np.ptp(items[n][0][:, 1])); W = bed-2*MARGIN; size = {n: np.ptp(items[n][0], axis=0) for n in names}
    for lim in (.55, .7, .85, 1.):
        rows = []
        for n in names:
            if not rows or rows[-1][1]+GAP+size[n][0] > W*lim: rows.append([[], -GAP])
            rows[-1][0].append(n); rows[-1][1] += GAP+size[n][0]
        H = sum(max(size[n][1] for n in r) for r, _ in rows)+GAP*(len(rows)-1)
        if H <= W and max(L for _, L in rows) <= W: break
    else: return None
    y = bed/2-H/2; out = {}
    for r, L in rows:
        h = max(size[n][1] for n in r); x = bed/2-L/2
        for n in r: out[n] = (x+size[n][0]/2, y+h/2); x += size[n][0]+GAP
        y += h+GAP
    return out
def write(path, items, at):
    o = ['<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>']; b = []
    for i, n in enumerate(items, 1):
        v, f = items[n]; o.append(f'<object id="{i}" type="model" name="{n}"><mesh><vertices>'+''.join('<vertex x="%.4f" y="%.4f" z="%.4f"/>' % tuple(q) for q in v)+'</vertices><triangles>'+''.join('<triangle v1="%d" v2="%d" v3="%d"/>' % tuple(t) for t in f)+'</triangles></mesh></object>'); b.append('<item objectid="%d" transform="1 0 0 0 1 0 0 0 1 %.3f %.3f 0"/>' % (i, *at[n]))
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'); z.writestr('3D/3dmodel.model', ''.join(o+['</resources><build>']+b+['</build></model>']))
def make(B, info, height, bed, out):
    """STL per part in assembly position, plus plates. The first plate proves every joint type before the big parts are printed."""
    out = Path(out); (out/'STL').mkdir(parents=True, exist_ok=True); (out/'raw').mkdir(exist_ok=True); done = {}
    for n, M in B.items():
        v, f = mesh(M); trimesh.Trimesh(v, f, process=False).export(out/'STL'/f'{n}.stl'); done[n] = orient(M, [np.array(i['axis']) for i in info.values() if i['kind'] == 'ball' and i['ball'] == n])
    P, L = jt.pin(height/270); v, f = mesh(P); trimesh.Trimesh(v, f, process=False).export(out/'STL'/'pin.stl'); v = v-[(v[:, 0].min()+v[:, 0].max())/2, 0, v[:, 2].min()]; pins = {f'pin_{i}': (v, f) for i in range(1, 7)}; done.update(pins)
    side = lambda s: [n for n in B if n.startswith(s+'_')]; want = [('right_arm_leg_and_pins', side('R')+list(pins)), ('left_arm_and_leg', side('L')), ('head_and_body', ['head', 'chest', 'pelvis'])]; res = {}; rest = [n for n in B if n not in sum((w for _, w in want), [])]; want += [('extras', rest)] if rest else []
    def put(name, names):
        at = pack({n: done[n] for n in names}, bed)
        if at: k = f'{len(res)+1}_{name}'; write(out/'raw'/f'{k}.3mf', {n: done[n] for n in names}, at); res[k] = names; return
        if len(names) == 1: raise SystemExit(f'{names[0]} does not fit the {bed} mm bed. Lower the height.')
        h = (len(names)+1)//2; put(name+'_a', names[:h]); put(name+'_b', names[h:])
    for n, p in want: put(n, p)
    return res

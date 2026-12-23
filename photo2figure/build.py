"""Step 2. spec.json -> jointed solid parts, checked for closed surfaces, overlaps, joint gaps and movement."""
import importlib.util, numpy as np, manifold3d as m3
from scipy.ndimage import gaussian_filter1d
import joints as jt
M3 = m3.Manifold; SEG = 96
SWING = dict(neck=22, waist=12, shoulder=26, hip=16, wrist=21, ankle=16)       # degrees of free movement cut into every ball joint


def closed(P):
    """Solid from rings of points shaped (rings, points, 3)."""
    n, u = P.shape[:2]; i = np.arange(n-1)[:, None]*u+np.arange(u)[None]; j = np.arange(n-1)[:, None]*u+(np.arange(u)+1)[None] % u; a, b, c, d = i.ravel(), j.ravel(), (j+u).ravel(), (i+u).ravel(); k = np.arange(u); w = (k+1) % u; A = n*u
    f = np.concatenate([np.stack(q, 1) for q in ((a, b, c), (a, c, d), (w, k, np.full(u, A)), ((n-1)*u+k, (n-1)*u+w, np.full(u, A+1)))]); v = np.vstack([P.reshape(-1, 3), P[0].mean(0), P[-1].mean(0)]).astype(np.float32)
    M = M3(m3.Mesh(v, f.astype(np.uint32))); return M if M.volume() > 0 else M3(m3.Mesh(v, f[:, ::-1].astype(np.uint32)))
def loft(C, U, V, w, d, n=2.3, tip=(0, 0)):
    """Smooth skin through rounded sections. C centres, U and V section directions, w and d half sizes, tip = rounding length at each end."""
    m = 90; t = np.linspace(0, 1, len(C)); g = .5-.5*np.cos(np.linspace(0, np.pi, m)); q = lambda A, s=2.2: gaussian_filter1d(np.stack([np.interp(g, t, np.asarray(A, float)[:, i]) for i in range(np.shape(A)[1])], 1), s, axis=0, mode='nearest')
    c = q(C); wd = q(np.column_stack([w, d]), 2.); L = np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]; k = np.ones(m)
    for e, x in ((tip[0], L), (tip[1], L[-1]-L)):
        if e: k *= np.sqrt(1-(1-np.clip(x/e, .02, 1))**2)
    p = np.linspace(0, 2*np.pi, SEG, endpoint=False); e = 2/n; co, si = np.sign(np.cos(p))*np.abs(np.cos(p))**e, np.sign(np.sin(p))*np.abs(np.sin(p))**e
    return closed(c[:, None]+(wd[:, :1]*k[:, None]*co)[..., None]*np.asarray(U)+(wd[:, 1:]*k[:, None]*si)[..., None]*np.asarray(V))
def bodies(spec):
    """Plain outer shapes before any joint is cut."""
    J = {n: np.array(p, float) for n, p in spec['joints'].items()}; H = spec['height_mm']; B = {}
    for n, R in spec['parts'].items():
        R = np.array(R, float)
        if n in ('head', 'chest', 'pelvis') or n.endswith('foot'):
            C = np.stack([R[:, 1], R[:, 3], R[:, 0]], 1); B[n] = loft(C, (1, 0, 0), (0, 1, 0), R[:, 2], R[:, 4], 2.2 if n == 'head' else 2.5, dict(head=(.012*H, 0), pelvis=(.03*H, 0)).get(n, (1.2, 0) if n.endswith('foot') else (0, 0)))
            continue
        s, part = n.split('_', 1); a, b = dict(upper_arm=('shoulder', 'elbow'), forearm=('elbow', 'wrist'), hand=('wrist', 'fingertip'), thigh=('hip', 'knee'), shin=('knee', 'ankle'))[part]; p, q = J[f'{s}_{a}'], J[f'{s}_{b}']; u = (q-p)/np.linalg.norm(q-p); V = np.array([0, 1., 0]); V = V-u*(V@u); V /= np.linalg.norm(V); U = np.cross(u, V)
        off = np.stack([R[:, 1], R[:, 4]-(p[1]+(q[1]-p[1])*R[:, 0]) if part in ('thigh', 'shin') else 0*R[:, 1], R[:, 2]], 1); C = p+(q-p)*R[:, :1]+off; e = .035*H if part != 'hand' else .0
        if e: C = np.vstack([C[0]-u*e, C, C[-1]+u*e]); R = np.vstack([R[0], R, R[-1]])     # run past the joints; the joint cuts trim it back
        B[n] = loft(C, U, V, R[:, 3], R[:, 5], 2.2, (2, 0) if part != 'hand' else (1.5, .014*H))
    return B, J


def assemble(spec, cfg, details=None):
    H = spec['height_mm']; k = H/270; gap = cfg['ball_gap_mm']; notes = []
    if k*jt.BALL['wrist'] < 5: raise SystemExit(f'{H:.0f} mm is too small: the wrist ball would be {k*7.5:.1f} mm and small joints snap. Use at least 180 mm.')
    B, J = bodies(spec)
    mod = None
    if details:
        sp = importlib.util.spec_from_file_location('details', details); mod = importlib.util.module_from_spec(sp); sp.loader.exec_module(mod)
        for n in list(B): B[n] = mod.detail(n, B[n], spec) or B[n]              # before the joints, so details can never fill a socket
    pins, info = {}, {}; tilt = lambda s: 1 if s == 'R' else -1
    def snap(name, sock, balln, axis, open_side=True):
        """axis points from the socket part to the ball part."""
        o = J[name]; d = jt.BALL[name.split('_')[-1]]*k; ax = np.array(axis, float); ax /= np.linalg.norm(ax); hm = jt.mouth_height(d, gap); R = jt.socket_radius(d)+d*SOCK_R; near = lambda M, r: M ^ M3.sphere(r, 64).translate(tuple(o))
        collar = M3.sphere(R+1.*k, 128).translate(tuple(o)) ^ jt.keep(o, -ax, -hm)
        S = (B[sock] ^ jt.keep(o, -ax, -hm)) if open_side else B[sock]-(jt.keep(o, ax, hm) ^ M3.sphere(3*d, 48).translate(tuple(o)))
        B[sock] = (S+collar)-jt.cavity(o, ax, d, gap)
        lift = hm+1.1*k; Q = (B[balln] ^ jt.keep(o, ax, lift)) if open_side else B[balln]-(jt.keep(o, -ax, -lift) ^ M3.sphere(3*d, 48).translate(tuple(o)))
        Q = Q-M3.sphere(R+1.9*k, 128).translate(tuple(o)); u = np.cross(ax, [0, 1, .01]); w = np.cross(ax, u); sw = near(B[sock], .16*H).simplify(.15); Q = Q-jt.union(*[turn(sw, o, u*np.cos(f)+w*np.sin(f), g) for f in np.arange(8)*np.pi/4 for g in np.r_[np.arange(4, SWING[name.split('_')[-1]], 4), SWING[name.split('_')[-1]]]]); stem = jt.rod(o, o+ax*(R+5*k), jt.NECK*d/2); base = M3.cylinder(3.5*k, d*.5, d*.62, 96); B[balln] = jt.union(Q, stem, jt.place(base, o+ax*(R+2.0*k), ax), jt.ball(o, d))
        info[name] = dict(kind='ball', d=d, socket=sock, ball=balln, axis=ax.tolist())
    SOCK_R = jt.SOCKET['relief']
    for s in 'RL':       # hinges first, while limbs are whole
        for name, up, lo, bend in ((f'{s}_elbow', f'{s}_upper_arm', f'{s}_forearm', (0, 1, 0)), (f'{s}_knee', f'{s}_thigh', f'{s}_shin', (0, -1, 0))):
            col = 5; prt = np.array(spec['parts'][lo]); rad = max(float(prt[0:3, col].mean()), 6.6*k); a, b = J[name], J[name.replace('elbow', 'wrist').replace('knee', 'ankle')]
            h = jt.hinge(a, b-a, bend, rad, k, (cfg['pin_press_gap_mm'], cfg['pin_turn_gap_mm']), (-tilt(s), 0, 0)); B[up], B[lo] = h['upper'](B[up]), h['lower'](B[lo]); pins[name] = h['pin']; info[name] = dict(kind='hinge', upper=up, lower=lo, axis=h['axis'].tolist(), bend=bend)
    snap('neck', 'head', 'chest', (0, 0, -1)); snap('waist', 'chest', 'pelvis', (0, 0, -1))
    for s in 'RL':
        t = tilt(s); leg = J[f'{s}_ankle']-J[f'{s}_knee']; fore = J[f'{s}_wrist']-J[f'{s}_elbow']
        snap(f'{s}_shoulder', 'chest', f'{s}_upper_arm', (t, 0, -.12)); snap(f'{s}_hip', f'{s}_thigh', 'pelvis', (-.45*t, 0, .9), False); snap(f'{s}_wrist', f'{s}_forearm', f'{s}_hand', fore); snap(f'{s}_ankle', f'{s}_foot', f'{s}_shin', -leg)
    # different parts that still share space: the later part in this order gives way, with a small gap
    order = ['pelvis', 'chest', 'head']+[f'{s}_{p}' for p in ('upper_arm', 'forearm', 'hand', 'thigh', 'shin', 'foot') for s in 'RL']; jointed = {frozenset(v) for v in ((i['socket'], i['ball']) if i['kind'] == 'ball' else (i['upper'], i['lower']) for i in info.values())}
    for n in B:
        c = B[n].decompose(); big = max(c, key=lambda q: q.volume()); lost = sum(q.volume() for q in c)-big.volume(); B[n] = big
        if lost > .02*big.volume(): notes.append(f'{n}: {lost:.0f} mm3 of loose fragments removed. Check its outline.')
    B = {n: B[n] for n in order}
    if hasattr(mod, 'extras'):
        new = mod.extras(spec, dict(B)); same = set(new) & set(B)
        if same: raise SystemExit(f'extras() must not reuse part names: {sorted(same)}')
        B.update(new); notes.append(f'Extra pieces {sorted(new)}: checked for overlap in the standing pose only, not while joints move.')
    return B, pins, info, J, notes


def turn(M, o, axis, deg):
    a = np.array(axis, float)/np.linalg.norm(axis); t = np.radians(deg); K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]]); R = np.eye(3)+np.sin(t)*K+(1-np.cos(t))*K@K; o = np.array(o, float); return M.transform(np.column_stack([R, o-R@o]))
def check(B, pins, info, J, cfg):
    """Returns (problems, report). Any problem stops the pipeline."""
    bad, rep = [], {}; N = list(B); hit = lambda a, b: (a ^ b).volume(); L = {}
    for n, M in B.items():
        if M.status() != m3.Error.NoError or len(M.decompose()) != 1: bad.append(f'{n} is not one closed solid')
    for i, a in enumerate(N):
        for b in N[i+1:]:
            v = hit(B[a], B[b])
            if v > .05: bad.append(f'{a} and {b} overlap by {v:.1f} mm3')
    for n, P in pins.items():
        for p in B:
            v = hit(P, B[p])
            if v > .05: bad.append(f'the {n} pin overlaps {p} by {v:.1f} mm3')
    for n, i in info.items():
        if i['kind'] == 'ball':
            g = 2*jt.ball(J[n], i['d']).min_gap(B[i['socket']], 3); rep[n] = dict(ball_mm=round(i['d'], 2), gap_mm=round(g, 3), moves={}); ax = np.array(i['axis'])
            if abs(g-cfg['ball_gap_mm']) > .03: bad.append(f'{n} ball gap is {g:.2f} mm, wanted {cfg["ball_gap_mm"]:.2f}')
            u = np.cross(ax, [0, 1, 0.01]); axes = {'forward': u, 'back': -u, 'side': [0, 1, 0], 'other side': [0, -1, 0]}; mv, st = (i['ball'], i['socket']) if n not in ('neck', 'waist') and not n.endswith(('hip', 'ankle')) else (i['socket'], i['ball'])
            for m, x in axes.items():
                clear = 0
                for d in (5, 10, 15, 20, 25, 30, 40):
                    if hit(turn(B[mv], J[n], x, d), B[st]) > .1: break
                    clear = d
                rep[n]['moves'][m] = clear
            if max(rep[n]['moves'].values()) < 5: bad.append(f'{n} cannot move')
        else:
            best = {}
            for sg in (1, -1):
                clear = 0
                for d in range(10, 100, 10):
                    if hit(turn(B[i['lower']], J[n], i['axis'], sg*d), B[i['upper']]) > .1: break
                    clear = d
                best[sg] = clear
            rep[n] = dict(bend_deg=max(best.values()))
            if max(best.values()) < 45: bad.append(f'{n} bends only {max(best.values())} degrees')
    return bad, rep

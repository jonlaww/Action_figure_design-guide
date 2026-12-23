"""Step 1. Pictures -> spec.json: where the joints are and how thick each part is, in printed millimetres.

front picture: whole body, facing the viewer, arms held away from the sides, legs apart, plain or transparent background.
side picture (recommended): same pose and height, seen from the side. Without it, depth is estimated from normal proportions."""
import json
import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import label

SIDES = {'R': 1, 'L': -1}      # the figure's right is +x here, so it appears on the left of a front picture


def mask(path, tol=38):
    """True where the figure is. Uses transparency if present, otherwise removes the background colour found at the border."""
    im = Image.open(path)
    if max(im.size) > 1600: im.thumbnail((1600, 1600))
    a = np.asarray(im.convert('RGBA')).astype(float)
    if (a[..., 3] < 128).mean() > .02: m = a[..., 3] > 127
    else:
        rgb = a[..., :3]; edge = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]]); bg = np.median(edge, 0)
        if (np.linalg.norm(edge-bg, axis=1) > tol).mean() > .15: raise SystemExit(f'{path}: the background is not plain. Remove it first and save a transparent PNG.')
        near = np.linalg.norm(rgb-bg, axis=2) < tol; L, n = label(near); rim = np.unique(np.r_[L[0], L[-1], L[:, 0], L[:, -1]]); size = np.bincount(L.ravel(), minlength=n+1)
        out = np.zeros(n+1, bool); out[rim] = True; out |= size > near.size*.003; out[0] = False; m = ~out[L]   # large enclosed patches are gaps, small ones are highlights
    L, n = label(m)
    if not n: raise SystemExit(f'{path}: no figure found')
    m = L == 1+np.argmax(np.bincount(L.ravel())[1:]); r, c = np.where(m.any(1))[0], np.where(m.any(0))[0]
    if r[0] == 0 or r[-1] == m.shape[0]-1: raise SystemExit(f'{path}: the figure touches the top or bottom edge. Use a picture that shows all of it with a margin.')
    return m[r[0]:r[-1]+1, c[0]:c[-1]+1]


class View:
    """Mask with millimetre lookups. h is across the picture, z is up from the soles."""
    def __init__(s, m, height, flip=False):
        s.m = m[:, ::-1] if flip else m; s.k = height/m.shape[0]; s.H = height; s.c = 0.
    def runs(s, z):
        """[(start, end)] of solid stretches across the picture at height z."""
        i = int(np.clip((s.H-z)/s.k, 0, s.m.shape[0]-1)); e = np.flatnonzero(np.diff(np.r_[0, s.m[i].astype(int), 0])); return [((a*s.k)-s.c, (b*s.k)-s.c) for a, b in e.reshape(-1, 2) if (b-a)*s.k > .8]
    def run_at(s, z, h):
        q = s.runs(z); 
        if not q: raise SystemExit(f'The outline has a break at height {z:.0f} mm, so something other than the figure was picked up (base, shadow, grid or text). Cut the figure out and save it as a transparent PNG.')
        return min(q, key=lambda r: 0 if r[0] <= h <= r[1] else min(abs(r[0]-h), abs(r[1]-h)))
    def inside(s, h, z):
        i, j = int((s.H-z)/s.k), int((h+s.c)/s.k); return 0 <= i < s.m.shape[0] and 0 <= j < s.m.shape[1] and bool(s.m[i, j])
    def reach(s, p, d, cap):
        t = 0.
        while t < cap and s.inside(p[0]+d[0]*t, p[1]+d[1]*t): t += s.k*.5
        return t


def arm_points(F, sg, H, sh):
    """Points of one arm: the outermost stretch beside the body, followed downwards without a break, so a coat hem is never taken for a hand."""
    P, last, miss = [], None, 0
    for z in np.arange(sh, .2*H, -.5):
        r = sorted((min(a*sg, b*sg), max(a*sg, b*sg)) for a, b in F.runs(z)); q = r[-1] if r and r[-1][0] > .02*H else None
        if q and last and (q[0] > last[1]+1 or q[1] < last[0]-1): q = None
        if q: last, miss = q, 0; P += [(x, z) for x in np.arange(q[0], q[1], .5)]
        elif last:
            miss += 1
            if miss > .015*H: break
    return np.array(P).reshape(-1, 2)


def fill(v, usual):
    """Replace hidden (nan) widths with their visible neighbours, or with a usual body width if nothing is visible."""
    v = np.array(v, float); ok = np.isfinite(v); return np.interp(np.arange(len(v)), np.flatnonzero(ok), np.minimum(v[ok], usual*1.12)) if ok.sum() >= 3 else np.full(len(v), usual)


def trace(front, side=None, height=270., side_faces='right', joints=None):
    """joints: corrected positions from an earlier spec. They are kept, and every part is measured again around them."""
    H = float(height); F = View(mask(front), H, flip=True); notes = []       # flip: +x is the figure's right
    mid = [np.mean(F.run_at(z, F.m.shape[1]*F.k/2)) for z in np.linspace(.62, .76, 15)*H]; F.c = float(np.median(mid))
    S = None
    if side:
        S = View(mask(side), H, flip=side_faces == 'left'); S.c = float(np.median([np.mean(S.run_at(z, S.m.shape[1]*S.k/2)) for z in np.linspace(.5, .75, 20)*H]))
        ratio = (S.m.shape[1]*S.k)/H
        if ratio > .75: notes.append('The side picture is very wide. Check that it really is a side view.')
    else: notes.append('No side picture: front-to-back depth is estimated.')
    wid = lambda z: (lambda r: r[1]-r[0])(F.run_at(z, 0))
    zs = np.linspace(.80, .90, 60)*H; neck = float(zs[np.argmin([wid(z) for z in zs])]); split = None
    for z in np.arange(.56*H, .2*H, -.5):
        r = F.runs(z)
        if len([q for q in r if abs(np.mean(q)) < .2*H]) >= 2 and not F.inside(0, z): split = z; break
    hidden = split is None or split < .36*H
    if hidden: split = .47*H; notes.append('Clothing hides the tops of the legs in the front picture. Hips, thighs and pelvis use normal proportions, and the clothing itself is NOT modelled: add it with --details.')
    crotch = float(split); hip = crotch+.035*H; zw = np.linspace(crotch+.09*H, .70*H, 50); waist = float(zw[np.argmin([wid(z) for z in zw])]); sh = neck-.055*H; J = {'neck': [0, neck], 'waist': [0, waist]}; ball = H/270
    torso = np.median([wid(z)/2 for z in np.linspace(waist, waist+.04*H, 8)])
    for s, sg in SIDES.items():
        pts = arm_points(F, sg, H, sh); sx = float(min(torso*1.02, wid(sh)/2-7*ball)); p0 = np.array([sx, sh])
        if len(pts) < 20: raise SystemExit('No arms found beside the body. Use a picture with the arms held away from the sides.')
        d = np.hypot(*(pts-p0).T); tip = pts[d > d.max()-.012*H].mean(0)
        if d.max() < .25*H: notes.append(f'{s} arm looks short ({d.max():.0f} mm). Check its joints in spec_check.png.')
        def centre(t):
            p = p0+(tip-p0)*t; u = (tip-p0)/np.linalg.norm(tip-p0); n = np.array([-u[1], u[0]]); a, b = [F.reach((p[0]*sg, p[1]), (n[0]*k*sg, n[1]*k), .06*H) for k in (1, -1)]; return p+n*(a-b)/2
        for n, p in (('shoulder', p0), ('elbow', centre(.47)), ('wrist', centre(.82)), ('fingertip', tip)): J[f'{s}_{n}'] = [float(p[0])*sg, float(p[1])]
        def leg(z):
            r = F.run_at(z, sg*.07*H); a, b = sorted((r[0]*sg, r[1]*sg))
            if hidden and (b-a > .15*H or z > .40*H): return .055*H*sg
            return float((max(a, .6)+b)/2)*sg
        J[f'{s}_hip'] = [leg(crotch-2), hip]; J[f'{s}_knee'] = [leg(.275*H), .275*H]; J[f'{s}_ankle'] = [leg(.062*H), .062*H]
    if joints:
        J = {n: [float(p[0]), float(p[2])] for n, p in joints.items()}; neck, waist, sh = J['neck'][1], J['waist'][1], J['R_shoulder'][1]; hip = J['R_hip'][1]; crotch = hip-.035*H
    # depth: front-back centre and half depth at height z
    def depth(z, half, k):
        if S is None: return 0., half*k
        r = S.run_at(z, 0); return float(np.mean(r)), float(r[1]-r[0])/2
    Yleg = lambda z: np.interp(z, [.1*H, .3*H], [depth(.1*H, 0, 0)[0], 0.])
    P = {}
    def rows(z0, z1, xc, lim, k, n=22):
        out = []
        for z in z0+(z1-z0)*(np.sin(np.linspace(0, np.pi/2, n)) if z1 > H-1 else np.linspace(0, 1, n)):   # closer rows near the crown
            r = F.run_at(np.clip(z, .6, H-.6), xc); a, b = max(r[0], lim[0]), min(r[1], lim[1]); c, d = depth(np.clip(z, .6, H-.6), (b-a)/2, k); out.append([round(float(v), 2) for v in (z, (a+b)/2, max((b-a)/2, .8), c, max(d, .8))])
        return out          # z, x centre, half width, y centre, half depth
    w = max(abs(J['R_shoulder'][0]), abs(J['L_shoulder'][0]))+3*ball
    P['head'] = rows(neck, H, 0, (-H, H), 1.1, 40); P['chest'] = rows(waist, neck, 0, (-w, w), .68, 34); P['pelvis'] = rows(crotch, waist, 0, *(((-.105*H, .105*H), .72) if hidden else ((-H, H), .72)))
    for r in P['head']:          # a ponytail or hood behind the head is not skull
        if r[4] > 1.3*r[2]: front = r[3]+r[4]; r[4] = round(1.25*r[2], 2); r[3] = round(front-r[4], 2)
    for r in P['chest']:         # nor is hair or a bag behind the back part of the chest
        if r[4] > .95*r[2]: front = r[3]+r[4]; r[4] = round(.9*r[2], 2); r[3] = round(front-r[4], 2)
    if hidden:
        for r in P['pelvis']: r[4] = round(min(r[4], .075*H), 2)
    for s, sg in SIDES.items():
        for part, a, b, k in (('upper_arm', 'shoulder', 'elbow', 1.), ('forearm', 'elbow', 'wrist', .95), ('hand', 'wrist', 'fingertip', .5), ('thigh', 'hip', 'knee', 1.05), ('shin', 'knee', 'ankle', 1.05)):
            p, q = np.array(J[f'{s}_{a}']), np.array(J[f'{s}_{b}']); L = np.linalg.norm(q-p); u = (q-p)/L; n = np.array([-u[1], u[0]]); arm = 'arm' in part or part == 'hand'; cap = .05*H if arm else .085*H; W = []
            for t in np.linspace(0, 1, 18):
                c = p+(q-p)*t; lo = [min(F.reach(c, n*g, cap), abs(c[0]/n[0]) if n[0]*g*c[0] < 0 and not arm else cap) for g in (1, -1)]; W.append(lo)
            W = np.array(W)
            if hidden and not arm: usual = {'thigh': .042, 'shin': .032}[part]*H; W = np.where(W > (.062 if part == 'thigh' else .055)*H, np.nan, W); W = np.column_stack([fill(W[:, 0], usual), fill(W[:, 1], usual)])
            med = np.median(W[4:], 0); W[:6] = np.minimum(W[:6], med*1.35) if arm else W[:6]; out = []
            for t, (g, h) in zip(np.linspace(0, 1, 18), W):
                c = p+(q-p)*t; hw = max((g+h)/2, 1.5); yc, yd = (depth(c[1], hw, k) if not arm else (None, hw*k)); yc, yd = (0. if S is None else float(Yleg(c[1])), hw*k) if hidden and not arm and yd > 1.5*hw else (yc, yd); m = c+n*(g-h)/2; out.append([round(float(v), 2) for v in (t, m[0]-c[0], m[1]-c[1], hw, 0. if yc is None else yc, min(yd, hw*1.6))])
            P[f'{s}_{part}'] = out  # t along the bone, centre offset x and z, half width, y centre, half depth
        P[f'{s}_foot'] = rows(0, J[f'{s}_ankle'][1]+4*ball, J[f'{s}_ankle'][0], (0, H) if sg > 0 else (-H, 0), 1, 14)
        if S is None:
            for r in P[f'{s}_foot']: f = 1-.55*r[0]/P[f'{s}_foot'][-1][0]; r[3], r[4] = round(.035*H*f, 2), round(.075*H*f, 2)
    Y = {}
    for n, (x, z) in J.items():
        arm = any(k in n for k in ('shoulder', 'elbow', 'wrist', 'finger')); Y[n] = depth(sh if arm else z, 0, 0)[0] if S else 0.
        if hidden and S and n.endswith(('knee', 'hip')): Y[n] = float(Yleg(z))
        if n.endswith('ankle') and S: Y[n] = depth(.09*H, 0, 0)[0]
    if joints: Y = {n: float(p[1]) for n, p in joints.items()}
    return dict(height_mm=H, notes=notes, joints={n: [round(p[0], 2), round(Y[n], 2), round(p[1], 2)] for n, p in J.items()}, parts=P), F


def picture(spec, F, path):
    """Joints drawn over the outline. Look at this before building."""
    m = F.m[:, ::-1]; im = Image.fromarray(np.where(m[..., None], np.array([196, 206, 222], np.uint8), np.uint8(255)).astype(np.uint8)); k = max(1, 1100/im.height); im = im.resize((int(im.width*k), int(im.height*k))); d = ImageDraw.Draw(im); w = F.m.shape[1]
    px = lambda p: ((w-(p[0]+F.c)/F.k)*k, (F.H-p[2])/F.k*k); J = spec['joints']
    for s in 'RL':
        for c in (('shoulder', 'elbow', 'wrist', 'fingertip'), ('hip', 'knee', 'ankle')): d.line([px(J[f'{s}_{n}']) for n in c], fill=(40, 70, 140), width=4)
    for n, p in J.items(): x, y = px(p); d.ellipse((x-9, y-9, x+9, y+9), fill=(214, 84, 40), outline='white', width=2); d.text((x+12, y-6), n, fill=(20, 20, 20))
    im.save(path)

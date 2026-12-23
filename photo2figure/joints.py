"""Snap balls, slotted sockets and printed hinge pins. Sizes are for a 270 mm figure and scale with height; gaps stay in real millimetres."""
import numpy as np, manifold3d as m3
M3 = m3.Manifold
# share of the ball diameter: mouth undercut, finger wall, slit depth below centre, free space around the fingers
SOCKET = dict(mouth=.034, wall=.165, slit=.42, relief=.09)
BALL = dict(neck=9, waist=12, shoulder=12, hip=12, wrist=7.5, ankle=7.5)
NECK = .70                     # stem thickness / ball diameter. Thin stems snapped on the first prints
PIN, TONGUE, EAR = 5.85, 9., 4.2


def frame(o, z, x=None):
    z = np.array(z, float); z /= np.linalg.norm(z); x = np.array(x if x is not None else ([1, 0, 0] if abs(z[0]) < .9 else [0, 1, 0]), float); x -= z*(x@z); x /= np.linalg.norm(x); return np.column_stack([x, np.cross(z, x), z, np.asarray(o, float)])
def place(M, o, z, x=None): return M.transform(frame(o, z, x))
def union(*a): return M3.batch_boolean([q for q in a if q is not None], m3.OpType.Add)
def ball(o, d): return M3.sphere(d/2, 128).translate(tuple(map(float, o)))
def rod(a, b, r): a, b = np.array(a, float), np.array(b, float); return place(M3.cylinder(np.linalg.norm(b-a), r, r, 96), a, b-a)
def keep(o, n, h=0., size=900): return place(M3.cube((size, size, size)).translate((-size/2, -size/2, h)), o, n)   # the half beyond the plane at o + n*h


def socket_radius(d): return d/2+d*SOCKET['wall']
def mouth_height(d, gap): rc, rm = (d+gap)/2, d*(1-SOCKET['mouth'])/2; return float(np.sqrt(rc*rc-rm*rm))
def cavity(o, axis, d, gap):
    """What to cut from the socket part. The mouth faces along axis; two crossed slits let the rim spring open."""
    rc, rm = (d+gap)/2, d*(1-SOCKET['mouth'])/2; hm = mouth_height(d, gap); w, zb, rw = d*SOCKET['wall'], d*SOCKET['slit'], d*SOCKET['relief']; L = hm+zb+d; R = rc+w; slot = max(.8, d*.09)
    cross = union(M3.cube((slot, 2*(R+rw), L), True), M3.cube((2*(R+rw), slot, L), True)).translate((0, 0, L/2)) ^ M3.cylinder(L, R+rw, R+rw, 96)
    ring = M3.cylinder(L, R+rw, R+rw, 96)-M3.cylinder(L+2, R, R, 96).translate((0, 0, -1))
    return place(union(M3.sphere(rc, 160), M3.cylinder(d, rm, rm+.9*d, 128).translate((0, 0, hm-.02)), cross.translate((0, 0, -zb)), ring.translate((0, 0, -zb))).rotate((0, 0, 45)), o, axis)


def pin(k):
    """Printed pin lying down, with a small flat for the bed."""
    r, L = PIN*k/2, 2*EAR*k+TONGUE*k-.6-1.6*k; c = .5*k; P = M3.batch_hull([M3.cylinder(L-2*c, r, r, 96).translate((0, 0, c)), M3.cylinder(L, r-c, r-c, 96)]).rotate((0, 90, 0)); return P-M3.cube((L+4, 4*r, 4*r)).translate((-2, -2*r, -5*r+.12*r)), L
def hinge(o, bone, bend, rad, k, gaps, inner):
    """bone: from upper to lower limb. bend: side it folds towards. inner: axis direction the pin goes in from.
    Returns (cut upper, add upper, cut lower, add lower, holes upper, hole lower, pin solid, axis)."""
    b = np.array(bone, float)/np.linalg.norm(bone); f = np.array(bend, float); f -= b*(f@b); f /= np.linalg.norm(f); a = np.cross(b, f); a *= np.sign(a@np.array(inner)) or 1; o = np.array(o, float); tw = TONGUE*k; hw = tw/2+.3+EAR*k; r = rad
    T = np.column_stack([a, f, b]); T = T if np.linalg.det(T) > 0 else np.column_stack([-a, f, b]); X = np.column_stack([T, o]); put = lambda M: M.transform(X)
    cyl = lambda rr, w: M3.cylinder(w, rr, rr, 128).translate((0, 0, -w/2)).rotate((0, 90, 0)); half = np.tan(np.radians(42)); big = 400
    def wedge(sg):   # material kept on one side: flat behind the axis, bevelled on the folding side
        c = m3.CrossSection([np.array([[-big, .35], [0, .35], [big, big*half+.35], [big, 2*big], [-big, 2*big]])]) ; W = M3.extrude(c, 2*big).translate((0, 0, -big)).transform(np.array([[0, 0, 1., 0], [1, 0, 0, 0], [0, 1, 0, 0]])); return W if sg > 0 else W.mirror((0, 0, 1))
    slot = union(cyl(r+.6, tw+.6), M3.cube((tw+.6, big, big), True).translate((0, 0, big/2)))
    tongue = union(cyl(r-.2, tw), M3.cube((tw, 1.5*r, r*1.0+3.5*k)).translate((-tw/2, -.75*r, 0))); s = 1 if T[:, 0]@a > 0 else -1; g1, g2 = gaps
    hole = lambda d, x0, x1: M3.cylinder(x1-x0, d/2, d/2, 96).translate((0, 0, x0)).rotate((0, 90, 0)) if s > 0 else M3.cylinder(x1-x0, d/2, d/2, 96).translate((0, 0, -x1)).rotate((0, 90, 0))
    P, L = pin(k); x0 = -hw+1.4*k; body = M3.cylinder(L, PIN*k/2, PIN*k/2, 96).translate((0, 0, x0+.1 if s > 0 else -(x0+.1)-L)).rotate((0, 90, 0))
    return dict(upper=lambda M: ((M ^ put(wedge(-1)))+put(cyl(r, 2*hw)))-put(union(slot, hole(PIN*k+g1, x0, hw+30))), lower=lambda M: ((M ^ put(wedge(1)))-put(cyl(r+.8, 2*big)))+put(tongue)-put(hole(PIN*k+g2, -hw, hw)), pin=put(body), axis=T[:, 0], o=o, hw=hw)

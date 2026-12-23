"""How to add character detail. Copy this file, change it, and pass it with --details.

detail(name, solid, spec)  runs before the joints are cut, so detail can never fill a socket. Return the changed solid, or None to leave it.
extras(spec, parts)        optional: separate printed pieces, returned as {name: solid}. Leave about 0.2 mm wherever they touch another part.
Sizes are millimetres of the printed figure: +x is the figure's right, +y is its front, z is up from the soles."""
import numpy as np, manifold3d as m3
M3 = m3.Manifold


def detail(name, solid, spec):
    H = spec['height_mm']
    if name == 'head':                  # a close cap of hair: the head made a little bigger, kept only at the top and back
        lo = np.array(solid.bounding_box()[:3]); hi = np.array(solid.bounding_box()[3:]); c = (lo+hi)/2; big = solid.translate(tuple(-c)).scale((1.09, 1.09, 1.03)).translate(tuple(c)); cut = c+[0, .1*(hi[1]-lo[1]), .16*(hi[2]-lo[2])]
        return solid+big.trim_by_plane((0, -.8, .6), float(np.dot(cut, (0, -.8, .6))))
    if name.endswith('_foot'): return solid ^ M3.cube((H, H, H)).translate((-H/2, -H/2, 0))
def extras(spec, parts):
    """A stand with a pocket for each foot."""
    H = spec['height_mm']; feet = parts['R_foot']+parts['L_foot']; b = feet.bounding_box(); c = ((b[0]+b[3])/2, (b[1]+b[4])/2); r = float(np.hypot(b[3]-b[0], b[4]-b[1])/2+.03*H); deep = .012*H
    pocket = M3.batch_boolean([feet.translate((.25*np.cos(t), .25*np.sin(t), -.05)) for t in np.arange(8)*np.pi/4], m3.OpType.Add)
    return {'stand': M3.cylinder(.03*H, r, r-1.5, 160).translate((*c, deep-.03*H))-pocket-(parts['R_shin']+parts['L_shin'])}

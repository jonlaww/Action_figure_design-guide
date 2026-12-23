"""preview.png: front, side, back and pulled-apart views of the parts that will be printed."""
import numpy as np
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
LIGHT = np.array([.35, .3, .89])


def draw(B, pins, H, path):
    fig, axes = plt.subplots(1, 4, figsize=(16, 7.5)); col = plt.cm.tab20(range(20)); items = [(M.simplify(.15).to_mesh(), i % 20) for i, M in enumerate([*B.values(), *pins.values()])]
    for ax, (name, turn, apart) in zip(axes, (('Front', 180, 0), ('Side', 90, 0), ('Back', 0, 0), ('Pulled apart', 215, .4))):
        a = np.radians(turn); right, away = np.array([np.cos(a), np.sin(a), 0]), np.array([-np.sin(a), np.cos(a), 0]); P, D, C = [], [], []
        for m, i in items:
            v = np.asarray(m.vert_properties)[:, :3].astype(float); f = np.asarray(m.tri_verts); v = v+(v.mean(0)-[0, 0, H/2])*apart; t = v[f]; n = np.cross(t[:, 1]-t[:, 0], t[:, 2]-t[:, 0]); n /= np.linalg.norm(n, axis=1)[:, None]+1e-12; see = n@away < 0; t, n = t[see], n[see]
            s = .45+.55*np.clip(np.stack([n@right, n[:, 2], -(n@away)], 1)@LIGHT, 0, 1); P.append(np.stack([t@right, t[..., 2]], -1)); D.append((t@away).mean(1)); C.append(np.column_stack([col[i, :3]*s[:, None], np.ones(len(s))]))
        P, D, C = map(np.concatenate, (P, D, C)); o = np.argsort(-D); ax.add_collection(PolyCollection(P[o], facecolors=C[o], edgecolors=C[o], linewidths=.3)); ax.autoscale_view(); ax.set_aspect('equal'); ax.axis('off'); ax.set_title(name)
    fig.tight_layout(); fig.savefig(path, dpi=80); plt.close(fig)

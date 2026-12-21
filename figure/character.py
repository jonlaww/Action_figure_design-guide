"""Load a rigged character in Blender at figure scale. Shared by ingest and cut.

Uses the rest pose and the base meshes before modifiers. Millimetres, Z up,
feet at Z = 0 and the bounding box centred on X and Y.
"""

from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roles  # noqa: E402


class Character:
    def __init__(self, source, height, armature=None, addons=()):
        """addons names mesh objects or materials to set aside from the body."""
        self.addons = list(addons)
        source = Path(source).resolve()
        kind = source.suffix.lower()
        if kind == ".blend":
            bpy.ops.wm.open_mainfile(
                filepath=str(source), load_ui=False, use_scripts=False
            )
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            if kind == ".fbx":
                try:
                    bpy.ops.import_scene.fbx(filepath=str(source))
                except (AttributeError, RuntimeError):
                    bpy.ops.wm.fbx_import(filepath=str(source))
            elif kind in (".glb", ".gltf"):
                bpy.ops.import_scene.gltf(filepath=str(source))
            else:
                raise ValueError("Use a .blend, .fbx, .glb or .gltf file")
        bpy.context.view_layer.update()
        rigs = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
        if armature:
            rigs = [o for o in rigs if o.name == armature]
        if not rigs:
            raise ValueError("No armature found. This step needs a rigged character")
        rig = max(rigs, key=lambda o: len(o.data.bones))
        rig.data.pose_position = "REST"
        bpy.context.view_layer.update()
        meshes = [
            o
            for o in bpy.context.scene.objects
            if o.type == "MESH"
            and (
                o.parent == rig
                or any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)
            )
        ]
        if not meshes:
            raise ValueError("No mesh is skinned to " + rig.name)
        self.source, self.rig, self.height = source, rig, height
        self.parents = {
            b.name: b.parent.name if b.parent else None for b in rig.data.bones
        }
        self.roles = roles.assign(self.parents)
        self.segment_of = {b: self.segment(b) for b in self.parents}
        self.names = ["body"] + sorted(self.roles)
        self.index = {n: i for i, n in enumerate(self.names)}
        self._read(meshes)

    def segment(self, bone):
        """Geometry follows the nearest ancestor bone that carries a joint."""
        while bone is not None and bone not in self.roles:
            bone = self.parents[bone]
        return bone or "body"

    def parent_segment(self, joint):
        return self.segment(self.parents[joint])

    def subtree(self, joint):
        """Joint bones whose segments hang from this joint, itself included."""
        found = set()
        for k in self.roles:
            b = k
            while b in self.roles:
                if b == joint:
                    found.add(k)
                    break
                b = self.parent_segment(b)
        return found

    def _read(self, meshes):
        points, labels, edges, faces, self.mesh_report = [], [], [], [], []
        self.addon_faces = {name: [] for name in self.addons}
        offset = 0
        for o in meshes:
            me = o.data
            world = np.array(o.matrix_world)
            co = np.empty(len(me.vertices) * 3)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3) @ world[:3, :3].T + world[:3, 3]
            groups = {
                g.index: g.name for g in o.vertex_groups if g.name in self.parents
            }
            lab = np.zeros(len(me.vertices), int)
            unweighted = 0
            for v in me.vertices:
                best, top = None, 0.0
                for g in v.groups:
                    if g.group in groups and g.weight > top:
                        best, top = groups[g.group], g.weight
                if best is None:
                    unweighted += 1
                else:
                    lab[v.index] = self.index[self.segment_of[best]]
            ed = np.empty(len(me.edges) * 2, int)
            me.edges.foreach_get("vertices", ed)
            ed = ed.reshape(-1, 2)
            loop_edges = np.empty(len(me.loops), int)
            me.loops.foreach_get("edge_index", loop_edges)
            loop_verts = np.empty(len(me.loops), int)
            me.loops.foreach_get("vertex_index", loop_verts)
            start = np.empty(len(me.polygons), int)
            total = np.empty(len(me.polygons), int)
            me.polygons.foreach_get("loop_start", start)
            me.polygons.foreach_get("loop_total", total)
            # Which add-on each face belongs to, by object name or by material. -1 is the body.
            which = np.full(len(me.polygons), -1)
            if o.name in self.addons:
                which[:] = self.addons.index(o.name)
            else:
                material = np.empty(len(me.polygons), int)
                me.polygons.foreach_get("material_index", material)
                for i, slot in enumerate(o.material_slots):
                    if slot.material and slot.material.name in self.addons:
                        which[material == i] = self.addons.index(slot.material.name)
            for s, t, w in zip(start, total, which):
                face = (loop_verts[s : s + t] + offset).tolist()
                (faces if w < 0 else self.addon_faces[self.addons[w]]).append(face)
            # An edge used by other than two faces marks an open or non-manifold mesh.
            in_body = np.repeat(which, total) < 0
            uses = np.bincount(loop_edges[in_body], minlength=len(me.edges))
            if (which >= 0).any():
                ed, uses = ed[uses > 0], uses[uses > 0]
            points.append(co)
            labels.append(lab)
            edges.append(ed + offset)
            offset += len(co)
            self.mesh_report.append(
                dict(
                    name=o.name,
                    vertices=len(co),
                    unweighted_vertices=unweighted,
                    open_or_nonmanifold_edges=int((uses != 2).sum()),
                )
            )
        empty = [k for k, v in self.addon_faces.items() if not v]
        if empty:
            known = sorted({o.name for o in meshes} | {s.material.name for o in meshes for s in o.material_slots if s.material})
            raise ValueError(f"No mesh or material is named {empty}. This character has: {known}")
        if not faces:
            raise ValueError("The add-ons leave no body")
        points = np.concatenate(points)
        lo, hi = points.min(0), points.max(0)
        if hi[2] - lo[2] <= 0:
            raise ValueError("Character has no height along Z")
        self.scale = self.height / (hi[2] - lo[2])
        self.origin = np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
        self.extent = (hi - lo) * self.scale
        self.points = (points - self.origin) * self.scale
        self.labels = np.concatenate(labels)
        self.edges = np.concatenate(edges)
        self.faces = faces
        self._world = np.array(self.rig.matrix_world)

    def mm(self, v):
        """Armature-space point to figure millimetres."""
        w = self._world
        return ((w[:3, :3] @ np.array(v) + w[:3, 3]) - self.origin) * self.scale

    def bone(self, name):
        """Head, unit axis and length of a bone in figure millimetres."""
        b = self.rig.data.bones[name]
        head, tail = self.mm(b.head_local), self.mm(b.tail_local)
        length = float(np.linalg.norm(tail - head))
        return head, (tail - head) / max(length, 1e-9), length

    def forward(self):
        """Unit horizontal vector the character faces, read from the feet."""
        total = np.zeros(3)
        for name, role in self.roles.items():
            if role != "ankle":
                continue
            head = self.bone(name)[0]
            reach = [self.bone(name)]
            reach += [self.bone(b) for b in self.parents if self._under(b, name)]
            tips = [h + a * n for h, a, n in reach]
            far = max(tips, key=lambda t: np.linalg.norm((t - head)[:2]))
            total[:2] += (far - head)[:2]
        if np.linalg.norm(total) < 1e-6:
            return np.array([0.0, -1.0, 0.0])  # Blender's usual facing
        return total / np.linalg.norm(total)

    def _under(self, bone, ancestor):
        b = self.parents[bone]
        while b is not None:
            if b == ancestor:
                return True
            b = self.parents[b]
        return False

    def section(self, point, normal, label):
        """Outline of one segment on a plane: inscribed and overall diameter."""
        points, edges, labels = self.points, self.edges, self.labels
        d = (points - point) @ normal
        a, b = edges[:, 0], edges[:, 1]
        cut = (d[a] * d[b] < 0) & ((labels[a] == label) | (labels[b] == label))
        if cut.sum() < 3:
            return None
        a, b = a[cut], b[cut]
        t = d[a] / (d[a] - d[b])
        hit = points[a] + (points[b] - points[a]) * t[:, None]
        # Any two unit vectors perpendicular to the normal.
        e1 = np.cross(normal, [0, 0, 1] if abs(normal[2]) < 0.9 else [1, 0, 0])
        e1 /= np.linalg.norm(e1)
        e2 = np.cross(normal, e1)
        uv = np.c_[(hit - point) @ e1, (hit - point) @ e2]
        centre = (uv.min(0) + uv.max(0)) / 2
        uv = uv - centre
        uv = uv[np.argsort(np.arctan2(uv[:, 1], uv[:, 0]))]
        nxt = np.roll(uv, -1, axis=0)
        gap = np.arctan2(uv[:, 0] * nxt[:, 1] - uv[:, 1] * nxt[:, 0], (uv * nxt).sum(1))
        if gap.max() >= np.pi * 0.95:
            # The outline does not wrap around the centre, so no diameter is defined.
            return None
        # Distance from the centre to each outline segment.
        seg = nxt - uv
        length = np.maximum((seg**2).sum(1), 1e-12)
        s = np.clip(-(uv * seg).sum(1) / length, 0, 1)
        near = np.linalg.norm(uv + seg * s[:, None], axis=1)
        centre3 = point + e1 * centre[0] + e2 * centre[1]
        return dict(
            inscribed_mm=round(float(2 * near.min()), 3),
            overall_mm=round(float(2 * np.linalg.norm(uv, axis=1).max()), 3),
            points=int(len(uv)),
            centre_mm=[round(float(x), 3) for x in centre3],
            normal=[round(float(x), 5) for x in normal],
        )

    def joint_cut(self, name, inset):
        """Where to cut a joint: the narrower of the child and parent side."""
        head, axis, length = self.bone(name)
        child = self.section(head + axis * length * inset, axis, self.index[name])
        parent = None
        pb = self.parents[name]
        if pb is not None:
            _, p_axis, p_length = self.bone(pb)
            parent = self.section(
                head - p_axis * min(p_length, length) * inset,
                p_axis,
                self.index[self.segment_of[pb]],
            )
        # Cut on whichever side is narrower. A tie stays inside the child.
        if parent and (not child or parent["overall_mm"] < child["overall_mm"] - 0.05):
            return child, dict(parent, side="parent")
        return child, child and dict(child, side="child")

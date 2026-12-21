"""Mesh tools shared by every Blender step: booleans, simple solids and measures.

Blender only. Everything works in millimetres on objects with no transform.
"""

import math

import bmesh
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import numpy as np


def activate(o):
    bpy.ops.object.select_all(action="DESELECT")
    o.select_set(True)
    bpy.context.view_layer.objects.active = o


def discard(o):
    """Remove an object and its mesh, so long runs do not fill the memory."""
    mesh = o.data
    bpy.data.objects.remove(o, do_unlink=True)
    if mesh.users == 0:
        bpy.data.meshes.remove(mesh)


def boolean(o, cutter, op, keep=False):
    activate(o)
    mod = o.modifiers.new("cut", "BOOLEAN")
    mod.operation, mod.object = op, cutter
    try:
        mod.solver = "MANIFOLD"
    except TypeError:
        mod.solver = "EXACT"
    bpy.ops.object.modifier_apply(modifier=mod.name)
    if not keep:
        discard(cutter)
    return o


def solid(build, matrix):
    bm = bmesh.new()
    build(bm)
    bm.transform(matrix)
    me = bpy.data.meshes.new("tool")
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new("tool", me)
    bpy.context.scene.collection.objects.link(o)
    return o


def cyl(m, radius, z0, z1, top=None, segments=64):
    """Cylinder or frustum along local Z. radius at z0, top radius at z1."""
    return solid(
        lambda bm: bmesh.ops.create_cone(
            bm, cap_ends=True, segments=segments, radius1=radius,
            radius2=radius if top is None else top, depth=z1 - z0,
        ),
        m @ Matrix.Translation((0, 0, (z0 + z1) / 2)),
    )


def ball(m, radius):
    return solid(
        lambda bm: bmesh.ops.create_uvsphere(bm, u_segments=64, v_segments=32, radius=radius), m
    )


def box(m, lo, hi):
    lo, hi = Vector(lo), Vector(hi)
    return solid(
        lambda bm: bmesh.ops.create_cube(bm, size=1),
        m @ Matrix.Translation((lo + hi) / 2) @ Matrix.Diagonal((*(hi - lo), 1)),
    )


def half(m):
    """Everything on the +Z side of a frame."""
    return solid(
        lambda bm: bmesh.ops.create_cube(bm, size=1),
        m @ Matrix.Translation((0, 0, 500)) @ Matrix.Diagonal((1000, 1000, 1000, 1)),
    )


def frame(origin, z, x=None):
    z = Vector(z).normalized()
    x = z.orthogonal() if x is None else Vector(x)
    x = (x - z * z.dot(x)).normalized()
    m = Matrix((x, z.cross(x), z)).transposed().to_4x4()
    m.translation = origin
    return m


def volume(o):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    v = bm.calc_volume(signed=True)
    bm.free()
    return v


def islands(o):
    """Split an object into its loose pieces, largest first."""
    scene = bpy.context.scene
    before = set(scene.objects)
    activate(o)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="LOOSE")
    bpy.ops.object.mode_set(mode="OBJECT")
    bits = [o] + [x for x in scene.objects if x not in before]
    return sorted(bits, key=lambda x: -abs(volume(x)))


def join(objects):
    if len(objects) > 1:
        bpy.ops.object.select_all(action="DESELECT")
        for o in objects:
            o.select_set(True)
        bpy.context.view_layer.objects.active = objects[0]
        bpy.ops.object.join()
    return objects[0]


def copy(o, name):
    c = o.copy()
    c.data = o.data.copy()
    c.name = c.data.name = name
    bpy.context.scene.collection.objects.link(c)
    return c


def fat(o, by, matrix=None):
    """A copy grown along its normals, to cut clearance with. Optionally moved."""
    ghost = copy(o, "ghost")
    grow(ghost, by)
    if matrix is not None:
        ghost.data.transform(matrix)
    return ghost


def grow(o, by):
    """Move every point of a mesh out along its normal."""
    n = len(o.data.vertices)
    co, normal = np.empty(n * 3), np.empty(n * 3)
    o.data.vertices.foreach_get("co", co)
    o.data.vertices.foreach_get("normal", normal)
    o.data.vertices.foreach_set("co", co + normal * by)
    o.data.update()


def points(o):
    co = np.empty(len(o.data.vertices) * 3)
    o.data.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def tree(o, matrix=None):
    """Search tree of a mesh, optionally moved. Face numbers match the mesh."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    if matrix is not None:
        bm.transform(matrix)
        # Faces with many sides are split along their normals, which must turn with them.
        bm.normal_update()
    found = BVHTree.FromBMesh(bm)
    bm.free()
    return found


def bounds(o, matrix=None):
    """Lowest and highest corner, optionally after a move."""
    v = points(o)
    if matrix is not None:
        m = np.array(matrix)
        v = v @ m[:3, :3].T + m[:3, 3]
    return v.min(0), v.max(0)


def apart(a, b):
    """True when two boxes from bounds() do not meet, so their meshes cannot."""
    return bool((a[0] > b[1]).any() or (b[0] > a[1]).any())


def inside(bvh, q):
    """Ray parity test. True when q is inside the closed surface."""
    q, d, n = Vector(q), Vector((0.5377, 0.2691, 0.7990)), 0
    while True:
        hit = bvh.ray_cast(q, d)
        if hit[0] is None:
            return n % 2 == 1
        n += 1
        q = hit[0] + d * 1e-4


def room(bvh, q):
    """Distance from q to the surface, or 0 when q is outside."""
    return bvh.find_nearest(q)[3] if inside(bvh, q) else 0.0


def groups(bm):
    seen, found = set(), []
    for v in bm.verts:
        if v in seen:
            continue
        group, stack = set(), [v]
        while stack:
            x = stack.pop()
            if x not in group:
                group.add(x)
                stack.extend(e.other_vert(x) for e in x.link_edges)
        seen |= group
        found.append(group)
    return found


def drop_slivers(o, least=0.5):
    """Remove shavings a cut leaves behind, under least mm3. Returns the volume removed."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    found, lost = groups(bm), 0.0
    if len(found) > 1:
        for group in found:
            faces = {f for v in group for f in v.link_faces}
            size = abs(sum(f.calc_center_median().dot(f.normal) * f.calc_area() for f in faces) / 3)
            if size < least:
                lost += size
                bmesh.ops.delete(bm, geom=list(group), context="VERTS")
        bm.to_mesh(o.data)
    bm.free()
    return lost


def measure(o):
    bm = bmesh.new()
    bm.from_mesh(o.data)
    co = [v.co for v in bm.verts]
    result = dict(
        volume_mm3=round(bm.calc_volume(signed=True), 2),
        open_or_nonmanifold_edges=sum(not e.is_manifold for e in bm.edges),
        loose_parts=len(groups(bm)),
        triangles=sum(len(f.verts) - 2 for f in bm.faces),
        size_mm=[round(max(c[i] for c in co) - min(c[i] for c in co), 2) for i in range(3)],
    )
    bm.free()
    return result


def open_edges(o):
    """Edges that do not join exactly two faces."""
    bm = bmesh.new()
    bm.from_mesh(o.data)
    count = sum(not e.is_manifold for e in bm.edges)
    bm.free()
    return count


def union_shells(o):
    """Join the overlapping closed shells of an object without touching their surface.

    Returns None, and leaves the object alone, when it is not made of closed
    shells or when they do not make one piece. Shells that only touch, end to
    end, are not joined: they have to overlap a little.
    """
    trial = copy(o, "trial")
    bm = bmesh.new()
    bm.from_mesh(trial.data)
    # Importers split points along texture seams, which opens a closed mesh.
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-4)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=1e-5)
    closed = all(e.is_manifold for e in bm.edges)
    bm.to_mesh(trial.data)
    bm.free()
    if not closed:
        discard(trial)
        return None
    shells = islands(trial)
    for x in shells:
        if volume(x) < 0:
            x.data.flip_normals()
    first, *rest = shells
    for x in rest:
        boolean(first, x, "UNION")
    drop_slivers(first)
    made = measure(first) if len(first.data.polygons) else None
    if not made or made["open_or_nonmanifold_edges"] or made["loose_parts"] != 1:
        discard(first)
        return None
    return first


def rotation(centre, axis, degrees):
    c = Matrix.Translation(Vector(centre))
    return c @ Matrix.Rotation(math.radians(degrees), 4, Vector(axis)) @ c.inverted()

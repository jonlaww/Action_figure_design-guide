"""Fixed Blender operations for the Tern 152 mm assembly."""
import bpy,bmesh,sys,json,math,csv,zipfile,re
from pathlib import Path
from mathutils import Vector,Matrix
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree
import numpy as np
base=Path(__file__).resolve().parent
req=json.loads(sys.argv[sys.argv.index('--')+1]);dest=Path(req['dest'])
bpy.ops.wm.open_mainfile(filepath=str(base/'Tern.blend'),load_ui=False,use_scripts=False)
sc=bpy.context.scene;objects=bpy.data.objects
report={};job=req['job']
def update():bpy.context.view_layer.update()
def collection(label):
    c=bpy.data.collections.new(label);sc.collection.children.link(c);return c
def put(o,c):
    for old in list(o.users_collection):old.objects.unlink(o)
    c.objects.link(o)
def active(o):
    bpy.ops.object.select_all(action='DESELECT');o.hide_select=False;o.select_set(True);bpy.context.view_layer.objects.active=o
def boolean(o,cutter,op='DIFFERENCE'):
    active(o);mod=o.modifiers.new('R09 geometry','BOOLEAN');mod.operation=op;mod.solver='EXACT';mod.object=cutter
    bpy.ops.object.modifier_apply(modifier=mod.name);bpy.data.objects.remove(cutter,do_unlink=True);update()
def block(where,size):
    bpy.ops.mesh.primitive_cube_add(size=1,location=where);o=bpy.context.object;o.dimensions=size
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);return o
def check(o):
    m=bmesh.new();m.from_mesh(o.data);v=m.calc_volume(signed=True);bad=sum(not e.is_manifold for e in m.edges);m.free()
    if bad or v<=0:raise ValueError(f'{o.name} {bad} bad edges, signed volume {v}')
    return round(v,4)
def stl(o,p):
    active(o);bpy.ops.wm.stl_export(filepath=str(p),export_selected_objects=True,use_scene_unit=False,apply_modifiers=True)
def refs():
    coll=collection('06 • Reference planes')
    for part,z in [('head',145.5),('torso',114.5)]:
        for side in ['front','side']:
            name=part+'_'+side
            im=bpy.data.images.load(str(base/'references'/(name+'.png')));im.pack()
            o=objects.new(name,None);coll.objects.link(o);o.empty_display_type='IMAGE';o.data=im;o.empty_display_size=32
            o.location=(0,-18,z) if side=='front' else (-34,0,z)
            d=Vector((0,1,0) if side=='front' else (1,0,0))
            o.rotation_euler=d.to_track_quat('Z','Y').to_euler()
            o.color[3]=.32;o.empty_image_depth='BACK';o.hide_render=True
    report['references']=4
def anatomy():
    coll=collection('07 • Sculpt guides');coll.hide_render=True
    def form(n,x,rows,parent):
        pts=[];faces=[];N=24
        for z,w,d in rows:
            for i in range(N):
                a=i*math.tau/N;pts.append((x+w*math.cos(a),d*math.sin(a),z))
        for j in range(len(rows)-1):
            for i in range(N):
                a=j*N+i;b=j*N+(i+1)%N;faces.append((a,b,b+N,a+N))
        faces.extend([tuple(reversed(range(N))),tuple(range(len(pts)-N,len(pts)))])
        mesh=bpy.data.meshes.new(n);mesh.from_pydata(pts,[],faces);mesh.update()
        o=objects.new('Guide_'+n,mesh);coll.objects.link(o);o.display_type='WIRE'
        if parent:o.parent=objects[parent];o.matrix_parent_inverse=o.parent.matrix_world.inverted()
        check(o)
    form('ribcage',0,[(100,9,7),(110,13,9),(119,16,10),(126,15,8),(130,7,6)],'waist')
    form('pelvic_girdle',0,[(79,12,7),(86,16,9),(92,13,8),(96,9,6)],None)
    form('head',0,[(138,5,5),(143,9,8),(149,9,8),(152,6,5)],'neck')
    for side,k in [('L_',-1),('R_',1)]:
        for n,x,rows,par in [('arm',21,[(105,4,4),(113,6,6),(120,6,6),(124,4,4)],'shoulder'),('forearm',21,[(75,3,3),(85,5,5),(92,4,4)],'elbow_B'),('thigh',9.5,[(54,5,5),(68,8,8),(79,7,7),(83,5,5)],'hip'),('calf',9.5,[(10,4,4),(22,5,5),(33,7,7),(42,5,5)],'knee_B')]:form(side+n,k*x,rows,side+par)
    report['sculpt_guides']=len(coll.objects);coll.hide_viewport=True
def fit():
    marks=json.loads((base/'references/landmarks.json').read_text())
    if len(marks)<3:raise ValueError('Three or more corresponding controls required')
    p=np.array([list(objects[n].matrix_world.translation) for n in marks]);q=np.array(list(marks.values()),float)
    a=p-p.mean(0);b=q-q.mean(0)
    if min(np.linalg.matrix_rank(a),np.linalg.matrix_rank(b))<2:raise ValueError('Collinear landmarks')
    u,s,v=np.linalg.svd(a.T@b);R=v.T@np.diag([1,1,np.sign(np.linalg.det(v.T@u.T))])@u.T
    t=q.mean(0)-R@p.mean(0);err=np.linalg.norm(p@R.T+t-q,axis=1)
    report['rigid_fit']={'rotation':R.tolist(),'translation_mm':t.tolist(),'rms_mm':float(np.sqrt(np.mean(err**2))),'max_mm':float(max(err))}
    root=objects.new('Aligned_assembly',None);sc.collection.objects.link(root)
    for o in list(sc.objects):
        if o!=root and o.type in ('EMPTY','MESH') and not o.parent:o.parent=root
    root.matrix_world=Matrix.Translation(Vector(t))@Matrix(R).to_4x4();update()
def segments():
    result={}
    for o in sc.objects:
        if o.type!='MESH' or o.name.startswith(('Guide_','AX_')):continue
        group=o.parent.name if o.parent else 'pelvis_base'
        result.setdefault(group,[]).append(o.name)
    for key,names in result.items():
        c=collection('Segment • '+key)
        for n in names:c.objects.link(objects[n])
    report['segments']=result
def socket():
    coll=collection('08 • Fit coupon')
    d=req.get('diameter',6);c=req.get('clearance',.1);r=(d+c)/2;zc=r+1.6;h=zc+math.sqrt(r*r-((d-.5)/2)**2)
    bpy.ops.mesh.primitive_cylinder_add(vertices=96,radius=r+1.6,depth=h,location=(0,0,h/2))
    o=bpy.context.object;put(o,coll);o.name='Test_socket'
    bpy.ops.mesh.primitive_uv_sphere_add(segments=96,ring_count=64,radius=r,location=(0,0,zc));boolean(o,bpy.context.object)
    for x,y in [(.8,20),(20,.8)]:boolean(o,block((0,0,2.05+h/2),(x,y,h)))
    report['coupon']={'ball_mm':d,'nominal_cavity_mm':d+c,'throat_mm':d-.5,'volume_mm3':check(o)}
    stl(o,dest/'Test_socket.stl');o.location.x=44;coll.hide_render=True
def armor():
    # New part on same mounting planes. The original is preserved in the input file.
    orig=objects['tern_chest'];c=orig.users_collection[0];bpy.data.objects.remove(orig,do_unlink=True)
    o=block((0,7,114.5),(25,2,23));o.name='Aurora_plate';put(o,c)
    bevel=o.modifiers.new('Soft corners','BEVEL');bevel.width=.65;bevel.segments=3
    bpy.ops.object.modifier_apply(modifier=bevel.name)
    for x in (-7,7):
        for z in (108,122):
            bpy.ops.mesh.primitive_cylinder_add(vertices=64,radius=1.1,depth=8,location=(x,7,z),rotation=(math.pi/2,0,0));boolean(o,bpy.context.object)
    for i in range(3):
        z=110.4+i*3.0
        pts=[(-4.2,z+.6),(0,z-.4),(4.2,z+.6),(4.2,z+2.1),(0,z+1.1),(-4.2,z+2.1)]
        mesh=bpy.data.meshes.new('Ridge')
        mesh.from_pydata([(x,y,v) for y in [7.8,9.8] for x,v in pts],[],[tuple(range(6)),tuple(reversed(range(6,12)))]+[(j,j+6,(j+1)%6+6,(j+1)%6) for j in range(6)])
        m=bmesh.new();m.from_mesh(mesh);bmesh.ops.recalc_face_normals(m,faces=list(m.faces));m.to_mesh(mesh);m.free()
        obj=objects.new('Ridge',mesh);sc.collection.objects.link(obj);boolean(o,obj,'UNION')
    o.data.materials.append(bpy.data.materials['Mint']);o.data.materials.append(bpy.data.materials['Amber'])
    for f in o.data.polygons:
        if f.center.y>1.01:f.material_index=1
    o.parent=objects['waist'];o.matrix_parent_inverse=o.parent.matrix_world.inverted();update()
    report['armor_volume_mm3']=check(o);stl(o,dest/'Aurora_plate.stl')
def walls():
    o=objects[req.get('part','Aurora_plate')]
    bm=bmesh.new();bm.from_mesh(o.data);bmesh.ops.triangulate(bm,faces=list(bm.faces));bm.normal_update()
    tree=BVHTree.FromBMesh(bm);vals=[];miss=0
    for f in bm.faces:
        v=f.calc_center_median();d=-f.normal
        if d.length<.5:continue
        loc,n,idx,dist=tree.ray_cast(v+d*.0001,d,100)
        if loc is None:miss+=1;continue
        vals.append([f.index,*list(o.matrix_world@v),round(dist+.0001,5)])
    bm.free()
    if not vals:raise ValueError('No valid samples')
    with (dest/'wall_samples.csv').open('w') as f:
        w=csv.writer(f);w.writerow(['triangle','x','y','z','inward_chord_mm']);w.writerows(vals)
    report['wall']={'part':o.name,'samples':len(vals),'misses':miss,'min_sample_mm':min(v[-1] for v in vals),'under_threshold':sum(v[-1]<req.get('threshold',1.2) for v in vals)}
def sweep():
    rows=[]
    for side in ['L','R']:
        for joint in ['elbow','knee']:
            pivots=[objects[side+'_'+joint+'_'+s] for s in 'AB']
            for angle in [-150,-120,-60,0,60,120,150]:
                for p in pivots:p.rotation_euler.x=math.radians(angle/2)
                update();moving=[];fixed=[]
                for o in sc.objects:
                    if o.type!='MESH' or o.name.startswith(('Guide_','AX_','Test_')):continue
                    m=bmesh.new();m.from_mesh(o.data);m.transform(o.matrix_world);tree=BVHTree.FromBMesh(m);m.free()
                    (moving if o in pivots[0].children_recursive else fixed).append((o.name,tree))
                hits=[(a,b) for a,t in moving for b,u in fixed if t.overlap(u)]
                rows.append([side,joint,angle,len(hits),str(hits)])
            for p in pivots:p.rotation_euler.x=0
            update()
    with (dest/'sweep.csv').open('w') as f:
        w=csv.writer(f);w.writerow(['side','joint','angle','pairs','surface_contacts']);w.writerows(rows)
    report['sweep']={'poses':len(rows),'flagged':sum(bool(r[3]) for r in rows)}
def package():
    folder=dest/'STL';folder.mkdir()
    result=[]
    for o in list(sc.objects):
        if o.type!='MESH' or o.name.startswith(('Guide_','AX_','Test_')):continue
        if not re.fullmatch('[A-Za-z0-9_]+',o.name):raise ValueError(o.name)
        result.append([o.name,check(o)]);stl(o,folder/(o.name+'.stl'))
    if len(result)!=40:raise ValueError('Expected 40 printable components')
    with (dest/'manifest.csv').open('w') as f:
        w=csv.writer(f);w.writerow(['part','mesh_volume_mm3']);w.writerows(result)
    report['stls']=len(result)
operations={'reference':refs,'anatomy':anatomy,'fit':fit,'segments':segments,'socket':socket,'armor':armor,'walls':walls,'sweep':sweep,'package':package}
if job=='all':
    for stage in ['armor','walls','sweep','package','segments','anatomy','reference','socket']:
        print(stage,flush=True);operations[stage]()
else:
    if job=='walls' and req.get('part')=='Aurora_plate':armor()
    if job in ['package','sweep']:armor()
    operations[job]()
update()
if job not in ('walls','sweep','package'):
    bpy.ops.wm.save_as_mainfile(filepath=str(dest/'Aurora.blend'),compress=True)
if job in ('armor','all'):
    sc.render.filepath=str(dest/'Aurora.png');bpy.ops.render.render(write_still=True)
(dest/'results.json').write_text(json.dumps(report,indent=2))

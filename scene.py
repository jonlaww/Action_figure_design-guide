import bpy, bmesh, sys, gzip, json, math
from pathlib import Path
from mathutils import Vector
base=Path(__file__).resolve().parent
request=json.loads(sys.argv[sys.argv.index('--')+1])
out=Path(request['out'])
def save():
    bpy.ops.wm.save_as_mainfile(filepath=str(out/'Tern.blend'),compress=True)
def make():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc=bpy.context.scene
    sc.unit_settings.system='METRIC';sc.unit_settings.scale_length=.001;sc.unit_settings.length_unit='MILLIMETERS'
    cols={}
    for label in ['01 • Pose controls','02 • Mechanical reference','03 • Exterior','04 • Axles','05 • Studio']:
        c=bpy.data.collections.new(label);sc.collection.children.link(c);cols[label[:2]]=c
    def link(o,g,parent=None,p=(0,0,0)):
        cols[g].objects.link(o)
        if parent:o.parent=bpy.data.objects[parent]
        o.location=Vector(p)-(origins[parent] if parent else Vector())
        origins[o.name]=Vector(p)
        return o
    origins={}
    def control(n,p,parent=None):
        o=link(bpy.data.objects.new(n,None),'01',parent,p)
        o.empty_display_type='CIRCLE';o.empty_display_size=2.7;o.show_in_front=True
        o.lock_location=(True,)*3;o.lock_scale=(True,)*3
        if 'elbow' in n or 'knee' in n:o.lock_rotation=(False,True,True)
    control('waist',(0,0,95));control('neck',(0,0,133),'waist')
    for side,sign in [('L',-1),('R',1)]:
        for names,zs,x,par in [(['shoulder','elbow_A','elbow_B','wrist'],[124,102,94,75],21,'waist'),(['hip','knee_A','knee_B','ankle'],[83,52,44,9],9.5,None)]:
            for n,z in zip(names,zs):
                key=side+'_'+n;control(key,(sign*x,0,z),par);par=key
    mats={}
    for name,col in [('Slate',(.045,.09,.145,1)),('Mint',(.055,.49,.47,1)),('Amber',(.94,.28,.045,1)),('Steel',(.37,.47,.53,1)),('Glass',(.012,.029,.049,1))]:
        m=bpy.data.materials.new(name);m.diffuse_color=col;m.use_nodes=True
        m.node_tree.nodes.get('Principled BSDF').inputs['Base Color'].default_value=col;mats[name]=m
    with gzip.open(base/'tern.json.gz','rt') as f: data=json.load(f)
    for n,(verts,faces) in data.items():
        par=None;g='02'
        if n.startswith('AX_'):
            g='04';_,x,z=n.split('_');side='L' if float(x)<0 else 'R'
            par=side+'_'+{'44':'knee_B','52':'knee_A','94':'elbow_B','102':'elbow_A'}[z]
        elif n[:2] in ('L_','R_'):
            for prefix,j in [('upper_arm','shoulder'),('forearm','elbow_B'),('elbow_link','elbow_A'),('tool_hand','wrist'),('thigh','hip'),('knee_link','knee_A'),('shin','knee_B'),('foot','ankle')]:
                if n[2:].startswith(prefix):par=n[:2]+j;break
        elif n=='tern_helmet':par='neck'
        elif n=='survey_sensor':par='L_wrist'
        elif n in ('chest','utility_back','tern_chest'):par='waist'
        if n.endswith('_shell') or n in ('utility_back','tern_chest','belt_front','pelvis_panel_rear','survey_sensor'):g='03'
        mesh=bpy.data.meshes.new(n)
        mesh.from_pydata(verts,[],faces);mesh.update()
        bm=bmesh.new();bm.from_mesh(mesh);bmesh.ops.remove_doubles(bm,verts=list(bm.verts),dist=.00001);bm.to_mesh(mesh);bm.free()
        mesh.validate();mesh.update()
        o=link(bpy.data.objects.new(n,mesh),g,par)
        o.hide_select=g!='03';o['source_part']=n
        color='Steel' if g=='04' else 'Amber' if n.startswith('tern_') or n=='survey_sensor' else 'Mint' if g=='03' else 'Slate'
        mesh.materials.append(mats[color])
        if n.startswith('tern_'):
            mesh.materials.append(mats['Glass'])
            for poly in mesh.polygons:
                if abs(poly.center.y-(5.5 if n=='tern_helmet' else 12.3))<.001:poly.material_index=1
    cam=link(bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera')),'05',p=(95,360,132))
    cam.rotation_euler=(Vector((0,0,76))-cam.location).to_track_quat('-Z','Y').to_euler()
    cam.data.type='ORTHO';cam.data.ortho_scale=187;cam.data.clip_end=1500;sc.camera=cam
    for i,p in enumerate([(160,210,300),(-210,90,170),(20,-120,210)]):
        light=bpy.data.lights.new(str(i),'AREA');light.energy=[1400000,650000,800000][i];light.shape='DISK';light.size=175
        o=link(bpy.data.objects.new('Area',light),'05',p=p);o.rotation_euler=(Vector((0,0,76))-o.location).to_track_quat('-Z','Y').to_euler()
    sc.world=bpy.data.worlds.new('Studio');sc.world.color=(.19,.22,.27)
    sc.render.engine='CYCLES';sc.cycles.samples=64;sc.cycles.use_denoising=False
    sc.render.resolution_x=640;sc.render.resolution_y=900;sc.render.resolution_percentage=100
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type=='VIEW_3D':
                v=area.spaces.active;v.clip_end=5000;v.region_3d.view_distance=265;v.region_3d.view_location=(0,0,76)
                v.region_3d.view_rotation=cam.rotation_euler.to_quaternion();v.region_3d.view_perspective='ORTHO';v.shading.color_type='MATERIAL'
                v.overlay.show_floor=False;v.overlay.show_extras=False
    bpy.context.view_layer.update()
if request['job']=='create':make()
else:bpy.ops.wm.open_mainfile(filepath=str(base/'Tern.blend'),load_ui=False,use_scripts=False)
sc=bpy.context.scene
if request['job']=='pose':
    for key,ang in request['bends'].items():
        for end in ['_A','_B']:bpy.data.objects[key+end].rotation_euler.x=math.radians(ang/2)
    bpy.context.view_layer.update()
meshes=[o for o in sc.objects if o.type=='MESH']
pts=[o.matrix_world@Vector(c) for o in meshes for c in o.bound_box]
report={'count':len(meshes),'height_mm':round(max(p.z for p in pts)-min(p.z for p in pts),4),'controls':[o.name for o in sc.objects if o.type=='EMPTY'],'parts':{}}
for o in meshes:
    bm=bmesh.new();bm.from_mesh(o.data)
    report['parts'][o.name]={'open_or_nonmanifold_edges':sum(not e.is_manifold for e in bm.edges),'volume':round(bm.calc_volume(),4),'parent':o.parent.name if o.parent else None}
    bm.free()
if request['job'] in ('create','pose'):save()
if request.get('preview'):
    sc.render.filepath=str(out/'view.png');bpy.ops.render.render(write_still=True)
(out/'report.json').write_text(json.dumps(report,indent=2))
if request['job']=='export':
    o=bpy.data.objects[request['part']]
    if o not in list(bpy.data.collections['03 • Exterior'].objects):raise ValueError('Exterior only')
    if any(abs(x.rotation_euler[i])>1e-6 for x in sc.objects if x.type=='EMPTY' for i in range(3)):raise ValueError('Return controls to neutral before exporting')
    bpy.ops.object.select_all(action='DESELECT')
    o.select_set(True);bpy.context.view_layer.objects.active=o
    bpy.ops.wm.stl_export(filepath=str(out/(o.name+'.stl')),export_selected_objects=True,use_scene_unit=False,apply_modifiers=True)

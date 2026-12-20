"""Update the R07 front panel in the example's plate layouts. Static Tern baseline only."""
import zipfile,struct,collections,csv,shutil,json
from pathlib import Path
import xml.etree.ElementTree as ET
base=Path(__file__).resolve().parent
dest=base/'example'
def read(p):
    data=p.read_bytes();count=struct.unpack_from('<I',data,80)[0];assert len(data)==84+50*count
    ids={};tris=[];edges=collections.Counter()
    for i in range(count):
        t=struct.unpack_from('<12fH',data,84+i*50);face=[]
        for j in (3,6,9):
            v=t[j:j+3];face.append(ids.setdefault(v,len(ids)))
        assert len(set(face))==3,p
        for a,b in zip(face,face[1:]+face[:1]):edges[tuple(sorted((a,b)))]+=1
        tris.append(face)
    assert all(n==2 for n in edges.values()),p
    return list(ids),tris
stats={}
for p in list((dest/'STL').glob('*.stl'))+[dest/'Test_socket.stl']:
    v,t=read(p);stats[p.name]=len(t)
assert len(stats)==41
(dest/'stl_triangle_counts.json').write_text(json.dumps(stats,indent=2))
verts,tris=read(dest/'Aurora_plate.stl')
folder=base/'R07_reference'/'plates';plates=dest/'plates';plates.mkdir(exist_ok=True)
for p in folder.glob('*.3mf'):
    if p.name!='character.3mf':shutil.copyfile(p,plates/p.name);continue
    with zipfile.ZipFile(p) as z,zipfile.ZipFile(plates/p.name,'w',zipfile.ZIP_DEFLATED) as w:
        for name in z.namelist():
            raw=z.read(name)
            if name.endswith('.model'):
                m=ET.fromstring(raw);ns=m.tag.split('}')[0]+'}';ET.register_namespace('',ns[1:-1])
                obj=next(o for o in m[0] if o.attrib['name']=='tern_chest');obj.set('name','Aurora_plate')
                mesh=obj[0];mesh.clear();vs=ET.SubElement(mesh,ns+'vertices');ts=ET.SubElement(mesh,ns+'triangles')
                for x,y,h in verts:ET.SubElement(vs,ns+'vertex',x=str(x),y=str(114.5-h),z=str(y-6))
                for a,b,c in tris:ET.SubElement(ts,ns+'triangle',v1=str(a),v2=str(b),v3=str(c))
                raw=ET.tostring(m,encoding='utf-8',xml_declaration=True)
            w.writestr(name,raw)
names=[]
for p in plates.glob('*.3mf'):
    with zipfile.ZipFile(p) as z:
        assert z.testzip() is None
        m=ET.fromstring(z.read('3D/3dmodel.model'))
        names.extend(o.attrib['name'] for o in m[0])
assert sorted(names)==sorted(p.stem for p in (dest/'STL').glob('*.stl'))
rows=list(csv.reader((base/'R07_reference/docs/BOM.csv').open()))
for row in rows:
    if row[0]=='tern_chest':row[0]='Aurora_plate';row[3]='1.482'
with (dest/'BOM.csv').open('w') as f:csv.writer(f).writerows(rows)
print(len(names),'parts checked')

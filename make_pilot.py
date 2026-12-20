from pattern import *
import cadquery as cq
from pathlib import Path
from PIL import Image,ImageDraw
root=Path(__file__).parent/'pilot'
parts=[]
for n,x,y,d in [('A'+str(i+1),*p,12) for i,p in enumerate(anchors)]+[('C'+str(i+1),*p,8) for i,p in enumerate(checks)]+features:
    s=cq.Workplane('XY').center(x+78,163-y)
    s=(s.circle(d/2) if n[0]=='D' else s.rect(d,d)).extrude(1.6).val()
    assert s.isValid()
    parts.append(s)
s=cq.Compound.makeCompound(parts)
cq.exporters.export(s,str(root/'targets.step'))
cq.exporters.export(s,str(root/'targets.stl'),tolerance=.01,angularTolerance=.1)
assert len(cq.importers.importStep(str(root/'targets.step')).solids().vals())==16

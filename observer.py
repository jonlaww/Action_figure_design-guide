"""Read local captures. No printer, network, control or command interface."""
from pathlib import Path
from PIL import Image, ImageDraw
import numpy as np
import json,datetime,csv,hashlib
from pattern import anchors,checks,features
def load(p):
    with Image.open(p) as im:
        if im.width*im.height>20000000:raise ValueError('Image too large')
        return np.asarray(im.convert('L'),dtype=float)
def matrix(src,dst):
    a=[];b=[]
    for (x,y),(u,v) in zip(src,dst):
        a.extend([[x,y,1,0,0,0,-u*x,-u*y],[0,0,0,x,y,1,-v*x,-v*y]]);b.extend([u,v])
    return np.r_[np.linalg.solve(a,b),1].reshape(3,3)
def project(h,x,y):
    z=h[2,0]*x+h[2,1]*y+1
    if np.any(z<=.01):raise ValueError('Invalid calibration')
    return (h[0,0]*x+h[0,1]*y+h[0,2])/z,(h[1,0]*x+h[1,1]*y+h[1,2])/z
def warp(img,h):
    y,x=np.mgrid[-40:321,-40:441]/4
    u,v=project(h,x,y)
    if min(u.min(),v.min())<0 or u.max()>=img.shape[1] or v.max()>=img.shape[0]:raise ValueError('Target outside image')
    return img[v.astype(int),u.astype(int)]
def sample(a,b,cfg):
    h=matrix(anchors,cfg['anchors_px'])
    pts=np.array(cfg['anchors_px'],float)
    e=np.roll(pts,-1,axis=0)-pts;f=np.roll(e,-1,axis=0)
    if np.any(e[:,0]*f[:,1]-e[:,1]*f[:,0]<=0) or min(np.linalg.norm(e,axis=1))<100:raise ValueError('Corner order or scale invalid')
    a,b=warp(a,h),warp(b,h)
    if cfg.get('dark',False):a,b=255-a,255-b
    y,x=np.mgrid[-40:321,-40:441]/4
    def occupancy(img):
        mid=[];bg=[]
        for cx,cy in anchors:
            dist=np.maximum(abs(x-cx),abs(y-cy));mid.append(np.median(img[dist<3]));bg.append(np.median(img[(dist>7)&(dist<9)]))
        if min(np.subtract(mid,bg))<45:raise ValueError('anchor contrast low or anchor hidden')
        mask=img>(np.median(mid)+np.median(bg))/2
        for cx,cy in anchors+checks:
            r=6 if (cx,cy) in anchors else 4
            dist=np.maximum(abs(x-cx),abs(y-cy))
            union=(dist<r+2)&(mask|(dist<=r))
            if (mask&(dist<=r)).sum()/union.sum()<.65:raise ValueError('registration check failed')
        return mask
    ma,mb=occupancy(a),occupancy(b)
    rows=[]
    for n,cx,cy,d in features:
        dist=np.hypot(x-cx,y-cy) if n.startswith('D') else np.maximum(abs(x-cx),abs(y-cy))
        roi=dist<=d/2+2;expected=dist<=d/2
        def iou(m):return float((m&expected).sum()/((m&roi)|expected).sum())
        ia,ib=iou(ma),iou(mb);delta=float(((ma^mb)&roi).sum()/expected.sum())
        state='INCONCLUSIVE' if delta>.20 or (ia<.7)!=(ib<.7) else ('REVIEW' if max(ia,ib)<.70 else 'NO_FLAG')
        rows.append([n,round(ia,3),round(ib,3),round(delta,3),state])
    return rows
def compare(a,b,ref,cfg):
    if a.shape!=ref.shape:raise ValueError('Reference size changed')
    x,y,w,h=cfg['roi_px']
    if min(x,y)<0 or min(w,h)<16 or x+w>a.shape[1] or y+h>a.shape[0]:raise ValueError('Invalid ROI')
    roi=np.s_[y:y+h,x:x+w]
    if np.std(ref[roi])<10:raise ValueError('Choose a region with visible part edges')
    context=np.ones(a.shape,bool);context[roi]=False
    if context.sum()<a.size*.1:raise ValueError('Leave over ten percent for context')
    diffs=[]
    for frame in [a,b]:
        diff=frame-ref;diff-=np.median(diff[context])
        if (abs(diff[context])>40).mean()>.12:raise ValueError('Context changed, verify view and layer')
        diffs.append(abs(diff[roi])>40)
    first,second=diffs
    both=(first&second).mean();trans=(first^second).mean()
    state='INCONCLUSIVE' if trans>.05 else ('REVIEW' if both>.06 else 'NO_FLAG')
    return [['ROI',round(float(first.mean()),4),round(float(second.mean()),4),round(float(trans),4),state]],float(both)
def analyze(folder,dest):
    folder=Path(folder);dest=Path(dest);dest.mkdir(exist_ok=False,parents=True)
    report={'observation_only':True,'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'state':'INCONCLUSIVE','source':folder.name,'measurements':[]}
    try:
        cfg=json.loads((folder/'config.json').read_text())
        report['config']=cfg
        a,b=[load(folder/(k+'.png')) for k in ['A','B']]
        if a.shape!=b.shape or list(a.shape[::-1])!=cfg['size']:raise ValueError('Frame size changed')
        report['frame_hashes']=[hashlib.sha256(i.tobytes()).hexdigest() for i in (a,b)]
        if np.array_equal(a,b):raise ValueError('Duplicate images, freshness unknown')
        if cfg['mode']=='pilot':
            rows=sample(a,b,cfg);report['columns']=['feature','IoU_A','IoU_B','disagreement_over_expected_area','state']
        elif cfg['mode']=='reference':
            rows,report['persistent_fraction']=compare(a,b,load(folder/'reference.png'),cfg)
            report['columns']=['feature','change_A','change_B','transient_fraction','state']
        else:raise ValueError('Unknown mode')
        report['measurements']=rows
        report['state']='REVIEW' if any(r[-1]=='REVIEW' for r in rows) else ('INCONCLUSIVE' if any(r[-1]=='INCONCLUSIVE' for r in rows) else 'NO_FLAG')
        with (dest/'measurements.csv').open('w') as f:
            w=csv.writer(f);w.writerow(report['columns']);w.writerows(rows)
    except (ValueError,KeyError,TypeError,IndexError,OSError,np.linalg.LinAlgError) as error:report['reason']=str(error)
    (dest/'report.json').write_text(json.dumps(report,indent=2))
    return report

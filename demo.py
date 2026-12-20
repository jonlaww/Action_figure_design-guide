"""Synthetic controls. No camera or printer required."""
from observer import *
import tempfile,shutil
def demo(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    rng=np.random.default_rng(73)
    corners=[[150,100],[630,125],[705,450],[85,435]]
    H=matrix(corners,anchors)
    yy,xx=np.mgrid[:540,:800]
    u,v=project(H,xx,yy)
    def scene(drop=False):
        mask=np.zeros(u.shape,bool)
        for name,x,y,d in [('A',*p,12) for p in anchors]+[('C',*p,8) for p in checks]+features:
            if drop and name=='D10':continue
            r=np.hypot(u-x,v-y) if name.startswith('D') else np.maximum(abs(u-x),abs(v-y))
            mask|=r<=d/2
        return np.where(mask,207,35)
    good=scene();bad=scene(True)
    from PIL import ImageFilter
    def frame(a):
        return Image.fromarray(np.clip(a+rng.normal(0,3,a.shape),0,255).astype('uint8')).filter(ImageFilter.GaussianBlur(.6))
    for name,target in [('normal','NO_FLAG'),('missing_feature','REVIEW'),('occluded_once','INCONCLUSIVE'),('duplicate','INCONCLUSIVE'),('missing_frame','INCONCLUSIVE'),('registration_lost','INCONCLUSIVE'),('reference_normal','NO_FLAG'),('reference_defect','REVIEW'),('reference_occlusion','INCONCLUSIVE')]:
        path=root/name;path.mkdir()
        ref=name.startswith('reference')
        cfg={'mode':'reference' if ref else 'pilot','size':[800,540],'checkpoint':'synthetic test','anchors_px':corners,'roi_px':[470,160,75,85]}
        if name=='registration_lost':cfg['anchors_px']=(np.array(corners)+[46,0]).tolist()
        (path/'config.json').write_text(json.dumps(cfg,indent=2))
        if ref:frame(good).save(path/'reference.png')
        a=frame(bad if name in ('missing_feature','reference_defect') else good)
        b=frame(bad if name in ('missing_feature','occluded_once','reference_defect','reference_occlusion') else good)
        a.save(path/'A.png')
        if name!='missing_frame':(a if name=='duplicate' else b).save(path/'B.png')
        result=analyze(path,path/'result')
        print(name,result['state'],result.get('reason',''));assert result['state']==target,result
if __name__=='__main__':
    import sys
    demo(sys.argv[1])

from calibrate import *
from PIL import Image,ImageFilter
import tempfile,shutil
def test(root):
    root=Path(root);src=root/'capture';src.mkdir(parents=True);(src/'SYNTHETIC').touch()
    cfg=json.loads(Path('inbox/demo/config.json').read_text())
    inv=matrix(cfg['anchors_px'],anchors)
    yy,xx=np.mgrid[:540,:800];u,v=project(inv,xx,yy)
    from pattern import checks
    mask=np.zeros(u.shape,bool);rng=np.random.default_rng(110)
    for n,x,y,d in [('A',*p,12) for p in anchors]+[('C',*p,8) for p in checks]+features:
        r=np.hypot(u-x,v-y) if n.startswith('D') else np.maximum(abs(u-x),abs(v-y))
        mask|=r<=(d+(.16 if n[0] in 'DS' else 0))/2
    for i in range(5):
        p=src/f'pair_{i+1:04d}';p.mkdir();(p/'config.json').write_text(json.dumps(cfg))
        for k in 'AB':
            im=np.where(mask,210,36)+rng.normal(0,6,u.shape)
            Image.fromarray(np.clip(im,0,255).astype('uint8')).filter(ImageFilter.GaussianBlur(.65)).save(p/(k+'.png'))
    shutil.copytree(src/'pair_0001',src/'pair_0006')
    shutil.copytree(src/'pair_0002',src/'pair_0007');(src/'pair_0007/B.png').unlink()
    refs=root/'synthetic_calipers.csv'
    write(refs,[dict(feature=n,axis=k,CAD_mm=d,reading1=d+.15,reading2=d+.16,reading3=d+.17) for n,x,y,d in features for k in 'XY'])
    stats=run(src,root/'report',refs);print(stats)
    assert stats['eligible_axes']==20 and stats['excluded_axis_observations']==40 and stats['MAE_mm']<.3
    blank=run(src,root/'blank','pilot/calipers.csv');assert blank['MAE_mm'] is None and blank['eligible_axes']==0
if __name__=='__main__':
    import sys
    if len(sys.argv)>1:test(sys.argv[1])
    else:
        with tempfile.TemporaryDirectory() as t:test(t)

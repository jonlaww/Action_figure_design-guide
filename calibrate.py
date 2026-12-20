"""Offline dimensional screening of a single unchanged P2S pilot target."""
import argparse,csv,hashlib,json,math,statistics as st
from pathlib import Path
import numpy as np
from observer import load,matrix,project,sample
from pattern import anchors,features

def write(path,rows):
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def template(path):
    if path.exists():raise FileExistsError(path)
    write(path,[dict(feature=n,axis=k,CAD_mm=d,reading1='',reading2='',reading3='') for n,x,y,d in features for k in 'XY'])
def reference(path):
    if not path:return {}
    refs={};valid={(n,k) for n,x,y,d in features for k in 'XY'}
    with Path(path).open(encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            key=r['feature'],r['axis']
            if key not in valid or key in refs:raise ValueError('Unknown or duplicate caliper row')
            vals=[float(r['reading'+str(i)]) for i in (1,2,3) if r['reading'+str(i)].strip()]
            if any(not math.isfinite(v) or v<=0 for v in vals):raise ValueError('Invalid caliper reading')
            refs[key]=vals
    return refs
def width(img,H,x,y,d,k):
    # Bilinear intensity samples locate the two half-contrast crossings.
    t=np.linspace(-d/2-2,d/2+2,int((d+4)*20)+1)
    u,v=project(H,x+t*(k=='X'),y+t*(k=='Y'))
    i,j=np.floor(u).astype(int),np.floor(v).astype(int)
    a,b=u-i,v-j
    s=(1-a)*(1-b)*img[j,i]+a*(1-b)*img[j,i+1]+(1-a)*b*img[j+1,i]+a*b*img[j+1,i+1]
    fg=np.median(s[abs(t)<d*.20]);bg=np.median(s[abs(t)>d/2+1.25])
    if fg-bg<45:raise ValueError('low contrast')
    s-=(fg+bg)/2
    mix=np.flatnonzero(np.diff(s>=0))
    if len(mix)!=2 or s[0]>=0 or s[-1]>=0:raise ValueError('ambiguous edges')
    edges=[t[m]-s[m]*(t[m+1]-t[m])/(s[m+1]-s[m]) for m in mix]
    if abs(sum(edges)/2)>.65:raise ValueError('off center')
    return edges[1]-edges[0]
def rnd(x):return None if x is None else round(float(x),4)
def run(src,out,cal=None):
    src=Path(src);out=Path(out);refs=reference(cal)
    paths=sorted(p for p in src.glob('pair_*') if p.is_dir())
    if not paths:raise ValueError('Expected one capture folder containing pair_0001 etc.')
    out.mkdir(parents=True,exist_ok=False)
    log=[];seen=set();baseline=None
    for folder in paths:
        issue='';states={}
        try:
            cfg=json.loads((folder/'config.json').read_text())
            if cfg.get('mode')!='pilot':raise ValueError('pilot only')
            if baseline is not None and cfg!=baseline:raise ValueError('changed profile')
            frames=[load(folder/(k+'.png')) for k in 'AB']
            if any(list(im.shape[::-1])!=cfg['size'] for im in frames):raise ValueError('changed dimensions')
            hashes={hashlib.sha256(im.tobytes()).digest() for im in frames}
            if len(hashes)!=2 or hashes&seen:raise ValueError('duplicate frame')
            seen.update(hashes)
            states={r[0]:r[-1] for r in sample(*frames,cfg)}
            H=matrix(anchors,cfg['anchors_px']);baseline=cfg
            if cfg.get('dark'):frames=[255-im for im in frames]
        except (ValueError,TypeError,OSError,KeyError,IndexError,np.linalg.LinAlgError) as exc:issue=str(exc)
        for n,x,y,d in features:
            for k in 'XY':
                why=issue or ('' if states[n]=='NO_FLAG' else states[n])
                wa=wb=mid=None
                if not why:
                    try:
                        wa,wb=[width(im,H,x,y,d,k) for im in frames]
                        if abs(wa-wb)>.35:raise ValueError('pair disagrees')
                        mid=(wa+wb)/2
                    except ValueError as exc:why=str(exc)
                log.append(dict(pair=folder.name,feature=n,axis=k,A_mm=rnd(wa),B_mm=rnd(wb),pair_mm=rnd(mid),status=why or 'USED'))
    write(out/'pairs.csv',log)
    rows=[];errors=[]
    for n,x,y,d in features:
        for k in 'XY':
            vals=[r['pair_mm'] for r in log if r['feature']==n and r['axis']==k and r['status']=='USED']
            readings=refs.get((n,k),[])
            cam=st.mean(vals) if vals else None
            true=st.mean(readings) if readings else None
            err=cam-true if cam!=None and true!=None else None
            if err!=None and len(vals)>=3:errors.append(err)
            rows.append(dict(feature=n,axis=k,CAD_mm=d,used=len(vals),excluded=len(paths)-len(vals),camera_mm=rnd(cam),pair_sd_mm=rnd(st.stdev(vals) if len(vals)>1 else None),caliper_n=len(readings),caliper_mm=rnd(true),caliper_sd_mm=rnd(st.stdev(readings) if len(readings)>1 else None),camera_minus_caliper_mm=rnd(err),caliper_minus_CAD_mm=rnd(true-d if true!=None else None)))
    write(out/'dimensions.csv',rows)
    stats={'pairs':len(paths),'feature_axes':20,'eligible_axes':len(errors),'excluded_axis_observations':sum(r['excluded'] for r in rows),'bias_mm':rnd(st.mean(errors) if errors else None),'MAE_mm':rnd(st.mean(map(abs,errors)) if errors else None),'RMSE_mm':rnd(math.sqrt(st.mean(e*e for e in errors)) if errors else None),'source':'SYNTHETIC' if (src/'SYNTHETIC').exists() else 'USER INPUT — unverified','printer_commands':0}
    (out/'summary.json').write_text(json.dumps(stats,indent=2))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,ax=plt.subplots(figsize=(11,5.8));fig.subplots_adjust(left=.10,right=.97,top=.76,bottom=.24)
    fig.text(.06,.91,'R11   /   Camera vs. calipers',fontsize=20,weight='bold',color='#12334a')
    fig.text(.06,.84,f"{stats['source']}    •    {len(paths)} pairs    •    {len(errors)} of 20 axes eligible for error statistics",fontsize=11)
    ax.axhline(0,color='#547080',lw=1);ax.set_ylabel('Camera minus caliper mean (mm)')
    for off,k,color in [(-.12,'X','#007975'),(.12,'Y','#c35821')]:
        subset=rows[int(k=='Y')::2]
        valid=[(i+off,r) for i,r in enumerate(subset) if r['used']>=3 and r['caliper_n']]
        if valid:ax.errorbar([i for i,r in valid],[r['camera_minus_caliper_mm'] for i,r in valid],yerr=[r['pair_sd_mm'] for i,r in valid],fmt='o',color=color,capsize=4,label=k)
    if errors:ax.legend(ncol=2)
    else:ax.text(.5,.6,'Awaiting calipers and three usable pairs per axis',ha='center',transform=ax.transAxes)
    ax.set_xticks(range(10),[n for n,*_ in features]);ax.set_xlim(-.6,9.6);ax.grid(axis='y',alpha=.15)
    fig.text(.06,.1,'Whiskers show ±1 sample SD across pair means. Missing points lack enough data. D = disk, S = square.',fontsize=10)
    fig.savefig(out/'comparison.png',dpi=140);plt.close(fig)
    return stats
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('run_dir');p.add_argument('output');p.add_argument('--calipers')
    a=p.parse_args();print(json.dumps(run(a.run_dir,a.output,a.calipers),indent=2))

"""Mac-local, explicitly initiated and finite image capture. No printer connection."""
import sys,time,json,argparse,shutil,subprocess
from pathlib import Path
from datetime import datetime,timezone
from observer import analyze
from PIL import Image
def snap(rect,dest):
    if sys.platform!='darwin':raise RuntimeError('Use imported PNGs outside macOS')
    if len(rect)!=4 or any(type(x)!=int for x in rect) or min(rect[:2])<0 or min(rect[2:])<100:raise ValueError('Specify x y width height on the primary display')
    subprocess.run(['/usr/sbin/screencapture','-x','-t','png','-R'+','.join(map(str,rect)),str(dest)],check=True,timeout=15)
def configure(src,dest,mode,checkpoint,dark):
    import matplotlib.pyplot as plt
    im=Image.open(src).convert('RGB')
    fig,ax=plt.subplots(figsize=(12,8));ax.imshow(im)
    ax.set_title('Click square centers A1, A2, A3, A4 in map order' if mode=='pilot' else 'Mark two opposite corners of one visible region in a good reference')
    points=plt.ginput(4 if mode=='pilot' else 2,timeout=0);plt.close(fig)
    if len(points)!=(4 if mode=='pilot' else 2):raise ValueError('Selection incomplete')
    dest.mkdir(parents=True,exist_ok=False)
    cfg={'size':list(im.size),'mode':mode,'checkpoint':checkpoint,'dark':dark}
    if mode=='pilot':cfg['anchors_px']=[[round(float(a),2),round(float(b),2)] for a,b in points]
    else:
        (x,y),(a,b)=points;cfg['roi_px']=list(map(round,[min(x,a),min(y,b),abs(a-x),abs(b-y)]))
        im.save(dest/'reference.png')
    (dest/'config.json').write_text(json.dumps(cfg,indent=2))
def capture(profile,out,rect,count,interval,gap,publish=False):
    if not (1<=count<=300 and .2<=gap<=15 and gap+1<=interval<=3600):raise ValueError('Use 1–300 cycles and interval >= gap + 1 second')
    cfg=json.loads((profile/'config.json').read_text())
    out.mkdir(parents=True,exist_ok=False)
    for i in range(count):
        start=time.monotonic();cycle=out/f'pair_{i+1:04d}';cycle.mkdir()
        shutil.copy(profile/'config.json',cycle)
        if cfg['mode']=='reference':shutil.copy(profile/'reference.png',cycle)
        times=[]
        for name in ['A','B']:
            try:snap(rect,cycle/(name+'.png'))
            except (OSError,subprocess.SubprocessError,RuntimeError) as e:
                print('Capture failed',e);break
            times.append(datetime.now(timezone.utc).isoformat())
            if name=='A':time.sleep(gap)
        (cycle/'times.json').write_text(json.dumps(times))
        result=analyze(cycle,cycle/'result')
        if publish and len(times)==2:
            import uuid
            target=Path(__file__).resolve().parent/'inbox'/('cycle_'+uuid.uuid4().hex[:12])
            target.mkdir(parents=True)
            for filename in ['A.png','B.png','reference.png','config.json','times.json']:
                if (cycle/filename).exists():shutil.copyfile(cycle/filename,target/filename)
            print('MCP inbox',target.name,flush=True)
        print(i+1,result['state'],result.get('reason',''),flush=True)
        with (out/'events.jsonl').open('a') as f:f.write(json.dumps({'cycle':i+1,'timestamps':times,**result})+'\n')
        if len(times)<2 or 'reason' in result:break
        if i+1<count:time.sleep(max(0,interval-(time.monotonic()-start)))
if __name__=='__main__':
    cli=argparse.ArgumentParser();subs=cli.add_subparsers(dest='action',required=True)
    for cmd in ['preview','configure','capture','replay']:
        p=subs.add_parser(cmd)
        if cmd!='preview':p.add_argument('source',type=Path)
        p.add_argument('output',type=Path)
        if cmd in ('preview','capture'):p.add_argument('--rect',type=int,nargs=4,required=True)
        if cmd=='configure':
            p.add_argument('--mode',choices=['pilot','reference'],required=True);p.add_argument('--checkpoint',required=True);p.add_argument('--dark',action='store_true')
        if cmd=='capture':
            p.add_argument('--publish',action='store_true');p.add_argument('--cycles',type=int,default=1);p.add_argument('--interval',type=float,default=30);p.add_argument('--gap',type=float,default=1.5)
    a=cli.parse_args()
    if a.action=='preview':
        if a.output.exists():cli.error('Choose a new output filename')
        snap(a.rect,a.output)
    if a.action=='configure':configure(a.source,a.output,a.mode,a.checkpoint,a.dark)
    if a.action=='capture':capture(a.source,a.output,a.rect,a.cycles,a.interval,a.gap,a.publish)
    if a.action=='replay':print(json.dumps(analyze(a.source,a.output),indent=2))

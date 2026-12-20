"""Fixed-operation local Blender MCP server for Tern."""
from mcp.server.fastmcp import FastMCP
from pathlib import Path
import os,shutil,subprocess,tempfile,json
base=Path(__file__).resolve().parent
app=FastMCP('Tern Blender')
def run(job,**kw):
    exe=os.getenv('BLENDER_BIN') or shutil.which('blender') or '/Applications/Blender.app/Contents/MacOS/Blender'
    folder=base/'jobs';folder.mkdir(exist_ok=True)
    dest=Path(tempfile.mkdtemp(dir=folder,prefix=job+'-'))
    req=dict(job=job,out=str(dest),**kw)
    result=subprocess.run([exe,'-b','--factory-startup','--disable-autoexec','--python-exit-code','1','-P',str(base/'scene.py'),'--',json.dumps(req)],capture_output=True,text=True,timeout=240)
    if result.returncode:raise RuntimeError((result.stdout+result.stderr)[-1200:])
    data=json.loads((dest/'report.json').read_text())
    return {'folder':str(dest),'files':[p.name for p in dest.iterdir()],'meshes':data['count'],'world_bbox_height_mm':data['height_mm'],'controls':data['controls'],'mesh_warnings':[n for n,r in data['parts'].items() if r['open_or_nonmanifold_edges']]}
@app.tool()
def inspect_tern()->dict:
    """Inspect the saved Tern scene in Blender and return controls, dimensions and topology warnings."""
    return run('inspect')
@app.tool()
def pose_tern(left_elbow:float=0,right_elbow:float=0,left_knee:float=0,right_knee:float=0)->dict:
    """Save a new posed .blend and render PNG. Total bends in degrees, split equally over two pivots. Does not check collisions."""
    bends=dict(L_elbow=left_elbow,R_elbow=right_elbow,L_knee=left_knee,R_knee=right_knee)
    if any(not -150<=a<=150 for a in bends.values()):raise ValueError('Use -150 through 150 degrees')
    return run('pose',bends=bends,preview=True)
@app.tool()
def export_shell(part:str)->dict:
    """Export one neutral exterior mesh with modifiers in assembly coordinates, mm. Example tern_chest."""
    import re
    if not re.fullmatch(r'[A-Za-z0-9_]{1,60}',part):raise ValueError('Expected a part name')
    return run('export',part=part)
def work(job,**kw):
    exe=os.getenv('BLENDER_BIN') or shutil.which('blender') or '/Applications/Blender.app/Contents/MacOS/Blender'
    folder=base/'jobs';folder.mkdir(exist_ok=True)
    dest=Path(tempfile.mkdtemp(dir=folder,prefix=job+'-'))
    result=subprocess.run([exe,'-b','--factory-startup','--disable-autoexec','--python-exit-code','1','-P',str(base/'worker.py'),'--',json.dumps(dict(job=job,dest=str(dest),**kw))],capture_output=True,text=True,timeout=300)
    if result.returncode:raise RuntimeError((result.stdout+result.stderr)[-1200:])
    report=json.loads((dest/'results.json').read_text())
    if job in ('package','all'):
        shutil.make_archive(str(dest/'Aurora_parts'),'zip',dest/'STL')
    return {'folder':str(dest),'files':sorted(p.name for p in dest.iterdir()),'results':report}
@app.tool()
def import_character_reference()->dict:
    """Pack the four registered head and torso PNGs in references/ into a Blender scene copy."""
    return work('reference')
@app.tool()
def generate_anatomical_mesh()->dict:
    """Create eleven hidden, pose-parented proportion guides for manual sculpting at 152 mm."""
    return work('anatomy')
@app.tool()
def fit_mechanical_skeleton()->dict:
    """Align the whole Tern assembly rigidly to manually supplied references/landmarks.json in mm. Report RMS."""
    return work('fit')
@app.tool()
def segment_body_components()->dict:
    """Group existing Tern meshes into rigid segments based on pose parents."""
    return work('segments')
@app.tool()
def generate_joint_cavities(diameter:int=6,clearance:float=.1)->dict:
    """Cut and export one independent slotted test socket. Clearance is diametral mm."""
    if diameter not in (4,6,8,10) or not .05<=clearance<=.30:raise ValueError('Use 4/6/8/10 mm ball and 0.05–0.30 mm allowance')
    return work('socket',diameter=diameter,clearance=clearance)
@app.tool()
def create_interchangeable_armor()->dict:
    """Build the Aurora chest replacement with four bores and three raised ridges."""
    return work('armor')
@app.tool()
def check_wall_thickness(part:str='Aurora_plate',threshold:float=1.2)->dict:
    """Sample inward face-normal chords on one mesh. Does not prove minimum thickness."""
    if not 0<threshold<=10:raise ValueError('threshold must be 0–10 mm')
    return work('walls',part=part,threshold=threshold)
@app.tool()
def simulate_articulation()->dict:
    """Check moving versus stationary surfaces at 28 discrete elbow and knee poses with Aurora fitted."""
    return work('sweep')
@app.tool()
def export_manufacturing_package()->dict:
    """Export all 40 neutral STL meshes with Aurora fitted, plus CSV manifest and ZIP."""
    return work('package')
@app.tool()
def build_aurora()->dict:
    """Build the full scene, socket coupon, segment groups, guides, checks, render and print files in one neutral job."""
    return work('all')
if __name__=='__main__':app.run(transport='stdio')

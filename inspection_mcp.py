"""Offline, read-only with respect to the printer. No screen capture tools exposed."""
from pathlib import Path
from mcp.server.fastmcp import FastMCP
import tempfile,re,json
from observer import analyze
base=Path(__file__).resolve().parent
app=FastMCP('P2S observation only')
@app.tool()
def inspect_pair(pair:str)->dict:
    """Inspect a named local inbox pair. Never accesses printer or desktop."""
    if not re.fullmatch('[A-Za-z0-9_-]{1,64}',pair):raise ValueError('Use a simple folder name')
    path=base/'inbox'/pair
    if not path.is_dir() or path.is_symlink() or any(p.is_symlink() for p in path.iterdir()):raise ValueError('Expected a local inbox folder')
    parent=base/'reports';parent.mkdir(exist_ok=True)
    dest=Path(tempfile.mkdtemp(dir=parent,prefix=pair+'-'))/'result'
    return {'local_report':str(dest),'result':analyze(path,dest)}
@app.tool()
def list_pairs()->list[str]:
    """List local image-pair folders available for inspection."""
    return sorted(p.name for p in (base/'inbox').iterdir() if p.is_dir() and not p.is_symlink())
if __name__=='__main__':app.run(transport='stdio')

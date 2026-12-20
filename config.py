import sys,os,json,shutil
from pathlib import Path
cmd=os.getenv('BLENDER_BIN') or shutil.which('blender') or '/Applications/Blender.app/Contents/MacOS/Blender'
print(json.dumps({"mcpServers":{"tern":{"command":sys.executable,"args":[str(Path(__file__).resolve().with_name("server.py"))],"env":{"BLENDER_BIN":cmd}},"p2s_observer":{"command":sys.executable,"args":[str(Path(__file__).resolve().with_name("inspection_mcp.py"))]}}},indent=2))

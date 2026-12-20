import asyncio,tempfile,json,sys,shutil
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
import monitor
base=Path(__file__).resolve().parent
async def test():
    params=StdioServerParameters(command=sys.executable,args=[str(base/'inspection_mcp.py')])
    async with stdio_client(params) as (r,w):
        async with ClientSession(r,w) as client:
            await client.initialize()
            assert {t.name for t in (await client.list_tools()).tools}=={'list_pairs','inspect_pair'}
            result=await client.call_tool('inspect_pair',{'pair':'demo'})
            assert not result.isError and json.loads(result.content[0].text)['result']['state']=='REVIEW'
            print('MCP read-only inspection passed')
    with tempfile.TemporaryDirectory() as tmp:
        pair=base/'inbox/demo'
        monitor.snap=lambda rect,dst:shutil.copyfile(pair/dst.name,dst)
        monitor.capture(pair,Path(tmp)/'out',[0,0,800,540],2,1.3,.2)
        rows=(Path(tmp)/'out/events.jsonl').read_text().splitlines()
        assert len(rows)==2 and all(json.loads(row)['state']=='REVIEW' for row in rows)
        print('Two simulated cycles passed')
asyncio.run(test())

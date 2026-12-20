import asyncio,sys,json
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
async def test():
    server=StdioServerParameters(command=sys.executable,args=[str(Path(__file__).with_name('server.py').resolve())])
    async with stdio_client(server) as (r,w):
        async with ClientSession(r,w) as c:
            await c.initialize()
            tools=[t.name for t in (await c.list_tools()).tools]
            print(tools,flush=True)
            for name in tools:
                args={'part':'tern_chest'} if name=='export_shell' else {'left_elbow':70} if name=='pose_tern' else {}
                msg=await c.call_tool(name,args)
                if msg.isError:raise RuntimeError(msg.content[0].text)
                data=json.loads(msg.content[0].text)
                print(name,'ok',data['folder'],flush=True)
                if name=='fit_mechanical_skeleton':assert data['results']['rigid_fit']['rms_mm']<.001
                if name=='build_aurora':
                    x=data['results'];assert x['stls']==40 and x['sweep']['poses']==28 and x['sculpt_guides']==11
if __name__=='__main__':asyncio.run(test())

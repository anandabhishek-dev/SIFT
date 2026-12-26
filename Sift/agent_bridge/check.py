import asyncio, json, sys
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

async def main():
    path = str(Path(__file__).resolve().with_name("bridge.py"))
    params = StdioServerParameters(command=sys.executable, args=[path])
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        assert {t.name for t in (await client.list_tools()).tools} == {"find","inspect","open"}
        async def ask(name, **args):
            reply = await client.call_tool(name, args)
            if reply.isError:
                raise RuntimeError(reply.content[0].text)
            data = json.loads(reply.content[0].text)
            print(name, data["trace"]["tier"], data["trace"]["elapsed_ms"], "ms")
            return data
        r = await ask("find", query="Northwind Cloud",mode="sample")
        url = r["results"][0]["url"]
        outline = await ask("inspect",url=url,query="How many uploads per minute?")
        assert "text" not in outline and outline["recommended_slice_id"]
        args = dict(url=url,slice_id=outline["recommended_slice_id"])
        result = await ask("open",**args)
        assert "up to 100 file uploads per minute" in result["text"]
        print(result["text"])
        bad = await ask("open",**args,claim="Each workspace can make 200 file uploads per minute.")
        assert bad["claim_supported"] is False
        print("PASS - Sift MCP sample and unsupported claim check")
        print("Codex CLI registration command (optional):")
        import shlex
        print(shlex.join(["codex","mcp","add","sift","--",sys.executable,path]))
        Path(path).with_name("mcp-config.json").write_text(json.dumps(
            {"mcpServers":{"sift":{"command":sys.executable,"args":[path]}}},indent=2))
asyncio.run(main())

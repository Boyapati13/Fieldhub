import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    server = StdioServerParameters(command=sys.executable, args=[os.path.join(os.path.dirname(__file__) or '.', 'server.py')],
                                   env=dict(os.environ))
    async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = [t.name for t in (await session.list_tools()).tools]
        print('tools:', ', '.join(tools))
        failed = 0
        for name in tools:
            result = await session.call_tool(name, {'project_id': int(os.environ.get('CHECK_PROJECT', '0'))}
                                             if name == 'boq_progress' else {})
            error = getattr(result, 'is_error', getattr(result, 'isError', False))
            failed += bool(error)
            print(name, 'ERROR' if error else 'ok', ' '.join(c.text for c in result.content)[:200].replace('\n', ' '))
    sys.exit(1 if failed else 0)


asyncio.run(main())

"""Expose the tool registry as a real MCP server (stdio): `python -m agents.mcp_server`.
The caller identity is passed through the SH_MCP_TOKEN environment variable (a JWT issued by the identity service)."""
import inspect, os
from mcp.server.fastmcp import FastMCP
from agents.tools import AGENT_TOOLS, TOOLS, run_tool

mcp = FastMCP("smarthospital-tools")


def _wrap(name):
    fn = TOOLS[name]; agent = next(a for a, t in AGENT_TOOLS.items() if name in t)
    params = list(inspect.signature(fn).parameters.values())[1:]

    def tool_fn(**kw):
        return run_tool(agent, name, {"token": os.environ.get("SH_MCP_TOKEN")}, **kw)
    tool_fn.__name__, tool_fn.__doc__ = name, (fn.__doc__ or name)
    tool_fn.__signature__ = inspect.Signature(params)
    tool_fn.__annotations__ = {p.name: p.annotation for p in params}
    return tool_fn


for _n in TOOLS:
    mcp.tool()(_wrap(_n))

if __name__ == "__main__":
    mcp.run()

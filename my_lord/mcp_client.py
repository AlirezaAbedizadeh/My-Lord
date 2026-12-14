"""Connect the shared My Lord controller to its optional workspace MCP server."""

import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from threading import Lock


@dataclass(frozen=True)
class MCPImage:
    path: str
    mime_type: str
    data: str

    def model_input(self) -> dict:
        return {"type": "image_url", "image_url": {"url": f"data:{self.mime_type};base64,{self.data}"}}


class WorkspaceMCP:
    def __init__(self, workspace: Path, chrome_port: int | None, ask):
        self.workspace = workspace
        self.chrome_port = chrome_port
        self.ask = ask
        self.enabled: dict = {}
        self._tab_prompt = Lock()

    async def _request(self, name=None, arguments=None):
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
            from mcp.types import ElicitResult
        except ImportError as error:
            raise RuntimeError("Install requirements-mcp.txt in the Python environment running My Lord.") from error

        async def choose_tab(_context, params):
            if name != "read_chrome_tab":
                return ElicitResult(action="decline")
            answer = self.ask(params.message + "\n\nTab number (0 to cancel): ").strip()
            if answer.isdecimal() and 0 < int(answer) <= 100_000:
                return ElicitResult(action="accept", content={"tab_number": int(answer)})
            return ElicitResult(action="cancel")

        args = ["-B", str(Path(__file__).with_name("mcp_server.py")), "--workspace", str(self.workspace)]
        if self.chrome_port is not None:
            args += ["--chrome-debug-port", str(self.chrome_port)]
        config = StdioServerParameters(command=sys.executable, args=args, cwd=str(self.workspace))
        async with asyncio.timeout(15 if name is None else None):
            async with stdio_client(config) as streams:
                async with ClientSession(*streams, elicitation_callback=choose_tab) as session:
                    await session.initialize()
                    if name is None:
                        return (await session.list_tools()).tools
                    return await session.call_tool(name, arguments)

    def discover(self):
        return asyncio.run(self._request())

    def call(self, name: str, arguments: dict):
        if name not in self.enabled:
            return f"MCP tool {name!r} is disabled. Enable it with /mcp.", []
        if name == "read_chrome_tab":
            with self._tab_prompt:
                result = asyncio.run(self._request(name, arguments))
        else:
            result = asyncio.run(self._request(name, arguments))
        images = []
        if result.structuredContent is not None:
            return json.dumps(result.structuredContent, ensure_ascii=False)[:16_000], images
        texts = []
        skip_blocks = set()
        image_paths = {}
        if name == "read_file" and not result.isError and result.content:
            metadata = json.loads(result.content[0].text)
            if metadata.get("encoding") == "base64":
                skip_blocks.add(1)
            skip_blocks.update(
                entry["content_index"] for entry in metadata.get("entries", [])
                if entry.get("encoding") == "base64"
            )
            if metadata.get("encoding") == "image":
                image_paths[1] = metadata["path"]
            for entry in metadata.get("entries", []):
                if entry.get("encoding") == "image":
                    image_paths[entry["content_index"]] = f"{metadata['path']}!{entry['path']}"
        for index, block in enumerate(result.content):
            if block.type == "text" and index not in skip_blocks:
                texts.append(block.text)
            elif block.type == "image":
                images.append(MCPImage(image_paths.get(index, f"MCP image {index}"), block.mimeType, block.data))
        if skip_blocks:
            texts.append("Binary payload omitted from the model context. File metadata is above.")
        return "\n".join(texts)[:16_000], images

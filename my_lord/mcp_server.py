"""Read-only workspace tools for local MCP clients."""

import argparse
import asyncio
import base64
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import file_digest
from itertools import islice
import json
import mimetypes
import os
from pathlib import Path, PureWindowsPath
import re
import stat
from unicodedata import category
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile
from zlib import error as DecompressionError

from docx import Document
from docx.text.paragraph import Paragraph
from httpx import AsyncClient, HTTPError
from mcp.server.fastmcp import Context, FastMCP
from mcp.types import ClientCapabilities, ElicitationCapability, FormElicitationCapability
from mcp.types import ImageContent, TextContent, ToolAnnotations
from pydantic import BaseModel, Field
from pypdf import PdfReader
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException


MAX_READ_BYTES = 1024 * 1024
MAX_ZIP_ENTRIES = 32
MAX_SEARCH_FILE_BYTES = 1024 * 1024
MAX_EXTRACT_CHARS = 100_000
READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
CHROME_READ_ONLY = ToolAnnotations(readOnlyHint=True, openWorldHint=True)
TAB_SELECTION = ClientCapabilities(elicitation=ElicitationCapability(form=FormElicitationCapability()))
Content = TextContent | ImageContent


@dataclass(frozen=True)
class ChromeTab:
    target_id: str
    title: str
    url: str


class ChromeTabChoice(BaseModel):
    tab_number: int = Field(ge=1, description="Number of the Chrome tab you want to share")


async def chrome_tabs(port: int) -> list[ChromeTab]:
    try:
        async with AsyncClient(trust_env=False, timeout=5) as client:
            response = await client.get(f"http://127.0.0.1:{port}/json/list")
            response.raise_for_status()
            targets = response.json()
    except (HTTPError, ValueError) as error:
        raise ValueError(
            f"Could not list Chrome tabs on 127.0.0.1:{port}. "
            "Start Chrome with the debugging port and separate profile from the MCP setup guide."
        ) from error
    if not isinstance(targets, list):
        raise ValueError("The Chrome debugging endpoint did not return a tab list.")
    tabs = []
    for target in targets:
        if not isinstance(target, dict) or target.get("type") != "page":
            continue
        target_id, title, url = (target.get(key) for key in ("id", "title", "url"))
        if not all(isinstance(value, str) for value in (target_id, title, url)):
            continue
        if re.fullmatch(r"[a-zA-Z0-9_-]+", target_id) and urlsplit(url).scheme in {"http", "https"}:
            tabs.append(ChromeTab(target_id, title, url))
    return tabs


def choice_label(value: str) -> str:
    return "".join(" " if category(char) in {"Cc", "Cf", "Zl", "Zp"} else char for char in value)


async def cdp_request(socket: ClientConnection, sequence: int, method: str, **params) -> dict:
    await socket.send(json.dumps({"id": sequence, "method": method, "params": params}))
    while True:
        message = json.loads(await socket.recv())
        if message.get("id") == sequence:
            if "error" in message:
                raise ValueError("Chrome could not read this page. Select the tab again after it loads.")
            return message["result"]


async def chrome_tab_text(port: int, tab: ChromeTab, max_chars: int) -> dict:
    # Run a fixed read in an isolated frame so page scripts cannot replace its built-ins.
    expression = f"""(() => {{
        const url = location.href;
        if (url !== {json.dumps(tab.url)}) return null;
        const limit = {max_chars};
        const text = document.body?.innerText ?? "";
        const chars = Array.from(text.slice(0, 2 * (limit + 1)));
        return {{title: document.title, url,
                 text: chars.slice(0, limit).join(""), truncated: chars.length > limit}};
    }})()"""
    try:
        async with asyncio.timeout(10):
            async with connect(
                f"ws://127.0.0.1:{port}/devtools/page/{tab.target_id}",
                proxy=None, open_timeout=5, close_timeout=1, max_size=2 * 1024 * 1024,
            ) as socket:
                tree = await cdp_request(socket, 1, "Page.getFrameTree")
                frame_id = tree["frameTree"]["frame"]["id"]
                context = await cdp_request(socket, 2, "Page.createIsolatedWorld", frameId=frame_id)
                result = await cdp_request(
                    socket, 3, "Runtime.evaluate", expression=expression,
                    contextId=context["executionContextId"], returnByValue=True, timeout=5000,
                )
    except (OSError, TimeoutError, WebSocketException) as error:
        raise ValueError("Could not read the selected Chrome tab. Check that it is still open.") from error
    if "exceptionDetails" in result:
        raise ValueError("Chrome could not read the selected page.")
    value = result["result"].get("value")
    if value is None:
        raise ValueError("The tab navigated after selection. Choose the tab again.")
    return value


def workspace_path(workspace: Path, value: str) -> Path:
    relative = Path(value)
    if relative.anchor or ".." in relative.parts:
        raise ValueError("Use a relative path inside the workspace.")
    if os.name == "nt" and any(
        ":" in part or PureWindowsPath(part).is_reserved() for part in relative.parts
    ):
        raise ValueError("Use a relative path inside the workspace.")
    target = (workspace / relative).resolve(strict=True)
    if not target.is_relative_to(workspace):
        raise ValueError("Path is outside the workspace.")
    return target


def file_paths(directory: Path, workspace: Path) -> Iterator[str]:
    for folder, dirs, names in os.walk(directory):
        parent = Path(folder)
        dirs[:] = sorted(name for name in dirs if not (
            (parent / name).is_symlink() or (parent / name).is_junction()
        ))
        for name in sorted(names):
            path = parent / name
            if not path.is_symlink() and path.is_file():
                yield path.relative_to(workspace).as_posix()


def regular_file(workspace: Path, value: str) -> Path:
    target = workspace_path(workspace, value)
    if not target.is_file():
        raise ValueError("The requested path is not a regular file.")
    return target


def decode_text(data: bytes) -> str | None:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    else:
        if any(byte < 32 and byte not in b"\t\n\r" for byte in data):
            return None
        encoding = "utf-8-sig"
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        return None


def document_parts(path: Path) -> Iterator[str]:
    with path.open("rb") as stream:
        if path.suffix.lower() == ".pdf":
            reader = PdfReader(stream)
            if reader.is_encrypted:
                raise ValueError("Password protected PDF extraction is unavailable.")
            for index, page in enumerate(reader.pages):
                if index:
                    yield "\n\f\n"
                yield page.extract_text() or ""
        elif path.suffix.lower() == ".docx":
            document = Document(stream)
            for index, element in enumerate(document.element.body.xpath(".//w:p")):
                if index:
                    yield "\n"
                yield Paragraph(element, document).text
        else:
            raise ValueError("Text extraction supports PDF and DOCX files.")


def text_window(parts: Iterator[str], offset: int, length: int) -> str:
    pieces = []
    remaining = length
    for part in parts:
        if offset >= len(part):
            offset -= len(part)
            continue
        piece = part[offset:offset + remaining]
        pieces.append(piece)
        remaining -= len(piece)
        offset = 0
        if remaining == 0:
            break
    if offset:
        raise ValueError("Offset is past the end of the extracted text.")
    return "".join(pieces)


def search_sources(candidate: Path, name: str, expand: bool) -> Iterator[tuple[str, str | None]]:
    suffix = candidate.suffix.lower()
    if expand and suffix == ".zip":
        with ZipFile(candidate) as archive:
            for entry in archive.infolist():
                if entry.is_dir():
                    continue
                label = f"{name}!{entry.filename}"
                if entry.file_size > MAX_SEARCH_FILE_BYTES:
                    yield label, None
                    continue
                try:
                    with archive.open(entry) as stream:
                        yield label, decode_text(stream.read(MAX_SEARCH_FILE_BYTES + 1))
                except (BadZipFile, RuntimeError, NotImplementedError, EOFError, DecompressionError):
                    yield label, None
        return
    if expand and suffix in {".pdf", ".docx"}:
        with closing(document_parts(candidate)) as parts:
            text = text_window(parts, 0, MAX_SEARCH_FILE_BYTES + 1)
        yield name, text if len(text) <= MAX_SEARCH_FILE_BYTES else None
        return
    if candidate.stat().st_size > MAX_SEARCH_FILE_BYTES:
        yield name, None
        return
    with candidate.open("rb") as stream:
        data = stream.read(MAX_SEARCH_FILE_BYTES + 1)
    yield name, decode_text(data) if len(data) <= MAX_SEARCH_FILE_BYTES else None


def image_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def json_content(metadata: dict) -> TextContent:
    return TextContent(type="text", text=json.dumps(metadata))


def file_content(
    name: str, data: bytes, size: int, offset: int, next_offset: int | None, raw: bool,
) -> tuple[dict, Content]:
    mime = image_mime(data) if offset == 0 else None
    metadata = {
        "path": name,
        "mime_type": mime or mimetypes.guess_type(name)[0] or "application/octet-stream",
        "size": size,
        "offset": offset,
        "bytes_read": len(data),
        "next_offset": next_offset,
        "encoding": "base64",
    }
    if not raw and offset == 0 and next_offset is None:
        if mime:
            metadata["encoding"] = "image"
            return metadata, ImageContent(
                type="image", mimeType=mime, data=base64.b64encode(data).decode("ascii"),
            )
        if all(byte >= 32 or byte in b"\t\n\r" for byte in data):
            try:
                decoded = data.decode("utf-8")
            except UnicodeDecodeError:
                pass
            else:
                metadata["encoding"] = "utf-8"
                return metadata, TextContent(type="text", text=decoded)
    return metadata, TextContent(type="text", text=base64.b64encode(data).decode("ascii"))


def read_zip_page(
    archive: ZipFile, path: str, zip_index: int, offset: int, length: int,
) -> list[Content]:
    entries = archive.infolist()
    if zip_index > len(entries) or (zip_index == len(entries) and offset):
        raise ValueError("ZIP cursor is past the end of the archive.")

    metadata = []
    payloads: list[Content] = []
    index = zip_index
    remaining = length
    while index < len(entries) and len(metadata) < MAX_ZIP_ENTRIES and remaining:
        entry = entries[index]
        if offset > entry.file_size:
            raise ValueError("Offset is past the end of the ZIP entry.")
        item = {"path": entry.filename, "zip_index": index}
        metadata.append(item)
        if entry.is_dir():
            item["kind"] = "directory"
        else:
            item["kind"] = "file"
            try:
                # Decompress entry bytes directly. Archive names are never filesystem paths.
                with archive.open(entry) as member:
                    member.seek(offset)
                    size = min(remaining, entry.file_size - offset)
                    data = member.read(size)
                    if len(data) != size:
                        raise BadZipFile("ZIP entry ended before its declared size.")
            except (BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, DecompressionError) as error:
                item["error"] = str(error)
            else:
                end = offset + len(data)
                next_offset = end if end < entry.file_size else None
                info, content = file_content(entry.filename, data, entry.file_size, offset, next_offset, False)
                item.update(info, content_index=len(payloads) + 1)
                payloads.append(content)
                remaining -= len(data)
                if next_offset is not None:
                    offset = next_offset
                    break
        index += 1
        offset = 0

    cursor = {"zip_index": index, "offset": offset} if index < len(entries) else None
    return [json_content({"path": path, "entries": metadata, "next_cursor": cursor}), *payloads]


def create_server(workspace: Path, chrome_debug_port: int | None = None) -> FastMCP:
    workspace = workspace.resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("Workspace must be a directory.")
    server = FastMCP("My Lord Workspace")

    if chrome_debug_port is not None:
        port = chrome_debug_port
        if not 1 <= port <= 65535:
            raise ValueError("Chrome debugging port must be between 1 and 65535.")

        @server.tool(annotations=CHROME_READ_ONLY)
        async def read_chrome_tab(ctx: Context, max_chars: int = 20_000) -> dict:
            """Ask the user to select a Chrome tab, then read its title, URL and visible main-page text."""
            if not 1 <= max_chars <= 100_000:
                raise ValueError("max_chars must be between 1 and 100000.")
            if not ctx.session.check_client_capability(TAB_SELECTION):
                raise ValueError("Use an MCP client that supports an interactive tab selection form.")
            tabs = await chrome_tabs(port)
            if not tabs:
                raise ValueError("Open an HTTP or HTTPS page in the Chrome debugging window.")
            choices = "\n".join(
                f"{index}. {choice_label(tab.title)[:120] or '(untitled)'} — {choice_label(tab.url)}"
                for index, tab in enumerate(tabs, 1)
            )
            selection = await ctx.elicit(
                message=f"Choose the number of the Chrome tab to share with this MCP client.\n\n{choices}",
                schema=ChromeTabChoice,
            )
            if selection.action != "accept":
                return {"status": "cancelled"}
            index = selection.data.tab_number - 1
            if not 0 <= index < len(tabs):
                raise ValueError("Choose one of the listed tab numbers.")
            return await chrome_tab_text(port, tabs[index], max_chars)

    @server.tool(annotations=READ_ONLY)
    def list_files(subpath: str = ".", offset: int = 0, limit: int = 200) -> dict:
        """List workspace-relative file paths recursively. Follow next_offset for more."""
        if offset < 0 or not 1 <= limit <= 1000:
            raise ValueError("Use offset >= 0 and a limit between 1 and 1000.")
        directory = workspace_path(workspace, subpath)
        if not directory.is_dir():
            raise ValueError("The requested path is not a directory.")
        page = list(islice(file_paths(directory, workspace), offset, offset + limit + 1))
        return {"files": page[:limit], "next_offset": offset + limit if len(page) > limit else None}

    @server.tool(annotations=READ_ONLY)
    def search_text(
        query: str, subpath: str = ".", case_sensitive: bool = False, offset: int = 0, limit: int = 50,
    ) -> dict:
        """Search for a literal string. Set subpath to a ZIP, DOCX or PDF file to search its extracted text."""
        if not query or len(query) > 1000 or "\n" in query or "\r" in query:
            raise ValueError("Query must be one line between 1 and 1000 characters.")
        if offset < 0 or not 1 <= limit <= 200:
            raise ValueError("Use offset >= 0 and a limit between 1 and 200.")
        target = workspace_path(workspace, subpath)
        expand = not target.is_dir()
        if not expand:
            names = file_paths(target, workspace)
        else:
            names = iter((target.relative_to(workspace).as_posix(),))

        pattern = re.compile(re.escape(query), 0 if case_sensitive else re.IGNORECASE)
        matches = []
        seen = 0
        skipped = 0
        for name in names:
            try:
                candidate = regular_file(workspace, name)
                with closing(search_sources(candidate, name, expand)) as sources:
                    for label, decoded in sources:
                        if decoded is None:
                            skipped += 1
                            continue
                        for number, line in enumerate(decoded.splitlines(), 1):
                            match = pattern.search(line)
                            if match is None:
                                continue
                            seen += 1
                            if seen <= offset:
                                continue
                            if len(matches) == limit:
                                return {"matches": matches, "next_offset": offset + limit, "files_skipped": skipped}
                            start = max(0, match.start() - 120)
                            end = min(len(line), match.end() + 120)
                            matches.append({
                                "path": label, "line": number, "column": match.start() + 1,
                                "text": line[start:end], "truncated": start > 0 or end < len(line),
                            })
            except (OSError, ValueError):
                if expand:
                    raise
                skipped += 1
        return {"matches": matches, "next_offset": None, "files_skipped": skipped}

    @server.tool(annotations=READ_ONLY)
    def file_info(path: str, include_hash: bool = True) -> dict:
        """Return a file's size, MIME type, modification time, and optional SHA-256 digest."""
        target = regular_file(workspace, path)
        with target.open("rb") as stream:
            info = os.fstat(stream.fileno())
            header = stream.read(16)
            mime = image_mime(header)
            if header.startswith(b"%PDF-"):
                mime = "application/pdf"
            digest = None
            if include_hash:
                stream.seek(0)
                digest = file_digest(stream, "sha256").hexdigest()
        return {
            "path": target.relative_to(workspace).as_posix(),
            "size": info.st_size,
            "mime_type": mime or mimetypes.guess_type(target.name)[0] or "application/octet-stream",
            "modified_at_unix_seconds": info.st_mtime,
            "modified_at_utc": datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(),
            "sha256": digest,
        }

    @server.tool(annotations=READ_ONLY)
    def extract_text(path: str, offset: int = 0, length: int = 20_000) -> dict:
        """Extract embedded text from PDF pages or DOCX body content. Offsets count characters."""
        if offset < 0 or not 1 <= length <= MAX_EXTRACT_CHARS:
            raise ValueError(f"Use offset >= 0 and a length between 1 and {MAX_EXTRACT_CHARS}.")
        target = regular_file(workspace, path)
        parts = document_parts(target)
        try:
            text = text_window(parts, offset, length + 1)
        finally:
            parts.close()
        return {
            "path": target.relative_to(workspace).as_posix(),
            "offset": offset,
            "text": text[:length],
            "next_offset": offset + length if len(text) > length else None,
        }

    @server.tool(annotations=READ_ONLY, structured_output=False)
    def read_file(
        path: str, offset: int = 0, length: int = MAX_READ_BYTES, raw: bool = False, zip_index: int = 0,
    ) -> list[Content]:
        """Read a file or decompress ZIP entries. Follow next_cursor for ZIPs or next_offset for other files. Use raw for original bytes."""
        if min(offset, zip_index) < 0 or not 1 <= length <= MAX_READ_BYTES:
            raise ValueError(f"Use nonnegative offsets and a length between 1 and {MAX_READ_BYTES} bytes.")
        target = regular_file(workspace, path)
        with target.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("The requested path is not a regular file.")
            name = target.relative_to(workspace).as_posix()
            if not raw and target.suffix.lower() == ".zip":
                with ZipFile(stream) as archive:
                    return read_zip_page(archive, name, zip_index, offset, length)
            if zip_index:
                raise ValueError("zip_index is only available when reading ZIP contents.")
            if offset > info.st_size:
                raise ValueError("Offset is past the end of the file.")
            stream.seek(offset)
            chunk = stream.read(length + 1)

        data = chunk[:length]
        next_offset = offset + len(data) if len(chunk) > length else None
        metadata, content = file_content(name, data, info.st_size, offset, next_offset, raw)
        return [json_content(metadata), content]

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True, help="Directory to share with the MCP client")
    parser.add_argument("--chrome-debug-port", type=int, help="Opt in to reading user-selected Chrome tabs on this localhost port")
    args = parser.parse_args()
    try:
        server = create_server(args.workspace, args.chrome_debug_port)
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    server.run(transport="stdio")


if __name__ == "__main__":
    main()

# My Lord Workspace MCP server

The standalone server gives local MCP clients read-only workspace tools over stdio. It runs as a separate process and needs neither My Lord's CLI or GUI nor LM Studio. It requires Python 3.12 or later and the dependencies in `requirements-mcp.txt`.

From the repository root, create a separate environment on Windows:

```powershell
python -m venv .venv/mcp
.\.venv\mcp\Scripts\python.exe -m pip install -r requirements-mcp.txt
```

## Use MCP in My Lord CLI or GUI

Install `requirements-mcp.txt` in the same Python environment that runs My Lord. In either interface enter `/mcp` and choose tool numbers or names from the list. Use `/mcp all` to enable all available tools or `/mcp off` to disable them. The Planner can call the selected tools in later requests.

When MCP returns an image, My Lord loads a separate local Vision model to describe it. The default, `--vision-model auto`, prefers `qwen3.5-4b` if LM Studio reports Vision support for it, then uses another installed Vision model if available. Select a specific local model with `--vision-model MODEL_KEY` or disable descriptions with `--vision-model off`. Vision needs to be enabled in the local model installation. The worker runs on CPU and unloads when it finishes.

The Planner receives the description as text. When a coding step lists an image in `context_files`, the Coder receives its description as read-only context. Repeated reads of the same image within a request reuse its description. MCP returns complete PNG, JPEG, GIF, and WebP files as image data when they fit in a single response. Raw byte ranges and Base64 downloads remain available through the standalone server.

If you start Chrome as described below, add `--chrome-debug-port 9222` to your My Lord launch command to include the tab reader in `/mcp`. When the Planner requests a tab, enter its number in the same interface.

## Use MCP from another application

For clients that use an `mcpServers` JSON configuration, add this entry. Set the three absolute paths to your Python executable, the server script, and the directory you want to share. The absolute script path lets the client launch the server from any working directory.

```json
{
  "mcpServers": {
    "my-lord-workspace": {
      "command": "D:/My-Lord/My-Lord/.venv/mcp/Scripts/python.exe",
      "args": [
        "D:/My-Lord/My-Lord/my_lord/mcp_server.py",
        "--workspace",
        "D:/My-Lord/My-Lord/examples/invoice"
      ]
    }
  }
}
```

The client launches the process. It can read files the process has permission to open within the chosen workspace, including hidden files. Choose the directory accordingly. Paths outside it are rejected.

## Tools

- `list_files(subpath=".", offset=0, limit=200)` returns workspace-relative paths recursively. Pass `next_offset` back as `offset` with the same `subpath` to fetch another page. Directory listings skip symbolic links and junctions.
- `read_file(path, offset=0, length=1048576, raw=false, zip_index=0)` returns complete UTF-8 text as text and complete PNG, JPEG, GIF, and WebP images as native MCP images. Other formats and partial reads return base64. For a regular file the first block contains metadata and the second contains the data. Offsets and lengths are in bytes. For large files, pass `next_offset` back as `offset` until it is `null`, then decode and join the chunks in order.
- `search_text(query, subpath=".", case_sensitive=false, offset=0, limit=50)` searches for a literal string and returns matching snippets with one-based line and column numbers. Pass a ZIP, DOCX or PDF as `subpath` to search extracted text, including the paths of matching ZIP entries. Directory searches scan UTF-8 and BOM-marked UTF-16 files up to 1 MiB. Follow `next_offset` for more matches.
- `file_info(path, include_hash=true)` returns the file size, MIME type, modification time in Unix seconds, and SHA-256. Set `include_hash` to `false` to inspect metadata without reading the entire file.
- `extract_text(path, offset=0, length=20000)` returns embedded text from PDF pages or Word `.docx` body paragraphs and tables. Follow `next_offset` in characters to retrieve more text. Image-only PDFs require OCR, and older `.doc` files require conversion to `.docx`.

### ZIP archives

Calling `read_file` on a `.zip` decompresses its entries in memory. The first content block lists the entries on that page, including their paths and directories. Each readable file entry has a `content_index` pointing to its data block in the response's zero-based `content` array. The same encoding rules apply to entry data. Entries that cannot be read, such as encrypted files, include an error.

Each call returns up to 32 entries and 1 MiB of decompressed data. To fetch the entire archive, pass both fields of `next_cursor` back with the same `path` until the cursor is `null`. A large entry can span multiple calls. Use `raw: true` to receive the original ZIP bytes. ZIPs nested inside another ZIP are returned as entry data.

## Read a Chrome tab

`read_chrome_tab(max_chars=20000)` is optional. It asks the user to select a tab in the MCP client, then returns the title, URL, and visible text from the main page. It supports HTTP and HTTPS tabs and reports whether text was truncated. The MCP client must support form elicitation and present the selection to the user.

On Windows, start a separate Chrome profile with a local debugging port:

```powershell
$chrome = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
& $chrome --remote-debugging-port=9222 "--user-data-dir=$env:LOCALAPPDATA\MyLord\ChromeDebug"
```

Open the page you want to share in that Chrome window. Install or update `requirements-mcp.txt` in the MCP environment, then append `"--chrome-debug-port", "9222"` to the My Lord MCP server's `args` and reload it in the client. When the tool asks, enter the number of the tab you want to share. Declining or cancelling ends the request.

The server connects only to `127.0.0.1` on the configured port. To disable the tool, remove the flag and reload the server. Close the debugging Chrome window when finished.

For connecting to an existing Chrome profile, Chrome 144 and later also offer Remote Debugging under `chrome://inspect/#remote-debugging`. Enable it there and approve Chrome's connection dialog when using Google's [Chrome DevTools MCP auto-connect](https://developer.chrome.com/docs/devtools/agents/use-cases/auto-connect). My Lord's tab reader uses the manual local-port setup above.

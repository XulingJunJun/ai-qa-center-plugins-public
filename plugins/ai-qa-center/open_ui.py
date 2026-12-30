"""Open the workbench without printing its private pairing link."""

import ipaddress
import json
import os
import time
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

host = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser().resolve()
base = (
    (host.parent / ".ai-qa-center-plugin")
    if host.name == ".codex"
    else (host / "ai-qa-center-data")
)
link = base / "open.url"
if not link.is_file() or not (base / "running.json").is_file():
    raise SystemExit("工作台未启动，请先在启用插件的 Codex 会话中调用 list_projects。")
state = json.loads((base / "running.json").read_text())
if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
    # A separately managed, short-lived gateway may already have paired the browser.
    # Never open a listener, forward credentials, or append the local pairing code.
    preview = base / "preview.json"
    if preview.is_file():
        record = json.loads(preview.read_text())
        url = urlsplit(record["origin"])
        if (
            record["expires"] > time.time()
            and url.scheme == "http"
            and url.port == state["port"]
            and ipaddress.IPv4Address(url.hostname).is_private
            and record["origin"] == f"http://{url.hostname}:{url.port}"
        ):
            print(record["origin"] + "/#studio")
            raise SystemExit(0)
    # The Codex browser can open this host's loopback service over its own
    # port mapping. The MCP server will issue a single-use browser link.
    raise SystemExit(3)
origin = f"http://127.0.0.1:{state['port']}"
address, sep, secret = link.read_text().strip().partition("/#connect/")
if not sep or address != origin:
    raise SystemExit("Invalid local pairing link")
request = urllib.request.Request(
    origin + "/api/connect",
    data=json.dumps(
        {"code": secret, "issue_ticket": True, "browser_origin": origin}
    ).encode(),
    headers={"Content-Type": "application/json", "X-TraceQA": "1"},
)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
with opener.open(request, timeout=5) as response:
    ticket = json.load(response)["ticket"]
if not webbrowser.open_new_tab(origin + "/#connect/" + ticket):
    raise SystemExit(3)

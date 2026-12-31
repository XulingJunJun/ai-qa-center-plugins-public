"""AI QA Center local plugin launcher for Linux x86_64."""

import fcntl
import hashlib
import hmac
import json
import os
import platform
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from zipfile import ZipFile

import tomllib

os.umask(0o077)
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from provision import Components

VERSION = json.loads((ROOT / ".codex-plugin/plugin.json").read_text())["version"]
DIGEST = (ROOT / "runtime.sha256").read_text().strip()
BUILD = hashlib.sha256(
    Path(__file__).read_bytes()
    + (ROOT / "provision.py").read_bytes()
    + (ROOT / "packages/linux/bundle.json").read_bytes()
    + DIGEST.encode()
    + VERSION.encode()
).hexdigest()
HOST = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser().resolve()
HOME = HOST.parent if HOST.name == ".codex" else Path.home()
MARKET = "ai-qa-plugins"
PLUGIN = "ai-qa-center@" + MARKET
BASE = (
    (HOME / ".ai-qa-center-plugin")
    if HOST.name == ".codex"
    else (HOST / "ai-qa-center-data")
)
PROFILE = BASE / "profile"
DB_HOME = PROFILE / ".ai-qa-center/studio"
STATE = BASE / "running.json"
LINK = BASE / "open.url"
EVENTS = BASE / "events.jsonl"
CWD = ROOT.relative_to(HOST).parts if ROOT.is_relative_to(HOST) else ()
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def event(kind, **fields):
    with EVENTS.open("a") as f:
        f.write(
            json.dumps({"at": time.time(), "event": kind, "pid": os.getpid(), **fields})
            + "\n"
        )


def registered():
    """During an upgrade Codex can remove the old cache before the new worker starts."""
    try:
        cfg = tomllib.loads((HOST / "config.toml").read_text())
        legacy = cfg.get("mcp_servers", {}).get("ai_qa_center")
        return (
            CWD[:4] == ("plugins", "cache", "ai-qa-plugins", "ai-qa-center")
            and (legacy is None or legacy.get("enabled", True) is False)
            and cfg["plugins"][PLUGIN]["enabled"] is True
        )
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        return False


def enabled():
    return registered() and all(
        (ROOT / name).is_file()
        for name in (".codex-plugin/plugin.json", ".mcp.json", "launcher.py")
    )


def prepare_profile():
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (
        BASE.is_symlink()
        or BASE.stat().st_uid != os.getuid()
        or BASE.stat().st_mode & 0o077
    ):
        raise RuntimeError("Insecure data directory for AI QA Center")
    return BASE


def lock():
    f = (BASE / "launcher.lock").open("a")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def write_atomic(path, text):
    tmp = path.with_suffix(".new")
    tmp.write_text(text)
    tmp.replace(path)


def worker():
    """Identify only a worker launched for this profile, including a previous version."""
    try:
        state = json.loads(STATE.read_text())
        root = Path(state["root"])
        if root.parent != ROOT.parent or root.name in {"", ".", ".."}:
            return None
        pid, port = state["pid"], state["port"]
        if not isinstance(port, int) or not 1024 <= port <= 65535:
            return None
        if (
            not isinstance(pid, int)
            or pid <= 1
            or not re.fullmatch(r"runtime-[0-9a-f]{16}", state["runtime"])
        ):
            return None
        cmd = (Path("/proc") / str(pid) / "cmdline").read_bytes().split(bytes([0]))
        if cmd[1:] != [
            b"-IBS",
            os.fsencode(root / "launcher.py"),
            b"--web",
            os.fsencode(BASE / state["runtime"]),
            b"",
        ]:
            return None
        return state
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def service():
    state = worker()
    if not state or state.get("build") != BUILD or state["root"] != str(ROOT):
        return None
    try:
        port = state["port"]
        with OPENER.open(f"http://127.0.0.1:{port}/healthz", timeout=0.6) as r:
            if json.load(r) != {"ok": True, "edition": "studio"}:
                return None
        # The worker publishes its state only after taking its own listening socket.
        if not LINK.is_file() or not (DB_HOME / "workbench.db").is_file():
            return None
        return state
    except (OSError, ValueError, KeyError, TypeError):
        return None


def stop_previous(state):
    # Never interrupt an active task, or signal a PID recycled since reading the state.
    pidfd = os.pidfd_open(state["pid"])
    try:
        if worker() != state:
            return
        db_file = DB_HOME / "workbench.db"
        with sqlite3.connect(db_file.as_uri() + "?mode=rw", uri=True, timeout=2) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                "SELECT 1 FROM codex_jobs WHERE state IN ('queued','running','cancelling') LIMIT 1"
            ).fetchone():
                raise RuntimeError(
                    "工作台有未完成的任务。请在任务结束后重新打开 Codex 会话升级插件。"
                )
            signal.pidfd_send_signal(pidfd, signal.SIGTERM)
            event("upgrade", previous_pid=state["pid"], version=VERSION)
    finally:
        os.close(pidfd)


def install():
    digest = DIGEST
    dest = BASE / ("runtime-" + digest[:16])
    archive = Components(BASE, dest).asset("runtime.zip")
    if not hmac.compare_digest(
        hashlib.sha256(archive.read_bytes()).hexdigest(), digest
    ):
        raise RuntimeError("Bad runtime digest")
    if dest.is_symlink():
        raise RuntimeError("Unsafe runtime directory")
    if not dest.is_dir():
        tmp = Path(tempfile.mkdtemp(dir=BASE, prefix="unpack-"))
        try:
            with ZipFile(archive) as z:
                for n in z.namelist():
                    if (
                        not n.startswith(("app/", "lib/"))
                        or ".." in Path(n).parts
                        or chr(92) in n
                    ):
                        raise RuntimeError("Invalid archive path")
                z.extractall(tmp)
            tmp.replace(dest)
            event("unpack", sha256=digest)
        finally:
            if tmp.exists():
                shutil.rmtree(tmp)
    return dest


def web(runtime):
    """The launcher owns this service. No browser or authentication tokens on stdio."""
    sys.path[:0] = [str(runtime / "app"), str(runtime / "lib")]
    components = Components(BASE, runtime)
    if not shutil.which("codex"):
        components.install_cli()
    os.environ["PLAYWRIGHT_NODEJS_PATH"] = shutil.which("node") or str(
        components.node()
    )
    os.environ.setdefault(
        "PLAYWRIGHT_BROWSERS_PATH", str(HOME / ".cache/ms-playwright")
    )
    os.environ.update(QA_STUDIO_HOME=str(DB_HOME), CODEX_HOME=str(HOST))
    port_file = BASE / "port"
    preferred = (
        int(port_file.read_text())
        if port_file.is_file()
        else int(os.environ.pop("QA_PREVIOUS_PORT", "0"))
    )
    if preferred and not 1024 <= preferred <= 65535:
        raise ValueError("Invalid loopback port")
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", preferred))
        port = sock.getsockname()[1]
        os.environ["QA_STUDIO_PORT"] = str(port)
        from studio import local

        if not enabled():
            raise RuntimeError("Plugin not enabled")
        local.bind_plugin(enabled, VERSION, components.mastergo)
        import uvicorn

        from studio import server

        server.enable_manual_sync()
        srv = uvicorn.Server(
            uvicorn.Config(
                server.app,
                proxy_headers=False,
                access_log=False,
                log_level="warning",
                timeout_graceful_shutdown=2,
            )
        )

        def observe():
            while not srv.started and not srv.should_exit:
                time.sleep(0.05)
            if srv.should_exit:
                return
            write_atomic(LINK, local.ORIGIN + "/#connect/" + server.connect_code + "\n")
            write_atomic(
                STATE,
                json.dumps(
                    {
                        "port": port,
                        "pid": os.getpid(),
                        "instance": server.instance,
                        "root": str(ROOT),
                        "runtime": runtime.name,
                        "version": VERSION,
                        "build": BUILD,
                    }
                ),
            )
            event("ready", port=port)
            while not srv.should_exit:
                if (BASE / "updates/stop.json").is_file():
                    try:
                        if (
                            json.loads((BASE / "updates/stop.json").read_text())
                            == os.getpid()
                        ):
                            srv.should_exit = True
                            return
                    except (OSError, ValueError):
                        pass
                if not registered():
                    time.sleep(0.25)
                    if not registered():
                        event("disabled")
                        srv.should_exit = True
                        return
                time.sleep(0.25)

        threading.Thread(target=observe, daemon=True).start()
        try:
            srv.run(sockets=[sock])
        finally:
            with lock():
                if (
                    STATE.is_file()
                    and json.loads(STATE.read_text())["pid"] == os.getpid()
                ):
                    for p in [STATE, LINK]:
                        p.unlink(missing_ok=True)
                event("stopped", port=port)
                if (
                    not enabled()
                    and runtime.parent == BASE
                    and runtime.name.startswith("runtime-")
                ):
                    shutil.rmtree(runtime, ignore_errors=True)


def ensure(*, upgrading=False):
    if not upgrading and (BASE / "updates/active").exists():
        raise RuntimeError("QA 工作台正在升级，请稍后重试")
    # Release launcher.lock while the old worker exits so its finally block can run.
    previous = None
    for _ in range(120):
        with lock():
            state = worker()
            if not state:
                if not enabled():
                    raise RuntimeError("插件已更新，请新建 Codex 会话。")
                return start(previous)
            if state.get("build") == BUILD and state["root"] == str(ROOT):
                if service():
                    event("reused", web_pid=state["pid"])
                    return BASE / state["runtime"], state
            elif previous is None or state["pid"] != previous["pid"]:
                if tuple(map(int, state.get("version", "0").split("."))) > tuple(
                    map(int, VERSION.split("."))
                ):
                    raise RuntimeError("当前会话仍使用旧插件，请新建 Codex 会话。")
                install()  # Check integrity before stopping a working installation.
                try:
                    stop_previous(state)
                except ProcessLookupError:
                    pass
                previous = state
        time.sleep(0.1)
    raise TimeoutError("工作台切换版本超时，请稍后重试。")


def start(previous):
    runtime = install()
    PROFILE.mkdir(mode=0o700, exist_ok=True)
    if PROFILE.is_symlink() or PROFILE.stat().st_mode & 0o077:
        raise RuntimeError("Unsafe profile directory")
    with (BASE / "service.log").open("ab") as log:
        child = subprocess.Popen(
            [
                sys.executable,
                "-IBS",
                str(ROOT / "launcher.py"),
                "--web",
                str(runtime),
            ],
            env={
                **os.environ,
                "QA_PREVIOUS_PORT": str(previous["port"])
                if previous
                else os.getenv("QA_PREVIOUS_PORT", "0"),
            },
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            cwd=BASE,
            start_new_session=True,
            close_fds=True,
        )
    event("spawn", web_pid=child.pid)
    for _ in range(2400):
        if child.poll() is not None:
            raise RuntimeError("Studio exited. See private service.log")
        state = service()
        if state and state["pid"] == child.pid:
            if previous and previous["runtime"] != runtime.name:
                retired = BASE / previous["runtime"]
                if not retired.is_symlink():
                    shutil.rmtree(retired, ignore_errors=True)
            return runtime, state
        time.sleep(0.05)
    child.terminate()
    raise TimeoutError("Studio startup timed out")


def open_workbench():
    _, current = ensure()
    result = subprocess.run(
        [sys.executable, "-IBS", str(ROOT / "open_ui.py")],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if result.returncode == 3:
        return {
            "opened": False,
            "localBrowser": True,
            "origin": f"http://127.0.0.1:{current['port']}",
        }
    if result.returncode:
        raise ValueError(
            "此主机没有可用桌面。远程使用请先在 Windows 运行 Setup-Chrome.cmd。"
        )
    preview = result.stdout.strip()
    if preview:
        if not re.fullmatch(r"http://[0-9.]+:[0-9]+/#studio", preview):
            raise ValueError("工作台预览地址无效")
        return {"opened": False, "preview": preview}
    return {"opened": True, "origin": f"http://127.0.0.1:{current['port']}"}


def serve_mcp():
    event("mcp_start")
    # Discovery runs in every Codex conversation. Start the web worker only
    # when a QA tool is called, including the first explicit $qa request.
    with lock():
        runtime = install()
    os.environ["QA_STUDIO_HOME"] = str(DB_HOME)
    # The lazy web worker provisions the bundled node before ordinary QA calls.
    os.environ["PLAYWRIGHT_NODEJS_PATH"] = shutil.which("node") or str(runtime / "node")
    sys.path[:0] = [str(runtime / "app"), str(runtime / "lib")]
    from desktop_relay import open_desktop

    from studio import local
    from studio.mcp_server import call, enable_workbench, mcp

    local.bind_plugin(enabled, VERSION)
    enable_workbench(
        lambda: ensure()[1]["port"],
        open_workbench,
        desktop=lambda link_only: open_desktop(BASE, ensure, call, link_only),
    )

    event("mcp_ready")
    mcp.run(transport="stdio")


if __name__ == "__main__":
    if (
        sys.platform != "linux"
        or platform.machine() != "x86_64"
        or sys.version_info[:2] != (3, 12)
    ):
        raise RuntimeError("AI QA Center requires Linux x86_64 and CPython 3.12")
    if not enabled():
        raise RuntimeError(
            "请在 ai-qa-plugins 中启用 ai-qa-center，并先停用旧版同名用户级 MCP。"
        )
    prepare_profile()
    if sys.argv[1:] == ["--upgrade-start"]:
        ensure(upgrading=True)
    elif len(sys.argv) == 3 and sys.argv[1] == "--web":
        with (BASE / "web.lock").open("a") as exclusive:
            fcntl.flock(exclusive, fcntl.LOCK_EX | fcntl.LOCK_NB)
            web(Path(sys.argv[2]))
    else:
        serve_mcp()

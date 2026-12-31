"""Windows x64 MCP entry point. Run only with the packaged isolated interpreter."""

import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZipFile

import tomllib

NAME = "ai-qa-center"
MARKET = "ai-qa-plugins"
PLUGIN = f"{NAME}@{MARKET}"
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from provision import Components, paths

# Portable MCP hosts may filter CODEX_HOME. An installed plugin lives under
# <host>/plugins/cache/<market>/<plugin>/<version>.
HOST = (
    ROOT.parents[4]
    if len(ROOT.parents) > 4 and ROOT.parts[-5:-1] == ("plugins", "cache", MARKET, NAME)
    else Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()
)


def profile(appdata, host):
    base = appdata / "AI-QA-Center"
    if host != (Path.home() / ".codex").resolve():
        key = hashlib.sha256(os.fsencode(os.path.normcase(host))).hexdigest()[:16]
        base = base / key
    return base


def prepare_profile():
    os.environ.setdefault("LOCALAPPDATA", str(Path.home() / "AppData/Local"))
    base = profile(Path(os.environ["LOCALAPPDATA"]).resolve(), HOST)
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if base.is_symlink() or base.is_junction() or base.resolve() != base:
        raise RuntimeError("工作台目录不能是链接")
    return base


def enabled():
    try:
        if ROOT.parent != HOST / "plugins/cache" / MARKET / NAME:
            return False
        cfg = tomllib.loads((HOST / "config.toml").read_text(encoding="utf-8"))
        legacy = cfg.get("mcp_servers", {}).get("ai_qa_center")
        return (
            cfg["plugins"][PLUGIN]["enabled"] is True
            and not cfg["plugins"]
            .get("ai-qa-center-windows@ai-qa-plugins", {})
            .get("enabled")
            and (legacy is None or legacy.get("enabled", True) is False)
        )
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return False


@contextmanager
def lock(path, timeout=90):
    """Windows releases byte-range locks even after an unclean process exit."""
    import msvcrt

    deadline = time.monotonic() + timeout
    with path.open("a+b") as stream:
        stream.seek(0)
        while True:
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("工作台繁忙，请稍后重试") from None
                time.sleep(0.1)
        try:
            yield
        finally:
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def install(base, manifest):
    digest = manifest["runtime"]
    dest = base / ("runtime-" + digest[:16])
    if dest.is_symlink() or dest.is_junction():
        raise ValueError("工作台运行目录异常")
    if not dest.is_dir():
        with Components(base, dest).asset("runtime.zip").open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                raise ValueError("工作台运行包损坏，请重新安装插件")
            with ZipFile(file) as archive, tempfile.TemporaryDirectory(dir=base) as tmp:
                for name in archive.namelist():
                    if paths(name)[0] not in ("lib", "app"):
                        raise ValueError("工作台运行包内容异常")
                archive.extractall(tmp)
                Path(tmp).replace(dest)
    return dest


def activate(runtime):
    lib = runtime / "lib"
    sys.path[:0] = [
        str(runtime / "app"),
        str(lib),
        str(lib / "win32"),
        str(lib / "win32/lib"),
    ]
    import pywin32_bootstrap  # noqa: F401 - isolated mode does not process .pth files

    os.environ["PLAYWRIGHT_NODEJS_PATH"] = str(lib / "playwright/driver/node.exe")


class Workbench:
    def __init__(self, base, manifest, runtime):
        self.base, self.manifest, self.runtime = base, manifest, runtime
        self.state_file = base / "running.json"
        self.web_lock = base / "web.lock"
        self.stop_file = base / "stop-idle"
        self.build = hashlib.sha256(
            (ROOT / "windows.py").read_bytes()
            + (ROOT / "provision.py").read_bytes()
            + json.dumps(manifest).encode()
        ).hexdigest()

    def current(self):
        # Never signal a PID from disk. Only a live lock holder can publish state.
        try:
            with lock(self.web_lock, 0):
                self.state_file.unlink(missing_ok=True)
                return None
        except TimeoutError:
            if not self.state_file.is_file():
                return {}
            return json.loads(self.state_file.read_text(encoding="utf-8"))

    def ensure(self, *, upgrading=False):
        if not upgrading and (self.base / "updates/active").exists():
            raise RuntimeError("QA 工作台正在升级，请稍后重试")
        if not enabled():
            raise RuntimeError("请启用 AI QA Center 并新建本机会话")
        with lock(self.base / "launch.lock"):
            child = None
            deadline = time.monotonic() + 125
            while time.monotonic() < deadline:
                if child is not None and child.poll() is not None:
                    raise RuntimeError(
                        "启动失败，请检查本机 AI-QA-Center 目录中的 service.log"
                    )
                state = self.current()
                if state:
                    if state["build"] == self.build:
                        return state["port"]
                    if tuple(map(int, state["version"].split("."))) > tuple(
                        map(int, self.manifest["version"].split("."))
                    ):
                        raise RuntimeError("请新建对话使用新版插件")
                    if self.busy():
                        raise RuntimeError("请在当前测试任务结束后重试升级")
                    self.stop_file.write_text(state["build"])
                elif state is None and child is None:
                    with (self.base / "service.log").open("ab") as log:
                        child = subprocess.Popen(
                            [
                                sys.executable,
                                "-IBS",
                                "-X",
                                "utf8",
                                str(ROOT / "windows.py"),
                                "--web",
                            ],
                            stdin=subprocess.DEVNULL,
                            stdout=log,
                            stderr=log,
                            cwd=self.base,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                            close_fds=True,
                        )
                time.sleep(0.1)
            raise TimeoutError("工作台启动超时，请稍后重试")

    def busy(self):
        db = self.base / "studio/workbench.db"
        if not db.exists():
            return False
        with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2) as conn:
            return bool(
                conn.execute(
                    "SELECT 1 FROM codex_jobs WHERE state IN ('queued','running','cancelling') LIMIT 1"
                ).fetchone()
            )

    def serve(self):
        import uvicorn

        from studio import local  # imported after binding the loopback port in main

        components = Components(self.base, self.runtime)
        if not local.cli():
            components.install_cli()
        local.bind_plugin(enabled, self.manifest["version"], components.mastergo)
        from studio import server

        server.enable_manual_sync()
        srv = uvicorn.Server(
            uvicorn.Config(
                server.app,
                proxy_headers=False,
                access_log=False,
                log_level="warning",
                timeout_graceful_shutdown=3,
            )
        )

        def observe():
            while not srv.started and not srv.should_exit:
                time.sleep(0.05)
            if srv.should_exit:
                return
            temporary = self.state_file.with_suffix(".new")
            temporary.write_text(
                json.dumps(
                    {
                        "version": self.manifest["version"],
                        "build": self.build,
                        "pid": os.getpid(),
                        "port": local.PORT,
                    }
                )
            )
            temporary.replace(self.state_file)
            while not srv.should_exit:
                time.sleep(0.5)
                stopping = (
                    self.stop_file.is_file()
                    and self.stop_file.read_text() == self.build
                )
                request = self.base / "updates/stop.json"
                if request.is_file():
                    try:
                        stopping = (
                            stopping or json.loads(request.read_text()) == os.getpid()
                        )
                    except (OSError, ValueError):
                        pass
                if stopping or not enabled():
                    time.sleep(0.5)
                    with server.write_lock:
                        if (stopping or not enabled()) and not self.busy():
                            local.bind_plugin(lambda: False, self.manifest["version"])
                            srv.should_exit = True
                            return

        threading.Thread(target=observe, daemon=True).start()
        try:
            srv.run(sockets=[self.sock])
        finally:
            self.state_file.unlink(missing_ok=True)
            self.stop_file.unlink(missing_ok=True)

    def web(self):
        with lock(self.web_lock, 0), socket.socket() as sock:
            self.state_file.unlink(missing_ok=True)
            self.stop_file.unlink(missing_ok=True)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            port = int(os.environ.pop("QA_PREVIOUS_PORT", "0"))
            if port and not 1024 <= port <= 65535:
                raise ValueError("工作台端口无效")
            sock.bind(("127.0.0.1", port))
            os.environ["QA_STUDIO_PORT"] = str(sock.getsockname()[1])
            self.sock = sock
            self.serve()


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 14):
        raise RuntimeError("请使用插件自带的 Windows x64 解释器")
    if not enabled():
        raise RuntimeError(
            "请启用 AI QA Center，停用旧 Windows 试用版和同名用户级 MCP 后新建本机会话"
        )
    base = prepare_profile()
    os.environ.update(CODEX_HOME=str(HOST), QA_STUDIO_HOME=str(base / "studio"))
    manifest = json.loads(
        (ROOT / "packages/windows/bundle.json").read_text(encoding="utf-8")
    )
    with lock(base / "install.lock"):
        runtime = install(base, manifest)
    activate(runtime)
    workbench = Workbench(base, manifest, runtime)
    if sys.argv[1:] == ["--upgrade-start"]:
        workbench.ensure(upgrading=True)
    elif sys.argv[1:] == ["--web"]:
        workbench.web()
    else:
        from studio import local, mcp_server

        local.bind_plugin(enabled, manifest["version"])
        mcp_server.enable_workbench(workbench.ensure)
        mcp_server.mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

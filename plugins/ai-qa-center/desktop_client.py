"""Windows companion. One trusted SSH destination, one loopback listener, Chrome only."""

import contextlib
import http.client
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

HOST = r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}@)?[A-Za-z0-9_][A-Za-z0-9_.-]{0,252}"
REMOTE = (
    'cd "$HOME/.codex/plugins/cache/ai-qa-plugins/ai-qa-center" && '
    r"""v=$(printf '%s\n' [0-9]* | grep -Ex '[0-9]+\.[0-9]+\.[0-9]+' | sort -Vr | head -1) && """
    'test -n "$v" && cd "$v" && exec ./python/python -IBSu desktop_relay.py '
)
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
READY = b"QA-DESKTOP 1\n"


def command(ssh, host, *args, check=False):
    if not re.fullmatch(HOST, host):
        raise ValueError("SSH 主机名无效")
    options = [
        "ForwardAgent=no",
        "GatewayPorts=no",
        "ForwardX11=no",
        "PermitLocalCommand=no",
        "ControlMaster=no",
        "ControlPath=none",
        "ExitOnForwardFailure=yes",
        "ConnectTimeout=8",
        "ServerAliveInterval=10",
        "ServerAliveCountMax=2",
        "PasswordAuthentication=no",
        "KbdInteractiveAuthentication=no",
        "StrictHostKeyChecking=ask" if check else "StrictHostKeyChecking=yes",
        "BatchMode=no" if check else "BatchMode=yes",
    ]
    return [*ssh, "-T", *(f"-o{x}" for x in options), *args, host]


def dependencies():
    ssh = Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh.exe"
    if not ssh.is_file():
        raise ValueError("请启用 Windows OpenSSH 客户端。")
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if os.getenv(var):
            chrome = Path(os.environ[var]) / "Google/Chrome/Application/chrome.exe"
            if chrome.is_file():
                return [str(ssh)], str(chrome)
    raise ValueError("未找到 Google Chrome，请检查安装位置。")


def validate_forwards(host, ssh):
    # ClearAllForwardings also removes our explicit -L. Reject inherited
    # forwards instead of opening ports from unrelated SSH configuration.
    settings = subprocess.run(
        command(ssh, host, "-G"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=6,
        check=False,
        creationflags=HIDDEN,
    )
    if settings.returncode or not settings.stdout:
        raise ValueError("无法检查 OpenSSH 配置，请检查主机名和 SSH 别名。")
    if re.search(
        rb"^(?:(?:local|remote|dynamic)forward[ \t]|clearallforwardings yes)",
        settings.stdout,
        re.MULTILINE | re.IGNORECASE,
    ):
        raise ValueError(
            "当前 SSH 配置包含额外的转发规则，请选择不带转发规则的主机名或别名。"
        )


def check(host, ssh):
    validate_forwards(host, ssh)
    # Allow a first-use host fingerprint confirmation in the setup console.
    # A second noninteractive check verifies the actual unattended login path.
    for prompt in (True, False):
        result = subprocess.run(
            [
                *command(ssh, host, "-oClearAllForwardings=yes", check=prompt),
                REMOTE + "--check",
            ],
            stdout=subprocess.PIPE,
            timeout=90 if prompt else 20,
            check=False,
        )
        if result.returncode or result.stdout != READY:
            raise ValueError(
                "连接检查失败。请检查 SSH 别名、主机指纹、密钥或 ssh-agent，以及远程用户的 QA 插件是否已启用并更新到 0.9.2 或以上。"
            )


def close(process):
    if process is None:
        return
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    for stream in (process.stdin, process.stdout):
        if stream:
            stream.close()


def healthy(port, instance):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.request("GET", "/healthz")
        response = client.getresponse()
        return (
            response.status == 200 and response.getheader("X-QA-Instance") == instance
        )
    except (OSError, http.client.HTTPException):
        return False
    finally:
        client.close()


def available_port(preferred=None):
    with socket.socket() as sock:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", preferred or 0))
        except OSError:
            if not preferred:
                raise
            sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Forward:
    def __init__(self, ssh, host):
        self.ssh = ssh
        self.host = host
        self.process = None
        self.target = None
        self.port = None

    def stop(self):
        close(self.process)
        self.process = None

    def connect(self, remote, instance, stopped):
        target = (remote, instance)
        if not 1024 <= remote <= 65535:
            raise ValueError
        if (
            self.process
            and self.process.poll() is None
            and self.target == target
            and healthy(self.port, instance)
        ):
            return self.port
        self.stop()
        validate_forwards(self.host, self.ssh)
        for attempt in range(3):
            # Reuse the old port after a network outage when it is still free.
            port = available_port(self.port if not attempt else None)
            spec = f"127.0.0.1:{port}:127.0.0.1:{remote}"
            self.process = subprocess.Popen(
                command(self.ssh, self.host, "-N", "-L", spec),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=HIDDEN,
            )
            end = time.monotonic() + 11
            while self.process.poll() is None and time.monotonic() < end:
                if stopped():
                    raise InterruptedError
                if healthy(port, instance) and self.process.poll() is None:
                    self.port, self.target = port, target
                    return port
                time.sleep(0.12)
            running = self.process.poll() is None
            self.stop()
            if running:
                break
        raise OSError("forward unavailable")


def read_lines(stream, inbox):
    try:
        while line := stream.readline(128):
            inbox.put_nowait(line)
            if not line.endswith(b"\n"):
                break
    except (ValueError, OSError, queue.Full):
        pass
    finally:
        with contextlib.suppress(queue.Full):
            inbox.put_nowait(b"")


def launch(chrome, port, ticket):
    # Chrome's executable, URL origin and route are all chosen locally.
    if not re.fullmatch(rb"[a-zA-Z0-9_-]{43}", ticket):
        raise ValueError
    url = f"http://127.0.0.1:{port}/#connect/" + ticket.decode("ascii")
    app = subprocess.Popen(
        [chrome, "--new-tab", url],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        if app.wait(timeout=0.35) != 0:
            raise OSError("Chrome failed")
    except subprocess.TimeoutExpired:
        pass


def run(host, folder, ssh, chrome):
    stop = folder / "stop.flag"
    status = folder / "desktop-status.txt"
    tunnel = Forward(ssh, host)

    def report(message):
        with contextlib.suppress(OSError):
            status.write_text(message + "\n", encoding="utf-8-sig")

    delay = 1
    connected = False
    while not stop.exists():
        proc = None
        try:
            report("CONNECTING · 正在连接 SSH")
            proc = subprocess.Popen(
                [*command(ssh, host, "-oClearAllForwardings=yes"), REMOTE + "--serve"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=HIDDEN,
            )
            inbox = queue.Queue(maxsize=8)
            threading.Thread(
                target=read_lines, args=(proc.stdout, inbox), daemon=True
            ).start()
            ready = False
            port = None
            deadline = time.monotonic() + 20
            while not stop.exists():
                if deadline and time.monotonic() > deadline:
                    raise OSError
                try:
                    line = inbox.get(timeout=0.35)
                except queue.Empty:
                    if proc.poll() is not None or (
                        ready and tunnel.process and tunnel.process.poll() is not None
                    ):
                        raise OSError
                    continue
                if not ready:
                    if line == b"BUSY\n":
                        if connected:
                            # sshd may still be retiring our previous connection.
                            raise OSError
                        report(
                            "BUSY · 此远程账号已连接其他电脑，请先在原电脑停止助手。"
                        )
                        return 1
                    current = re.fullmatch(
                        rb"QA-DESKTOP 1 ([1-9][0-9]{3,4}) ([0-9a-f]{32})\n", line
                    )
                    if line != READY and not current:
                        raise ValueError
                    # Restore a previous, verified tunnel after reconnecting. Never
                    # replay the last Chrome action or start a different workbench.
                    if current and tunnel.target == (
                        int(current[1]),
                        current[2].decode(),
                    ):
                        tunnel.connect(*tunnel.target, stop.exists)
                    ready, connected, delay, deadline = True, True, 1, None
                    report("READY · 已连接，请在远程 Codex 会话发送 $qa")
                    continue
                if line == b"PING\n" and port is None:
                    reply = b"PONG\n"
                elif port is None:
                    match = re.fullmatch(
                        rb"FORWARD ([1-9][0-9]{3,4}) ([a-f0-9]{32})\n", line
                    )
                    if not match:
                        raise ValueError
                    port = tunnel.connect(int(match[1]), match[2].decode(), stop.exists)
                    deadline = time.monotonic() + 20
                    reply = f"PORT {port}\n".encode()
                else:
                    if (
                        not tunnel.process
                        or tunnel.process.poll() is not None
                        or not healthy(port, tunnel.target[1])
                    ):
                        raise OSError
                    if line != b"LINK\n":
                        match = re.fullmatch(rb"OPEN ([A-Za-z0-9_-]{43})\n", line)
                        if not match or stop.exists() or proc.poll() is not None:
                            raise ValueError
                        launch(chrome, port, match[1])
                    port, deadline = None, None
                    reply = b"OK\n"
                    report("READY · 工作台连接正常")
                proc.stdin.write(reply)
                proc.stdin.flush()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            report("RETRY · 正在重连，请检查 SSH 密钥、网络、Chrome 和远程 QA 插件")
        finally:
            tunnel.stop()
            close(proc)
        until = time.monotonic() + delay
        while not stop.exists() and time.monotonic() < until:
            time.sleep(0.25)
        delay = min(12, delay * 2)
    report("STOPPED · 已停止")
    return 0


def main():
    mode, host = sys.argv[1:]
    ssh, chrome = dependencies()
    if mode == "--check":
        check(host, ssh)
        print("SSH、远程插件和 Chrome 检查通过。")
        return 0
    if mode != "--run" or not re.fullmatch(HOST, host):
        return 1
    import msvcrt

    folder = Path(__file__).resolve().parent
    with (folder / "desktop.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return 1
        return run(host, folder, ssh, chrome)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        if sys.stderr is not None:
            print(
                str(exc)
                if isinstance(exc, ValueError)
                else "启动失败，请检查 OpenSSH、主机和网络。",
                file=sys.stderr,
            )
        sys.exit(1)

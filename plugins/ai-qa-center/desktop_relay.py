"""Private per-profile rendezvous between the Linux MCP and a desktop SSH client."""

import fcntl
import re
import select
import signal
import socket
import stat
import sys
from pathlib import Path

SOCKET = "desktop.sock"
READY = b"QA-DESKTOP 1\n"
PORT = rb"PORT ([1-9][0-9]{3,4})\n"


def open_desktop(base, ensure, issue, link_only):
    """Return None only when there is no registered desktop. Never retry an open."""
    path = base / SOCKET
    if not path.is_socket():
        return None
    state = ensure()[1]
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(24)
            client.connect(str(path))
            with client.makefile("rb") as reply:
                client.sendall(
                    f"FORWARD {state['port']} {state['instance']}\n".encode()
                )
                match = re.fullmatch(PORT, reply.readline(32))
                if not match or not 1024 <= int(match[1]) <= 65535:
                    raise ValueError
                origin = "http://127.0.0.1:" + match[1].decode()
                result = issue("workbench_link", browser_origin=origin)
                ticket = result["url"].removeprefix(origin + "/#connect/")
                if not re.fullmatch(r"[A-Za-z0-9_-]{43}", ticket):
                    raise ValueError
                client.sendall(b"LINK\n" if link_only else f"OPEN {ticket}\n".encode())
                if reply.readline(16) != b"OK\n":
                    raise ValueError
                if link_only:
                    return {**result, "connection": "ssh"}
                return {
                    "opened": True,
                    "origin": origin,
                    "connection": "ssh",
                    "browser": "Chrome",
                }
    except (OSError, KeyError, ValueError):
        raise ValueError(
            "未收到 Windows 连接助手的成功确认。请检查助手状态、SSH 和 Chrome，连接恢复后再发送 $qa。"
        ) from None


def exchange(client):
    """Relay exactly one port negotiation and one browser action over SSH stdio."""
    with client.makefile("rb") as stream:
        for command, response in (
            (rb"FORWARD [1-9][0-9]{3,4} [a-f0-9]{32}\n", PORT),
            (rb"(?:LINK|OPEN [a-zA-Z0-9_-]{43})\n", rb"OK\n"),
        ):
            line = stream.readline(128)
            if not re.fullmatch(command, line):
                raise ValueError
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
            reply = sys.stdin.buffer.readline(64)
            if not re.fullmatch(response, reply):
                raise ValueError
            client.sendall(reply)


def timed_out(*_):
    raise TimeoutError


def serve(base, enabled, service):
    signal.signal(signal.SIGALRM, timed_out)
    # One OS account owns one receiver. A second computer cannot take over
    # a live connection. The advisory lock also makes stale socket cleanup safe.
    path = base / SOCKET
    with (base / "desktop.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("BUSY", flush=True)
            return 73
        if path.is_socket() and stat.S_ISSOCK(path.lstat().st_mode):
            path.unlink()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(path))
            try:
                listener.listen(4)
                state = service()
                greeting = READY
                if state and state.get("instance"):
                    greeting = (
                        f"QA-DESKTOP 1 {state['port']} {state['instance']}\n".encode()
                    )
                sys.stdout.buffer.write(greeting)
                sys.stdout.buffer.flush()
                while enabled():
                    active, _, _ = select.select([listener, sys.stdin], [], [], 10)
                    if not active:
                        # Detect a sleeping laptop even if sshd has not noticed yet.
                        signal.alarm(15)
                        sys.stdout.buffer.write(b"PING\n")
                        sys.stdout.buffer.flush()
                        if sys.stdin.buffer.readline(8) != b"PONG\n":
                            return 1
                        signal.alarm(0)
                    if sys.stdin in active:
                        return 0
                    if listener in active:
                        client, _ = listener.accept()
                        with client:
                            # A timed-out stream must be replaced, never replayed.
                            signal.alarm(25)
                            exchange(client)
                            signal.alarm(0)
            finally:
                path.unlink(missing_ok=True)
    return 0


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import launcher

    if not launcher.enabled():
        return 1
    if sys.argv[1:] == ["--check"]:
        sys.stdout.buffer.write(READY)
        return 0
    if sys.argv[1:] == ["--serve"]:
        return serve(launcher.prepare_profile(), launcher.enabled, launcher.service)
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError):
        sys.exit(1)

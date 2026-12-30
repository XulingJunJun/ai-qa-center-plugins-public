"""Interactive per-user Windows setup for the optional QA Chrome companion."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LINK = "AI QA Center Chrome.lnk"
HOST = re.compile(
    r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}@)?[A-Za-z0-9_][A-Za-z0-9_.-]{0,252}"
)
OWNER = ".ai-qa-chrome"
RUNTIME = {"python.exe", "pythonw.exe", "LICENSE.txt"}


def folder(csidl):
    """Resolve the current user's actual Windows folders, including redirected ones."""
    import ctypes

    path = ctypes.create_unicode_buffer(260)
    if (
        ctypes.windll.shell32.SHGetFolderPathW(None, csidl | 0x8000, None, 0, path)
        or not path.value
    ):
        raise RuntimeError("无法定位当前用户的 Windows 目录。")
    return Path(path.value).resolve()


def choose_host(source, home):
    default = ""
    for file in (home / "host.txt", source / "default-host.txt"):
        if file.is_file() and file.stat().st_size <= 512:
            candidate = file.read_text(encoding="utf-8-sig").strip()
            if HOST.fullmatch(candidate):
                default = candidate
                break
    hint = f" [回车使用 {default}]" if default else ""
    target = input(f"请输入 Windows SSH 别名或 用户名@主机{hint}：").strip() or default
    if not HOST.fullmatch(target):
        raise ValueError(
            "请输入一个 SSH 主机，不要附带密码、端口或参数。自定义端口请使用 SSH 别名。"
        )
    return target


def busy(home):
    import msvcrt

    with (home / "desktop.lock").open("a+b") as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        return False


def stop(home):
    flag = home / "stop.flag"
    flag.touch()
    deadline = time.monotonic() + 20
    while busy(home):
        if time.monotonic() >= deadline:
            raise RuntimeError("已请求助手停止，仍在等待退出。请稍后重试。")
        time.sleep(0.25)
    time.sleep(0.25)  # Allow Windows to release the interpreter's file handles.
    flag.unlink(missing_ok=True)


def shortcut(path, home, host):
    # PowerShell receives fixed source only. User paths and the SSH host are data.
    shell = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    command = """
$ErrorActionPreference = 'Stop'
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($env:QA_LINK)
$link.TargetPath = $env:QA_PYTHONW
$link.Arguments = $env:QA_ARGS
$link.WorkingDirectory = $env:QA_DIR
$link.Description = 'AI QA Center Chrome'
$link.Save()
"""
    env = {
        **os.environ,
        "QA_LINK": str(path),
        "QA_DIR": str(home),
        "QA_PYTHONW": str(home / "python/pythonw.exe"),
        "QA_ARGS": subprocess.list2cmdline(
            ["-IBS", str(home / "desktop_client.py"), "--run", host]
        ),
    }
    subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", command],
        env=env,
        check=True,
        timeout=20,
    )


def runtime_files(source):
    for file in (source / "python").iterdir():
        if file.name in RUNTIME or file.suffix in {".zip", "._pth", ".pyd", ".dll"}:
            yield file


def bundle(source, target, default=""):
    """Export only the portable Windows helper, never a local profile."""
    from zipfile import ZIP_DEFLATED, ZipFile

    if default and not HOST.fullmatch(default):
        raise ValueError("无效的主机名")
    files = [
        source / name
        for name in ("Setup-Chrome.cmd", "desktop_setup.py", "desktop_client.py")
    ]
    files.extend(runtime_files(source))
    if any(path.is_symlink() or not path.is_file() for path in files):
        raise ValueError("助手文件不完整")
    with ZipFile(target, "x", compression=ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(source).as_posix())
        if default:
            archive.writestr("default-host.txt", default + "\n")


def install(source, home, manual, startup, host, autostart):
    check = subprocess.run(
        [
            source / "python/python.exe",
            "-IBS",
            source / "desktop_client.py",
            "--check",
            host,
        ],
        cwd=source,
        check=False,
        timeout=130,
    )
    if check.returncode:
        raise RuntimeError("连接检查失败，未改变安装和启动设置。")
    with tempfile.TemporaryDirectory(dir=home.parent) as tmp:
        new = Path(tmp) / "new"
        (new / "python").mkdir(parents=True)
        for file in runtime_files(source):
            shutil.copyfile(file, new / "python" / file.name)
        shutil.copyfile(source / "desktop_client.py", new / "desktop_client.py")
        (new / "host.txt").write_text(host, encoding="utf-8")
        (new / OWNER).touch()
        link = Path(tmp) / LINK
        shortcut(link, home, host)
        if home.exists():
            stop(home)
            home.rename(Path(tmp) / "old")
        try:
            new.rename(home)
        except OSError:
            if (Path(tmp) / "old").exists():
                (Path(tmp) / "old").rename(home)
            raise
        shutil.copyfile(link, manual)
        if autostart:
            shutil.copyfile(link, startup)
        else:
            startup.unlink(missing_ok=True)

    proc = subprocess.Popen(
        [
            home / "python/pythonw.exe",
            "-IBS",
            home / "desktop_client.py",
            "--run",
            host,
        ],
        cwd=home,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    status = home / "desktop-status.txt"
    for _ in range(48):
        try:
            state = status.read_text(encoding="utf-8-sig").partition(" ")[0]
        except (OSError, UnicodeError):
            state = ""
        if state == "BUSY":
            raise RuntimeError(
                "该 SSH 账号已连接其他电脑。请先停止原助手，再从开始菜单启动。"
            )
        if proc.poll() is not None:
            raise RuntimeError(f"助手启动后退出，请查看 {status}。")
        if state in {"READY", "RETRY"}:
            return state == "READY"
        time.sleep(0.25)
    return False


def yes(question):
    return input(question + " [y/N] ").strip().lower() in {"y", "yes", "是"}


def setup(source, home, manual, startup):
    if (
        home.is_symlink()
        or home.is_junction()
        or (home.exists() and not (home / OWNER).is_file())
    ):
        raise ValueError("目标目录不属于此助手，请检查 " + str(home))
    if any(
        p.is_symlink() or (p.exists() and not home.exists()) for p in (manual, startup)
    ):
        raise ValueError("已存在其他同名快捷方式，未做更改。")
    print("AI QA Center · Chrome 连接助手（当前 Windows 用户）")
    print("1  安装或更新并连接    2  停止并关闭登录启动    3  卸载    0  退出")
    choice = input("请选择 [1]：").strip() or "1"
    if choice == "1":
        target = choose_host(source, home)
        if not yes(
            f"允许助手通过现有 SSH 配置连接 {target}，并响应该主机的 $qa 请求打开 Chrome 吗？"
        ):
            return
        auto = yes("每次登录 Windows 后自动连接吗？")
        if install(source, home, manual, startup, target, auto):
            print("助手已连接。在该主机的 Codex 对话中发送 $qa 即可。")
        else:
            print("助手已启动，连接尚未就绪。请等状态显示 READY 再发送 $qa。")
        print(
            "登录启动已启用。"
            if auto
            else "下次登录后可从开始菜单启动 AI QA Center Chrome。"
        )
        print(
            f"连接状态见 {home / 'desktop-status.txt'}。再次运行 Setup-Chrome.cmd 可停止或卸载。"
        )
    elif choice in {"2", "3"}:
        if not home.exists():
            print("尚未安装助手。")
            return
        if choice == "3" and not yes("确认卸载连接助手及其快捷方式吗？"):
            return
        startup.unlink(missing_ok=True)
        stop(home)
        if choice == "3":
            manual.unlink(missing_ok=True)
            shutil.rmtree(home)
            print("已卸载助手，SSH 配置和工作台数据保持不变。")
        else:
            print("助手已停止，登录启动已关闭。可从开始菜单重新启动。")


if __name__ == "__main__":
    if len(sys.argv) in (3, 4) and sys.argv[1] == "--bundle":
        bundle(ROOT, Path(sys.argv[2]), *sys.argv[3:])
        sys.exit(0)
    if sys.platform != "win32":
        sys.exit("请在使用 Chrome 的 Windows 电脑上运行 Setup-Chrome.cmd。")
    try:
        setup(
            ROOT, folder(28) / "AI-QA-Center-Chrome", folder(2) / LINK, folder(7) / LINK
        )
    except (
        OSError,
        RuntimeError,
        ValueError,
        subprocess.SubprocessError,
        EOFError,
    ) as exc:
        sys.exit(f"操作未完成。{exc}")

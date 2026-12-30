"""Install only this host's verified optional components, with no system-wide changes."""

import hashlib
import http.client
import json
import lzma
import os
import re
import shutil
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path, PureWindowsPath
from zipfile import ZipFile

WINDOWS = os.name == "nt"
TARGET = "windows" if WINDOWS else "linux"
ROOT = Path(__file__).resolve().parent / "packages" / TARGET


def paths(name):
    path = PureWindowsPath(name)
    if (
        not path.parts
        or path.anchor
        or ".." in path.parts
        or "\\" in name
        or any(":" in p or p.endswith((" ", ".")) for p in path.parts)
        or (WINDOWS and any(os.path.isreserved(p) for p in path.parts))
    ):
        raise ValueError("工作台运行包路径异常")
    return path.parts


class Components:
    def __init__(self, base, runtime):
        self.base = base
        self.runtime = runtime
        self.manifest = json.loads((ROOT / "bundle.json").read_text(encoding="utf-8"))

    def asset(self, name):
        """Fetch only a pinned, platform-specific file, and reuse a verified local copy."""
        expected = (
            self.manifest["runtime"]
            if name == "runtime.zip"
            else self.manifest["files"][name]
        )
        if not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("运行组件校验清单无效")
        folder = self.base / "downloads"
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.is_symlink() or folder.is_junction():
            raise ValueError("运行组件缓存目录异常")
        cached = folder / expected
        if cached.is_file() and not cached.is_symlink():
            with cached.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == expected:
                    return cached
        release = "https://github.com/XulingJunJun/ai-qa-center-plugins-public/releases/download/v"
        if self.manifest["url"] != release + self.manifest["version"]:
            raise ValueError("运行组件来源不匹配")
        # Unchanged optional components retain their original checksums and release.
        base = self.manifest["url"] if name == "runtime.zip" else release + "0.9.2"
        url = base + "/" + TARGET + "-" + name
        for attempt in range(3):
            try:
                with tempfile.TemporaryDirectory(dir=folder) as tmp:
                    download = Path(tmp) / "asset"
                    with (
                        urllib.request.urlopen(url, timeout=90) as src,
                        download.open("xb") as dst,
                    ):
                        if not src.url.startswith("https://"):
                            raise ValueError("运行组件下载地址不安全")
                        shutil.copyfileobj(src, dst)
                    with download.open("rb") as stream:
                        if (
                            hashlib.file_digest(stream, "sha256").hexdigest()
                            != expected
                        ):
                            raise ValueError(f"运行组件校验失败：{name}")
                    download.replace(cached)
                    return cached
            except (OSError, http.client.HTTPException):
                if attempt == 2:
                    raise RuntimeError(
                        f"无法下载 {name}，请检查 GitHub Releases 的网络连接后重试。"
                    ) from None
                time.sleep(2**attempt)

    def install_cli(self):
        target = self.runtime / "codex"
        exe = target / "bin" / ("codex.exe" if WINDOWS else "codex")
        if exe.is_file():
            return exe
        triple = "x86_64-pc-windows-msvc" if WINDOWS else "x86_64-unknown-linux-musl"
        prefix = "package/vendor/" + triple + "/"
        with tempfile.TemporaryFile(dir=self.runtime) as file:
            for i in range(self.manifest["parts"]):
                with self.asset(f"codex.{i:02d}").open("rb") as part:
                    shutil.copyfileobj(part, file)
            file.seek(0)
            with (
                tarfile.open(fileobj=file, mode="r|xz") as archive,
                tempfile.TemporaryDirectory(dir=self.runtime) as tmp,
            ):
                for item in archive:
                    if not item.name.startswith(prefix):
                        continue
                    if not item.isfile():
                        raise ValueError("内置 Codex 文件类型异常")
                    out = Path(tmp).joinpath(*paths(item.name[len(prefix) :]))
                    out.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(item) as src, out.open("xb") as dst:
                        shutil.copyfileobj(src, dst)
                    if not WINDOWS and item.mode & 0o111:
                        out.chmod(0o700)
                if not (Path(tmp) / "bin" / exe.name).is_file():
                    raise ValueError("缺少 Codex 运行组件")
                Path(tmp).replace(target)
        return exe

    def node(self):
        if WINDOWS:
            return self.runtime / "lib/playwright/driver/node.exe"
        node = self.runtime / "node"
        if not node.exists():
            with tempfile.TemporaryDirectory(dir=self.runtime) as tmp:
                staged = Path(tmp) / "node"
                with lzma.open(self.asset("node.xz")) as src, staged.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
                staged.chmod(0o700)
                staged.replace(node)
        return node

    def mastergo(self):
        # The Codex configuration references this stable per-user path after updates.
        digest = self.manifest["files"]["mastergo.zip"]
        folder = self.base / ("mg-" + digest[:16])
        exe = folder / ("node.exe" if WINDOWS else "node")
        script = folder / "node_modules/@mastergo/magic-mcp/dist/index.js"
        if not folder.exists():
            with (
                ZipFile(self.asset("mastergo.zip")) as z,
                tempfile.TemporaryDirectory(dir=self.base) as tmp,
            ):
                for name in z.namelist():
                    if paths(name)[0] != "node_modules":
                        raise ValueError("MasterGo 连接器内容异常")
                z.extractall(tmp)
                shutil.copyfile(self.node(), Path(tmp) / exe.name)
                if not WINDOWS:
                    (Path(tmp) / exe.name).chmod(0o700)
                Path(tmp).replace(folder)
        if folder.resolve() != folder or not exe.is_file() or not script.is_file():
            raise ValueError("MasterGo 连接器目录异常")
        return str(exe), [str(script)]

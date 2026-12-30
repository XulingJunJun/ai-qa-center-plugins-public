"""Explicit, per-user installer for a local, extracted cross-platform marketplace."""

import json
import subprocess
import sys
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parent


def main():
    sys.path.insert(0, str(ROOT / "plugins/ai-qa-center"))
    if sys.platform == "win32":
        import windows as launcher
    elif sys.platform == "linux":
        import launcher
    else:
        raise RuntimeError("本安装包支持 Windows x64 和 Linux x86_64。")

    market = ROOT / ".agents/plugins/marketplace.json"
    if not market.is_file() or not (ROOT / "plugins/ai-qa-center").samefile(
        launcher.ROOT
    ):
        raise RuntimeError("请先完整解压 AI QA Center 市场包。")
    cfg = launcher.HOST / "config.toml"
    settings = tomllib.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}
    old = settings.get("marketplaces", {}).get(launcher.MARKET)
    if old:
        source = Path(old.get("source") or "")
        if (
            old.get("source_type") != "local"
            or not source.is_dir()
            or not source.samefile(ROOT)
        ):
            raise RuntimeError("已存在同名市场。请从原市场更新，或使用原来的解压目录。")
    if (
        settings.get("plugins", {})
        .get("ai-qa-center-windows@ai-qa-plugins", {})
        .get("enabled")
    ):
        raise RuntimeError("请先停用旧版 ai-qa-center-windows，再安装统一版。")
    legacy = settings.get("mcp_servers", {}).get("ai_qa_center")
    if legacy is not None and legacy.get("enabled", True):
        raise RuntimeError("请先停用旧版用户级 ai_qa_center MCP。")
    print("正在验证并准备本机工作台…", flush=True)
    base = launcher.prepare_profile()
    if sys.platform == "win32":
        manifest = json.loads(
            (launcher.ROOT / "packages/windows/bundle.json").read_text(encoding="utf-8")
        )
        with launcher.lock(base / "install.lock"):
            runtime = launcher.install(base, manifest)
            exe = launcher.Components(base, runtime).install_cli()
    else:
        with launcher.lock():
            runtime = launcher.install()
            exe = launcher.Components(base, runtime).install_cli()

    def plugin(*args):
        subprocess.run([str(exe), "plugin", *args], cwd=ROOT, check=True, timeout=120)

    if not old:
        plugin("marketplace", "add", str(ROOT))
    plugin("add", launcher.PLUGIN)
    print("安装完成。请在 Codex 中新建本机会话并发送 $qa。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"安装未完成。{exc}")

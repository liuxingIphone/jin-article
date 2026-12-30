#!/usr/bin/env python3
"""一键抓取 + 归档：fetch → 生成 md/html。

只做"抓取 + 归档"这两步（纯写入、无系统副作用）。登录态（prepare）仍单独执行——
prepare 会临时改系统代理，属于低频高风险操作，不并入日常命令。

用法：
  python3 wxrun.py "https://mp.weixin.qq.com/s/xxxx"
  python3 wxrun.py                          # 不带链接时运行后粘贴
  python3 wxrun.py "链接" --date 2026-12-08 --title 标题
  python3 wxrun.py "链接" --with-prepare    # 登录态失效时，顺带跑一次 prepare（交互式）

流程：
  1) 离线检查登录态；不可用则提示你先单独运行 prepare（加 --with-prepare 才会就地跑）
  2) fetch 抓正文+评论（短链即可，登录态存在 auth.json）
  3) 从快照读发布日期，生成归档 md + html，并更新 index.html 目录
"""
import venv_bootstrap  # noqa: F401  # 自动切换到同目录 .venv，无需手动激活

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
PY = sys.executable
FC = str(HERE / "fetch_comments.py")
GA = str(HERE / "generate_archive.py")

CRED_KEYS = ("key=", "pass_ticket=", "uin=", "exportkey=")


def mask(url: str) -> str:
    """终端回显用：抓取链接可能带登录凭据，打印时隐去。"""
    if any(k in url for k in CRED_KEYS):
        p = urlparse(url)
        return f"{p.scheme}://{p.netloc}{p.path}?<凭据已隐藏>"
    return url


def _run(script_args, capture=True):
    return subprocess.run(
        [PY] + script_args,
        cwd=str(HERE),
        capture_output=capture,
        text=True,
    )


def auth_ok() -> bool:
    r = _run([FC, "check"])
    out = (r.stdout or "") + (r.stderr or "")
    if "还没有登录态" in out:
        return False
    return "✓ ok" in out


def ensure_auth(timeout: int, allow_prepare: bool) -> bool:
    if auth_ok():
        print("✓ 登录态可用，继续。")
        return True

    if not allow_prepare:
        print("\n✗ 登录态缺失或已过期。", file=sys.stderr)
        print("  请先单独运行一次（这一步会临时改系统代理，不并入本命令）：", file=sys.stderr)
        print(f"    cd {HERE}", file=sys.stderr)
        print("    export PATH=\"$PWD/.venv/bin:$PATH\"", file=sys.stderr)
        print("    python3 fetch_comments.py prepare", file=sys.stderr)
        print("  ⚠️ 运行前先 Command+Q 完全退出微信，prepare 启动后再打开微信点开文章。", file=sys.stderr)
        print("  准备好后重跑本命令即可。", file=sys.stderr)
        return False

    print("\n登录态缺失或已过期，按 --with-prepare 要求先抓一次。")
    print("⚠️  请先按 Command + Q 完全退出微信（点红叉只是关窗口，进程还在），")
    print("    退出后按回车，脚本会开启抓包；随后再重新打开微信、点开文章。")
    try:
        input()
    except EOFError:
        pass

    r = subprocess.run(
        [PY, FC, "prepare", "--timeout", str(timeout)],
        cwd=str(HERE),
    )
    if r.returncode != 0:
        print("\n✗ 登录态准备失败，已中止。", file=sys.stderr)
        return False
    return True


def fetch(url: str):
    print(f"\n抓取：{mask(url)}")
    r = subprocess.run([PY, FC, "fetch", url], cwd=str(HERE), stdout=subprocess.PIPE, text=True)
    sys.stdout.write(r.stdout or "")
    if r.returncode != 0:
        return None
    m = re.search(r"JSON:\s*(\S+)", r.stdout or "")
    return m.group(1) if m else None


def archive(snap: str, url: str, date: str | None, title: str | None, short: str | None = None,
            no_doc: bool = False, ip_location: str | None = None):
    data = json.load(open(snap, encoding="utf-8"))
    art = data.get("article", {})
    if not date:
        date = (art.get("published_at") or "")[:10]
    if not date:
        date = input("未能读到发布日期，请手动输入 (YYYY-MM-DD)：").strip()

    cmd = [PY, GA, snap, date, url]
    if short:
        cmd += ["--short-url", short]
    if title:
        cmd.append(title)
    if no_doc:
        cmd.append("--no-doc")
    if ip_location:
        cmd += ["--ip-location", ip_location]
    r = subprocess.run(cmd, cwd=str(HERE), text=True)
    return r.returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser(description="一键抓取微信文章评论并归档")
    ap.add_argument("url", nargs="?", help="文章链接（短链即可）")
    ap.add_argument("--date", help="发布日期 YYYY-MM-DD（默认从文章读）")
    ap.add_argument("--title", help="标题（默认从文章读）")
    ap.add_argument("--ip-location", help="手动补录文章 IP 属地")
    ap.add_argument("--timeout", type=int, default=180, help="prepare 等待秒数")
    ap.add_argument("--with-prepare", action="store_true", help="登录态失效时，就地跑 prepare（交互式）")
    ap.add_argument("--skip-auth", action="store_true", help="跳过登录态检查，直接抓")
    ap.add_argument("--short-url", help="归档里显示的原文短链（不给则自动从抓取链接脱敏）")
    ap.add_argument("--no-doc", action="store_true", help="不同步到腾讯文档《2026年》（默认同步）")
    args = ap.parse_args()

    url = args.url or input("粘贴文章链接：").strip()
    if not url:
        print("没有链接，退出。", file=sys.stderr)
        return 1

    if not args.skip_auth and not ensure_auth(args.timeout, args.with_prepare):
        return 1

    snap = fetch(url)
    if not snap:
        print("\n✗ 抓取失败，没有生成快照。", file=sys.stderr)
        print("  若是短链（/s/xxxx）：微信不允许外部解析，短链在微信外拿不到 __biz，", file=sys.stderr)
        print("  即使 auth.json 有效也不行。请改用带 __biz/mid/idx/sn 的完整链接，", file=sys.stderr)
        print("  或先在微信里打开该文章、用 prepare 截到完整链接后再抓。", file=sys.stderr)
        print("  若已是完整链接仍失败：多半是登录态过期，重跑 prepare。", file=sys.stderr)
        return 1

    if not archive(snap, url, args.date, args.title, args.short_url, args.no_doc, args.ip_location):
        print("\n✗ 归档失败。", file=sys.stderr)
        return 1

    print("\n✓ 完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

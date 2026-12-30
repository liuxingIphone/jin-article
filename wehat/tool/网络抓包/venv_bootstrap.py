"""自动切换到同目录的 .venv（相对定位，不依赖 activate / PATH 设置）。

入口脚本 import 本模块即可：若当前解释器不是同目录 .venv 里的 Python，
会先按需修正 .venv/bin 下启动脚本的旧 shebang（项目搬家后），然后原地 exec 到
.venv/bin/python3 重新执行，并把 .venv/bin 放进 PATH，保证脚本能找到 mitmdump。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / ".venv"


def _repair_scripts(bin_dir: Path) -> None:
    """console script（pip/mitmdump 等）的 shebang 可能在项目搬家后仍指向旧路径。"""
    target = "#!" + str(bin_dir / "python3")
    try:
        entries = list(bin_dir.iterdir())
    except OSError:
        return
    for path in entries:
        if path.is_symlink() or not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        first, sep, rest = data.partition(b"\n")
        if not first.startswith(b"#!") or b"python" not in first or not sep:
            continue
        try:
            if first.decode("utf-8", "replace") == target:
                continue
        except Exception:
            continue
        path.write_bytes(target.encode() + b"\n" + rest)
        path.chmod(path.stat().st_mode | 0o111)


def ensure_venv() -> None:
    py = VENV / "bin" / "python3"
    if not py.exists():
        return
    if Path(sys.prefix).resolve() == VENV.resolve():
        return
    _repair_scripts(VENV / "bin")
    os.environ["VIRTUAL_ENV"] = str(VENV)
    os.environ["PATH"] = str(VENV / "bin") + os.pathsep + os.environ.get("PATH", "")
    os.execv(str(py), [str(py), *sys.argv])


ensure_venv()

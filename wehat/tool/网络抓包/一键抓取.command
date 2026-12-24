#!/bin/bash
# 按脚本自身所在位置定位项目，不写死绝对路径；整个项目搬家后仍可直接运行。
DIR="$(cd "$(dirname "$0")" && pwd)" || exit 1
cd "$DIR" || exit 1
VENV="$DIR/.venv"

if [ ! -x "$VENV/bin/python3" ]; then
  echo "找不到 .venv，请先按 README 安装本机 Python 依赖。"
  read -r -p "按回车关闭窗口"
  exit 1
fi

# .venv 里 pip/mitmdump 等启动脚本的 shebang 由 Python 写成绝对路径。
# 项目搬家后，这里自动把它们改指向当前位置，避免 "bad interpreter"。
for f in "$VENV/bin"/*; do
  [ -f "$f" ] || continue
  first="$(head -n 1 "$f" 2>/dev/null)"
  case "$first" in
    '#!'*'/bin/python'*)
      if [ "$first" != "#!$VENV/bin/python3" ]; then
        tmp="$f.tmp.$$"
        { printf '#!%s\n' "$VENV/bin/python3"; tail -n +2 "$f"; } > "$tmp" && chmod +x "$tmp" && mv "$tmp" "$f"
      fi
      ;;
  esac
done

# 直接用相对定位的 venv，不 source activate（activate 里写死了创建时的绝对路径）
export VIRTUAL_ENV="$VENV"
export PATH="$VENV/bin:$PATH"

if [ "$#" -eq 0 ]; then
  PYTHONDONTWRITEBYTECODE=1 python3 -u web_capture.py
else
  python3 wxrun.py "$@"
fi
status=$?
if [ "$status" -ne 0 ] || [ "$#" -ne 0 ]; then
  read -r -p "按回车关闭窗口"
fi
exit "$status"

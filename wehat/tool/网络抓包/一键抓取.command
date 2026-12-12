#!/bin/bash
cd "$(dirname "$0")" || exit 1
source .venv/bin/activate || {
  echo "找不到 .venv，请先按 README 安装本机 Python 依赖。"
  read -r -p "按回车关闭窗口"
  exit 1
}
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

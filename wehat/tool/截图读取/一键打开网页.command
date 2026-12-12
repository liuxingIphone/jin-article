#!/bin/bash
cd "$(dirname "$0")" || exit 1
python="../网络抓包/.venv/bin/python"
if [ ! -x "$python" ]; then
  echo "找不到截图读取所需的 Python 环境 ../网络抓包/.venv"
  read -r -p "按回车关闭窗口"
  exit 1
fi
PYTHONDONTWRITEBYTECODE=1 "$python" -u web_editor.py
status=$?
if [ "$status" -ne 0 ]; then
  read -r -p "按回车关闭窗口"
fi
exit "$status"

#!/bin/bash
# 双击运行：自动进入工具目录、激活 venv、执行一键抓取
cd "$(dirname "$0")" || exit 1
source .venv/bin/activate || {
  echo "✗ 找不到 .venv，请在终端执行：/opt/homebrew/bin/python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  read -n 1 -s -r -p "按任意键关闭…"
  exit 1
}
python3 wxrun.py "$@"
echo
read -n 1 -s -r -p "按任意键关闭窗口…"

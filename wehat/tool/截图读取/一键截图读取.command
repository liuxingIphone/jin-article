#!/bin/bash
# 双击运行：进工具目录、激活 venv，问一句链接和截图，然后跑完整链路（默认写进 wehat 归档）
cd "$(dirname "$0")" || exit 1
source ../网络抓包/.venv/bin/activate || {
  echo "✗ 找不到 ../网络抓包/.venv，先在网络抓包目录建一下："
  echo "  /opt/homebrew/bin/python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  read -n 1 -s -r -p "按任意键关闭…"
  exit 1
}

read -r -p "文章链接（直接回车跳过，就只出留言区）：" URL
read -r -p "留言区长截图（把图片拖进来后回车）：" SHOT

# 拖拽进终端会自动裹一层引号/转义，顺手剥掉
SHOT="${SHOT% }"; SHOT="${SHOT#\'}"; SHOT="${SHOT%\'}"
SHOT="${SHOT#\"}"; SHOT="${SHOT%\"}"
SHOT="${SHOT//\\ / }"

if [ -z "$SHOT" ]; then
  echo "✗ 没给截图路径"
  read -n 1 -s -r -p "按任意键关闭…"
  exit 1
fi

if [ -n "$URL" ]; then
  python3 run.py --url "$URL" --shot "$SHOT"
else
  python3 run.py --shot "$SHOT"
fi

echo
read -n 1 -s -r -p "按任意键关闭窗口…"

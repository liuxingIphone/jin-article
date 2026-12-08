#!/bin/bash
# 双击运行：粘贴一篇微信文章链接，自动保存成本地 HTML 并更新目录
cd "$(dirname "$0")" || exit 1

echo "==============================================="
echo "  添加一篇公众号文章到本地归档"
echo "==============================================="
echo ""
printf "粘贴文章链接（https://mp.weixin.qq.com/s/... ），回车："
read -r URL

if [ -z "$URL" ]; then
  echo "没有输入链接，退出。"
  read -r -p "按回车关闭窗口" _
  exit 1
fi

echo ""
python3 wx2html.py "$URL"
CODE=$?

echo ""
if [ $CODE -eq 0 ]; then
  echo "完成。文件在 articles/ 目录，双击 index.html 可看目录。"
  printf "现在打开这篇文章？(y/n) "
  read -r OPEN
  if [ "$OPEN" = "y" ] || [ "$OPEN" = "Y" ] || [ -z "$OPEN" ]; then
    LAST=$(python3 -c "import json;d=json.load(open('articles.json'));print('articles/'+d[-1]['file'])" 2>/dev/null)
    [ -n "$LAST" ] && open "$LAST"
  fi
else
  echo "转换失败，请把上面的提示发给我。"
fi

echo ""
read -r -p "按回车关闭窗口" _

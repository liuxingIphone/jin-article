# -*- coding: utf-8 -*-
"""入口一：链接取正文 + 手机长截图读留言区 -> 出稿 + 归档。

  python3 run.py --url "https://mp.weixin.qq.com/s/xxxx" --shot ~/Downloads/IMG_3337.JPG

PDF 截图导出走 run_pdf.py（先把 PDF 渲染拼成长图，后面共用同一套链路）。

链路（与「网络抓包」分工一致）：
  正文  ← 只从文章链接取（js_content），不做 OCR
  留言区 ← 只从手机长截图取（行级 OCR + 头像锚点分条），emoji 全弃

产物：
  out/<日期_标题>/            出稿工作区（每次重跑覆盖）
    page.html                 整篇 = 归档模板产物，归档时原样复制
    comments-only.html        只留言区
    comments.json/md          留言结构化数据 / 纯文本
    body.html / body.md       正文（链接来的）
    meta.json                 标题/日期/链接/段落，archive.py 也用
    assets/style.css          从 wehat/html/金渐成/assets 复制，单一来源
    assets/avatars/<日期>/    读者头像（从截图裁，目录名=接口发布时间）
  comments/<日期>_<标题>.json/md     原始快照（同一篇覆盖，只留最新）
  归档（默认开启同名覆盖，--no-archive 关闭）：
    wehat/md/天玑全集/金渐成/[日期]标题.md
    wehat/html/金渐成/日期_标题.html
    wehat/html/金渐成/assets/avatars/<日期>/mNN.jpg
    wehat/html/金渐成/index.html 目录条目 upsert
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE / 'tools'
WECHAT = HERE.parents[1]
HTML_DIR = WECHAT / 'html' / '金渐成'
sys.path.insert(0, str(TOOLS))

import pipeline       # noqa: E402
import time_fix       # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='', help='文章链接（正文从这里取）')
    ap.add_argument('--shot', required=True, help='留言区完整长截图（手机截屏）')
    ap.add_argument('--out', default='', help='出稿目录，默认 out/<日期_标题>')
    ap.add_argument('--title', default='', help='标题，缺省用链接里的')
    ap.add_argument('--account', choices=('金渐成', '天机奇谈'), default='', help='公众号（链接无法识别时手动指定）')
    ap.add_argument('--author', default='', help='署名，缺省用链接里的')
    ap.add_argument('--date', default='', help='日期，缺省用链接里的')
    ap.add_argument('--ip-location', default='', help='手动补录文章 IP 属地')
    ap.add_argument('--no-archive', action='store_true', help='只出稿，不写进 wehat 归档')
    ap.add_argument('--no-doc', action='store_true', help='不同步到腾讯文档《2026年》（默认同步）')
    ap.add_argument('--no-snapshot', action='store_true', help='只出稿，不写 comments/ 快照（试跑用）')
    ap.add_argument('--keep-shot', action='store_true', help='把原截图一并存进 comments/')
    a = ap.parse_args()

    shot = os.path.abspath(os.path.expanduser(a.shot))
    if not os.path.exists(shot):
        sys.exit('截图不存在: ' + shot)

    # ---------- 1. 正文：只走链接 ----------
    print('[1/4] 正文')
    meta = pipeline.fetch_meta(a.url, a.title, a.author, a.date)
    if a.ip_location:
        meta["ip_location"] = a.ip_location
    if a.account:
        detected = meta.get('account')
        if detected and pipeline.resolve_account(meta) != pipeline.resolve_account({'account': a.account}):
            sys.exit('指定公众号与原文公众号不一致')
        meta['account'] = a.account
        if a.author:
            meta['real_author'] = a.author
    account = pipeline.choose_account(meta, legacy=not a.url)
    slug = '%s_%s' % (meta['date'] or 'undated', pipeline.safe_name(meta['title']))
    out_dir = os.path.abspath(os.path.expanduser(a.out or str(HERE / 'out' / slug if account.sync_doc else HERE / 'out' / account.directory / slug)))

    # ---------- 2. 截图 OCR ----------
    print('[2/4] 识别截图文字（分块送 Vision）')
    lines_json = os.path.join(HERE, '.cache', os.path.basename(shot) + '.lines.json')
    os.makedirs(os.path.dirname(lines_json), exist_ok=True)
    if not os.path.exists(lines_json) or os.path.getmtime(lines_json) < os.path.getmtime(shot):
        subprocess.run([sys.executable, str(TOOLS / 'ocr_image.py'), shot, lines_json], check=True)
    print('      %d 行' % len(json.load(open(lines_json))))

    # ---------- 3. 留言区结构化 + 读者头像 ----------
    print('[3/4] 还原留言区（头像锚点分条）')
    av_key = meta['date'] or 'undated'
    data = pipeline.parse_comments.parse(shot, lines_json, out_dir, av_key)
    total = len(data['items']) + sum(len(x['replies']) for x in data['items'])
    print('      主评 %d / 回复 %d / 丢弃 %s'
          % (len(data['items']), total - len(data['items']), data['dropped'] or '无'))

    tstat = time_fix.apply(data, shot, meta.get('title') or '', meta=meta)
    print('      时间 锚点 %s｜接口真值 %d 条 / 估算 %d 条'
          % (data['time_anchor'], tstat['api'], tstat['est']))

    # ---------- 4. 出稿 + 快照 + 归档 ----------
    print('[4/4] 出稿 / 归档')
    pipeline.emit(meta, data, slug, out_dir, HERE, HTML_DIR, HERE / 'assets',
                  source_path=shot, keep_source=a.keep_shot, no_archive=a.no_archive,
                  write_snapshot=not a.no_snapshot, no_doc=a.no_doc)


if __name__ == '__main__':
    main()

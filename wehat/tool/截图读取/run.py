# -*- coding: utf-8 -*-
"""一条命令跑完：链接取正文 + 截图读留言区 -> 出稿 + 归档。

  python3 run.py --url "https://mp.weixin.qq.com/s/xxxx" --shot ~/Downloads/IMG_3337.JPG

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
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE / 'tools'
ASSETS = HERE / 'assets'
WECHAT = HERE.parents[1]
HTML_DIR = WECHAT / 'html' / '金渐成'
sys.path.insert(0, str(TOOLS))

import archive           # noqa: E402
import fetch_body        # noqa: E402
import parse_comments    # noqa: E402
import render_comments   # noqa: E402
import time_fix          # noqa: E402


def safe_name(s, limit=60):
    s = re.sub(r'[\\/:*?"<>|]+', '_', s or '').strip()
    return (s[:limit] or 'untitled')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='', help='文章链接（正文从这里取）')
    ap.add_argument('--shot', required=True, help='留言区完整长截图')
    ap.add_argument('--out', default='', help='出稿目录，默认 out/<日期_标题>')
    ap.add_argument('--title', default='', help='标题，缺省用链接里的')
    ap.add_argument('--author', default='', help='署名，缺省用链接里的')
    ap.add_argument('--date', default='', help='日期，缺省用链接里的')
    ap.add_argument('--no-archive', action='store_true', help='只出稿，不写进 wehat 归档')
    ap.add_argument('--keep-shot', action='store_true', help='把原截图一并存进 comments/')
    a = ap.parse_args()

    shot = os.path.abspath(os.path.expanduser(a.shot))
    if not os.path.exists(shot):
        sys.exit('截图不存在: ' + shot)

    # ---------- 1. 正文：只走链接 ----------
    meta = dict(title=a.title, author=a.author, date=a.date, url=a.url,
                body_html='', paragraphs=[])
    if a.url:
        print('[1/4] 取正文：%s' % a.url)
        try:
            got = fetch_body.fetch(a.url)
            meta.update(title=a.title or got['title'], author=a.author or got['author'],
                        date=a.date or got['date'], body_html=got['body_html'],
                        paragraphs=got['paragraphs'])
            print('      %s | %s %s | %d 段 %d 字'
                  % (meta['title'], meta['author'], meta['date'],
                     len(got['paragraphs']), sum(len(p) for p in got['paragraphs'])))
        except SystemExit as e:
            print('      正文没取到：%s' % e)
            print('      继续跑留言区（正文留空）')
    else:
        print('[1/4] 未给链接，正文留空（只出留言区）')

    slug = '%s_%s' % (meta['date'] or 'undated', safe_name(meta['title']))
    out_dir = os.path.abspath(os.path.expanduser(a.out or str(HERE / 'out' / slug)))
    os.makedirs(out_dir, exist_ok=True)

    # ---------- 2. 截图 OCR ----------
    print('[2/4] 识别截图文字（分块送 Vision）')
    lines_json = os.path.join(HERE, '.cache', os.path.basename(shot) + '.lines.json')
    os.makedirs(os.path.dirname(lines_json), exist_ok=True)
    if not os.path.exists(lines_json) or os.path.getmtime(lines_json) < os.path.getmtime(shot):
        subprocess.run([sys.executable, str(TOOLS / 'ocr_image.py'), shot, lines_json], check=True)
    print('      %d 行' % len(json.load(open(lines_json))))

    # ---------- 3. 留言区结构化 + 读者头像 ----------
    print('[3/4] 还原留言区（头像锚点分条）')
    # 头像目录按文章日期分：assets/avatars/<日期>/mNN.jpg
    av_key = meta['date'] or 'undated'
    data = parse_comments.parse(shot, lines_json, out_dir, av_key)
    total = len(data['items']) + sum(len(x['replies']) for x in data['items'])
    print('      主评 %d / 回复 %d / 丢弃 %s'
          % (len(data['items']), total - len(data['items']), data['dropped'] or '无'))

    # 时间：截图只有「6小时前」，换成和现有 md 一致的绝对时间（快照有真值就用真值）
    tstat = time_fix.apply(data, shot, meta.get('title') or '')
    print('      时间 锚点 %s｜接口真值 %d 条 / 估算 %d 条'
          % (data['time_anchor'], tstat['api'], tstat['est']))

    # ---------- 4. 出稿 ----------
    print('[4/4] 出稿')
    if meta.get('body_html'):
        with open(os.path.join(out_dir, 'body.html'), 'w', encoding='utf-8') as f:
            f.write(meta['body_html'])
        with open(os.path.join(out_dir, 'body.md'), 'w', encoding='utf-8') as f:
            f.write(fetch_body.to_markdown(meta))
    with open(os.path.join(out_dir, 'comments.json'), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    with open(os.path.join(out_dir, 'comments.md'), 'w', encoding='utf-8') as f:
        f.write(parse_comments.to_markdown(data))
    with open(os.path.join(out_dir, 'meta.json'), 'w', encoding='utf-8') as f:
        json.dump({k: meta.get(k) for k in ('title', 'author', 'date', 'url', 'paragraphs')},
                  f, ensure_ascii=False, indent=1)

    # 样式与固定头像：优先用归档目录那一份，保证两边同一来源；缺失时退回工具自带
    dst_assets = os.path.join(out_dir, 'assets')
    os.makedirs(dst_assets, exist_ok=True)
    for name in ('style.css', 'author_avatar.jpg', 'default_avatar.svg'):
        src = HTML_DIR / 'assets' / name
        if not src.exists():
            src = ASSETS / name
        if src.exists():
            shutil.copy2(src, os.path.join(dst_assets, name))

    r = render_comments.render(meta, data, out_dir)

    # 原始快照：与网络抓包 comments/ 同规格；按文章名覆盖，同一篇只留最新一份
    snap_dir = HERE / 'comments'
    stem = slug if meta.get('title') else ''
    if stem:
        snap_dir.mkdir(parents=True, exist_ok=True)
        snap = dict(data, fetched_at=time.strftime('%Y-%m-%d %H:%M:%S'))
        with open(snap_dir / (stem + '.json'), 'w', encoding='utf-8') as f:
            json.dump(snap, f, ensure_ascii=False, indent=1)
        shutil.copy2(os.path.join(out_dir, 'comments.md'), snap_dir / (stem + '.md'))
        if a.keep_shot:
            shutil.copy2(shot, snap_dir / (stem + os.path.splitext(shot)[1].lower()))

    print('\n完成：留言 %d 条（主评 %d / 回复 %d）' % (r['total'], r['main'], r['rep']))
    print('  整篇      %s' % r['page'])
    print('  只留言区  %s' % r['comments_only'])
    if stem:
        print('  快照      %s' % (snap_dir / stem))
    else:
        print('  快照      未写（没拿到标题，无法命名）')

    # ---------- 5. 归档 ----------
    if a.no_archive:
        print('  （--no-archive，未写入归档）')
        return
    res = archive.archive(meta, data, slug, out_dir)
    if not res.get('ok'):
        print('  归档失败：%s' % res['reason'])
    else:
        if res.get('overwritten'):
            print('  归档覆盖 %s' % '、'.join(res['overwritten']))
        print('  归档 md   %s' % res['md'])
        print('  归档 html %s' % res['html'])
        print('  头像 %d 张 → %s' % (res['avatars'], res['avatar_dir']))


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""入口二：链接取正文 + PDF（截图导出）读留言区 -> 出稿 + 归档。

  python3 run_pdf.py --url "https://mp.weixin.qq.com/s/xxxx" --pdf ~/Downloads/文章.pdf

和 run.py 的分工：
  正文一样只从链接取；差别只在「留言区怎么变成一张可 OCR 的长图」——
  PDF 是分页的截图导出，要先 300DPI 渲染、挑出含「留言 N」的页、裁掉正文、
  拼成长图，再按 PDF 的列距做标定，并修掉被 OCR 拆散的「昵称/地区+时间」行。
  拿到 data 之后，出稿/快照/归档全走 tools/pipeline.py，与截图链共用。

为什么 300DPI：实测 150DPI 会把「波澜 北京 5小时前」这类整行漏掉，300DPI 才齐。

标定参数（--left-crop / --main-x / --reply-av-x 等）来自 2026-12-11《药不能停~》
在 2479px 宽、300DPI 渲染页上的实测；不同版式可用参数覆盖，不必改代码。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE / 'tools'
WECHAT = HERE.parents[1]
HTML_DIR = WECHAT / 'html' / '金渐成'
CACHE = HERE / '.cache' / 'pdf'
sys.path.insert(0, str(TOOLS))

import parse_comments  # noqa: E402
import pipeline        # noqa: E402
import time_fix        # noqa: E402

# 「地区 N小时前」被 OCR 拆出的碎片
SPLIT_LOC_RE = re.compile(r'^[一-龥]{2,4}\s*\d+\s*(小时|分钟|天)前$')


def find_renderer(explicit=''):
    """找 PDF→PNG 的渲染器。优先显式路径，其次环境变量，最后常见安装位置。"""
    cands = [explicit, os.environ.get('WORKBUDDY_PDF_RENDER', '')]
    root = Path('/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/resources'
                '/plugins/workbuddy-builtin/skills/workbuddy-pdf/scripts/run.sh')
    cands.append(str(root))
    for c in cands:
        if c and Path(c).is_file():
            return c
    sys.exit('找不到 PDF 渲染器。用 --render-tool 指定，或设 WORKBUDDY_PDF_RENDER。')


def render_pages(pdf, work, renderer, dpi):
    """PDF 逐页渲染成 PNG 到 work/pages。按 PDF mtime 缓存。"""
    pages = work / 'pages'
    stamp = work / 'render.stamp'
    pdf_m = os.path.getmtime(pdf)
    if pages.is_dir() and stamp.exists() and float(stamp.read_text() or 0) >= pdf_m:
        got = sorted(pages.glob('page-*.png'))
        if got:
            return got
    if pages.exists():
        shutil.rmtree(pages)
    pages.mkdir(parents=True)
    subprocess.run(['sh', renderer, pdf, str(pages), '-f', 'png', '--dpi', str(dpi)],
                   check=True)
    got = sorted(pages.glob('page-*.png'))
    if not got:
        sys.exit('PDF 渲染没有产出页面：%s' % pdf)
    stamp.write_text(str(pdf_m))
    return got


def find_comment_start(pages, work):
    """找「留言 N」标题所在页和 y（逐页 OCR 一次，结果进缓存）。"""
    for idx in range(len(pages) - 1, -1, -1):
        page = pages[idx]
        jf = work / (page.stem + '.lines.json')
        if not jf.exists() or os.path.getmtime(jf) < os.path.getmtime(page):
            subprocess.run([sys.executable, str(TOOLS / 'ocr_image.py'), str(page), str(jf)],
                           check=True, stderr=subprocess.DEVNULL)
        lines = json.load(open(jf, encoding='utf-8'))
        for r in lines:
            if parse_comments.COMMENT_HEADER_RE.fullmatch(r['text']):
                return idx, r['y']
    sys.exit('所有页都没找到「留言 N」标题行；可能是文字版 PDF 或需要更高 DPI。')


def stitch(pages, start_idx, start_y, lead=60):
    """从留言标题页的标题上方 lead 像素开始，拼到最后页，返回长图。

    lead=60 对齐 2026-12-11 手工链路。关键：**先拼长图再整图 OCR**，
    不能拿逐页 OCR 的行拼——Vision 分块边界不同，同一段字会识别成不同结果
    （实测「盈利/留」「微软/微软？」就是这么差的）。逐页 OCR 只用来定位标题页。
    """
    from PIL import Image
    parts = []
    for idx in range(start_idx, len(pages)):
        page = pages[idx]
        im = Image.open(page).convert('RGB')
        top = max(0, int(start_y) - lead) if idx == start_idx else 0
        parts.append(im.crop((0, top, im.width, im.height)))
    W = max(p.width for p in parts)
    H = sum(p.height for p in parts)
    canvas = Image.new('RGB', (W, H), 'white')
    y = 0
    for p in parts:
        canvas.paste(p, (0, y))
        y += p.height
    return canvas


def fix_author_x(lines, main_x, pad=13):
    """作者回复头部带绿色小图标，OCR 把图标算进 x，会和主评昵称同列；推到分栏右侧。"""
    n = 0
    for r in lines:
        if '作者' in r['text'] and re.search(r'\d+\s*(小时|分钟|天)前|昨天|刚刚', r['text']):
            if r['x'] < main_x + pad:
                r['x'] = main_x + pad
                n += 1
    return n


def fix_split_lines(lines):
    """OCR 常把「Dexter Hou...」和「美国 5小时前」拆成两行；把后者并回前者。"""
    fixed, drop = [], set()
    for i, r in enumerate(lines):
        if SPLIT_LOC_RE.match(r['text'].strip()) and r['x'] > 400:
            near = [q for j, q in enumerate(lines)
                    if j != i and j not in drop and abs(q['y'] - r['y']) < 40
                    and q['x'] < 400 and not re.search(r'\d+\s*(小时|分钟|天)前', q['text'])]
            if near:
                q = min(near, key=lambda z: abs(z['y'] - r['y']))
                q['text'] = q['text'] + ' ' + r['text']
                drop.add(i)
    return [r for i, r in enumerate(lines) if i not in drop], len(drop)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--url', default='', help='文章链接（正文从这里取）')
    ap.add_argument('--pdf', required=True, help='留言区 PDF（截图导出的）')
    ap.add_argument('--dpi', type=int, default=300, help='渲染 DPI，默认 300（150 会漏行）')
    ap.add_argument('--lead', type=int, default=60, help='从留言标题上方多少像素开始拼图（默认 60）')
    ap.add_argument('--render-tool', default='', help='PDF→PNG 渲染脚本路径')
    ap.add_argument('--left-crop', type=int, default=160, help='左侧裁掉多少像素（标题行对齐）')
    ap.add_argument('--main-x', type=int, default=335, help='主评/回复分栏的 x 阈值')
    ap.add_argument('--reply-av-x', default='270,345', help='读者回复头像的 x 区间')
    ap.add_argument('--reply-av-min', type=int, default=50, help='回复头像最小直径')
    ap.add_argument('--anchor-h', default='60,104', help='头像锚点高度区间')
    ap.add_argument('--out', default='', help='出稿目录，默认 out/<日期_标题>')
    ap.add_argument('--title', default='', help='标题，缺省用链接里的')
    ap.add_argument('--account', choices=('金渐成', '天机奇谈'), default='', help='公众号（链接无法识别时手动指定）')
    ap.add_argument('--author', default='', help='署名，缺省用链接里的')
    ap.add_argument('--date', default='', help='日期，缺省用链接里的')
    ap.add_argument('--ip-location', default='', help='手动补录文章 IP 属地')
    ap.add_argument('--no-archive', action='store_true', help='只出稿，不写进 wehat 归档')
    ap.add_argument('--no-doc', action='store_true', help='不同步到腾讯文档《2026年》（默认同步）')
    ap.add_argument('--no-snapshot', action='store_true', help='只出稿，不写 comments/ 快照（试跑用）')
    ap.add_argument('--keep-pdf', action='store_true', help='把原 PDF 一并存进 comments/')
    a = ap.parse_args()

    pdf = os.path.abspath(os.path.expanduser(a.pdf))
    if not os.path.exists(pdf):
        sys.exit('PDF 不存在: ' + pdf)
    renderer = find_renderer(a.render_tool)
    CACHE.mkdir(parents=True, exist_ok=True)

    # ---------- 1. 正文：只走链接 ----------
    print('[1/5] 正文')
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

    # ---------- 2. PDF 渲染 + 定位留言页 ----------
    print('[2/5] PDF 渲染 %dDPI，定位留言页' % a.dpi)
    pages = render_pages(pdf, CACHE, renderer, a.dpi)
    # OCR 结果写到 CACHE（stitch 也要读），find_comment_start 共用同一份
    start_idx, start_y = find_comment_start(pages, CACHE)
    print('      共 %d 页，留言从第 %d 页 y=%d 开始' % (len(pages), start_idx + 1, int(start_y)))

    # ---------- 3. 拼长图 + 行校正 + 结构化 ----------
    print('[3/5] 拼接长图 + 整图 OCR + 还原留言区')
    canvas = stitch(pages, start_idx, start_y, lead=a.lead)
    full_png = CACHE / (Path(pdf).stem + '_full.png')     # 左裁前，OCR 在这张图上做
    canvas.save(full_png)
    raw_json = CACHE / (Path(pdf).stem + '_raw.lines.json')
    subprocess.run([sys.executable, str(TOOLS / 'ocr_image.py'), str(full_png), str(raw_json)],
                   check=True, stderr=subprocess.DEVNULL)
    lines = json.load(open(raw_json, encoding='utf-8'))
    if a.left_crop:
        canvas = canvas.crop((a.left_crop, 0, canvas.width, canvas.height))
        for r in lines:
            r['x'] = int(r['x']) - a.left_crop
    na = fix_author_x(lines, a.main_x)      # 作者绿标推回回复列（在左裁后的坐标上）
    lines, nd = fix_split_lines(lines)
    stitched = CACHE / (Path(pdf).stem + '_stitched.png')
    st_json = CACHE / (Path(pdf).stem + '_lines.json')
    canvas.save(stitched)
    json.dump(lines, open(st_json, 'w', encoding='utf-8'), ensure_ascii=False)

    av_key = meta['date'] or 'undated'
    rx = [int(v) for v in a.reply_av_x.split(',')]
    ah = [int(v) for v in a.anchor_h.split(',')]
    data = parse_comments.parse(
        str(stitched), str(st_json), out_dir, av_key,
        main_x=a.main_x,
        calib=dict(h_range=tuple(ah), mask_kind='ink', band_frac=0.12, scan_frac=0.11),
        reply_av_x=tuple(rx), reply_av_min=a.reply_av_min)
    total = len(data['items']) + sum(len(x['replies']) for x in data['items'])
    print('      主评 %d / 回复 %d / 丢弃 %s / 并回拆行 %d / 作者列校正 %d'
          % (len(data['items']), total - len(data['items']), data['dropped'] or '无', nd, na))

    # ---------- 4. 时间：PDF 落盘时刻作锚点，早于文章发布时间的夹到发布时间 ----------
    print('[4/5] 评论时间')
    tstat = time_fix.apply(data, pdf, meta.get('title') or '', meta=meta)
    # 优先接口的秒级发布时间（var ct）；拿不到时退回日期当天 00:00
    publish = meta.get('publish_at') or ((a.date or meta['date']) + ' 00:00:00'
                                         if (a.date or meta['date']) else '')
    clamped = 0
    if publish:
        floor = publish
        for it in data['items']:
            for head in [it] + it['replies']:
                if head.get('time_source') == 'est' and head.get('time_abs') \
                        and head['time_abs'] < floor:
                    head['time_abs'], clamped = floor, clamped + 1
    print('      锚点 %s｜接口真值 %d / 估算 %d / 早于发布夹回 %d'
          % (data['time_anchor'], tstat['api'], tstat['est'], clamped))

    # ---------- 5. 出稿 + 快照 + 归档 ----------
    print('[5/5] 出稿 / 归档')
    pipeline.emit(meta, data, slug, out_dir, HERE, HTML_DIR, HERE / 'assets',
                  source_path=pdf, keep_source=a.keep_pdf, no_archive=a.no_archive,
                  write_snapshot=not a.no_snapshot, no_doc=a.no_doc)


if __name__ == '__main__':
    main()

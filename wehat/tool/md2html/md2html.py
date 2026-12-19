#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 wehat 导出的文章 md 转成静态 html 文章页（复用 html/金渐成 的模板与样式）。

用法：
    # 批量：转换整个目录，已有同名 html 的自动跳过，只补缺的
    python3 md2html.py                     # 用默认目录（脚本位置往上两级）
    python3 md2html.py --batch [md目录] [html目录]

    # 单篇
    python3 md2html.py "<文章.md>" "<输出目录>" [--out-name 名字.html]

默认目录：
    md   = <wehat>/md/天玑全集/金渐成
    html = <wehat>/html/金渐成

输出命名：{日期}_{md 一级标题}.html，与手工归档一致；同日期同标题的重复 md
按文件大小降序，大的占正式名，其余加 _2/_3 后缀，不互相覆盖。
"""
import re
import os
import sys
import html as htmlmod
from pathlib import Path

BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEF_MD = os.path.join(BASE, 'md', '天玑全集', '金渐成')
DEF_OUT = os.path.join(BASE, 'html', '金渐成')
sys.path.insert(0, os.path.join(BASE, 'tool', 'common'))
from accounts import ACCOUNTS, SHARED_HTML
from ip_location import markdown_location, location_html

TS_RE = r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}'
HDR_RE = re.compile(r'^(?P<head>.+?)' + TS_RE + r'(?P<likes>\d*)\s*$')
IMG_RE = re.compile(r'!\[[^\]]*\]\(([^)\s]+)\)')
LINK_RE = re.compile(r'\[([^\]]*)\]\(([^)\s]+)\)')
BOLD_RE = re.compile(r'\*\*(.+?)\*\*')

# 常见地区（用于从「昵称+地区」里切出地区，长的优先）
LOCS = [
    '中国香港', '中国澳门', '中国台湾', '内蒙古', '黑龙江',
    '北京', '天津', '上海', '重庆', '河北', '山西', '辽宁', '吉林', '江苏',
    '浙江', '安徽', '福建', '江西', '山东', '河南', '湖北', '湖南', '广东',
    '海南', '四川', '贵州', '云南', '陕西', '甘肃', '青海', '台湾', '香港', '澳门',
    '广西', '西藏', '宁夏', '新疆',
    '美国', '日本', '英国', '法国', '德国', '加拿大', '澳大利亚', '新西兰',
    '新加坡', '马来西亚', '泰国', '越南', '韩国', '意大利', '西班牙', '荷兰',
    '瑞士', '瑞典', '挪威', '丹麦', '芬兰', '俄罗斯', '印度', '巴西', '阿联酋',
    '爱尔兰', '葡萄牙', '奥地利', '比利时', '以色列', '土耳其', '墨西哥',
]
LOCS.sort(key=len, reverse=True)

LIKE_SVG = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10.5v9M7 10.5l3.2-6.1c'
            '.3-.6 1-.9 1.6-.6.9.4 1.3 1.5.9 2.4L11.8 9h5.6c1.1 0 1.9 1 1.7 2.1l-1.1 6.2'
            'c-.2 1-1 1.7-2 1.7H7"/><path d="M3.6 10.5h3.4v7.7H3.6z"/></svg>')


def esc(s):
    return htmlmod.escape(s, quote=False)


def inline(text):
    """行内 markdown → html（先转义，再还原语法）"""
    t = esc(text)
    t = t.replace('\\[', '[').replace('\\]', ']')
    t = IMG_RE.sub(lambda m: '<img src="%s" alt="">' % m.group(1), t)
    t = LINK_RE.sub(lambda m: '<a href="%s">%s</a>' % (m.group(2), m.group(1)), t)
    t = BOLD_RE.sub(lambda m: '<strong>%s</strong>' % m.group(1), t)
    return t


def is_comment_head(line):
    return bool(HDR_RE.match(line.strip()))


def parse_head(line):
    """昵称+地区+时间+赞 → dict"""
    m = HDR_RE.match(line.strip())
    head, likes = m.group('head').strip(), m.group('likes')
    author = head.endswith('作者')
    if author:
        head = head[:-2].strip()
    loc = ''
    for cand in LOCS:
        if head.endswith(cand) and len(head) > len(cand):
            loc, head = cand, head[:-len(cand)]
            break
    return {
        'name': head.strip(),
        'loc': loc,
        'time': re.search(TS_RE, line).group(0),
        'likes': likes,
        'author': author,
    }


def blocks_to_html(lines):
    """正文：空行分段 → <section><span leaf="">…</span></section>"""
    out, buf = [], []

    def flush():
        if not buf:
            return
        block = '\n'.join(buf).strip()
        buf.clear()
        if not block:
            return
        if re.fullmatch(r'!\[[^\]]*\]\([^)\s]+\)', block):
            out.append('<section><img src="%s" alt=""></section>'
                       % IMG_RE.match(block).group(1))
        elif block.startswith('### '):
            out.append('<section><h3>%s</h3></section>' % inline(block[4:].strip()))
        elif block.startswith('## '):
            out.append('<section><h2>%s</h2></section>' % inline(block[3:].strip()))
        elif re.fullmatch(r'-{3,}', block):
            out.append('<section><hr></section>')
        elif all(re.match(r'^[-*] ', l) for l in block.split('\n')):
            items = ''.join('<li>%s</li>' % inline(l[2:].strip())
                            for l in block.split('\n'))
            out.append('<section><ul>%s</ul></section>' % items)
        else:
            out.append('<section><span leaf="">%s</span></section>' % inline(block))

    for line in lines:
        if line.strip() == '':
            flush()
        else:
            buf.append(line.rstrip())
    flush()

    spacer = '<section><span leaf=""><br/></span></section>'
    return spacer.join(out)


def render_comment(c):
    cls = 'cm cm-reply' if (c['author'] or c['text'].startswith('回复 ')) else 'cm'
    avatar = 'assets/author_avatar.jpg' if c['author'] else 'assets/default_avatar.svg'
    head = ['<span class="cm-name">%s</span>' % esc(c['name'])]
    if c['author']:
        head.append('<span class="cm-badge">作者</span>')
    if c['loc']:
        head.append('<span class="cm-loc">%s</span>' % esc(c['loc']))
    if c['time']:
        head.append('<span class="cm-time">%s</span>' % c['time'][:16])
    if c['likes']:
        head.append('<span class="cm-like">%s<span>%s</span></span>'
                    % (LIKE_SVG, c['likes']))
    text = inline(c['text'])
    m = re.match(r'^(回复\s+[^:：]{1,30}[:：])', text)
    if m:
        text = '<span class="cm-at">%s</span>%s' % (m.group(1), text[m.end():])
    return ('<div class="%s"><img class="cm-avatar" src="%s" alt=""><div class="cm-main">'
            '<div class="cm-head">%s</div><div class="cm-text">%s</div></div></div>'
            % (cls, avatar, ''.join(head), text))


def guess_from_name(md_path):
    """文件名 [YYYY-MM-DD]标题.md → (日期, 标题)"""
    base = os.path.basename(md_path)
    m = re.match(r'\[(\d{4}-\d{2}-\d{2})\](.+)\.md$', base)
    if m:
        return m.group(1), m.group(2)
    return '', os.path.splitext(base)[0]


def target_name(md_path):
    """输出文件名：优先用 md 里的一级标题（与手工归档命名一致），无标题则用文件名"""
    date, fn_title = guess_from_name(md_path)
    title = ''
    try:
        with open(md_path, encoding='utf-8') as f:
            for l in f.read(2000).split('\n'):
                if l.startswith('# '):
                    title = l[2:].strip()
                    break
    except Exception:
        pass
    return '%s_%s.html' % (date or 'undated', re.sub(r'[/:]', '_', title or fn_title))


def convert(md_path, out_dir, out_name=None, quiet=False):
    with open(md_path, encoding='utf-8') as f:
        lines = f.read().replace('\r\n', '\n').split('\n')

    title = ''
    for l in lines:
        if l.startswith('# '):
            title = l[2:].strip()
            break
    fn_date, fn_title = guess_from_name(md_path)
    if not title:
        title = fn_title

    # 原文地址
    url = ''
    src_idx = -1
    for i, l in enumerate(lines):
        if '原文地址' in l:
            m = re.search(r'https?://[^\s\)\]]+', l)
            if m:
                url = m.group(0).replace('\\', '')
                src_idx = i
            break

    # 清单式头部（- 日期：/- 公众号：/- 原文：）
    date, account, author_name = '', '天玑', '金渐成'
    list_style = any(l.startswith('- 日期：') for l in lines[:15])
    if list_style:
        for i, l in enumerate(lines[:15]):
            if l.startswith('- 日期：'):
                dm = re.search(r'(\d{4}-\d{2}-\d{2})', l)
                date = dm.group(1) if dm else ''
            elif l.startswith('- 公众号：'):
                raw = l.split('：', 1)[1].strip()
                mm = re.match(r'^(.+?)（(.+?)）$', raw)
                if mm:
                    author_name, account = mm.group(1), mm.group(2)
                else:
                    author_name = raw
            elif l.startswith('- 原文'):
                m = re.search(r'https?://[^\s\)\]]+', l)
                if m:
                    url = m.group(0)
                    src_idx = i
    # meta 行：原文地址上一行的非空行
    elif src_idx > 0:
        for j in range(src_idx - 1, -1, -1):
            if lines[j].strip():
                meta = lines[j].strip()
                dm = re.search(r'(\d{4}-\d{2}-\d{2})', meta)
                if dm:
                    date = dm.group(1)
                toks = [t for t in re.split(r'\s+', meta.split(date)[0])
                        if t and t not in ('原创', 'undefined')]
                if len(toks) >= 2:
                    account, author_name = toks[0], toks[-1]
                elif toks:
                    author_name = toks[0]
                break

    # 正文结束位置：第一个评论头 或 ## 评论区
    body_start = src_idx + 1 if src_idx >= 0 else 0
    if not date:
        date = fn_date
    # 跳过正文开头空行与紧随头部的分隔线
    while body_start < len(lines) and not lines[body_start].strip():
        body_start += 1
    if body_start < len(lines) and re.fullmatch(r'-{3,}', lines[body_start].strip()):
        body_start += 1
    cm_start = len(lines)
    for i in range(body_start, len(lines)):
        s = lines[i].strip()
        if is_comment_head(s) or s in ('## 评论区', '## 留言'):
            cm_start = i
            break

    body_html = blocks_to_html(lines[body_start:cm_start])

    # 评论：头行 + 后续文本（直到下一个头行）
    comments = []
    cur = None
    for i in range(cm_start, len(lines)):
        s = lines[i].strip()
        if not s:
            continue
        if is_comment_head(s):
            if cur:
                cur['text'] = '\n'.join(cur.pop('_buf')).strip()
                comments.append(cur)
            cur = parse_head(s)
            cur['_buf'] = []
        elif cur is not None:
            cur['_buf'].append(s)
    if cur:
        cur['text'] = '\n'.join(cur.pop('_buf')).strip()
        comments.append(cur)

    cm_html = '\n'.join(render_comment(c) for c in comments)

    for config in ACCOUNTS:
        if Path(md_path).parent.name == config.directory and config.directory != "金渐成":
            account = config.name
            author_name = config.author
        if Path(out_dir).resolve() == config.html_dir.resolve():
            config.prepare_assets()
    os.makedirs(out_dir, exist_ok=True)
    tpl_path = str(SHARED_HTML / "template" / "article.html")
    if os.path.exists(tpl_path):
        with open(tpl_path, encoding='utf-8') as f:
            tpl = f.read()
    else:
        tpl = ('<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
               '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
               '<title>__TITLE__</title>\n<link rel="stylesheet" href="assets/style.css">\n'
               '</head>\n<body>\n<article class="page">\n  <h1 class="article-title">__TITLE__</h1>\n'
               '  <div class="article-meta"><span class="meta-account">__ACCOUNT__</span>　__AUTHOR__　__DATE____IP_LOCATION__</div>\n'
               '  <div class="article-source">原文：<a href="__URL__">__URL__</a></div>\n'
               '  <div class="article-content">__BODY__</div>\n  <section class="comments">\n'
               '    <h2 class="cm-title">留言 <span>__TOTAL__</span></h2>\n__COMMENTS__\n  </section>\n'
               '</article>\n</body>\n</html>\n')

    out = (tpl.replace('__TITLE__', esc(title))
              .replace('__DATE__', date)
              .replace('__IP_LOCATION__', location_html(markdown_location('\n'.join(lines))))
              .replace('__URL__', url)
              .replace('__BODY__', body_html)
              .replace('__TOTAL__', str(len(comments)))
              .replace('__COMMENT_STATUS__', '')
              .replace('__COMMENTS__', cm_html))
    if '__ACCOUNT__' in out:
        out = out.replace('__ACCOUNT__', esc(account)).replace('__AUTHOR__', esc(author_name))

    # 没有留言时整块去掉，避免出现「留言 0」
    if not cm_html.strip():
        out = re.sub(r'\n\s*<section class="comments">.*?</section>\n', '\n', out, flags=re.S)

    if not out_name:
        safe_title = re.sub(r'[/:]', '_', title)
        out_name = '%s_%s.html' % (date or fn_date or 'undated', safe_title)
    out_path = os.path.join(out_dir, out_name)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(out)

    if not quiet:
        print('标题:', title)
        print('日期:', date, '| 账号:', account, '| 作者:', author_name)
        print('原文:', url or '(无)')
        print('正文段落数:', body_html.count('<section>'))
        print('评论条数:', len(comments), '（其中作者回复',
              sum(1 for c in comments if c['author']), '条）')
        print('输出:', out_path)
    return out_path


def batch(md_dir, out_dir):
    import glob
    files = sorted(glob.glob(os.path.join(md_dir, '*.md')),
                   key=lambda p: (-os.path.getsize(p), p))  # 大的先占正式名
    added, skipped, failed = 0, 0, []
    claimed = set()
    for p in files:
        target = target_name(p)
        if target in claimed:  # 同日期同标题：加 _2/_3 后缀，避免互相覆盖
            stem = target[:-5]
            i = 2
            while '%s_%d.html' % (stem, i) in claimed:
                i += 1
            target = '%s_%d.html' % (stem, i)
        claimed.add(target)
        if os.path.exists(os.path.join(out_dir, target)):
            skipped += 1
            continue
        try:
            convert(p, out_dir, target, quiet=True)
            added += 1
        except Exception as e:
            failed.append((os.path.basename(p), repr(e)[:80]))
    print('完成：新增 %d 篇 / 跳过（已有）%d 篇 / 失败 %d 篇，共扫描 %d 篇'
          % (added, skipped, len(failed), len(files)))
    for name, why in failed[:20]:
        print('  失败:', name, '->', why)


if __name__ == '__main__':
    args = sys.argv[1:]
    if not args or args[0] in ('-h', '--help'):
        print(__doc__)
        if not args:
            batch(DEF_MD, DEF_OUT)
        sys.exit(0)
    if args[0] == '--batch':
        md_dir = args[1] if len(args) > 1 else DEF_MD
        inferred = next((config.html_dir for config in ACCOUNTS if Path(md_dir).name == config.directory), DEF_OUT)
        out_dir = args[2] if len(args) > 2 else str(inferred)
        batch(md_dir, out_dir)
        sys.exit(0)
    name = None
    if '--out-name' in args:
        k = args.index('--out-name')
        name = args[k + 1]
        args = args[:k]
    if len(args) < 2:
        print(__doc__)
        sys.exit(1)
    convert(args[0], args[1], name)

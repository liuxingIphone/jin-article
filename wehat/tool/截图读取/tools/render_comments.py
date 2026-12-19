# -*- coding: utf-8 -*-
"""S3 出稿：留言结构化数据 -> 文章页 HTML。

不再自己写一套 CSS/模板，直接套归档用的 `wehat/html/金渐成/template/article.html` +
`assets/style.css`：截图链和抓包链产出**同一套标记**（cm-*），归档时页面文件原样复制即可。
留言区数值是 2026-12-07 按真实截图取色取尺寸标定的（见 style.css 注释）。

头像一律走相对路径 `assets/avatars/<日期>/mNN.jpg`（读者）、`assets/author_avatar.jpg`（作者），
不加 loading="lazy"——预览面板/iframe 里原生懒加载不触发，会一直是灰圆。
"""
import argparse
import html
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent            # 截图读取/tools
TOOL = HERE.parent                                # 截图读取
WECHAT = TOOL.parents[1]                          # wehat/
HTML_DIR = WECHAT / 'html' / '金渐成'
ARTICLE_TPL = HTML_DIR / 'template' / 'article.html'
sys.path.insert(0, str(WECHAT / 'tool' / 'common'))
from accounts import resolve_account
from ip_location import location_html

AUTHOR_AVATAR = 'assets/author_avatar.jpg'
DEFAULT_AVATAR = 'assets/default_avatar.svg'

THUMB = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10.5v9M7 10.5l3.2-6.1c.3-.6 1-.9 1.6-.6'
         '.9.4 1.3 1.5.9 2.4L11.8 9h5.6c1.1 0 1.9 1 1.7 2.1l-1.1 6.2c-.2 1-1 1.7-2 1.7H7"/>'
         '<path d="M3.6 10.5h3.4v7.7H3.6z"/></svg>')


def esc(s, quote=True):
    return html.escape(s or '', quote=quote)


def head_html(it, is_author=False):
    p = ['<div class="cm-head"><span class="cm-name">%s</span>' % esc(it.get('nick'))]
    if is_author or it.get('is_author'):
        p.append('<span class="cm-badge">作者</span>')
    if it.get('loc'):
        p.append('<span class="cm-loc">%s</span>' % esc(it['loc']))
    if it.get('time'):
        p.append('<span class="cm-time">%s</span>' % esc(it['time']))
    if it.get('like'):
        p.append('<span class="cm-like">%s<span>%s</span></span>' % (THUMB, esc(it['like'])))
    p.append('</div>')
    return ''.join(p)


def block(it, avatar, is_author=False, indent=False):
    cls = 'cm cm-reply' if indent else 'cm'
    body = '<div class="cm-text">%s%s</div>' % (
        ('<span class="cm-at">回复 %s：</span>' % esc(it['reply_to'])) if it.get('reply_to') else '',
        esc(it.get('text')))
    return ('<div class="%s"><img class="cm-avatar" src="%s" alt="">'
            '<div class="cm-main">%s%s</div></div>'
            % (cls, esc(avatar), head_html(it, is_author), body))


def build_section(data):
    """只返回留言条目；「留言 N」标题由模板（整篇）或调用方（只留言区）给，避免出现两次。"""
    parts = []
    for it in data['items']:
        av = AUTHOR_AVATAR if it.get('is_author') else (it.get('avatar') or DEFAULT_AVATAR)
        parts.append(block(it, av))
        for r in it['replies']:
            rav = AUTHOR_AVATAR if r.get('is_author') else (r.get('avatar') or av)
            parts.append(block(r, rav, indent=True))
    total = len(data['items']) + sum(len(x['replies']) for x in data['items'])
    return '\n'.join(parts), total


def title_html(total):
    return '<h2 class="cm-title">留言 <span>%d</span></h2>' % total


def fill(tpl_text, mapping):
    for k, v in mapping.items():
        tpl_text = tpl_text.replace('__%s__' % k, v)
    return tpl_text


def render(meta, data, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    section, total = build_section(data)
    n_main = len(data['items'])
    title = meta.get('title') or '留言区'
    account = resolve_account(meta, legacy=True)
    name, author = account.attribution(meta)

    # ---------- 整篇：直接套归档模板，归档时原样复制 ----------
    page = fill(ARTICLE_TPL.read_text(encoding='utf-8'), {
        'TITLE': esc(title), 'DATE': esc(meta.get('date')),
        'ACCOUNT': esc(name), 'AUTHOR': esc(author),
        'IP_LOCATION': location_html(meta.get('ip_location')),
        'BODY': meta.get('body_html') or '', 'URL': esc(meta.get('url')),
        'TOTAL': str(total), 'COMMENTS': section,
        'COMMENT_STATUS': '（未取得留言）' if data.get('comment_warning') and not total else '',
    })
    page_path = os.path.join(out_dir, 'page.html')
    with open(page_path, 'w', encoding='utf-8') as f:
        f.write(page)

    # ---------- 只留言区：便于单独核对 ----------
    foot = ('<div class="page-foot">正文取自文章链接的原始 HTML；留言区文字与读者头像取自手机长截图'
            '（行级 OCR + 头像锚点切分），未做人工改写。表情符号按约定全部省略，'
            '留言时间为截图里的相对时间。</div>')
    if data.get('source') == 'network':
        foot = '<div class="page-foot">留言来自微信接口，可在归档前编辑。</div>'
    only = ('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>%s · 留言区</title><link rel="stylesheet" href="assets/style.css">'
            '</head><body><article class="page"><section class="comments">%s%s</section>%s'
            '</article></body></html>' % (esc(title), title_html(total), section, foot))
    only_path = os.path.join(out_dir, 'comments-only.html')
    with open(only_path, 'w', encoding='utf-8') as f:
        f.write(only)

    return dict(page=page_path, comments_only=only_path, total=total,
                main=n_main, rep=total - n_main)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('comments_dir')
    ap.add_argument('--title', default='')
    ap.add_argument('--date', default='')
    ap.add_argument('--url', default='')
    ap.add_argument('--ip-location', default='')
    a = ap.parse_args()
    data = json.load(open(os.path.join(a.comments_dir, 'comments.json'), encoding='utf-8'))
    body = ''
    bp = os.path.join(a.comments_dir, 'body.html')
    if os.path.exists(bp):
        body = open(bp, encoding='utf-8').read()
    r = render(dict(title=a.title, date=a.date, url=a.url, body_html=body, ip_location=a.ip_location), data, a.comments_dir)
    print('留言 %d（主评 %d / 回复 %d）' % (r['total'], r['main'], r['rep']))
    print(r['page'])
    print(r['comments_only'])


if __name__ == '__main__':
    main()

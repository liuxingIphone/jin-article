# -*- coding: utf-8 -*-
"""S1 正文链：只给一条文章链接，取回标题 / 署名 / 发布时间 / 正文。

依据 2026-12-08 定下的口径：链接是正文唯一高保真源，正文 HTML 只准“删”不准“重排”。
所以这里只做三件事：拿到 js_content、删掉脚本与广告块、把段落折成纯文本给 md 用。
"""
import re
import sys
import time
from html import unescape
from datetime import datetime
from urllib.parse import urljoin, urlsplit

from pathlib import Path

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "common"))
from ip_location import extract_ip_location, location_suffix

UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
      "(KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.44(0x18002c2b) "
      "NetType/WIFI Language/zh_CN")

# 这些是微信塞在正文里的运营块，不属于文章内容
DROP_SELECTORS = [
    'script', 'style', 'iframe', 'mpvoice', 'qqmusic',
    '[class*=js_ad]', '[class*=ad_area]', '[id*=js_ad]',
    '[class*=js_article_card]', '[class*=js_wx_card]', '[class*=js_reward]',
    '[class*=js_pc_qr_code]', '[class*=js_tags]', '[class*=js_share]',
    '[class*=rich_media_tool]', '[class*=qr_code_pc]',
]


def _var(html: str, name: str) -> str:
    val = ''
    for rx in (r'var\s+%s\s*=\s*["\']([^"\']*)["\']' % name,
               r'var\s+%s\s*=\s*([^;\n]+)' % name,
               r'%s\s*:\s*["\']([^"\']*)["\']' % name):
        m = re.search(rx, html)
        if m:
            val = m.group(1).strip()
            break
    # 新版页面把昵称包成 htmlDecode("金渐成")，再解一层
    m = re.search(r'htmlDecode\(\s*["\'](.*?)["\']\s*\)', val)
    if m:
        val = m.group(1)
    return unescape(val).strip().strip('"\'')


def _ct_to_date(ct: str) -> str:
    try:
        return datetime.fromtimestamp(int(ct)).strftime('%Y-%m-%d')
    except Exception:
        return ''


def _ct_to_datetime(ct: str) -> str:
    """文章的完整发布时间，秒级。PDF 链的评论时间下界要用，避免估到发布之前。"""
    try:
        return datetime.fromtimestamp(int(ct)).strftime('%Y-%m-%d %H:%M:%S')
    except Exception:
        return ''


BLOCK_TAGS = {'p', 'section', 'div', 'li', 'blockquote', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'tr'}


def _paragraphs(node) -> list[str]:
    """把正文折成段落：遇到没有块级子元素的容器就收一段文本。"""
    out: list[str] = []

    def walk(el):
        kids = [c for c in el.children if getattr(c, 'name', None) in BLOCK_TAGS]
        if not kids:
            txt = el.get_text('\n', strip=True)
            txt = re.sub(r'\n{2,}', '\n', txt).strip()
            if txt:
                out.append(txt)
            return
        for c in kids:
            walk(c)

    walk(node)
    return out


def _get_article(url, headers, timeout, redirect_host):
    if redirect_host is None:
        return requests.get(url, headers=headers, timeout=timeout)
    with requests.Session() as session:
        for _ in range(6):
            target = urlsplit(url)
            if target.scheme != 'https' or target.netloc != redirect_host:
                raise SystemExit('文章链接跳转到了其他站点')
            response = session.get(url, headers=headers, timeout=timeout, allow_redirects=False)
            if not response.is_redirect:
                return response
            url = urljoin(url, response.headers['Location'])
    raise SystemExit('文章链接跳转次数过多')


def fetch(url: str, timeout: int = 20, retries: int = 3, *, redirect_host=None) -> dict:
    headers = {
        'User-Agent': UA,
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'zh-CN,zh;q=0.9',
        'Referer': 'https://mp.weixin.qq.com/',
    }
    html, last = '', ''
    for i in range(retries):
        r = _get_article(url, headers, timeout, redirect_host)
        r.raise_for_status()
        html = r.text
        if 'js_content' in html:
            break
        last = '风控验证页' if ('环境异常' in html or '验证' in html[:8000]) else '空壳页'
        time.sleep(1.5 * (i + 1))          # 短时间连续请求会被拦，退避后重试
    if 'js_content' not in html:
        raise SystemExit('没拿到正文（%s）。可稍等几分钟重试，或改用带 key 的完整链接。' % last)

    soup = BeautifulSoup(html, 'html.parser')
    content = soup.find(id='js_content')
    for sel in DROP_SELECTORS:
        for node in content.select(sel):
            node.decompose()

    # 懒加载图：data-src 提到 src，否则导出后全是空白图
    for img in content.find_all('img'):
        src = img.get('data-src') or img.get('src') or ''
        if src:
            img['src'] = src
        for attr in ('data-src', 'data-croporisrc', 'data-backh', 'data-backw',
                     'data-ratio', 'data-w', 'data-type', 'data-fail',
                     'loading'):          # loading=lazy 在预览面板里不触发，一律去掉
            img.attrs.pop(attr, None)

    title = _var(html, 'msg_title') or (soup.title.get_text(strip=True) if soup.title else '')
    author = _var(html, 'nickname') or _var(html, 'nick_name')
    ct = _var(html, 'ct')
    date = _ct_to_date(ct)
    publish_at = _ct_to_datetime(ct)
    real_author = _var(html, 'author')

    body_html = content.decode_contents().strip()
    paras = _paragraphs(content)
    return dict(title=title, author=author, real_author=real_author,
                biz=_var(html, '__biz') or _var(html, 'biz'), date=date,
                publish_at=publish_at, ip_location=extract_ip_location(html),
                body_html=body_html, paragraphs=paras)


def to_markdown(meta: dict) -> str:
    parts = ['# ' + meta['title'],
             '> %s  %s%s' % (meta['author'], meta['date'], location_suffix(meta.get('ip_location'))),
             '> 原文地址：' + meta['url']]
    parts += [p for p in meta['paragraphs'] if p.strip()]
    return '\n\n'.join(parts) + '\n'


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit('usage: python3 fetch_body.py <文章链接> [out.md]')
    meta = fetch(sys.argv[1])
    meta['url'] = sys.argv[1]
    md = to_markdown(meta)
    if len(sys.argv) > 2:
        open(sys.argv[2], 'w', encoding='utf-8').write(md)
        print('写入', sys.argv[2])
    print('标题:', meta['title'])
    print('公众号 / 作者:', meta['author'], '/', meta['real_author'])
    print('日期:', meta['date'])
    print('段落:', len(meta['paragraphs']), '正文字数:', sum(len(p) for p in meta['paragraphs']))

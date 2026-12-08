#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wx2html.py —— 把一篇微信公众号文章保存成本地 HTML，观感与微信阅读页一致。

用法：
    python3 wx2html.py <文章URL>
    python3 wx2html.py <文章URL> --no-img      # 不下载图片，保留远程地址
    python3 wx2html.py --reindex               # 仅重建 index.html 与翻页链接

产出结构：
    公众号HTML归档/
      ├── wx2html.py
      ├── index.html                 # 目录（自动生成，按日期分组）
      ├── articles.json              # 元数据（供索引与翻页使用）
      ├── articles/YYYY-MM-DD_标题.html
      └── assets/YYYY-MM-DD_标题/img-01.jpg...

设计要点：
  * 正文原样保留微信返回的行内样式，不做重排，因此字体/颜色/加粗与原页一致
  * 段落间距来自微信自己的空 <section><br></section>，所以不再额外加 margin
  * 唯一交互是「上一篇 / 下一篇」（含键盘 ← →），无评论、划线、点赞
"""

import sys, os, re, json, html, shutil, hashlib, urllib.request, urllib.parse
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
ART_DIR = os.path.join(ROOT, 'articles')
AST_DIR = os.path.join(ROOT, 'assets')
META = os.path.join(ROOT, 'articles.json')
INDEX = os.path.join(ROOT, 'index.html')
COOKIE_FILE = os.path.join(ROOT, 'cookie.txt')
COOKIE_OVERRIDE = ''

UA_MOBILE = ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) '
             'AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 '
             'MicroMessenger/8.0.50(0x18003228) NetType/WIFI Language/zh_CN')
UA_DESKTOP = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
              'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')


# ----------------------------------------------------------------------------
# 抓取
# ----------------------------------------------------------------------------
def fetch(url, ua=UA_DESKTOP):
    req = urllib.request.Request(url, headers={
        'User-Agent': ua,
        'Accept': 'text/html,application/xhtml+xml',
        'Accept-Language': 'zh-CN,zh;q=0.9',
        'Referer': 'https://mp.weixin.qq.com/',
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    return raw.decode('utf-8', 'ignore')


def pick(pat, s, default=''):
    m = re.search(pat, s, re.S)
    return html.unescape(m.group(1)).strip() if m else default


def parse_meta(h, url):
    title = (pick(r'<meta property="og:title" content="([^"]*)"', h)
             or pick(r"var msg_title\s*=\s*'([^']*)'", h)
             or pick(r'var msg_title\s*=\s*"([^"]*)"', h)
             or '未命名文章')
    account = (pick(r"nick_name:\s*'([^']*)'", h)
               or pick(r'id="js_name">\s*([^<]+?)\s*<', h))
    author = pick(r'<meta name="author" content="([^"]*)"', h)
    created = pick(r"create_time:\s*'([^']*)'", h)
    ip = pick(r'id="js_ip_wording"[^>]*>([^<]*)<', h)
    if not created:
        ts = pick(r'create_timestamp:\s*\'(\d+)\'', h)
        if ts:
            created = datetime.fromtimestamp(int(ts)).strftime('%Y-%m-%d %H:%M')
    date = created[:10] if created else datetime.now().strftime('%Y-%m-%d')
    # 评论接口需要这四个参数
    biz = pick(r'biz:\s*"([^"]+)"', h) or pick(r"biz:\s*'([^']+)'", h)
    mid = pick(r'mid:\s*"(\d+)"', h) or pick(r"mid:\s*'(\d+)'", h)
    idx = pick(r'idx:\s*(\d+)', h) or '1'
    comment_id = pick(r"comment_id:\s*'(\d+)'", h) or pick(r'comment_id:\s*"(\d+)"', h)
    # 标题里的日期前缀有时是文件名一部分，统一用抓取日期
    return {
        'url': url,
        'title': title,
        'account': account,
        'author': author,
        'created': created,
        'date': date,
        'ip': ip,
        'biz': biz,
        'mid': mid,
        'idx': idx,
        'comment_id': comment_id,
    }


# ----------------------------------------------------------------------------
# 正文提取
# ----------------------------------------------------------------------------
def strip_scripts(s):
    s = re.sub(r'<script\b.*?</script>', '', s, flags=re.S | re.I)
    s = re.sub(r'<style\b.*?</style>', '', s, flags=re.S | re.I)
    s = re.sub(r'<!--.*?-->', '', s, flags=re.S)
    return s


def extract_body(h):
    """截取 id=js_content 的内部 HTML（div 深度配平）"""
    h = strip_scripts(h)
    i = h.find('id="js_content"')
    if i < 0:
        return None
    start = h.find('>', i) + 1
    depth, pos = 1, start
    end = len(h)
    while depth > 0:
        nd = h.find('<div', pos)
        cd = h.find('</div', pos)
        if cd < 0:
            end = len(h)
            break
        if 0 <= nd < cd:
            depth += 1
            pos = nd + 4
        else:
            depth -= 1
            pos = cd + 5
            if depth == 0:
                end = cd
    return h[start:end]


def clean_body(body, slug=None, download=True):
    """清洗正文：图片落地、小程序/视频号降级、去掉无用属性"""
    body = strip_scripts(body)

    # 微信图片：真实地址在 data-src，src 常是占位
    def img_repl(m):
        tag = m.group(0)
        src = pick(r'data-src="([^"]+)"', tag) or pick(r'\ssrc="([^"]+)"', tag)
        if not src or src.startswith('data:'):
            return ''
        if download and slug:
            local = download_image(src, slug)
            if local:
                return '<img class="wx-img" src="%s" alt="">' % local
        return '<img class="wx-img" src="%s" alt="">' % html.escape(src)

    body = re.sub(r'<img\b[^>]*>', img_repl, body, flags=re.I)

    # 小程序 / 视频号卡片等无法还原的嵌入，直接移除（不留占位）
    body = re.sub(r'<mp-[^>]*>.*?</mp-[^>]*>', '', body, flags=re.S | re.I)
    body = re.sub(r'<mp-[^>]*/?>', '', body, flags=re.I)
    body = re.sub(r'<iframe\b[^>]*>.*?</iframe>', '', body, flags=re.S | re.I)

    # 去掉残留的隐藏样式
    body = body.replace('visibility: hidden; opacity: 0;', '')
    body = re.sub(r'\sdata-\w+="[^"]*"', '', body)
    return body.strip()


def asset_dir_key(slug):
    """图片目录名：日期 + 标题hash，保持纯 ASCII，避免中文路径编码问题"""
    return slug[:10] + '-' + hashlib.md5(slug.encode('utf-8')).hexdigest()[:6]


def download_image(url, slug):
    url = html.unescape(url)
    if url.startswith('//'):
        url = 'https:' + url
    ext = '.jpg'
    m = re.search(r'wx_fmt=(\w+)', url)
    if m:
        ext = '.' + m.group(1).replace('jpeg', 'jpg')
    name = 'img-' + hashlib.md5(url.encode()).hexdigest()[:10] + ext
    key = asset_dir_key(slug)
    folder = os.path.join(AST_DIR, key)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return '../assets/%s/%s' % (key, name)
    try:
        req = urllib.request.Request(url, headers={
            'User-Agent': UA_DESKTOP,
            'Referer': 'https://mp.weixin.qq.com/',
        })
        with urllib.request.urlopen(req, timeout=30) as r:
            data = r.read()
        if len(data) < 200:
            return None
        with open(path, 'wb') as f:
            f.write(data)
        return '../assets/%s/%s' % (key, name)
    except Exception as e:
        print('  ! 图片下载失败：%s (%s)' % (url[:60], e))
        return None


# ----------------------------------------------------------------------------
# 评论（留言）——需要微信登录态 Cookie，否则接口返回「验证」页
# ----------------------------------------------------------------------------
def load_cookie():
    if COOKIE_OVERRIDE.strip():
        return COOKIE_OVERRIDE.strip()
    if os.environ.get('WX_COOKIE', '').strip():
        return os.environ['WX_COOKIE'].strip()
    if os.path.exists(COOKIE_FILE):
        t = open(COOKIE_FILE, encoding='utf-8').read().strip()
        t = re.sub(r'^Cookie:\s*', '', t, flags=re.I)
        t = t.replace('\n', ' ').strip()
        return t
    return ''


def cookie_dict(c):
    d = {}
    for part in (c or '').split(';'):
        if '=' in part:
            k, v = part.split('=', 1)
            d[k.strip()] = v.strip()
    return d


def fetch_comments(meta, cookie, limit=100):
    """取精选留言。成功返回 ({total, items}, None)，失败返回 (None, 原因)"""
    missing = [k for k in ('biz', 'mid', 'comment_id') if not meta.get(k)]
    if missing:
        return None, '页面缺少评论参数 %s' % ','.join(missing)
    ck = cookie_dict(cookie)
    params = {
        'action': 'getcomment',
        '__biz': meta['biz'],
        'appmsgid': meta['mid'],
        'idx': meta.get('idx') or '1',
        'comment_id': meta['comment_id'],
        'offset': '0',
        'limit': str(limit),
    }
    for k in ('uin', 'key', 'pass_ticket'):
        if ck.get(k):
            params[k] = ck[k]
    url = 'https://mp.weixin.qq.com/mp/appmsg_comment?' + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        'User-Agent': UA_MOBILE,
        'Referer': meta.get('url', 'https://mp.weixin.qq.com/'),
        'Cookie': cookie,
        'Accept': '*/*',
        'X-Requested-With': 'XMLHttpRequest',
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read().decode('utf-8', 'ignore')
    try:
        d = json.loads(raw)
    except Exception:
        if '验证' in raw or '<html' in raw.lower():
            return None, '返回验证页（Cookie 无效或已过期）'
        return None, '返回非 JSON 内容'
    ret = (d.get('base_resp') or {}).get('ret')
    if ret not in (0, None):
        return None, '接口 ret=%s' % ret
    items = d.get('elected_comment') or []
    total = d.get('elected_comment_total_cnt')
    if total is None:
        total = len(items)
    return {'total': total, 'items': items}, None


def fmt_ts(ts):
    try:
        return datetime.fromtimestamp(int(ts)).strftime('%Y-%m-%d %H:%M')
    except Exception:
        return ''


def render_comments(data, meta, slug):
    if not data or not data.get('items'):
        return ''
    rows = []
    for it in data['items']:
        name = html.escape(it.get('nick_name') or '')
        loc = html.escape(it.get('location') or '')
        text = html.escape(it.get('content') or '').replace('\n', '<br>')
        ts = fmt_ts(it.get('create_time'))
        like = it.get('like_num') or 0
        logo = it.get('logo_url') or ''
        avatar = ''
        if logo:
            local = download_image(logo, slug) if slug else None
            if local:
                avatar = ' style="background-image:url(%s)"' % local
        is_author = (name == html.escape(meta.get('account') or ''))
        badge = '<span class="cm-badge">作者</span>' if is_author else ''

        rep = it.get('reply') or {}
        reply_html = ''
        if rep and (rep.get('content') or rep.get('nick_name')):
            rname = html.escape(rep.get('nick_name') or '')
            rtext = html.escape(rep.get('content') or '').replace('\n', '<br>')
            reply_html = ('<div class="cm-reply"><b>%s</b>：%s</div>' % (rname, rtext))

        rows.append(
            '<div class="cm">'
            '<div class="cm-avatar"%s></div>'
            '<div class="cm-main">'
            '<div class="cm-name">%s%s%s</div>'
            '<div class="cm-text">%s</div>'
            '<div class="cm-foot"><span>%s%s</span><span class="cm-like">%s</span></div>'
            '%s'
            '</div></div>'
            % (avatar, name,
               '<span class="cm-loc">%s</span>' % loc if loc else '',
               badge, text, ts,
               ' · ' + loc if loc else '',
               '{:,}'.format(int(like)) if str(like).isdigit() else like,
               reply_html)
        )
    total = data.get('total') or len(data['items'])
    return ('<section class="comments">'
            '<h2 class="cm-title">留言 <span>%s</span></h2>%s</section>'
            % (total, ''.join(rows)))


# ----------------------------------------------------------------------------
# 模板
# ----------------------------------------------------------------------------
CSS = r"""
:root{
  --fg:#3f3f3f; --fg-sub:#8c8c8c; --link:#576b95; --line:#ededed; --bg:#fff;
  --btn:#f7f7f7; --btn-on:#07c160;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;padding:0;background:#f2f2f2}
body{
  font-family:-apple-system,BlinkMacSystemFont,"Helvetica Neue","PingFang SC",
    "Hiragino Sans GB","Microsoft YaHei",sans-serif;
  color:var(--fg); -webkit-font-smoothing:antialiased;
}
.page{
  max-width:677px; margin:0 auto; background:var(--bg);
  min-height:100vh; padding:28px 20px 84px;
}
.article-title{
  margin:0 0 16px; font-size:22px; line-height:1.4; font-weight:700;
  color:#1a1a1a; word-break:break-word;
}
.article-meta{
  display:flex; flex-wrap:wrap; align-items:center; gap:6px 12px;
  font-size:15px; color:var(--fg-sub); margin:0 0 22px; padding-bottom:14px;
  border-bottom:1px solid var(--line);
}
.article-meta .meta-account{color:var(--link)}
.article-content{
  font-size:17px; line-height:1.75; letter-spacing:.034em;
  color:var(--fg); word-break:break-word; overflow-wrap:break-word;
}
/* 微信正文靠自己的空段落提供间距，故此处不加 margin */
.article-content section,.article-content p{margin:0}
.article-content img,img.wx-img{
  max-width:100%; height:auto; display:block; margin:0 auto;
  border-radius:4px;
}
.article-content a{color:var(--link); text-decoration:none; word-break:break-all}
.article-content strong,.article-content b{font-weight:700}
.article-content blockquote{
  margin:16px 0; padding:10px 14px; border-left:3px solid #d9d9d9;
  background:#fafafa; color:#666;
}
.article-content ul,.article-content ol{padding-left:1.6em; margin:12px 0}
.article-content li{margin:6px 0}
.article-content table{
  border-collapse:collapse; width:100%; margin:16px 0; font-size:15px;
}
.article-content th,.article-content td{border:1px solid #e5e5e5; padding:8px 10px}
.article-source{
  margin:30px 0 0; padding-top:14px; border-top:1px solid var(--line);
  font-size:13px; color:var(--fg-sub); word-break:break-all;
}
.article-source a{color:var(--link); text-decoration:none}

/* 只读评论区 */
.comments{margin:34px 0 0; padding-top:18px; border-top:1px solid var(--line)}
.cm-title{font-size:15px; font-weight:600; color:#3f3f3f; margin:0 0 6px}
.cm-title span{color:#a3a3a3; font-weight:400; margin-left:4px; font-size:13px}
.cm{display:flex; gap:10px; padding:14px 0; border-bottom:1px solid #f6f6f6}
.cm:last-child{border-bottom:none}
.cm-avatar{
  flex:0 0 34px; width:34px; height:34px; border-radius:50%;
  background:#e9e9e9 center/cover no-repeat;
}
.cm-main{flex:1 1 auto; min-width:0}
.cm-name{font-size:14px; color:#576b95; line-height:1.5; margin-bottom:3px}
.cm-loc{color:#a3a3a3; margin-left:6px; font-size:12px}
.cm-badge{
  display:inline-block; margin-left:6px; padding:0 4px; font-size:11px;
  line-height:16px; color:#fff; background:#07c160; border-radius:3px;
  vertical-align:1px;
}
.cm-text{font-size:15px; line-height:1.7; color:#3f3f3f; word-break:break-word}
.cm-foot{
  display:flex; justify-content:space-between; align-items:center;
  font-size:12px; color:#b2b2b2; margin-top:7px;
}
.cm-like{color:#b2b2b2}
.cm-reply{
  margin-top:8px; padding:8px 10px; background:#f7f7f7; border-radius:4px;
  font-size:14px; line-height:1.65; color:#555; word-break:break-word;
}
.cm-reply b{color:#576b95; font-weight:400}

/* 唯一的交互：底部固定翻页 */
.pager{
  position:fixed; left:0; right:0; bottom:0; z-index:10;
  display:flex; gap:10px; justify-content:center; align-items:center;
  padding:10px 16px calc(10px + env(safe-area-inset-bottom));
  background:rgba(255,255,255,.96); backdrop-filter:blur(8px);
  border-top:1px solid var(--line);
}
.pager a,.pager span{
  flex:1 1 0; max-width:300px; text-align:center; text-decoration:none;
  font-size:15px; padding:11px 10px; border-radius:8px;
  background:var(--btn); color:#333; white-space:nowrap;
  overflow:hidden; text-overflow:ellipsis;
}
.pager a:hover{background:#eee}
.pager .disabled{color:#c3c3c3; background:#fafafa}
.pager .key{display:none}

@media (max-width:480px){
  .page{padding:20px 16px 84px}
  .article-content{font-size:17px}
}
@media print{
  body{background:#fff}
  .pager{display:none}
  .page{max-width:none; padding:0}
}
"""


def render_article(meta, body, prev_m, next_m, comments_html=''):
    def pager_link(m, cls, label):
        if not m:
            return '<span class="disabled">%s</span>' % label
        return '<a class="%s" href="%s" title="%s">%s</a>' % (
            cls, html.escape(m['file']), html.escape(m['title']), label)

    src_line = ('原文：<a href="%s" target="_blank" rel="noopener">%s</a>'
                % (html.escape(meta['url']), html.escape(meta['url']))
                if meta.get('url') else '')

    meta_bits = []
    if meta.get('account'):
        meta_bits.append('<span class="meta-account">%s</span>' % html.escape(meta['account']))
    if meta.get('author'):
        meta_bits.append('<span class="meta-author">%s</span>' % html.escape(meta['author']))
    if meta.get('created'):
        meta_bits.append('<span class="meta-time">%s</span>' % html.escape(meta['created']))
    if meta.get('ip'):
        meta_bits.append('<span class="meta-ip">%s</span>' % html.escape(meta['ip']))

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>{html.escape(meta['title'])}</title>
<style>{CSS}</style>
</head>
<body>
<div class="page">
  <h1 class="article-title">{html.escape(meta['title'])}</h1>
  <div class="article-meta">{''.join(meta_bits)}</div>
  <div class="article-content">
{body}
  </div>
  <div class="article-source">{src_line}</div>
  {comments_html}
</div>
<nav class="pager">
  {pager_link(prev_m, 'prev', '← 上一篇')}
  {pager_link(next_m, 'next', '下一篇 →')}
</nav>
<script>
(function(){{
  var prev=document.querySelector('.pager .prev'),
      next=document.querySelector('.pager .next');
  document.addEventListener('keydown',function(e){{
    if(e.key==='ArrowLeft'&&prev&&prev.href)location.href=prev.href;
    if(e.key==='ArrowRight'&&next&&next.href)location.href=next.href;
  }});
}})();
</script>
</body>
</html>
"""


INDEX_CSS = r"""
*{box-sizing:border-box}
body{
  margin:0; background:#f2f2f2; color:#3f3f3f;
  font-family:-apple-system,BlinkMacSystemFont,"Helvetica Neue","PingFang SC",
    "Hiragino Sans GB","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased;
}
.wrap{max-width:677px; margin:0 auto; background:#fff; min-height:100vh; padding:26px 18px 40px}
h1{margin:0 0 6px; font-size:20px; font-weight:700}
.sub{font-size:13px; color:#8c8c8c; margin:0 0 20px; padding-bottom:14px; border-bottom:1px solid #ededed}
h2{font-size:15px; color:#8c8c8c; font-weight:500; margin:26px 0 8px}
ul{list-style:none; margin:0; padding:0}
li{margin:0}
li a{
  display:flex; gap:10px; align-items:baseline; text-decoration:none; color:#3f3f3f;
  padding:12px 2px; border-bottom:1px solid #f3f3f3; font-size:16px; line-height:1.5;
}
li a:hover{background:#fafafa}
li .d{color:#8c8c8c; font-size:13px; flex:0 0 88px; font-variant-numeric:tabular-nums}
li .t{flex:1 1 auto; word-break:break-word}
.empty{font-size:14px; color:#999; padding:20px 0}
.tip{
  margin:34px 0 0; padding-top:14px; border-top:1px solid #ededed;
  font-size:12px; color:#b0b0b0; line-height:1.7; word-break:break-all;
}
.tip code{background:#f6f6f6; padding:2px 5px; border-radius:4px; color:#8c8c8c}
"""


def build_index(articles):
    groups = {}
    for a in articles:
        groups.setdefault(a['date'][:7], []).append(a)
    parts = []
    for ym in sorted(groups, reverse=True):
        rows = sorted(groups[ym], key=lambda x: (x['date'], x.get('created', '')))
        parts.append('<h2>%s</h2><ul>' % ym)
        for a in rows:
            parts.append(
                '<li><a href="%s"><span class="d">%s</span><span class="t">%s</span></a></li>'
                % (html.escape('articles/' + a['file']), a['date'], html.escape(a['title'])))
        parts.append('</ul>')
    body = '\n'.join(parts) if parts else '<p class="empty">还没有文章。用 wx2html.py 添加第一篇。</p>'
    n = len(articles)
    now = datetime.now().strftime('%Y-%m-%d %H:%M')
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>公众号文章 · 本地归档</title>
<style>{INDEX_CSS}</style>
</head>
<body>
<div class="wrap">
  <h1>公众号文章</h1>
  <p class="sub">共 {n} 篇 · 更新于 {now}</p>
  {body}
  <p class="tip">新增一篇：在归档目录执行 <code>python3 wx2html.py &lt;文章链接&gt;</code></p>
</div>
</body>
</html>
"""
    with open(INDEX, 'w', encoding='utf-8') as f:
        f.write(doc)


def relink(articles):
    """按日期重写每篇的上一页/下一页"""
    for i, a in enumerate(articles):
        prev_m = articles[i - 1] if i > 0 else None
        next_m = articles[i + 1] if i + 1 < len(articles) else None
        path = os.path.join(ART_DIR, a['file'])
        if not os.path.exists(path):
            continue
        s = open(path, encoding='utf-8').read()
        # 只替换 pager 区，避免重写正文
        new_nav = render_pager(prev_m, next_m)
        s2 = re.sub(r'<nav class="pager">.*?</nav>', new_nav, s, flags=re.S)
        if s2 != s:
            open(path, 'w', encoding='utf-8').write(s2)


def render_pager(prev_m, next_m):
    def one(m, cls, label):
        if not m:
            return '<span class="disabled">%s</span>' % label
        return '<a class="%s" href="%s" title="%s">%s</a>' % (
            cls, html.escape(m['file']), html.escape(m['title']), label)
    return ('<nav class="pager">\n  %s\n  %s\n</nav>'
            % (one(prev_m, 'prev', '← 上一篇'), one(next_m, 'next', '下一篇 →')))


# ----------------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------------
def safe_filename(s):
    s = re.sub(r'[/\\:*?"<>|\x00-\x1f]', '_', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s[:90]


def load_meta():
    if os.path.exists(META):
        try:
            return json.load(open(META, encoding='utf-8'))
        except Exception:
            return []
    return []


def save_meta(arts):
    json.dump(arts, open(META, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def convert(url, download=True):
    print('抓取 %s' % url)
    h = fetch(url)
    if 'js_content' not in h:
        if '隐私设置' in h:
            raise SystemExit('× 作者隐私设置，无法查看该内容')
        if '验证' in h or 'cooldown' in h:
            raise SystemExit('× 页面被风控拦截（需验证），请稍后重试')
        raise SystemExit('× 未找到正文容器 js_content')

    meta = parse_meta(h, url)
    print('  《%s》 %s %s' % (meta['title'], meta['date'], meta['created'][11:]))

    fname = '%s_%s.html' % (meta['date'], safe_filename(meta['title']))
    slug = fname[:-5]
    meta['file'] = fname

    body = extract_body(h)
    if not body:
        raise SystemExit('× 正文为空')
    body = clean_body(body, slug=slug, download=download)

    os.makedirs(ART_DIR, exist_ok=True)
    path = os.path.join(ART_DIR, fname)

    # 评论（留言）：需要登录态 Cookie
    comments_html = ''
    cookie = load_cookie()
    if not cookie:
        print('  · 无 cookie.txt，跳过评论')
    else:
        try:
            data, err = fetch_comments(meta, cookie)
            if err:
                print('  ! 评论未取到：%s' % err)
            else:
                comments_html = render_comments(data, meta, slug)
                n = len(data['items'])
                print('  · 评论 %d 条（共 %s）' % (n, data['total']))
                if n == 0:
                    comments_html = ''
        except Exception as e:
            print('  ! 评论抓取失败：%s' % e)

    # 先写占位，稍后统一 relink
    doc = render_article(meta, body, None, None, comments_html)
    open(path, 'w', encoding='utf-8').write(doc)

    arts = load_meta()
    arts = [a for a in arts if a['file'] != fname]
    arts.append(meta)
    arts.sort(key=lambda x: (x['date'], x.get('created', ''), x['title']))
    save_meta(arts)
    relink(arts)
    build_index(arts)

    idx = [a['file'] for a in arts].index(fname)
    print('  ✓ %s' % path)
    print('  正文 %d 字，目录第 %d/%d 篇' % (len(re.sub(r'<[^>]+>', '', body)), idx + 1, len(arts)))
    return path


def refresh_comments(only=None):
    """重抓已归档文章的留言并更新 HTML（正文不动）"""
    cookie = load_cookie()
    if not cookie:
        print('× 没有 Cookie。把 cookie.txt 放到归档目录，或用 --cookie 传入')
        return
    arts = load_meta()
    done = 0
    for a in arts:
        if only and a['file'] != only:
            continue
        try:
            data, err = fetch_comments(a, cookie)
        except Exception as e:
            data, err = None, str(e)
        if err:
            print('  ! %s：%s' % (a['file'][:34], err))
            continue
        slug = a['file'][:-5]
        ch = render_comments(data, a, slug)
        path = os.path.join(ART_DIR, a['file'])
        s = open(path, encoding='utf-8').read()
        if '<section class="comments">' in s:
            s = re.sub(r'<section class="comments">.*?</section>', ch, s, flags=re.S)
        elif ch:
            s = s.replace('</div>\n<nav class="pager">',
                          ch + '\n</div>\n<nav class="pager">', 1)
        open(path, 'w', encoding='utf-8').write(s)
        done += 1
        print('  ✓ %s：%d 条' % (a['title'], len((data or {}).get('items') or [])))
    print('完成 %d 篇' % done)


def main():
    global COOKIE_OVERRIDE
    argv = sys.argv[1:]
    download = '--no-img' not in argv

    if '--cookie' in argv:
        i = argv.index('--cookie')
        if i + 1 < len(argv):
            COOKIE_OVERRIDE = argv[i + 1]

    urls = [a for a in argv if a.startswith('http')]
    flags = [a for a in argv if a.startswith('--')]

    os.makedirs(ART_DIR, exist_ok=True)
    os.makedirs(AST_DIR, exist_ok=True)

    if '--comments-only' in flags:
        only = None
        if '--file' in argv:
            j = argv.index('--file')
            if j + 1 < len(argv):
                only = argv[j + 1]
        refresh_comments(only)
        return

    if '--reindex' in flags:
        arts = sorted(load_meta(), key=lambda x: (x['date'], x.get('created', ''), x['title']))
        relink(arts)
        build_index(arts)
        print('✓ 已重建 index.html 与翻页（%d 篇）' % len(arts))
        return

    if not urls:
        print(__doc__)
        return
    convert(urls[0], download=download)


if __name__ == '__main__':
    main()

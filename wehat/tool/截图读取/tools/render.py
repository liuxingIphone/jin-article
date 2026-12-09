# -*- coding: utf-8 -*-
# 来源：2026-12-07 一次性跑通的实现，原样迁入。
# 状态：未按命令行参数改造，顶部路径常量仍指向当时的输入；逻辑可复用，首次使用前改常量并按 8.2.3/8.2.4 补自校准与门禁。
# 注意：下方 BASE 指向的原项目目录已于 2026-12-09 删除，首次使用前必须改为新路径（如 wehat 下的工作目录）。
# 用途：S8 评论区 HTML 出稿（含排版 CSS）
"""评论区独立单元生成器：规范排版 + emoji 全弃"""
import json, os, re, html

BASE = '/Users/00393998/Documents/WorkBuddy/公众号HTML归档/_对比'
DATA = json.load(open('/tmp/comments_final.json'))

CSS = """
/* ===== 评论区（按微信客户端实测取色/取尺寸） ===== */
.ct{max-width:677px;margin:0 auto;padding:0 20px}
.ct-head-sec{padding:22px 0 4px;border-top:1px solid #ededed;margin-top:8px}
.ct-title{font-size:14px;color:#8c8c8c;font-weight:400;margin:0}
.ct-title b{font-weight:400;color:#8c8c8c;margin-left:4px}
.ct-item{display:flex;padding:16px 0}
.ct-item + .ct-item{border-top:1px solid #f7f7f7}
.ct-av{flex:0 0 36px;width:36px;height:36px;border-radius:50%;overflow:hidden;margin-right:12px;background:#f2f2f2}
.ct-av img{width:100%;height:100%;object-fit:cover;display:block}
.ct-body{flex:1;min-width:0}
.ct-meta{display:flex;align-items:baseline;font-size:13px;color:#8c8c8c;line-height:1.55}
.ct-nick{font-size:15px;color:#8c8c8c;margin-right:8px;max-width:46%;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.ct-role{font-size:13px;color:#0dc161;margin-right:8px;flex:0 0 auto}
.ct-loc{margin-right:8px;flex:0 0 auto}
.ct-time{flex:0 0 auto}
.ct-like{margin-left:auto;flex:0 0 auto;display:flex;align-items:center;gap:4px;
  font-size:13px;color:#8c8c8c;line-height:1;padding-left:12px}
.ct-like svg{width:13px;height:13px;display:block;fill:none;stroke:#b2b2b2;stroke-width:1.6}
.ct-text{font-size:16px;line-height:1.6;color:#191919;margin-top:5px;word-break:break-word;
  white-space:pre-wrap}
.ct-at{color:#8c8c8c}
.ct-rep{display:flex;margin-top:13px}
.ct-rep + .ct-rep{margin-top:11px}
.ct-rep-av{flex:0 0 24px;width:24px;height:24px;border-radius:50%;overflow:hidden;
  margin-right:8px;background:#f2f2f2}
.ct-rep-av img{width:100%;height:100%;object-fit:cover;display:block}
.ct-rep-body{flex:1;min-width:0}
.ct-rep-body .ct-nick{font-size:13px;margin-right:6px;max-width:50%}
.ct-rep-body .ct-role{font-size:12.5px;margin-right:6px}
.ct-rep-body .ct-meta{font-size:12.5px}
.ct-rep-body .ct-text{font-size:15px;line-height:1.62;margin-top:4px}
.ct-foot{max-width:677px;margin:0 auto;padding:18px 20px 40px;font-size:12.5px;color:#b2b2b2;
  line-height:1.7;border-top:1px solid #f0f0f0}
"""

THUMB = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10.5v9M7 10.5l3.2-6.1c.3-.6 1-.9 1.6-.6'
         '.9.4 1.3 1.5.9 2.4L11.8 9h5.6c1.1 0 1.9 1 1.7 2.1l-1.1 6.2c-.2 1-1 1.7-2 1.7H7"/>'
         '<path d="M3.6 10.5h3.4v7.7H3.6z"/></svg>')

def esc(s):
    return html.escape(s or '', quote=False)

def split_role(nick):
    n = (nick or '').strip()
    if n.endswith(' 作者'):
        return n[:-3].strip(), True
    return n, False

def meta_html(nick, loc, time, like, is_author, reply_level=False):
    name, role = split_role(nick)
    p = [f'<div class="ct-meta"><span class="ct-nick">{esc(name)}</span>']
    if role or is_author:
        p.append('<span class="ct-role">作者</span>')
    if loc:
        p.append(f'<span class="ct-loc">{esc(loc)}</span>')
    if time:
        p.append(f'<span class="ct-time">{esc(time)}</span>')
    if like:
        p.append(f'<span class="ct-like">{THUMB}<span>{esc(like)}</span></span>')
    p.append('</div>')
    return ''.join(p)

def build_list(items):
    out = []
    for it in items:
        out.append('<div class="ct-item">')
        out.append(f'<div class="ct-av"><img src="img2/m{it["idx"]:02d}.jpg" alt=""></div>')
        out.append('<div class="ct-body">')
        out.append(meta_html(it['nick'], it['loc'], it['time'], it['like'], False))
        out.append(f'<div class="ct-text">{esc(it["text"])}</div>')
        if it['replies']:
            out.append('<div class="ct-reps">')
            for r in it['replies']:
                out.append('<div class="ct-rep">')
                out.append('<div class="ct-rep-av"><img src="img2/author.jpg" alt=""></div>')
                out.append('<div class="ct-rep-body">')
                out.append(meta_html(r['nick'], r['loc'], r['time'], r['like'],
                                     r.get('is_author'), True))
                pre = ''
                if r.get('reply_to'):
                    pre = f'<span class="ct-at">回复 {esc(r["reply_to"])}：</span>'
                out.append(f'<div class="ct-text">{pre}{esc(r["text"])}</div>')
                out.append('</div></div>')
            out.append('</div>')
        out.append('</div></div>')
    return ''.join(out)

def section(items, standalone=False):
    total = len(items) + sum(len(x['replies']) for x in items)
    head = ('<div class="ct-head-sec"><p class="ct-title">留言<b>%d</b></p></div>' % total)
    return ('<div class="ct">' + head + build_list(items) + '</div>')

# ---------- 1. 独立页 ----------
com = section(DATA, standalone=True)
foot = ('<div class="ct-foot">共 28 条留言、28 条作者回复 · 文字由手机长截图行级 OCR + 头像锚点独立还原，'
        '未参考 PDF<br>表情符号已按约定全部省略（原图 15 处表情/徽章，其中 3 处为微信徽章非用户输入）</div>')
page = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>留言区独立校验 — 乡音难改~</title>
<style>
*{{box-sizing:border-box}}
html,body{{margin:0;padding:0}}
body{{background:#fff;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Helvetica Neue",
"Hiragino Sans GB","Microsoft YaHei",sans-serif;-webkit-font-smoothing:antialiased;
color:#191919;font-size:16px}}
.topbar{{max-width:677px;margin:0 auto;padding:16px 20px 12px;font-size:12.5px;color:#b2b2b2;
border-bottom:1px solid #f0f0f0}}
.topbar b{{color:#8c8c8c;font-weight:400}}
{CSS}
</style></head>
<body>
<div class="topbar">独立单元 · <b>评论区</b> · 乡音难改~ · 28 条留言 / 28 条回复</div>
{com}
{foot}
</body></html>
"""
open(os.path.join(BASE, 'comments-only.html'), 'w', encoding='utf-8').write(page)
print('comments-only.html', len(page), 'bytes')

# ---------- 2. 回写 B 版整页 ----------
bp = os.path.join(BASE, 'B-截图.html')
h = open(bp, encoding='utf-8').read()
h = h.replace('</style></head>', CSS + '</style></head>')
i = h.index('<section class="comments">')
j = h.index('</section>', i) + len('</section>')
h = h[:i] + section(DATA) + h[j:]
open(bp, 'w', encoding='utf-8').write(h)
print('B-截图.html patched', len(h), 'bytes')

# ---------- 3. 自检 ----------
txt = ''.join(x['text'] + ''.join(r['text'] for r in x['replies']) for x in DATA)
emoji = [c for c in txt if ord(c) > 0x2100 and not ('\u3000' <= c <= '\u9fff')]
print('残留 emoji/符号:', set(emoji) or '无')
print('条目:', len(DATA), '回复:', sum(len(x['replies']) for x in DATA))

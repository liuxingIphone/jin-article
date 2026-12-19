# -*- coding: utf-8 -*-
"""评论时间：把截图里的相对时间（「6小时前」）换成和现有 md 一致的绝对时间格式。

为什么要有这一步
----------------
归档 md 的评论头是 `昵称+作者+2026-12-07 09:08:48`，秒级绝对值。截图只有「N小时前」，
直接写进 md 就和现有格式对不上。这里按两个来源补：

1. **真值**：`网络抓包/comments/*.json` 里有同标题快照时，按「昵称 + 正文」匹配，
   直接用接口给的秒级时间（source=api）。
2. **估算**：没有快照时，用截图文件的创建时间作锚点倒推（source=est）。
   微信「N小时前」是向下取整，真实时间落在 (anchor-(N+1)h, anchor-N h]，
   取区间中点，误差 ≤ 30 分钟；分钟/秒归零，避免看着像精确值。

html 仍显示截图里的相对时间（微信原生就是这样），绝对时间只进 md 和 json。
"""
import difflib
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path

WECHAT = Path(__file__).resolve().parents[3]
SNAP_DIR = WECHAT / 'tool' / '网络抓包' / 'comments'

MINUTE, HOUR, DAY = 60, 3600, 86400
_UNIT = {'分钟': MINUTE, '小时': HOUR, '天': DAY, '分': MINUTE}


def norm(s):
    return re.sub(r'\s+', '', s or '')


def shot_anchor(img_path):
    """截图落盘时刻。iPhone 截图没有 EXIF 拍摄时间，用文件创建时间。"""
    st = os.stat(img_path)
    ts = getattr(st, 'st_birthtime', None) or st.st_mtime
    return datetime.fromtimestamp(ts)


def rel_seconds(s):
    """「6小时前」→ 秒。认不出返回 None。"""
    t = norm(s)
    if not t:
        return None
    if '刚刚' in t:
        return 0
    m = re.search(r'(\d+)\s*(分钟|小时|天)前', t)
    if m:
        return int(m.group(1)) * _UNIT[m.group(2)]
    for k, v in (('昨天', DAY), ('前天', 2 * DAY)):
        if k in t:
            return v
    if re.match(r'^\d{4}-\d{2}-\d{2}', t):      # 已经是绝对值
        return -1
    return None


def estimate(rel, anchor):
    """相对时间 → 绝对值（区间中点，秒归零）。已是绝对值则原样返回。"""
    sec = rel_seconds(rel)
    if sec is None:
        return None
    if sec < 0:
        return rel.strip()
    # 微信「N小时前」= floor(diff/N单位)，真实值在 (anchor-(N+1)单位, anchor-N单位]
    t = anchor - timedelta(seconds=sec + 0.5 * (HOUR if sec >= HOUR else MINUTE if sec >= MINUTE else 60))
    return t.replace(second=0, microsecond=0).strftime('%Y-%m-%d %H:%M:00')


def load_truth(title, meta=None, warnings=None):
    """抓包快照里同标题的评论 → [(昵称, 正文, 绝对时间)]，含回复。"""
    out = []
    directory = SNAP_DIR
    if meta:
        from accounts import resolve_account, TALK
        try:
            account = resolve_account(meta)
        except ValueError:
            return out
        if account == TALK:
            directory = SNAP_DIR / account.directory
    if not directory.is_dir():
        return out
    for f in directory.glob('*.json'):
        try:
            d = json.load(open(f, encoding='utf-8'))
        except Exception:
            continue
        art = d.get('article') or {}
        if norm(art.get('title')) != norm(title):
            continue
        if meta and meta.get('url') and art.get('url'):
            from generate_archive import sanitize_url
            if sanitize_url(art['url']) != sanitize_url(meta['url']):
                if warnings is not None:
                    warnings.append('同标题抓包快照的原文链接不一致，未采用该快照的留言时间')
                continue
        for c in d.get('comments') or []:
            out.append((c.get('author') or '', c.get('content') or '', c.get('time') or ''))
            for r in c.get('replies') or []:
                out.append((r.get('author') or '', r.get('content') or '', r.get('time') or ''))
    return out


def match_truth(head, truth):
    """按 昵称+正文 找真值时间；要昵称像、正文也像，避免同名不同条。"""
    a, b = norm(head.get('nick')), norm(head.get('text'))
    if not b:
        return None
    best, score = None, 0.0
    for nick, text, t in truth:
        if not t or not re.match(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}', t):
            continue
        ns = difflib.SequenceMatcher(None, a, norm(nick)).ratio()
        if ns < 0.6:
            continue
        ts = difflib.SequenceMatcher(None, b, norm(text)).ratio()
        if ts > 0.8 and ns * ts > score:
            best, score = t, ns * ts
    return best


def apply(data, img_path, title='', *, anchor=None, meta=None):
    """给每个主评/回复补 time_abs、time_source。返回统计。"""
    anchor = anchor or shot_anchor(img_path)
    warnings = []
    truth = load_truth(title, meta, warnings)
    stat = dict(api=0, est=0, none=0)
    for it in data['items']:
        for head in [it] + it['replies']:
            t = match_truth(head, truth) if truth else None
            if t:
                head['time_abs'], head['time_source'] = t, 'api'
                stat['api'] += 1
                continue
            v = estimate(head.get('time') or '', anchor)
            if v:
                head['time_abs'], head['time_source'] = v, 'est'
                stat['est'] += 1
            else:
                head['time_abs'], head['time_source'] = '', 'none'
                stat['none'] += 1
    data['time_anchor'] = anchor.strftime('%Y-%m-%d %H:%M:%S')
    data['time_stat'] = stat
    if meta and (stat['est'] or stat['none']):
        from accounts import resolve_account, TALK
        try:
            account = resolve_account(meta)
        except ValueError:
            account = None
        if account == TALK or account is None or warnings:
            messages = list(dict.fromkeys(warnings))
            messages.append('有 %d 条留言时间为估算值，%d 条时间无法识别，请核对' % (stat['est'], stat['none']))
            data['time_warning'] = '；'.join(messages)
    return stat


if __name__ == '__main__':
    import sys
    p = sys.argv[1] if len(sys.argv) > 1 else ''
    if not p:
        sys.exit('usage: python3 time_fix.py <截图>')
    a = shot_anchor(p)
    print('锚点', a)
    for rel in ('刚刚', '23分钟前', '6小时前', '昨天', '2天前', '2026-12-07 09:08:48'):
        print('  %-22s -> %s' % (rel, estimate(rel, a)))

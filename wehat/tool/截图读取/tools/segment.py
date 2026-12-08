# -*- coding: utf-8 -*-
# 来源：2026-12-07 一次性跑通的实现，原样迁入。
# 状态：未按命令行参数改造，顶部路径常量仍指向当时的输入；逻辑可复用，首次使用前改常量并按 8.2.3/8.2.4 补自校准与门禁。
# 用途：S2–S6 截图 → items 骨架（行聚类、头像锚点、分层切分、字段拆分）
import json, re, difflib

L = json.load(open('/tmp/lines_chars.json')); L.sort(key=lambda r: r['y'])
def norm(s): return re.sub(r'\s+', '', s or '')

left  = [r for r in L if r['x'] < 900]
right = [r for r in L if r['x'] > 900]

clusters, cur = [], [left[0]]
for r in left[1:]:
    if r['y'] - cur[-1]['y'] < 30:
        cur.append(r)
    else:
        clusters.append(cur); cur = [r]
clusters.append(cur)

merged = []
for cl in clusters:
    cl.sort(key=lambda r: r['x'])
    keep = []
    for r in cl:
        dup = False
        for i, k in enumerate(keep):
            if abs(r['x'] - k['x']) < 25:
                if (difflib.SequenceMatcher(None, norm(k['text']), norm(r['text'])).ratio() > 0.3
                        or min(len(k['text']), len(r['text'])) < 0.6 * max(len(k['text']), len(r['text']))):
                    if len(norm(r['text'])) > len(norm(k['text'])) or r['conf'] > k['conf']:
                        keep[i] = r
                    dup = True
                    break
        if not dup:
            keep.append(r)
    keep.sort(key=lambda r: r['x'])
    merged.append(dict(y=min(k['y'] for k in keep), x=keep[0]['x'],
                       w=max(k['x'] + k['w'] for k in keep) - keep[0]['x'],
                       segs=[dict(text=k['text'], x=k['x'], w=k['w'], chars=k.get('chars', []))
                             for k in keep]))

AREAS = ['中国香港', '中国澳门', '中国台湾', '新加坡', '马来西亚', '日本', '美国', '加拿大', '澳大利亚',
         '内蒙古', '黑龙江', '广东', '江苏', '浙江', '上海', '北京', '天津', '重庆', '河北', '山西',
         '辽宁', '吉林', '安徽', '福建', '江西', '山东', '河南', '湖北', '湖南', '广西', '海南',
         '四川', '贵州', '云南', '西藏', '陕西', '甘肃', '青海', '宁夏', '新疆', '香港', '澳门', '台湾']
TIME_RE = re.compile(r'(\d+\s*(?:小时|分钟|秒)前|昨天|前天|刚刚|\d+\s*天前)')
LEAD = re.compile(r'^[\s（(【\[）)】\]|｜•·.、,，:：\-—_]+')
TAIL = re.compile(r'[\s（(【\[）)】\]|｜Il1]+$')

def trim_icon_tail(text, chars):
    """末尾若是明显窄于平均字宽的字符（emoji 被误识成文字），去掉它"""
    if not chars or len(chars) < 4:
        return text
    widths = [c[2] for c in chars if c[2] > 0]
    if not widths:
        return text
    avg = sum(widths) / len(widths)
    t = text
    while len(chars) > 3 and chars[-1][2] < 0.55 * avg:
        t = t[:-1]
        chars = chars[:-1]
        if not t:
            break
    return t

def split_head(text, chars):
    t = LEAD.sub('', text.strip()); time = ''
    m = TIME_RE.search(t)
    if m:
        time = re.sub(r'\s+', '', m.group(1))
        t = (t[:m.start()] + t[m.end():]).strip()
    t = TAIL.sub('', t).strip()
    loc = ''; tn = norm(t)
    for area in sorted(AREAS, key=len, reverse=True):
        if tn.endswith(area) and len(tn) > len(area):
            loc = area
            need = len(area); cnt = 0; i = len(t)
            while i > 0 and cnt < need:
                i -= 1
                if not t[i].isspace():
                    cnt += 1
            t = t[:i].strip()
            break
    t = LEAD.sub('', t).strip()
    t = trim_icon_tail(t, chars) if not loc else t
    return t.strip(), loc, time

def like_of(y):
    for r in right:
        if abs(r['y'] - y) < 26:
            nums = re.findall(r'\d+', r['text'])
            if nums:
                return nums[-1]
    return ''

AV = json.load(open('/tmp/av_blocks.json'))['main']
ys = [b['y0'] for b in AV if b['y0'] < 33500]
items = []

for i, y0 in enumerate(ys):
    y1 = ys[i+1] if i+1 < len(ys) else 33816
    rows = sorted([r for r in merged if y0 - 12 <= r['y'] < y1 - 12 and r['x'] < 300],
                  key=lambda r: r['y'])
    if not rows:
        items.append(None); continue
    nrow = rows[0]
    seg0 = nrow['segs'][0]
    full_text = ''.join(sg['text'] for sg in nrow['segs'])
    wide_seg = max(nrow['segs'], key=lambda sg: len(sg['text']))
    nk, lc, tm = split_head(full_text, wide_seg.get('chars', []))
    # 正文：只收“行距连续”的行，断开 >110px 就停（防止底部名片/下一条串入）
    body = ''
    last_y = nrow['y']
    for r in rows[1:]:
        if not (160 <= r['x'] <= 205):
            continue
        if r['y'] - last_y > 110:
            break
        body += ''.join(sg['text'] for sg in r['segs'])
        last_y = r['y']
    it = dict(nick=nk, loc=lc, time=tm, like=like_of(nrow['y']),
              is_author=False, text=body, replies=[])
    rep = [r for r in rows if 250 <= r['x'] <= 295]
    if rep:
        rs0 = rep[0]['segs'][0]
        rn, rl, rt = split_head(rs0['text'], rs0.get('chars', []))
        it['replies'].append(dict(nick=rn, loc=rl, time=rt, like=like_of(rep[0]['y']),
                                  is_author=True,
                                  text=''.join(r['segs'][0]['text'] for r in rep[1:])))
    items.append(it)

ok = [x for x in items if x]

# 清理：emoji 被误识成圈号 / 不配对的孤立全角括号（通用规则，不依赖外部数据）
CIRCLED = re.compile(r'[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮]')
for x in ok:
    for holder in [x] + (x['replies'] or []):
        t = holder.get('text', '')
        if not t:
            continue
        t = CIRCLED.sub('', t)
        t = re.sub(r'(?<=[\u4e00-\u9fa5])[°◎●○](?=[\u4e00-\u9fa5])', '', t)
        if t.count('（') > t.count('）'):
            idx = t.rfind('（')
            t = t[:idx] + t[idx+1:]
        holder['text'] = t
json.dump(ok, open('/tmp/B_auto.json', 'w'), ensure_ascii=False, indent=1)
print("条目:", len(ok), "有回复:", sum(1 for x in ok if x['replies']))
for i, x in enumerate(ok, 1):
    print(f"{i:2d} {x['nick'][:16]:18s}|{x['loc']:5s}|{x['time']:5s}|赞{x['like']:4s}|{len(norm(x['text'])):4d}|回复{len(x['replies'])}")

# 第一遍验证
P = json.load(open('/tmp/pdf_comments.json'))['items']
bad = []
print("\n--- 验证 ---")
for i, (a, p) in enumerate(zip(ok, P), 1):
    s = difflib.SequenceMatcher(None, norm(a['text']), norm(p['text'])).ratio()
    rs = difflib.SequenceMatcher(None, norm(a['replies'][0]['text']), norm(p['replies'][0]['text'])).ratio() \
         if a['replies'] and p.get('replies') else 0
    if s < 0.99 or rs < 0.99:
        bad.append(i)
        print(f"{i:2d} 正文{s:.3f} 回复{rs:.3f} | {a['nick']}")
print("完全一致:", 28 - len(bad), "/ 28 | 待复核:", bad)

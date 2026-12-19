# -*- coding: utf-8 -*-
"""S2 评论链：长截图 -> 评论区结构化数据 + 读者头像切片。

规矩（沿用 2026-12-07 定下的口径）：
  · 截图只负责评论区，正文一律从链接取，不从这儿 OCR 出来。
  · 像素量一律现场量，不写死；量不出来就停，不硬跑。
  · emoji 全弃，不设占位符。
  · 作者头像固定用 assets/author_avatar.jpg；读者头像从截图里裁。
"""
import json
import os
import re
import shutil
import sys
from html import unescape

from PIL import Image, ImageChops

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), 'assets')


def norm(s):
    return re.sub(r'\s+', '', s or '')


# ---------------- emoji 清理 ----------------
EMOJI_RANGES = [
    (0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0x2B00, 0x2BFF), (0x2190, 0x21FF),
    (0xFE00, 0xFE0F), (0x1F1E6, 0x1F1FF), (0x200D, 0x200D), (0x20E3, 0x20E3),
]
WX_EMOJI = re.compile(r'\[[\u4e00-\u9fa5]{1,3}\]')      # 微信表情码：[呲牙] [旺柴]


def strip_emoji(t):
    if not t:
        return ''
    t = WX_EMOJI.sub('', t)
    out = []
    for ch in t:
        o = ord(ch)
        if any(a <= o <= b for a, b in EMOJI_RANGES):
            continue
        out.append(ch)
    return re.sub(r'[ \t]{2,}', ' ', ''.join(out)).strip()


# ---------------- 0. 几何标定 ----------------
def calibrate(img_path, h_range=None, mask_kind='sat', band_frac=0.14, scan_frac=0.125):
    """h_range / mask_kind / band_frac / scan_frac：PDF 渲染页的头像比手机长截图短得多、
    也靠右，默认按 H 比例卡高度、按饱和度找头像时会漏。调用方可按图现场标定。"""
    im = Image.open(img_path).convert('RGB')
    W, H = im.size
    h_lo, h_hi = h_range or (int(H * 0.0016), int(H * 0.0045))

    # 头像列：左边缘一条竖带。彩/暗都能命中，浅灰默认头像靠暗度兜住
    band_w = max(120, int(W * band_frac))
    strip = im.crop((0, 0, band_w, H))
    if mask_kind == 'ink':                 # PDF 白底渲染：非白即头像，不看饱和度
        src = strip.load()
        mask = Image.new('L', strip.size, 0)
        mp = mask.load()
        for yy in range(strip.height):
            for xx in range(strip.width):
                r, g, b = src[xx, yy]
                if r <= 238 or g <= 238 or b <= 238:
                    mp[xx, yy] = 255
    else:
        R, G, B = strip.split()
        mx = ImageChops.lighter(ImageChops.lighter(R, G), B)
        mn = ImageChops.darker(ImageChops.darker(R, G), B)
        mask = ImageChops.lighter(
            ImageChops.subtract(mx, mn).point(lambda v: 255 if v > 45 else 0),
            ImageChops.invert(mx).point(lambda v: 255 if v > 60 else 0))
    px = mask.load()
    mw, mh = mask.size

    scan_x = int(W * scan_frac)      # 只认这一列，避开正文文字
    rowink = [any(px[x, y] for x in range(0, scan_x)) for y in range(mh)]
    runs, st = [], None
    for y in range(mh):
        if rowink[y]:
            if st is None:
                st = y
        elif st is not None:
            runs.append((st, y - 1))
            st = None
    if st is not None:
        runs.append((st, mh - 1))

    joined = []                       # 浅色头像常被切碎，间隔 ≤6px 合并
    for r in runs:
        if joined and r[0] - joined[-1][1] <= 6:
            joined[-1] = (joined[-1][0], r[1])
        else:
            joined.append((r[0], r[1]))

    av = []
    for y0, y1 in joined:
        if not (h_lo <= y1 - y0 <= h_hi):
            continue
        xs = [x for y in range(y0, y1 + 1, 3) for x in range(0, band_w) if px[x, y]]
        if not xs:
            continue
        if min(xs) <= W * 0.078 and max(xs) - min(xs) >= W * 0.035:
            av.append(dict(y0=y0, y1=y1, x0=min(xs), x1=max(xs)))
    return im, W, H, av


COMMENT_HEADER_RE = re.compile(r'\s*留言\s*(\d+)\s*')


def detect_header(lines):
    """返回留言区标题的纵坐标和总条数。标题数字读不到时仍可定位。"""
    fallback_y = None
    for row in lines:
        text = row['text'].strip()
        match = COMMENT_HEADER_RE.fullmatch(text)
        if match:
            return row['y'], int(match.group(1))
        if fallback_y is None and text.startswith('留言'):
            fallback_y = row['y']
    return fallback_y, None


# ---------------- 1. 行聚类 ----------------
def dedupe(segs):
    segs = sorted(segs, key=lambda s: s['x'])
    keep = []
    for s in segs:
        dup = False
        for i, k in enumerate(keep):
            if abs(s['x'] - k['x']) < 30:
                a, b = norm(k['text']), norm(s['text'])
                if a == b or (a and b and __import__('difflib').SequenceMatcher(None, a, b).ratio() > 0.5) \
                        or min(len(a), len(b)) < 0.6 * max(len(a), len(b)):
                    if len(b) > len(a) or s['conf'] > k['conf']:
                        keep[i] = s
                    dup = True
                    break
        if not dup:
            keep.append(s)
    return sorted(keep, key=lambda s: s['x'])


def merge_rows(rows, gap=14):
    rows = sorted(rows, key=lambda r: (r['y'], r['x']))
    out = []
    for r in rows:
        if out and abs(out[-1]['y'] - r['y']) < gap:
            out[-1]['raw'].append(r)
            out[-1]['y'] = min(out[-1]['y'], r['y'])
        else:
            out.append(dict(y=r['y'], raw=[r]))
    for o in out:
        segs = dedupe(o['raw'])
        o['left'] = [s for s in segs if s['x'] < 900]
        o['right'] = [s for s in segs if s['x'] >= 900]
        o['text'] = ''.join(s['text'] for s in o['left'])
        o['x'] = min((s['x'] for s in o['left']), default=min(s['x'] for s in segs))
    return out


# ---------------- 2. 字段拆分 ----------------
AREAS = ['中国香港', '中国澳门', '中国台湾', '新加坡', '马来西亚', '日本', '美国', '加拿大', '澳大利亚',
         '内蒙古', '黑龙江', '广东', '江苏', '浙江', '上海', '北京', '天津', '重庆', '河北', '山西',
         '辽宁', '吉林', '安徽', '福建', '江西', '山东', '河南', '湖北', '湖南', '广西', '海南',
         '四川', '贵州', '云南', '西藏', '陕西', '甘肃', '青海', '宁夏', '新疆', '香港', '澳门', '台湾']
TIME_RE = re.compile(r'(\d+\s*(?:小时|分钟|秒)前|昨天|前天|刚刚|\d+\s*天前)')
LEAD = re.compile(r'^[\s（(【\[）)】\]|｜•·.、,，:：\-—_]+')
TAIL = re.compile(r'[\s（(【\[）)】\]|｜Il1]+$')
ICON = re.compile(r'[\s又Xx止比凸以心口°◎●○]$')
LEADJUNK = re.compile(r'^[表@#*※尺]')


def split_head(text):
    t = LEAD.sub('', text.strip())
    t = re.sub(r'\s*回复\s*\d*\s*[以山止心比凸又]?$', '', t).strip()   # 行尾挤进来的「回复 71以」
    tm = ''
    m = TIME_RE.search(t)
    if m:
        tm = re.sub(r'\s+', '', m.group(1))
        t = (t[:m.start()] + t[m.end():]).strip()
    t = TAIL.sub('', t).strip()
    loc = ''
    tn = norm(t)
    for area in sorted(AREAS, key=len, reverse=True):
        if tn.endswith(area) and len(tn) > len(area):
            loc = area
            need, cnt, i = len(area), 0, len(t)
            while i > 0 and cnt < need:
                i -= 1
                if not t[i].isspace():
                    cnt += 1
            t = t[:i].strip()
            break
    t = LEAD.sub('', t).strip()
    if not loc and not tm:                 # 昵称末尾被误识的表情
        t = ICON.sub('', t).strip()
    t = re.sub(r'\s+[又Xx心口止比凸以山]$', '', t).strip()
    t = re.sub(r'(?<=\d)\.\s+(?=\d)', '', t)   # 昵称里被切碎的数字：20220. 0 -> 202200
    if len(norm(t)) > 2:                   # 开头的徽章被误识成字
        t = LEADJUNK.sub('', t).strip()
    t = re.sub(r'\s*作者\s*$', '', t).strip()   # 昵称行里带出来的「作者」标记
    t = re.sub(r'(?<=\d)厂$', '', t).strip()     # ²⁰²⁶ 的上标被读成「厂」
    t = re.sub(r'\s+\d$', '', t).strip()         # 昵称尾部孤立的徽章数字
    t = re.sub(r'[•·]+$', '', t).strip()         # 尾部误识的圆点
    return strip_emoji(t), loc, tm


def like_of(rows):
    for o in rows:
        for s in o['right']:
            m = re.search(r'(\d+)', s['text'].replace(' ', ''))
            if m:
                return m.group(1)
    return ''


def _like_from_text(text):
    """点赞数偶尔和昵称挤在同一行（「… 1小时前 回复 71以」），从行内兜一次。"""
    m = re.search(r'回复\s*(\d+)', text or '')
    return m.group(1) if m else ''


def is_emoji_row(o):
    """整行只有一个表情时，Vision 会读成几个低置信的怪字。

    但「睿智😋」这种行会读成「睿智谷」——有 2 个以上真汉字就不能整行丢。
    """
    conf = row_conf(o)
    w = max((s['x'] + s['w'] for s in o['left']), default=0) - o['x']
    cjk = len(re.findall(r'[\u4e00-\u9fa5]', o['text']))
    return conf < 0.55 and w < 320 and len(norm(o['text'])) <= 8 and cjk <= 1


def row_text(o):
    """行尾的表情常被读成一个汉字（睿智😋 → 睿智谷）。

    只对「极短的低分行」生效——长句末字是正文，不能动。
    """
    t = o['text']
    if row_conf(o) < 0.55 and len(norm(t)) <= 4 and len(norm(t)) >= 2:
        t = t[:-1]
    return t


def row_conf(o):
    return sum(s['conf'] for s in o['left']) / max(len(o['left']), 1)


def is_reply_header(o):
    """回复块的头部行：带「N小时前」且时间后面几乎没字（正文里偶尔提到时间，尾巴会很长）。"""
    m = TIME_RE.search(o['text'])
    if not m:
        return False
    return len(norm(o['text'][m.end():])) <= 8


REPLY_TO = re.compile(r'^回复\s*([^：:\n]{1,20}?)\s*[：:]\s*')


def split_reply_to(text):
    """读者回复的「回复 某某：」前缀单独拎出来，正文保持干净。"""
    m = REPLY_TO.match(text or '')
    if m:
        return m.group(1).strip(), text[m.end():].strip()
    return '', text


def cut_reply_avatar(im, W, y, out_path, size=96, x_range=None, min_d=None):
    """回复行左侧的小头像（缩进后约在 x=0.14~0.20W）。

    只用高度定尺寸、只用左边缘定中心：这个窗口上方可能压着上一行的文字尾巴，
    按外接框宽高算会把头像裁小。头像左边缘一定干净（文字都在右边）。
    PDF 渲染图的列距和手机截图不同，x_range/min_d 供调用方现场标定。
    """
    x0, x1 = x_range or (int(W * 0.135), int(W * 0.205))
    y0, y1 = max(0, int(y)), min(im.size[1], int(y) + 80)
    sub = im.crop((x0, y0, x1, y1)).convert('RGB')
    px = sub.load()
    w, h = sub.size
    xs, ys = [], []
    for yy in range(h):
        for xx in range(w):
            r, g, b = px[xx, yy]
            if not (r > 238 and g > 238 and b > 238):
                xs.append(xx)
                ys.append(yy)
    if not xs:
        return None
    bh = max(ys) - min(ys) + 1
    if bh < (min_d or int(W * 0.02)) * 0.6:   # 只是一行文字，不是头像
        return None
    d = max(bh, min_d or int(W * 0.052))      # 浅色头像会被低估，给个下限
    left = min(xs) + x0
    cx = left + bh / 2
    cy = (min(ys) + max(ys)) / 2 + y0
    box = (int(cx - d / 2), int(cy - d / 2), int(cx + d / 2), int(cy + d / 2))
    box = (max(0, box[0]), max(0, box[1]), min(im.size[0], box[2]), min(im.size[1], box[3]))
    im.crop(box).resize((size, size), Image.LANCZOS).save(out_path, 'JPEG', quality=88)
    return box


# ---------------- 3. 逐条还原 ----------------
CIRCLED = re.compile(r'[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮]')
FIXDICT = [('现哥', '玑哥')]       # 本号读者对作者的固定称呼，OCR 常把「玑」认成「现」
TRAIL_JUNK = set('起心又以山止比凸©®＠@谷圖0')


def clean_text(t):
    t = t or ''
    t = CIRCLED.sub('', t)
    t = re.sub(r'(?<=[\u4e00-\u9fa5])[°◎●○©®](?=[\u4e00-\u9fa5])', '', t)
    if len(t) > 3:
        t = re.sub(r'[°◎●○©®]', '', t)
    if t.count('（') > t.count('）'):
        t = t[:t.rfind('（')] + t[t.rfind('（') + 1:]
    for a, b in FIXDICT:
        t = t.replace(a, b)
    if len(t) >= 2 and t[-1] in TRAIL_JUNK and re.match(r'[\u4e00-\u9fa5]', t[-2]):
        t = t[:-1]
    return strip_emoji(t)


def cut_avatar(im, av, out_path, size=96):
    """按锚点外接框裁圆形头像，正方形裁切后由 CSS 做圆形。

    头像本身是正方形；外接框宽度若明显大于高度，是右侧昵称被扫进来了
    （PDF 白底图用「非白即头像」标定时常见），此时以高度为准、左边缘对齐，
    否则裁切框会偏大偏右。手机截图上宽高接近，行为不变。
    """
    W, H = im.size
    w, h = av['x1'] - av['x0'], av['y1'] - av['y0']
    wide = w > h * 1.25                     # 宽度异常 → 右侧混入昵称，按高度取
    if wide:
        d = max(h, 60)
        cx = av['x0'] + d / 2
    else:
        d = max(w, 60)
        cx = (av['x0'] + av['x1']) / 2
    cy = (av['y0'] + av['y1']) / 2
    if not wide:                            # 手机截图右缘含背景，略收；PDF 高度已是精确值
        d = int(d * 0.94)
    box = (int(cx - d / 2), int(cy - d / 2), int(cx + d / 2), int(cy + d / 2))
    box = (max(0, box[0]), max(0, box[1]), min(W, box[2]), min(H, box[3]))
    im.crop(box).resize((size, size), Image.LANCZOS).save(out_path, 'JPEG', quality=88)
    return box


def parse(img_path, lines_json, out_dir, avatar_key, main_x=None, anchor_h=None, calib=None,
          reply_av_x=None, reply_av_min=None):
    """avatar_key = 文章日期（接口发布时间），读者头像落在 assets/avatars/<日期>/ 下。"""
    os.makedirs(out_dir, exist_ok=True)
    avatar_dir = os.path.join(out_dir, 'assets', 'avatars', avatar_key)
    if os.path.isdir(avatar_dir):                 # 重跑时清掉上次多出来的 mNN.jpg
        shutil.rmtree(avatar_dir)
    os.makedirs(avatar_dir, exist_ok=True)

    opts = dict(calib or {})
    if anchor_h:
        opts['h_range'] = anchor_h
    im, W, H, av = calibrate(img_path, **opts)
    lines = json.load(open(lines_json))
    lines.sort(key=lambda r: r['y'])

    y_hdr, expected_count = detect_header(lines)
    if y_hdr is None:
        sys.exit('未找到「留言」分界行，几何标定失败，停止')
    av = [a for a in av if a['y0'] > y_hdr]
    if not (5 <= len(av) <= 200):
        sys.exit('头像锚点 %d 个，不在可信区间，停止' % len(av))

    # 分栏阈值按图宽等比缩放（1284 宽时主评层 240、回复层 240-420）
    main_edge = main_x or int(W * 0.187)
    rep_edge = int(W * 0.327)

    items, dropped, footer_y = [], [], H
    for i, a in enumerate(av):
        y0 = a['y0']
        y_end = min(av[i + 1]['y0'] if i + 1 < len(av) else H, footer_y)
        rows = merge_rows([r for r in lines if y0 - 25 <= r['y'] < y_end - 25])
        mains = [o for o in rows if o['x'] < main_edge]
        reps = [o for o in rows if main_edge <= o['x'] <= rep_edge]
        if not mains:
            dropped.append((y0, '无主栏文字'))
            continue
        head = mains[0]
        nick, loc, tm = split_head(head['text'])
        body_rows = [o for o in mains[1:]
                     if o['x'] < main_edge - int(W * 0.023) and not is_emoji_row(o)]
        # 头部正下方 <30px 的低分行是徽章/重复框（如「FowerV I別」），不是正文
        body_rows = [o for o in body_rows
                     if not (o['y'] - head['y'] < 30 and row_conf(o) < 0.6)]
        body = ''.join(row_text(o) for o in body_rows)
        it = dict(idx=i + 1, nick=nick, loc=loc, time=tm, like=like_of(rows[:1]),
                  text=clean_text(body), replies=[], y=y0)

        # 一个主评下可以挂多条回复（作者 + 其他读者），按「带头部时间的行」切块
        blocks, cur = [], None
        for o in reps:
            if cur is None or is_reply_header(o):
                cur = [o]
                blocks.append(cur)
            else:
                cur.append(o)
        for k, blk in enumerate(blocks, 1):
            rh = blk[0]
            rn, rl, rt = split_head(rh['text'])
            rbody = clean_text(''.join(row_text(o) for o in blk[1:] if not is_emoji_row(o)))
            rto, rbody = split_reply_to(rbody)
            is_author = ('作者' in rh['text'])
            rep = dict(nick=rn, loc=rl, time=rt, text=rbody, is_author=is_author,
                       like=like_of([rh]) or _like_from_text(rh['text']),
                       reply_to=rto, avatar='')
            if is_author:
                rep['avatar'] = 'assets/author_avatar.jpg'
            else:                          # 读者之间的回复：头像也从截图里裁
                name = 'r%02d_%02d.jpg' % (it['idx'], k)
                if cut_reply_avatar(im, W, rh['y'], os.path.join(avatar_dir, name),
                                    x_range=reply_av_x, min_d=reply_av_min):
                    rep['avatar'] = 'assets/avatars/%s/%s' % (avatar_key, name)
            it['replies'].append(rep)

        # 页尾作者名片/二维码：无时间、无正文 → 作为评论区下边界
        if not it['time'] and not norm(it['text']):
            dropped.append((y0, '页尾名片: %s' % it['nick']))
            footer_y = min(footer_y, y0)
            continue
        it['avatar'] = 'assets/avatars/%s/m%02d.jpg' % (avatar_key, it['idx'])
        cut_avatar(im, a, os.path.join(avatar_dir, 'm%02d.jpg' % it['idx']))
        items.append(it)

    actual_count = len(items) + sum(len(item['replies']) for item in items)
    if expected_count is None:
        count_status = 'unavailable'
    elif actual_count == expected_count:
        count_status = 'matched'
    else:
        count_status = 'mismatched'

    data = dict(
        geometry=dict(img=[W, H], header_y=y_hdr, avatar_count=len(av),
                      avatar_x=[min(a['x0'] for a in av), max(a['x1'] for a in av)],
                      avatar_y0=av[0]['y0'], main_edge=main_edge, rep_edge=rep_edge),
        emoji_policy='全部丢弃，不设占位符',
        items=items, dropped=dropped,
        count_check=dict(expected=expected_count, actual=actual_count, status=count_status))
    if actual_count == 0 and expected_count != 0:
        data['comment_error'] = '未识别到留言，无法确认留言获取成功'
    with open(os.path.join(out_dir, 'comments.json'), 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return data


def to_markdown(data, heading='留言区'):
    out = ['## ' + heading, '']
    total = len(data['items']) + sum(len(x['replies']) for x in data['items'])
    source = '微信接口' if data.get('source') == 'network' else '截图 OCR 还原 · 表情已全弃'
    out.append('> 共 %d 条（主评 %d / 回复 %d）· %s'
               % (total, len(data['items']), total - len(data['items']), source))
    out.append('')
    for it in data['items']:
        meta = ' · '.join(x for x in [it['loc'], it.get('time_abs') or it['time']] if x)
        out.append('**%s**%s' % (it['nick'], ('　' + meta) if meta else ''))
        out.append('')
        if it['text']:
            out.append(it['text'])
            out.append('')
        for r in it['replies']:
            who = r['nick'] + ('（作者）' if r.get('is_author') else '')
            pre = ('回复 %s：' % r['reply_to']) if r.get('reply_to') else ''
            out.append('> %s：%s%s' % (who, pre, r['text']))
            out.append('')
    return '\n'.join(out)


if __name__ == '__main__':
    if len(sys.argv) < 4:
        sys.exit('usage: python3 parse_comments.py <截图> <lines.json> <输出目录> [头像目录名=日期]')
    key = sys.argv[4] if len(sys.argv) > 4 else 'test'
    d = parse(sys.argv[1], sys.argv[2], sys.argv[3], key)
    print('条目', len(d['items']), '回复', sum(len(x['replies']) for x in d['items']),
          '丢弃', d['dropped'])
    for i, x in enumerate(d['items'], 1):
        print('%2d %-14s|%-4s|%-5s|赞%-4s|%4d字|回复%d' %
              (i, x['nick'][:12], x['loc'], x['time'], x['like'], len(norm(x['text'])),
               len(x['replies'])))

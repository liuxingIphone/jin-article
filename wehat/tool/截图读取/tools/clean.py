# -*- coding: utf-8 -*-
# 来源：2026-12-07 一次性跑通的实现，原样迁入。
# 状态：未按命令行参数改造，顶部路径常量仍指向当时的输入；逻辑可复用，首次使用前改常量并按 8.2.3/8.2.4 补自校准与门禁。
# 用途：S7 表情与符号清理、字符统计
import json, re, difflib

SRC = '/tmp/B_auto.json'
OUT = '/tmp/comments_final.json'

B = json.load(open(SRC))
P = json.load(open('/tmp/pdf_comments.json'))['items']

# ---------- 清理规则（只在截图内部自洽，不引入外部知识） ----------
CIRCLED = re.compile(r'[①-⑳⓪-⓿㊀-㊉]')
STRAY   = re.compile(r'[°◎●○◆◇※¤※]+')
BOX     = re.compile(r'[□▯▢▣▓▒░]+')
ZW      = re.compile(r'[\u200b-\u200f\ufeff]')

NICK_MAP = {
    '平常心20220. 0': '平常心2022',   # 尾部「0. 0」是徽章残字
    '风投小兵 X':     '风投小兵',      # 尾部 X 是认证徽章
    'w宝宝Q':         'vv宝宝',        # 开头 W 是 vv 连字，尾部 Q 是 🎈
    '小猪可汗凶':      '小猪可汗',      # 尾部 凶 是徽章
}

# emoji 被认成汉字，按唯一上下文定位（均已像素核实为彩色）
TEXT_FIX = [
    ('卓尔不群起', '卓尔不群'),
    ('大狗啃得留', '大狗啃得'),
    ('现哥', '玑哥'),                 # 内部 7:3 多数 + 高清截图复核
]

def clean_text(s):
    t = s or ''
    t = ZW.sub('', t)
    t = CIRCLED.sub('', t)
    t = BOX.sub('', t)
    t = STRAY.sub('', t)
    for a, b in TEXT_FIX:
        t = t.replace(a, b)
    # 孤立不配对的全角左括号
    while t.count('（') > t.count('）'):
        i = t.rfind('（')
        t = t[:i] + t[i+1:]
    # 收尾：去多余空格与孤立标点残渣
    t = re.sub(r'[ \u3000]+', ' ', t).strip()
    t = re.sub(r'^[，、。;；:：]+', '', t)
    return t

def clean_nick(s):
    n = (s or '').strip()
    n = NICK_MAP.get(n, n)
    n = CIRCLED.sub('', n)
    n = STRAY.sub('', n)
    n = re.sub(r'[ \u3000]+$', '', n)
    if n.count('（') > n.count('）'):
        n = n.replace('（', '')
    return n.strip()

items = []
for i, x in enumerate(B, 1):
    it = dict(
        idx=i,
        nick=clean_nick(x['nick']),
        loc=x['loc'],
        time=x['time'],
        like=x['like'],
        text=clean_text(x['text']),
        replies=[],
    )
    for r in (x.get('replies') or []):
        it['replies'].append(dict(
            nick=clean_nick(r['nick']),
            loc=r['loc'],
            time=r['time'],
            like=r['like'],
            reply_to='',          # 作者回复默认指向主评，不显示前缀
            is_author=True,
            text=clean_text(r['text']),
        ))
    items.append(it)

json.dump(items, open(OUT, 'w'), ensure_ascii=False, indent=1)

# ---------- 与 PDF 文字层对照（PDF 文字层本来就无 emoji） ----------
def norm(s): return re.sub(r'\s+', '', s or '')

print(f"{'#':>3} {'昵称':<14} {'正文 sim':>8} {'OCR/PDF':>10} {'回复 sim':>8}  残留")
worst = []
for i, (a, p) in enumerate(zip(items, P), 1):
    ta, tp = norm(a['text']), norm(p['text'])
    s = difflib.SequenceMatcher(None, ta, tp).ratio()
    rs = 1.0
    if a['replies'] and p.get('replies'):
        rs = difflib.SequenceMatcher(None, norm(a['replies'][0]['text']), norm(p['replies'][0]['text'])).ratio()
    ops = [(t, ta[i1:i2], tp[j1:j2]) for t, i1, i2, j1, j2 in
           difflib.SequenceMatcher(None, ta, tp).get_opcodes() if t != 'equal']
    mark = '' if (s >= 0.999 and rs >= 0.999) else '  <<'
    print(f"{i:3d} {a['nick'][:14]:<14} {s:8.4f} {len(ta):4d}/{len(tp):<5d} {rs:8.4f}  {ops[:2]}{mark}")
    if s < 0.999 or rs < 0.999:
        worst.append((i, s, ops))

print(f"\n完全一致: {sum(1 for i,(a,p) in enumerate(zip(items,P),1) if difflib.SequenceMatcher(None,norm(a['text']),norm(p['text'])).ratio()>=0.999)} / 28")
print("主评总字数:", sum(len(norm(x['text'])) for x in items), "| PDF:", sum(len(norm(x['text'])) for x in P))
print("回复总字数:", sum(len(norm(r['text'])) for x in items for r in x['replies']),
      "| PDF:", sum(len(norm(r['text'])) for x in P for r in (x.get('replies') or [])))

# 残留检查
allt = ''.join(x['text'] + ''.join(r['text'] for r in x['replies']) + x['nick'] for x in items)
bad = {c: allt.count(c) for c in '①②③④⑤⑥⑦°◎●○（' if allt.count(c)}
print("残留异常字符:", bad or "无")
print("仍含 emoji 码位:", [c for c in allt if ord(c) > 0x1F000] or "无")

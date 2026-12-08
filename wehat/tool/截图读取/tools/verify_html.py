# -*- coding: utf-8 -*-
# 来源：2026-12-07 一次性跑通的实现，原样迁入。
# 状态：未按命令行参数改造，顶部路径常量仍指向当时的输入；逻辑可复用，首次使用前改常量并按 8.2.3/8.2.4 补自校准与门禁。
# 用途：早期版反抽校验（按 .cm 结构抽取），留作对照
import json, re, html as H, difflib, os

path = 'B-截图.html'
h = open(path, encoding='utf-8').read()
src = json.load(open('/tmp/B_auto.json'))
pdf = json.load(open('/tmp/pdf_comments.json'))['items']

# ---- 1) 从 HTML 反向抽取 ----
blocks = re.findall(r'<div class="cm">(.*?)(?=<div class="cm">|</section>)', h, re.S)
print("HTML 主评块:", len(blocks))
rows = []
for b in blocks:
    av = re.search(r'<div class="cm-avatar"><img src="([^"]+)"', b)
    nick = re.search(r'<span class="cm-nick">(.*?)</span>', b)
    text = re.search(r'<div class="cm-text">(.*?)</div>', b, re.S)
    rep  = re.search(r'<div class="cm-rep-text">(.*?)</div>', b, re.S)
    rows.append(dict(avatar=av.group(1) if av else None,
                     nick=H.unescape(nick.group(1)) if nick else '',
                     text=H.unescape(text.group(1)) if text else '',
                     reply=H.unescape(rep.group(1)) if rep else ''))

def norm(s): return re.sub(r'\s+', '', s or '')

# ---- 2) HTML 与数据源一致性 ----
loss = 0
for i, (r, s) in enumerate(zip(rows, src), 1):
    if norm(r['text']) != norm(s['text']):
        loss += 1
        print(f"  渲染差异 #{i}: html {len(norm(r['text']))} vs src {len(norm(s['text']))}")
    if norm(r['reply']) != norm(s['replies'][0]['text']) if s['replies'] else False:
        loss += 1
        print(f"  回复渲染差异 #{i}")
print("渲染无损:", loss == 0, "| 差异数:", loss)

# ---- 3) 与 PDF 终检 ----
bad = []
for i, (r, p) in enumerate(zip(rows, pdf), 1):
    s1 = difflib.SequenceMatcher(None, norm(r['text']), norm(p['text'])).ratio()
    s2 = difflib.SequenceMatcher(None, norm(r['reply']), norm(p['replies'][0]['text'])).ratio() if p.get('replies') else 0
    if s1 < 0.99 or s2 < 0.99:
        bad.append((i, round(s1, 3), round(s2, 3)))
print("成稿与 PDF 完全一致:", 28 - len(bad), "/ 28")
for b in bad: print("   待复核:", b)

# ---- 4) 头像与条目对应 ----
missing = [r['avatar'] for r in rows if not r['avatar'] or not os.path.exists(r['avatar'])]
print("头像缺失:", missing or "无")
nums = [int(re.search(r'm(\d+)', r['avatar']).group(1)) for r in rows]
print("头像序号连续 1..28:", nums == list(range(1, 29)))

# ---- 5) 字段完整性 ----
for i, r in enumerate(rows, 1):
    if not r['nick'] or not r['text']:
        print("字段空缺:", i, r['nick'])
print("字段检查完成")
print("\n总字符: 主评", sum(len(norm(r['text'])) for r in rows),
      "| 回复", sum(len(norm(r['reply'])) for r in rows))

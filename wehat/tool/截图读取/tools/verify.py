# -*- coding: utf-8 -*-
# 来源：2026-12-07 一次性跑通的实现，原样迁入。
# 状态：未按命令行参数改造，顶部路径常量仍指向当时的输入；逻辑可复用，首次使用前改常量并按 8.2.3/8.2.4 补自校准与门禁。
# 注意：下方 BASE 指向的原项目目录已于 2026-12-09 删除，首次使用前必须改为新路径（如 wehat 下的工作目录）。
# 用途：10.2 第二遍验证：从 HTML 反抽，与数据源逐字对照
"""第二遍验证：从生成的 HTML 反抽，与数据源逐字对照"""
import json, os, re, html as H

BASE = '/Users/00393998/Documents/WorkBuddy/公众号HTML归档/_对比'
DATA = json.load(open('/tmp/comments_final.json'))
P = json.load(open('/tmp/pdf_comments.json'))['items']

def norm(s):
    return re.sub(r'\s+', '', s or '')

def unesc(s):
    return H.unescape(s)

def check(path, name):
    h = open(path, encoding='utf-8').read()
    print(f"\n===== {name} =====")
    print("文件大小 %.1f KB" % (os.path.getsize(path)/1024))

    items = re.findall(r'<div class="ct-item">(.*?)</div></div>', h, re.S)
    print("反抽条目:", len(items))

    # 文本
    texts = re.findall(r'<div class="ct-text">(.*?)</div>', h, re.S)
    texts = [unesc(re.sub(r'<[^>]+>', '', t)) for t in texts]
    print("ct-text 数:", len(texts), "(应 56 = 28 主评 + 28 回复)")

    # 作者标签
    roles = h.count('<span class="ct-role">作者</span>')
    print("「作者」绿字标签:", roles)

    # 头像
    srcs = re.findall(r'src="(img2/[^"]+)"', h)
    miss = sorted({s for s in srcs if not os.path.exists(os.path.join(BASE, s))})
    print("头像引用:", len(srcs), "唯一:", len(set(srcs)), "缺失:", miss or "无")
    av_n = re.findall(r'src="img2/m(\d{2})\.jpg"', h)
    seq = sorted({int(x) for x in av_n})
    print("主评头像序号:", f"{seq[0]}..{seq[-1]}", "连续:", seq == list(range(1, 29)))

    # 结构与样式
    print("div 平衡:", h.count('<div') == h.count('</div>'), "| ct-item:", h.count('class="ct-item"'))
    for k in ['#8c8c8c', '#191919', '#0dc161']:
        print(f"  取色 {k}:", h.count(k))
    print("残留旧样式 .cm- 使用:", h.count('class="cm"'), "| 旧蓝色 #576b95:",
          h.count('color:#576b95'))
    print("emoji 码位:", [c for c in h if 0x1F000 < ord(c) < 0x1FAFF] or "无")

    # 与数据源逐字比对
    dh = []
    for it in DATA:
        dh.append(it['text'])
        for r in it['replies']:
            dh.append(r['text'])
    dh_n = [norm(x) for x in dh]
    th_n = [norm(x) for x in texts]
    diff = [(i, a, b) for i, (a, b) in enumerate(zip(dh_n, th_n), 1) if a != b]
    print("数据源与 HTML 差异:", len(diff))
    for d in diff[:5]:
        print("   #", d[0], d[1][:40], "!=", d[2][:40])

    # 与 PDF 终检
    same = 0
    for it, p in zip(DATA, P):
        ok = norm(it['text']) == norm(p['text'])
        rok = True
        if it['replies'] and p.get('replies'):
            rok = norm(it['replies'][0]['text']) == norm(p['replies'][0]['text'])
        same += 1 if (ok and rok) else 0
    print("与 PDF 完全一致:", f"{same} / 28")
    print("总字数 主评:", sum(len(norm(x['text'])) for x in DATA),
          "| 回复:", sum(len(norm(r['text'])) for x in DATA for r in x['replies']))

check(os.path.join(BASE, 'comments-only.html'), 'comments-only.html')
check(os.path.join(BASE, 'B-截图.html'), 'B-截图.html')

# -*- coding: utf-8 -*-
# 来源：2026-12-07 一次性跑通的实现，原样迁入。
# 状态：未按命令行参数改造，顶部路径常量仍指向当时的输入；逻辑可复用，首次使用前改常量并按 8.2.3/8.2.4 补自校准与门禁。
# 用途：从 PDF 内容流取头像与正文字号分层
import re, zlib, struct, os, json
data=open("/Users/00393998/Downloads/乡音难改~.pdf","rb").read()
objs={}
for m in re.finditer(rb"(\d+)\s+0\s+obj(.*?)endobj", data, re.S):
    objs[int(m.group(1))]=m.group(2)
def raw_stream(num):
    b=objs.get(num,b""); i=b.find(b"stream")
    if i<0: return None
    s=b[i+6:].lstrip(b"\r\n"); j=s.rfind(b"endstream")
    return s[:j] if j>0 else s
def decoded(num):
    s=raw_stream(num); b=objs.get(num,b"")
    if s is None: return None
    if b"/FlateDecode" in b:
        try: return zlib.decompress(s)
        except Exception: return None
    return s
pages=sorted([n for n,b in objs.items() if re.search(rb"/Type\s*/Page[^s]", b)])

def mul(m1,m2):
    a1,b1,c1,d1,e1,f1=m1; a2,b2,c2,d2,e2,f2=m2
    return (a1*a2+b1*c2,a1*b2+b1*d2,c1*a2+d1*c2,c1*b2+d1*d2,e1*a2+f1*c2+e2,e1*b2+f1*d2+f2)

draws=[]
for pi,pnum in enumerate(pages,1):
    body=objs[pnum]
    xmap={k.decode():int(v) for k,v in re.findall(rb"/(X\d+)\s+(\d+)\s+0\s+R", body)}
    m=re.search(rb"/Contents\s+(\d+)\s+0\s+R", body)
    if not m: continue
    c=decoded(int(m.group(1)))
    if not c: continue
    ctm=(1,0,0,1,0,0); st=[]
    for line in c.split(b"\n"):
        t=line.strip()
        if t==b"q": st.append(ctm)
        elif t==b"Q":
            if st: ctm=st.pop()
        elif t.endswith(b" cm"):
            n=t[:-3].split()
            if len(n)==6:
                try: ctm=mul(ctm, tuple(float(x) for x in n))
                except ValueError: pass
        elif t.endswith(b" Do"):
            nm=t[:-3].strip().decode("latin1").lstrip("/")
            a,b_,cc,d,e,f=ctm
            w,h=abs(a),abs(d)
            if abs(w-h)<0.5 and 10<w<40:
                draws.append(dict(page=pi, name=nm, obj=xmap.get(nm), x=round(e,1), y=round(f,1), size=round(w,1)))

print("方形头像绘制数:", len(draws))
from collections import Counter
print("尺寸分布:", Counter(d['size'] for d in draws))
for p in range(1,9):
    ps=[d for d in draws if d['page']==p]
    if ps:
        print(f"p{p}: {len(ps)} 个 | sizes {Counter(d['size'] for d in ps)}")
json.dump(draws, open('/tmp/pdf_draws.json','w'), ensure_ascii=False, indent=1)

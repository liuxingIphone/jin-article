#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把一篇文章的正文「添加」到腾讯文档《2026年》金渐成全集。

只做添加，不修改已有内容：
  - 按「日期_标题」在文档里查，已存在就跳过（同一篇不会写两次）；
  - 不存在就追加到文档末尾，格式与现有文章逐字对齐（见下）。

写入格式（与现有文章完全一致）：
  h3  2026-12-11_药不能停~          Calibri 10.5pt 蓝 4F81BD 加粗，heading 3
  p   药不能停~                      宋体 14pt 黑 000000
  p   原文地址: https://mp.../s/xxxx  宋体 14pt
  p   <正文各段，每段一个段落>          宋体 14pt
  p   金渐成                          宋体 14pt
  文章前固定 6 个空段落作分隔。

本脚本被两条归档链路（pipeline.emit / generate_archive.generate）在写完 md/html 后调用，
也可单独命令行运行：

  python3 sync_tencent_doc.py --title "药不能停~" --date 2026-12-11 \
      --url "https://mp.weixin.qq.com/s/xxxx" --paragraphs-file out/xx/body_paras.json
  python3 sync_tencent_doc.py --meta out/2026-12-11_药不能停~/meta.json

依赖：本机 tencent-docs 插件的 tencentdocs.py（glob 取最新版本，避免版本升级断链）。
腾讯文档连接失败不抛异常，返回 dict(ok=False, reason=...)，由调用方决定是否阻断。
"""
import argparse
import glob
import html as htmllib
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

DOC_FILE_ID = 'DT2pZTFNycU1SRm91'
DOC_URL = 'https://docs.qq.com/doc/DT2pZTFNycU1SRm91'

# 内联样式常量：与现有文章逐字对齐（实测 insert_html_content 尊重内联样式）
# 标题：Calibri 10.5pt 蓝 4F81BD 加粗，heading 3
# 正文：宋体 14pt 黑，段后 10pt、行距 1.15（与现有文章段落属性一致）
H3_STYLE = 'font-family:Calibri;font-size:10.5pt;color:#4F81BD;font-weight:bold'
P_STYLE = 'font-family:宋体;font-size:14pt;color:#000000;margin-bottom:10pt;line-height:1.15'
BLANK_PARA = '<p><br></p>'          # <p></p> 会被吞掉，必须用 <br>
# 文档末尾自带 1 个空段落，再补 5 个即凑成文章间的 6 空段落分隔。
# 用 get_last_operable_pos 的 idx 插入，插入点就在末尾那 1 个空段落处。
SEP_BLANKS = 5


def _find_cli():
    """找 tencentdocs.py（取版本号最大的缓存目录），返回 (py_path, cwd)。"""
    pat = os.path.expanduser(
        '~/.workbuddy/plugins/cache/workbuddy-builtin/tencent-docs-plugin/'
        '*/skills/tencent-docs/tencentdocs.py')
    cands = sorted(glob.glob(pat))
    if not cands:
        return None, None
    py = cands[-1]
    return py, os.path.dirname(py)


def _call(py, cwd, tool, args, timeout=60):
    """调一个 tencentdocs.py tdoc_call，返回 data dict 或抛 RuntimeError。"""
    cmd = [sys.executable, py, 'tdoc_call', 'tencent-docs', tool,
           json.dumps(args, ensure_ascii=False)]
    env = dict(os.environ)
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       env=env, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError('tdoc_call %s 退出码 %d: %s' % (tool, r.returncode, r.stderr[:300]))
    try:
        resp = json.loads(r.stdout)
    except Exception:
        raise RuntimeError('tdoc_call %s 返回非 JSON: %s' % (tool, r.stdout[:300]))
    if 'error' in resp:
        raise RuntimeError('tdoc_call %s 报错: %s' % (tool, str(resp['error'])[:300]))
    inner = json.loads(resp['result']['content'][0]['text'])
    return inner.get('data', inner)


def _article_marker(date, title):
    return '%s_%s' % (date or 'undated', title or 'untitled')


# 与 generate_archive.sanitize_url 同口径：原文地址只写短链/公开链接，凭据一律不落盘。
_PUBLIC_KEEP = ('__biz', 'mid', 'idx', 'sn')
_CRED_KEYS = {
    'key', 'pass_ticket', 'uin', 'exportkey', 'chksm', 'poc_token',
    'sessionid', 'session_us', 'wx_header', 'ascene', 'subscene',
    'devicetype', 'version', 'lang', 'nettype', 'fontgear', 'abtest_cookie',
    'clicktime', 'enterid', 'from', 'isappinstalled', 'isappinstall',
    'scene', 'srcid', 'sharer_sharetime', 'sharer_shareid', 'sharer_shareinfo',
}


def sanitize_url(url):
    if not url:
        return url
    p = urlparse(url)
    q = parse_qs(p.query)
    if p.path.startswith('/s/') and len(p.path) > 3:
        return url
    if all(k in q for k in _PUBLIC_KEEP):
        return 'https://mp.weixin.qq.com/s?' + urlencode(
            {k: q[k][0] for k in _PUBLIC_KEEP}, safe='=')
    kept = {k: v[0] for k, v in q.items() if k.lower() not in _CRED_KEYS}
    base = '%s://%s%s' % (p.scheme or 'https', p.netloc or 'mp.weixin.qq.com', p.path)
    return '%s?%s' % (base, urlencode(kept, safe='=')) if kept else base


def build_html(date, title, url, paragraphs):
    """构造待追加文章的 HTML（不含前置空段落）。"""
    marker = _article_marker(date, title)
    clean_url = sanitize_url(url)
    out = ['<h3 style="%s">%s</h3>' % (H3_STYLE, htmllib.escape(marker)),
           '<p style="%s">%s</p>' % (P_STYLE, htmllib.escape(title or ''))]
    if clean_url:
        out.append('<p style="%s">%s</p>' % (P_STYLE, htmllib.escape('原文地址: ' + clean_url)))
    for para in (paragraphs or []):
        p = (para or '').strip()
        if p:
            out.append('<p style="%s">%s</p>' % (P_STYLE, htmllib.escape(p)))
    out.append('<p style="%s">金渐成</p>' % P_STYLE)
    return ''.join(out)


def sync(title, date, url, paragraphs, doc_file_id=None, verbose=True):
    """把文章添加到腾讯文档。返回 dict(ok, action, reason)。action: added/skipped/error。

    paragraphs 传正文段落列表（纯文本，不含留言）。
    doc_file_id 缺省用内置的《2026年》文档。
    """
    res = dict(ok=False, action='error', reason='')
    fid = doc_file_id or DOC_FILE_ID
    marker = _article_marker(date, title)
    try:
        py, cwd = _find_cli()
        if not py:
            res['reason'] = '找不到 tencentdocs.py（插件未安装？）'
            return res

        # 1) 查重：已存在就跳过（只添加，不修改）
        found = _call(py, cwd, 'doc.find', {'file_id': fid, 'text': marker})
        hits = found.get('text_and_locations') or []
        if hits:
            res.update(ok=True, action='skipped', reason='文档已存在「%s」' % marker)
            if verbose:
                print('  腾讯文档：已存在「%s」，跳过' % marker)
            return res

        # 2) 取末尾可操作位置
        pos_data = _call(py, cwd, 'doc.get_last_operable_pos', {'file_id': fid})
        idx = pos_data['position']

        # 3) 在末尾插入：6 空段落 + 文章（内联样式，层级 h3 一次到位）
        html_text = BLANK_PARA * SEP_BLANKS + build_html(date, title, url, paragraphs)
        _call(py, cwd, 'doc.insert_html_content',
              {'file_id': fid, 'idx': idx, 'html_text': html_text})

        res.update(ok=True, action='added', reason='已添加「%s」到末尾' % marker,
                   idx=idx, url=DOC_URL)
        if verbose:
            print('  腾讯文档：已添加「%s」到末尾（%d 段正文）' % (marker, len(paragraphs or [])))
        return res
    except Exception as e:
        res['reason'] = str(e)[:400]
        if verbose:
            print('  腾讯文档：失败（不影响归档）：%s' % res['reason'])
        return res


def main():
    ap = argparse.ArgumentParser(description='把文章正文添加到腾讯文档《2026年》金渐成全集')
    ap.add_argument('--meta', help='出稿目录的 meta.json（含 title/date/url/paragraphs）')
    ap.add_argument('--title')
    ap.add_argument('--date')
    ap.add_argument('--url', default='')
    ap.add_argument('--paragraphs-file', help='正文段落 JSON 数组文件；不传则从 meta 读 paragraphs')
    ap.add_argument('--paragraph', action='append', default=[], help='单段正文，可重复传')
    ap.add_argument('--doc-file-id', default=DOC_FILE_ID)
    ap.add_argument('--no-doc', action='store_true', help='只构造 HTML 不写文档（调试用）')
    a = ap.parse_args()

    paras = None
    if a.meta:
        m = json.load(open(a.meta, encoding='utf-8'))
        title = a.title or m.get('title') or ''
        date = a.date or m.get('date') or ''
        url = a.url or m.get('url') or ''
        paras = (json.load(open(a.paragraphs_file, encoding='utf-8'))
                 if a.paragraphs_file else m.get('paragraphs') or [])
    else:
        title, date = a.title or '', a.date or ''
        url = a.url
        paras = (json.load(open(a.paragraphs_file, encoding='utf-8'))
                 if a.paragraphs_file else a.paragraph)
    if not title or not date:
        sys.exit('需要 --title 和 --date（或 --meta）')

    if a.no_doc:
        print(build_html(date, title, url, paras))
        return
    r = sync(title, date, url, paras, doc_file_id=a.doc_file_id)
    print(json.dumps(r, ensure_ascii=False))


if __name__ == '__main__':
    main()

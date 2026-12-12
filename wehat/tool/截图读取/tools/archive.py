# -*- coding: utf-8 -*-
"""归档：把截图读取的产物按「网络抓包」同一套口径落盘，并进文章目录。

落盘位置（与 generate_archive.py 完全一致）：
  md     wehat/md/天玑全集/金渐成/[日期]标题.md
  文章页 wehat/html/金渐成/日期_标题.html
  头像   wehat/html/金渐成/assets/avatars/<日期>/mNN.jpg
  目录   wehat/html/金渐成/index.html

同名文件**直接覆盖**：同一篇文章重跑多少次，落盘都只有一份，目录清单按
文件名 upsert，不会重复追加条目。

日期一律取接口返回的发布时间（`var ct`），不用截图里的「6小时前」。
"""
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent          # 截图读取/tools
TOOL = HERE.parent                              # 截图读取
WECHAT = TOOL.parents[1]                        # wehat/
CAPTURE = WECHAT / 'tool' / '网络抓包'

# 复用抓包那边的链接脱敏与目录清单逻辑，避免两套实现走偏
sys.path.insert(0, str(CAPTURE))
from generate_archive import sanitize_url, load_articles, write_index  # noqa: E402

MD_DIR = WECHAT / 'md' / '天玑全集' / '金渐成'
HTML_DIR = WECHAT / 'html' / '金渐成'
AV_DIR = HTML_DIR / 'assets' / 'avatars'
SOURCE_MARK = '_source.txt'     # 目录归属标记，用于同日多篇时不互相覆盖


def safe_name(s, limit=60):
    s = re.sub(r'[\\/:*?"<>|]+', '_', s or '').strip()
    return s[:limit] or 'untitled'


def pick_avatar_dir(date, slug):
    """头像目录按日期分。同一天发了两篇时退化为 日期-2/日期-3，不互相覆盖。

    目录里的 _source.txt 记着属主 slug，据此判断是否是同一篇。
    """
    base = AV_DIR / date
    cand, n = base, 1
    while cand.exists() and (cand / SOURCE_MARK).exists() \
            and (cand / SOURCE_MARK).read_text(encoding='utf-8').strip() != slug:
        n += 1
        cand = AV_DIR / ('%s-%d' % (date, n))
    return cand


def build_md(meta, data, clean_url):
    """与 generate_archive.py 的 md 逐字同构：昵称+作者+时间一行、空行、正文。

    md 是纯文本，不放头像路径；历史 md 没记头像，这里也不加。
    """
    title = meta.get('title') or ''
    lines = ['# ' + title, '', '天玑 金渐成 %s' % (meta.get('date') or ''), '',
             '> 原文地址: [%s](%s)' % (clean_url, clean_url), '']
    paras = [p.strip() for p in (meta.get('paragraphs') or []) if p.strip()]
    if paras:
        lines += ['\n\n'.join(paras), '']
    for it in data['items']:
        lines += ['%s%s%s' % (it['nick'], '作者' if it.get('is_author') else '',
                             it.get('time_abs') or it.get('time') or ''),
                  '', it.get('text') or '', '']
        for r in it['replies']:
            lines += ['%s%s%s' % (r['nick'], '作者' if r.get('is_author') else '',
                                 r.get('time_abs') or r.get('time') or ''),
                      '', r.get('text') or '', '']
    while lines and lines[-1] == '':
        lines.pop()
    return '\n'.join(lines) + '\n'


def archive_paths(date, title, slug):
    return (MD_DIR / ('[%s]%s.md' % (date, safe_name(title))),
            HTML_DIR / ('%s.html' % slug))


def archive(meta, data, slug, out_dir):
    title = meta.get('title') or 'untitled'
    date = meta.get('date') or 'undated'
    clean_url = sanitize_url(meta.get('url') or '')

    md_path, html_path = archive_paths(date, title, slug)
    page_src = Path(out_dir) / 'page.html'
    if not page_src.exists():
        return dict(ok=False, reason='缺 page.html，先跑出稿')

    overwritten = [p.name for p in (md_path, html_path) if p.exists()]
    src_av = Path(out_dir) / 'assets' / 'avatars' / date
    dst_av = pick_avatar_dir(date, slug)

    # 1) md
    MD_DIR.mkdir(parents=True, exist_ok=True)
    md_path.write_text(build_md(meta, data, clean_url), encoding='utf-8')

    # 2) 同日多篇各自引用自己的归档头像目录。
    HTML_DIR.mkdir(parents=True, exist_ok=True)
    if dst_av.name == date:
        shutil.copy2(page_src, html_path)
    else:
        page = page_src.read_text(encoding='utf-8')
        page = page.replace('src="assets/avatars/%s/' % date,
                            'src="assets/avatars/%s/' % dst_av.name)
        html_path.write_text(page, encoding='utf-8')

    # 3) 读者头像：按日期分目录，整目录替换，重跑不留残图
    if src_av.is_dir():
        if dst_av.exists():
            shutil.rmtree(dst_av)
        dst_av.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src_av, dst_av)
        (dst_av / SOURCE_MARK).write_text(slug, encoding='utf-8')

    # 4) 目录清单：按文件名 upsert，重跑不追加
    articles = load_articles()
    entry = {'file': html_path.name, 'title': title, 'date': date}
    for i, a in enumerate(articles):
        if a.get('file') == html_path.name:
            articles[i] = entry
            break
    else:
        articles.append(entry)
    write_index(articles)

    n_av = len(list(dst_av.glob('*.jpg'))) if dst_av.is_dir() else 0
    return dict(ok=True, md=str(md_path), html=str(html_path), avatars=n_av,
                avatar_dir=str(dst_av), overwritten=overwritten,
                index=str(HTML_DIR / 'index.html'))


if __name__ == '__main__':
    if len(sys.argv) < 3:
        sys.exit('usage: python3 archive.py <out目录> <slug>')
    out_dir, slug = sys.argv[1], sys.argv[2]
    d = json.load(open(Path(out_dir) / 'comments.json', encoding='utf-8'))
    meta = json.load(open(Path(out_dir) / 'meta.json', encoding='utf-8'))
    print(archive(meta, d, slug, out_dir))

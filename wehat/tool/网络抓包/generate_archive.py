#!/usr/bin/env python3
"""从抓包快照生成归档文件：md（纯文本，无图） + 文章内容页 + 左目录 index.html。

固定需求：
  - 每篇文章产出 md / html 两份：md → md/天玑全集/金渐成/，html → html/金渐成/。
  - md 不含任何图像，纯文字。
  - 只有 html 含图像：作者头像 assets/author_avatar.jpg、读者头像 assets/avatars/network/，
    用相对路径引用（不用 data:base64 内联，部分预览环境不渲染超长内联图片）。
  - 旧快照或缺少读者头像时使用默认图标。
  - HTML 是一套固定模板：html/金渐成/template/{article,index}.html + assets/{style,toc}.css。
    样式与模板都在 html 目录下，改版只动模板/CSS，不用改脚本。

用法：
  python3 generate_archive.py <快照.json> <发布日期> <原文链接> [标题]
  python3 generate_archive.py <快照.json> <发布日期> <原文链接> [标题] --short-url "https://mp.weixin.qq.com/s/xxxx"

原文链接优先写短链（微信「复制链接」得到的那条，不带任何参数）。若传入的是抓包用的
完整链接，脚本会自动剥掉 key/pass_ticket/uin/exportkey 等登录凭据，只保留
__biz/mid/idx/sn 重建为公开链接——短时效凭据绝不会写进 md/html。
`--short-url` 用于显式指定落盘的短链（抓取用长链接、展示用短链时用）。

默认从快照 JSON 读正文与评论，文件名 = md/[日期]标题.md 与 html/日期_标题.html，
并往 index.html 的 ARTICLES 清单追加一条（已存在则不重复）。
"""
import venv_bootstrap  # noqa: F401  # 自动切换到同目录 .venv，无需手动激活

import shutil
import json
import re
import sys
import html as htmllib
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse
from bs4 import BeautifulSoup

BASE = Path(__file__).resolve().parents[2]          # wehat/（脚本在 wehat/tool/网络抓包/）
TOOLS = BASE / "tool" / "截图读取" / "tools"        # 共用的腾讯文档同步脚本所在目录
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(BASE / "tool" / "common"))
from accounts import GOLD, resolve_account, preserve_manual_comments, article_paths, ArchiveConflict, confirm_warning, choose_account
from ip_location import LocationConflict, reconcile_location, location_suffix, location_html

MD_DIR = BASE / "md" / "天玑全集" / "金渐成"
HTML_DIR = BASE / "html" / "金渐成"
TPL_DIR = HTML_DIR / "template"
ASSETS = HTML_DIR / "assets"
ARTICLE_TPL = TPL_DIR / "article.html"
INDEX_TPL = TPL_DIR / "index.html"
INDEX_OUT = HTML_DIR / "index.html"

# 头像相对路径（相对文章页所在目录），图片实体在 html/金渐成/assets/。
AUTHOR_AVATAR = "assets/author_avatar.jpg"
DEFAULT_AVATAR = "assets/default_avatar.svg"


# 原文链接只允许保留这四个定位参数（公开、长期有效）。
PUBLIC_KEEP = ("__biz", "mid", "idx", "sn")
# 微信客户端打开文章时 URL 里携带的登录凭据与跟踪参数，一律不得写进归档。
CREDENTIAL_KEYS = {
    "key", "pass_ticket", "uin", "exportkey", "chksm", "poc_token",
    "sessionid", "session_us", "wx_header", "ascene", "subscene",
    "devicetype", "version", "lang", "nettype", "fontgear", "abtest_cookie",
    "clicktime", "enterid", "from", "isappinstalled", "isappinstall",
    "scene", "srcid", "sharer_sharetime", "sharer_shareid", "sharer_shareinfo",
}


def sanitize_url(url):
    """把抓取用的链接转成可公开写入归档的无凭据链接。

    微信客户端打开文章时 URL 会带 key / pass_ticket / uin / exportkey，
    这些是短时效登录凭据，写进 md/html 等于把账号泄露给任何拿到文件的人。
    规则：
      - 短链 /s/<token>：原样返回（本来就不带凭据）
      - 完整链接：只保留 __biz/mid/idx/sn，重建为 /s?... 形式（永久有效）
      - 其他：剥掉凭据与跟踪参数后返回
    """
    if not url:
        return url
    p = urlparse(url)
    q = parse_qs(p.query)
    if p.path.startswith("/s/") and len(p.path) > 3:
        return p._replace(query="", fragment="").geturl()
    if all(k in q for k in PUBLIC_KEEP):
        kept = {k: q[k][0] for k in PUBLIC_KEEP}
        return "https://mp.weixin.qq.com/s?" + urlencode(kept, safe="=")
    kept = {k: v[0] for k, v in q.items() if k.lower() not in CREDENTIAL_KEYS}
    base = f"{p.scheme or 'https'}://{p.netloc or 'mp.weixin.qq.com'}{p.path}"
    return f"{base}?{urlencode(kept, safe='=')}" if kept else base


def esc(s):
    return htmllib.escape(s or "", quote=True)


def strip_emoji(s):
    """去掉微信表情代码 [呲牙] 等，以及真 emoji 字符。"""
    s = re.sub(r"\\?\[[^\]\[]{1,8}\]", "", s or "")
    return "".join(ch for ch in s if not (ord(ch) > 0xFFFF or 0x2600 <= ord(ch) <= 0x27BF)).strip()


def fill(template_path, mapping):
    txt = template_path.read_text(encoding="utf-8")
    for key, val in mapping.items():
        txt = txt.replace(f"__{key}__", str(val))
    return txt


def archive_avatar(row, source, html_dir=None):
    html_dir = html_dir or HTML_DIR
    if row.get("is_author"):
        return AUTHOR_AVATAR
    path = row.get("avatar") or ""
    if re.fullmatch(r"assets/avatars/network/m[0-9]+[.]jpg", path):
        try:
            target = html_dir / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                shutil.copyfile(source / path, target)
            return path
        except OSError:
            pass
    return DEFAULT_AVATAR


def cm_block(row, source, indent=False, html_dir=HTML_DIR):
    author, content, time = row["author"], row["content"], row["time"]
    is_author = row.get("is_author")
    avatar = archive_avatar(row, source, html_dir)
    badge = '<span class="cm-badge">作者</span>' if is_author else ""
    cls = "cm cm-reply" if indent else "cm"
    return (
        f'<div class="{cls}">'
        f'<img class="cm-avatar" src="{avatar}" alt="">'
        '<div class="cm-main">'
        f'<div class="cm-head"><span class="cm-name">{esc(author)}</span>{badge}'
        f'<span class="cm-time">{esc(time)}</span></div>'
        f'<div class="cm-text">{esc(strip_emoji(content))}</div>'
        "</div></div>"
    )


def load_articles(html_dir=HTML_DIR):
    """从 index.html 里读出 ARTICLES 数组。"""
    index_out = html_dir / "index.html"
    if not index_out.exists():
        return []
    txt = index_out.read_text(encoding="utf-8")
    m = re.search(r"const ARTICLES = (?=\[)", txt)
    if not m:
        return []
    try:
        articles, _ = json.JSONDecoder().raw_decode(txt, m.end())
        return articles
    except Exception:
        return []


def write_index(articles, account=GOLD):
    art_list_js = json.dumps(articles, ensure_ascii=False, indent=2).replace("<", "\\u003c")
    (account.html_dir / "index.html").write_text(fill(INDEX_TPL, {"ARTICLES": art_list_js, "DIRECTORY": esc(account.directory)}), encoding="utf-8")


def generate(snap_path, date_str, clean_url, title=None, no_doc=False, ip_location=None):
    clean_url = sanitize_url(clean_url)   # 兜底：无论传进来什么，凭据都不会落盘
    d = json.load(open(snap_path, encoding="utf-8"))
    art = d["article"]
    if ip_location is not None:
        art["ip_location"] = ip_location
    account = choose_account(art, legacy=True)
    md_dir, html_dir = account.md_dir, account.html_dir
    account_name, author_name = account.attribution(art)
    title = title or art["title"]
    comments = d["comments"]
    total = d.get("total", len(comments))

    # 正文：去掉微信空标签
    soup = BeautifulSoup(art["body_html"], "html.parser")
    for tag in soup.find_all(["mp-style-type", "script", "iframe"]):
        tag.decompose()
    body_html = str(soup)
    paras = [x.strip() for x in soup.get_text("\n", strip=True).split("\n") if x.strip()]
    body_md = "\n\n".join(paras)

    safe_title = re.sub(r'[\\/:*?"<>|]+', "_", title).strip()[:60] or "untitled"
    file_stem = f"{date_str}_{safe_title}"

    # ---------- md：纯文本，无图像 ----------
    md_lines = [
        f"# {title}", "", f"{account_name} {author_name} {date_str}", "",
        f"> 原文地址: [{clean_url}]({clean_url})", "", body_md, "",
    ]
    for c in comments:
        suffix = "作者" if c.get("is_author") else ""
        md_lines.extend([f"{c['author']}{suffix}{c['time']}", "", strip_emoji(c["content"]), ""])
        for r in c.get("replies", []):
            rsuffix = "作者" if r.get("is_author") else ""
            md_lines.extend([f"{r['author']}{rsuffix}{r['time']}", "", strip_emoji(r["content"]), ""])
    while md_lines and md_lines[-1] == "":
        md_lines.pop()
    try:
        md_out, art_out = article_paths(account, date_str, title, file_stem, clean_url)
    except ArchiveConflict as exc:
        if d.get("comment_error"):
            print("评论获取失败且发现已有归档，取消写入：", exc, file=sys.stderr)
            return False
        if not confirm_warning(str(exc)):
            return False
        md_out, art_out = article_paths(account, date_str, title, file_stem, clean_url, allow_conflict=True)
    if d.get("comment_error") and (md_out.exists() or art_out.exists()):
        print("评论获取失败，保留已有归档:", md_out, art_out, file=sys.stderr)
        return False
    try:
        ip_location = reconcile_location(art.get("ip_location"), (md_out, art_out))
    except LocationConflict as exc:
        if not confirm_warning(str(exc)):
            return False
        ip_location = reconcile_location(art.get("ip_location"), (md_out, art_out), accept_change=True)
    md_lines[2] += location_suffix(ip_location)
    account.prepare_assets()
    md_dir.mkdir(parents=True, exist_ok=True)
    md_out.write_text(preserve_manual_comments(md_out, "\n".join(md_lines) + "\n"), encoding="utf-8")

    # ---------- 文章页：固定模板 + 相对路径头像 ----------
    cm_html = []
    for c in comments:
        cm_html.append(cm_block(c, Path(snap_path).parent, html_dir=html_dir))
        for r in c.get("replies", []):
            cm_html.append(cm_block(r, Path(snap_path).parent, indent=True, html_dir=html_dir))
    article_doc = fill(ARTICLE_TPL, {
        "TITLE": esc(title),
        "DATE": esc(date_str),
        "ACCOUNT": esc(account_name), "AUTHOR": esc(author_name),
        "IP_LOCATION": location_html(ip_location),
        "BODY": body_html,
        "URL": esc(clean_url),
        "TOTAL": total,
        "COMMENT_STATUS": "（未取得留言）" if d.get("comment_error") else "",
        "COMMENTS": "\n".join(cm_html),
    })
    art_out.write_text(article_doc, encoding="utf-8")

    # ---------- 更新 index.html 目录清单 ----------
    articles = load_articles(html_dir)
    entry = {"file": art_out.name, "title": title, "date": date_str, "url": clean_url}
    for i, article in enumerate(articles):
        if article.get("file") == art_out.name:
            articles[i] = entry
            break
    else:
        articles.append(entry)
    write_index(articles, account)

    print("MD     :", md_out)
    print("ARTICLE:", art_out)
    print("INDEX  :", html_dir / "index.html")
    print("正文:", len(body_md), "字 | 评论/回复:", len(comments) + sum(len(c.get('replies', [])) for c in comments))

    # 把正文添加到腾讯文档《2026年》（只添加、不修改；失败不影响归档）
    if not no_doc and account.sync_doc:
        try:
            import sync_tencent_doc
            doc_res = sync_tencent_doc.sync(title, date_str, clean_url, paras)
            if doc_res.get('reason'):
                print("腾讯文档:", doc_res['reason'])
        except Exception as e:
            print("腾讯文档: 同步失败（不影响归档）:", str(e)[:200])


if __name__ == "__main__":
    argv = sys.argv[1:]
    short_url = None
    for a in list(argv):
        if a.startswith("--short-url="):
            short_url = a.split("=", 1)[1]
            argv.remove(a)
    if "--short-url" in argv:
        i = argv.index("--short-url")
        short_url = argv[i + 1] if i + 1 < len(argv) else None
        del argv[i:i + 2]
    ip_location = None
    if "--ip-location" in argv:
        i = argv.index("--ip-location")
        if i + 1 >= len(argv):
            sys.exit("--ip-location 需要属地名称")
        ip_location = argv[i + 1]
        del argv[i:i + 2]
    no_doc = "--no-doc" in argv
    if no_doc:
        argv.remove("--no-doc")
    if len(argv) < 3:
        print(__doc__)
        sys.exit(1)
    if generate(argv[0], argv[1], short_url or argv[2], argv[3] if len(argv) > 3 else None,
                no_doc=no_doc, ip_location=ip_location) is False:
        sys.exit(1)

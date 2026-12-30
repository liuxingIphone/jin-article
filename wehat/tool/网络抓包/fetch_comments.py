#!/usr/bin/env python3
"""按需抓取微信公众号文章的评论，并生成静态还原页面。

只在用户主动运行命令时抓取；不做后台监控，也不尝试抓取已被删除/屏蔽的历史评论。

推荐流程（一次准备，之后输入链接直接用）：
  1) python3 fetch_comments.py prepare
     先 Command+Q 完全退出微信（微信会缓存启动时的代理，不退出会抓不到），
     脚本临时开启抓包代理，你再打开微信、点开任意一篇公众号文章并滚到评论区，
     脚本自动抓取登录参数（key/pass_ticket/uin）存到 auth.json，并自动恢复网络。
 2) python3 fetch_comments.py fetch "文章链接"
     普通短链即可，脚本按公众号自动匹配缓存的登录态抓评论，
     默认输出 JSON、Markdown 和 HTML 到 comments/。
     HTML 会还原整篇文章（正文 + 评论），去掉广告和小程序等嵌入块，仅静态展示。

登录态有有效期，失效后重跑一次 prepare 即可（记得先 Cmd+Q 退出微信）。
微信「复制链接」现在只给短链（不带 key），因此无登录态时短链解析不出 __biz；
若手头有带 key/pass_ticket/uin 的完整链接，可直接传给 fetch。

备选：login 命令（浏览器 Cookie）一般无需使用。

登录参数（key/pass_ticket/uin/Cookie）都属于登录凭据，请只保存在本机，不要提交到 Git 或发给他人。
"""

from __future__ import annotations

import venv_bootstrap  # noqa: F401  # 自动切换到同目录 .venv，无需手动激活

import argparse
import html as html_lib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import requests
import reader_avatars
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
from accounts import choose_account, GOLD, confirm_warning
from ip_location import extract_ip_location, clean_location
from bs4 import BeautifulSoup

DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)
COMMENT_ENDPOINT = "https://mp.weixin.qq.com/mp/appmsg_comment"
MARK_START = "<!-- wx-comments:start -->"
MARK_END = "<!-- wx-comments:end -->"


class FetchError(RuntimeError):
    """抓取过程中的可预期错误。"""


# ---------- Cookie ----------

def cookie_header_from_file(path: Path) -> str:
    """从 cookies.json 或纯文本 Cookie 文件读取 Cookie 头。"""
    if not path.exists():
        raise FetchError(f"Cookie 文件不存在：{path}。请先运行 login 命令。")
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        raise FetchError(f"Cookie 文件为空：{path}")
    if text.startswith("{"):
        data = json.loads(text)
        cookies = data.get("cookies") if isinstance(data, dict) else None
        if isinstance(cookies, list):
            parts = []
            for item in cookies:
                if isinstance(item, dict) and "name" in item and "value" in item:
                    parts.append(f"{item['name']}={item['value']}")
            if parts:
                return "; ".join(parts)
        cookie = data.get("cookie") if isinstance(data, dict) else None
        if isinstance(cookie, str) and cookie.strip():
            return cookie.strip()
        raise FetchError(f"Cookie 文件里没有可用的 cookies/cookie 字段：{path}")
    if text.lower().startswith("cookie:"):
        text = text.split(":", 1)[1].strip()
    return text


def resolve_cookie(cookie_file: Path | None) -> str:
    if cookie_file is not None:
        return cookie_header_from_file(cookie_file)
    env_cookie = os.environ.get("WX_COOKIE", "").strip()
    if env_cookie:
        return env_cookie
    default = Path(__file__).with_name("cookies.json")
    if default.exists():
        return cookie_header_from_file(default)
    raise FetchError("未提供 Cookie。请运行 login 命令，或设置 WX_COOKIE 环境变量。")


def make_session(cookie: str, *, session=None) -> requests.Session:
    if session is None:
        session = requests.Session()
    headers = {
        "User-Agent": DESKTOP_UA,
        "Referer": "https://mp.weixin.qq.com/",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    if cookie:
        headers["Cookie"] = cookie
    session.headers.update(headers)
    return session


# ---------- 登录态缓存（auth.json） ----------

# 从微信客户端「复制链接」得到的完整链接里，这些参数本身就是登录凭据，
# 评论接口带上它们即可通过校验，无需 cookies.json / appmsg_token。
AUTH_KEYS = ("key", "pass_ticket", "uin", "devicetype", "version", "lang", "countrycode", "exportkey")
# 评论接口真正必需的登录参数；缺任一个都视为登录态不可用。
AUTH_REQUIRED = ("key", "pass_ticket", "uin")
DEFAULT_AUTH_FILE = "auth.json"


def auth_file_path(explicit: str | None = None) -> Path:
    return Path(explicit).expanduser().resolve() if explicit else Path(__file__).with_name(DEFAULT_AUTH_FILE)


def extract_auth_from_url(url: str) -> dict[str, str]:
    """从微信客户端复制的完整链接里提取登录参数。"""
    parsed = urlparse(url)
    if "mp.weixin.qq.com" not in parsed.netloc:
        raise FetchError(f"不是微信文章链接：{url}")
    qs = parse_qs(parsed.query)
    auth = {k: qs[k][0] for k in AUTH_KEYS if qs.get(k) and qs[k][0]}
    missing = [k for k in AUTH_REQUIRED if not auth.get(k)]
    if missing:
        raise FetchError(
            "这条链接不带登录态参数（缺 " + ", ".join(missing) + "）。"
            "请在微信电脑版打开一篇文章，用「···」→「复制链接」获取完整链接，或运行 prepare 命令。"
        )
    return auth


def load_auth_store(path: Path) -> dict[str, Any]:
    """读取 auth.json；不存在时返回空结构。"""
    if not path.exists():
        return {"version": 1, "accounts": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise FetchError(f"读取登录态文件失败：{path}（{exc}）") from exc
    if not isinstance(data, dict) or not isinstance(data.get("accounts"), dict):
        raise FetchError(f"登录态文件格式不正确：{path}")
    return data


def save_auth_from_url(url: str, path: Path) -> dict[str, Any]:
    """把一条完整链接里的登录态按 __biz 存入 auth.json。"""
    auth = extract_auth_from_url(url)
    params = parse_params_from_url(url) or {}
    biz = params.get("__biz", "")
    if not biz:
        raise FetchError("链接里缺少 __biz，无法判断属于哪个公众号。")
    store = load_auth_store(path)
    accounts = store.setdefault("accounts", {})
    # 记录来源文章的标识，供 check 命令探测该号登录态是否仍有效。
    source = {k: params[k] for k in ("__biz", "mid", "idx", "sn") if k in params}
    accounts[biz] = {
        **auth,
        "source": source,
        "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    store["version"] = 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    return store


def get_auth_for_biz(store: dict[str, Any], biz: str) -> dict[str, str]:
    """按 __biz 取出缓存登录态；只返回必需参数齐全的条目。"""
    accounts = store.get("accounts") or {}
    entry = accounts.get(biz) or {}
    if not isinstance(entry, dict):
        return {}
    return {k: str(entry[k]) for k in AUTH_KEYS if entry.get(k)} if all(entry.get(k) for k in AUTH_REQUIRED) else {}


# ---------- 链接脱敏 ----------

# 原文链接只保留这四个公开定位参数；其余（key/pass_ticket/uin/exportkey 等）都是登录凭据。
PUBLIC_KEEP = ("__biz", "mid", "idx", "sn")
CREDENTIAL_KEYS = {
    "key", "pass_ticket", "uin", "exportkey", "chksm", "poc_token",
    "sessionid", "session_us", "wx_header", "ascene", "subscene",
    "devicetype", "version", "lang", "nettype", "fontgear", "abtest_cookie",
    "clicktime", "enterid", "from", "isappinstalled", "isappinstall",
    "scene", "srcid", "sharer_sharetime", "sharer_shareid", "sharer_shareinfo",
}


def sanitize_url(url: str) -> str:
    """把抓取用的链接转成可落盘/可分享的无凭据链接。

    微信打开文章时的 URL 带 key / pass_ticket / uin / exportkey，属短时效登录凭据，
    一旦写进快照或归档就等于泄露账号。规则：
      - 短链 /s/<token>：原样返回
      - 完整链接：只保留 __biz/mid/idx/sn，重建为 /s?... 形式
      - 其他：剥掉凭据与跟踪参数
    """
    if not url:
        return url
    p = urlparse(url)
    qs = parse_qs(p.query)
    if p.path.startswith("/s/") and len(p.path) > 3:
        return url
    if all(k in qs for k in PUBLIC_KEEP):
        kept = {k: qs[k][0] for k in PUBLIC_KEEP}
        return "https://mp.weixin.qq.com/s?" + urlencode(kept, safe="=")
    kept = {k: v[0] for k, v in qs.items() if k.lower() not in CREDENTIAL_KEYS}
    base = f"{p.scheme or 'https'}://{p.netloc or 'mp.weixin.qq.com'}{p.path}"
    return f"{base}?{urlencode(kept, safe='=')}" if kept else base


# ---------- 文章参数解析 ----------


def parse_params_from_url(url: str) -> dict[str, str] | None:
    parsed = urlparse(url)
    if "mp.weixin.qq.com" not in parsed.netloc:
        raise FetchError(f"不是微信公众平台文章链接：{url}")
    qs = parse_qs(parsed.query)
    keys = ("__biz", "mid", "idx", "sn")
    if all(k in qs and qs[k][0] for k in keys):
        result = {k: qs[k][0] for k in keys}
        # 保留微信客户端链接里的登录态参数（若有）。
        for auth_key in AUTH_KEYS:
            if qs.get(auth_key) and qs[auth_key][0]:
                result[auth_key] = qs[auth_key][0]
        return result
    return None


def _first(patterns: list[str], text: str) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return match.group(1)
    return None


def parse_params_from_html(html: str) -> dict[str, str] | None:
    """从文章 HTML 中解析 __biz/mid/idx/sn，兼容短链接页面。"""
    embedded = _first([
        r"var\s+msg_link\s*=\s*[\"']([^\"']+mp\.weixin\.qq\.com[^\"']+)[\"']",
        r"[\"'](https?://mp\.weixin\.qq\.com/s\?[^\"']+)[\"']",
    ], html)
    if embedded:
        try:
            params = parse_params_from_url(html_lib.unescape(embedded))
            if params:
                return params
        except FetchError:
            pass

    patterns = {
        "__biz": [r"var\s+__biz\s*=\s*[\"']([^\"']+)[\"']", r"var\s+biz\s*=\s*[\"']([^\"']+)[\"']", r"__biz\s*[:=]\s*[\"']([^\"']+)[\"']"],
        "mid": [r"var\s+mid\s*=\s*[\"']([^\"']+)[\"']", r"\bmid\s*=\s*[\"'](\d+)[\"']"],
        "idx": [r"var\s+idx\s*=\s*[\"']([^\"']+)[\"']", r"\bidx\s*=\s*[\"'](\d+)[\"']"],
        "sn": [r"var\s+sn\s*=\s*[\"']([^\"']+)[\"']", r"\bsn\s*=\s*[\"']([0-9a-f]+)[\"']"],
    }
    result = {key: _first(pats, html) for key, pats in patterns.items()}
    if all(result.values()):
        return result  # type: ignore[return-value]
    return None


def resolve_article(session: requests.Session, url: str) -> tuple[dict[str, str], str, str]:
    params = parse_params_from_url(url)
    response = session.get(url, timeout=30, allow_redirects=True)
    response.raise_for_status()
    html = response.text
    final_url = response.url

    if not params:
        params = parse_params_from_url(final_url)
    if not params:
        params = parse_params_from_html(html)
    if not params:
        raise FetchError(
            "无法从链接或页面解析 __biz/mid/idx/sn。可能是登录态失效、文章被删除或触发了验证页面。"
        )
    return params, html, final_url


def extract_comment_id(html: str) -> str | None:
    return _first([
        r"comment_id\s*=\s*[\"'](\d+)[\"']",
        r"comment_id\.DATA'\)\s*:\s*'(\d+)'",
        r"[\"']comment_id[\"']\s*:\s*[\"'](\d+)[\"']",
        r"\bcomment_id\b\s*[:=]\s*[\"']?(\d+)[\"']?",
    ], html)


def extract_meta(html: str) -> tuple[str, str]:
    title = _first([
        r"<meta\s+property=[\"']og:title[\"']\s+content=[\"']([^\"']+)[\"']",
        r"var\s+msg_title\s*=\s*[\"']([^\"']+)[\"']",
        r"<title>([^<]+)</title>",
    ], html) or ""
    nick = _first([
        r"var\s+(?:nickname|nick_name)\s*=\s*htmlDecode\(\s*[\"']([^\"']+)[\"']",
        r"var\s+nick_name\s*=\s*[\"']([^\"']+)[\"']",
        r"nick_name[\"']?\s*[:=]\s*[\"']([^\"']+)[\"']",
        r"var\s+nickname\s*=\s*[\"']([^\"']+)[\"']",
        r"var\s+author\s*=\s*[\"']([^\"']+)[\"']",
    ], html) or ""
    return html_lib.unescape(title).strip(), html_lib.unescape(nick).strip()


# 广告、小程序、视频号、投票、音乐、商品卡等嵌入/交互块，一律删除，不留占位。
EMBED_SELECTORS = [
    "script", "style", "iframe", "object", "embed", "video", "audio",
    "form", "button", "input", "select", "textarea", "canvas",
    "[class*=js_video_channel]", "[class*=js_miniprogram]", "[class*=miniprogram]",
    "[class*=js_appmsg_card]", "[class*=appmsg_card]", "[class*=js_vote]",
    "[class*=js_music]", "[class*=js_product]", "[class*=js_ad]", "[class*=ad_]",
    "[class*=advert]", "[id*=js_ad]", "[class*=wx_ad]", "[class*=js_bottom_bar]",
    "[class*=rich_media_tool]", "[class*=js_poi]", "[class*=js_card]",
    "[class*=js_article_card]", "[class*=js_wx_card]", "[class*=js_reward]",
    "[class*=reward]", "[class*=js_unlike]",
]


def _node_label(node: Any) -> str:
    label = str(node.name or "tag")
    classes = node.get("class") if hasattr(node, "get") else None
    if classes:
        label += "." + ".".join(str(c) for c in classes[:3])
    return label


def extract_article_body(article_html: str) -> tuple[str, dict[str, Any]]:
    """提取正文并清理为静态展示内容。

    返回 (body_html, meta)。meta 包含作者、发布时间和被移除的嵌入块列表。
    """
    meta: dict[str, Any] = {"author": "", "published_at": "", "embeds_removed": [],
                            "ip_location": extract_ip_location(article_html)}
    _, nick = extract_meta(article_html)
    meta["author"] = nick

    ct = _first([r"\bct\s*=\s*[\"'](\d+)[\"']", r"var\s+ct\s*=\s*[\"'](\d+)[\"']"], article_html)
    if ct:
        meta["published_at"] = _format_time(ct)

    soup = BeautifulSoup(article_html, "html.parser")
    content = soup.find(id="js_content") or soup.find(class_="rich_media_content")
    if content is None:
        return "", meta

    removed: list[str] = []
    for selector in EMBED_SELECTORS:
        for node in content.select(selector):
            removed.append(_node_label(node))
            node.decompose()

    # 去掉所有事件属性和链接行为：页面只展示，不交互。
    for tag in content.find_all(True):
        for attr in list(tag.attrs):
            lowered = attr.lower()
            if lowered.startswith("on") or lowered in {"href", "target", "action", "formaction"}:
                del tag[attr]
        if tag.name == "a":
            tag.name = "span"
        if tag.name == "img":
            data_src = tag.get("data-src")
            if data_src:
                tag["src"] = data_src
        style = tag.get("style")
        if style:
            cleaned = re.sub(
                r"(?i)(visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0*)?|display\s*:\s*none)\s*;?",
                "",
                style,
            ).strip(" ;")
            if cleaned:
                tag["style"] = cleaned
            else:
                del tag["style"]

    # 微信会先把正文设为隐藏，等 JS 揭幕；离线页没有 JS，必须强制可见。
    outer_style = content.get("style")
    if outer_style:
        cleaned_outer = re.sub(
            r"(?i)(visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0*)?|display\s*:\s*none)\s*;?",
            "",
            outer_style,
        ).strip(" ;")
        if cleaned_outer:
            content["style"] = cleaned_outer
        else:
            del content["style"]
    content["style"] = (content.get("style", "") + ";visibility:visible;opacity:1;display:block;").strip(";")

    meta["embeds_removed"] = removed
    return str(content).strip(), meta


# ---------- 评论抓取与归一化 ----------

def _check_response_error(payload: dict[str, Any], text: str) -> None:
    base = payload.get("base_resp") or {}
    ret = base.get("ret", 0)
    errmsg = base.get("errmsg", "")
    if ret not in (0, None) or (errmsg and errmsg != "ok"):
        raise FetchError(f"微信接口返回错误：ret={ret}, errmsg={errmsg}")
    lowered = text[:500]
    if "环境异常" in lowered or "完成验证" in lowered:
        raise FetchError("触发了微信环境验证。请重新运行 login 命令，在浏览器中完成验证后再抓取。")


def fetch_comment_pages(
    session: requests.Session,
    params: dict[str, str],
    comment_id: str,
    limit: int = 100,
    max_pages: int = 10,
) -> list[dict[str, Any]]:
    """抓取评论。若链接里带 key/pass_ticket/uin（微信客户端复制的完整链接），
    则带上这些登录态参数；否则退回到 Cookie 方式。"""
    all_comments: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    offset = 0
    for page in range(max_pages):
        query: dict[str, str] = {
            "action": "getcomment",
            "scene": "0",
            "__biz": params["__biz"],
            "appmsgid": params["mid"],
            "idx": params["idx"],
            "comment_id": comment_id,
            "offset": str(offset),
            "limit": str(limit),
            "f": "json",
        }
        # 微信客户端链接里的登录态参数，评论接口需要它们通过校验。
        for auth_key in ("key", "pass_ticket", "uin", "devicetype", "version", "exportkey"):
            if auth_key in params:
                query[auth_key] = params[auth_key]
        url = COMMENT_ENDPOINT + "?" + urlencode(query)
        response = session.get(url, timeout=30)
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError as exc:
            raise FetchError(f"评论接口返回的不是 JSON：{response.text[:200]}") from exc
        _check_response_error(payload, response.text)

        batch = payload.get("elected_comment") or []
        if not isinstance(batch, list):
            batch = []
        new_in_batch = 0
        for item in batch:
            cid = str(item.get("content_id") or item.get("id") or "")
            if cid and cid in seen_ids:
                continue
            if cid:
                seen_ids.add(cid)
            all_comments.append(item)
            new_in_batch += 1
        offset += len(batch)
        # continue_flag 为真且本页满时继续翻页；否则结束。
        if new_in_batch == 0 or len(batch) < limit or not payload.get("continue_flag"):
            break
    return all_comments


def _format_time(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError, OSError):
        return ""


def _normalize_reply(reply: dict[str, Any], account_nick: str) -> dict[str, Any]:
    author = str(reply.get("nick_name") or reply.get("nickname") or "")
    content = str(reply.get("content") or "")
    return {
        "author": author,
        "content": content,
        "time": _format_time(reply.get("create_time")),
        "like_num": int(reply.get("like_num") or 0),
        "is_author": _is_author(reply, account_nick),
        "_avatar_url": reader_avatars.avatar_url(reply),
    }


def _is_author(item: dict[str, Any], account_nick: str) -> bool:
    """作者回复的判定：微信用 identity_type=1 / is_from=2 / is_from_me。"""
    if item.get("is_from_me"):
        return True
    if str(item.get("identity_type")) == "1" or str(item.get("is_from")) == "2":
        return True
    author = str(item.get("nick_name") or item.get("nickname") or "")
    return bool(account_nick and author == account_nick)


def normalize_comments(
    raw_comments: list[dict[str, Any]],
    title: str,
    account_nick: str,
    url: str,
    comment_id: str,
) -> dict[str, Any]:
    comments: list[dict[str, Any]] = []
    for item in raw_comments:
        author = str(item.get("nick_name") or item.get("nickname") or "")
        # 新版字段为 reply_new，旧版为 reply；两者结构相同。
        reply_data = item.get("reply_new") or item.get("reply") or {}
        reply_list = reply_data.get("reply_list") if isinstance(reply_data, dict) else []
        if not isinstance(reply_list, list):
            reply_list = []
        comments.append({
            "author": author,
            "content": str(item.get("content") or ""),
            "time": _format_time(item.get("create_time")),
            "like_num": int(item.get("like_num") or 0),
            "is_author": _is_author(item, account_nick),
            "_avatar_url": reader_avatars.avatar_url(item),
            "replies": [_normalize_reply(r, account_nick) for r in reply_list if isinstance(r, dict)],
        })
    return {
        "article": {"title": title, "url": url},
        "comment_id": comment_id,
        "fetched_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "total": len(comments),
        "comments": comments,
    }


def render_markdown(data: dict[str, Any]) -> str:
    lines = [
        MARK_START,
        f"留言 {data['total']}",
        "",
    ]
    for comment in data["comments"]:
        suffix = "作者" if comment["is_author"] else ""
        identity = f"{comment['author']}{suffix}{comment['time']}{comment['like_num']}"
        lines.extend([identity, "", comment["content"], ""])
        for reply in comment["replies"]:
            reply_suffix = "作者" if reply["is_author"] else ""
            lines.append(f"回复 {reply['author']}{reply_suffix}: {reply['content']}")
        if comment["replies"]:
            lines.append("")
    if lines[-1] == "":
        lines.pop()
    lines.append(MARK_END)
    return "\n".join(lines)


def render_html(data: dict[str, Any]) -> str:
    """生成一份可离线打开的静态文章还原页：正文 + 评论，无广告/小程序/交互。"""
    def esc(value: Any) -> str:
        return html_lib.escape(str(value or ""), quote=True)

    def text_block(value: Any) -> str:
        return esc(value).replace("\n", "<br>")

    article = data["article"]
    title = esc(article.get("title") or "微信文章评论")
    url = esc(article.get("url"))
    author = esc(article.get("author") or "")
    published_at = esc(article.get("published_at") or "")
    ip_location = esc(clean_location(article.get("ip_location")))
    body_html = article.get("body_html") or "<p>正文未能提取，请查看原文。</p>"
    removed_count = len(article.get("embeds_removed") or [])
    fetched_at = esc(data["fetched_at"])
    total = int(data["total"])
    comment_error = data.get("comment_error") or ""

    parts: list[str] = []
    for comment in data["comments"]:
        author_class = "author is-author" if comment["is_author"] else "author"
        reply_html = ""
        if comment["replies"]:
            reply_items = []
            for reply in comment["replies"]:
                reply_suffix = "作者" if reply["is_author"] else ""
                reply_items.append(
                    '<div class="reply">'
                    f'<img class="avatar" src="{esc(reply["avatar"])}" alt="">'
                    f'<span class="reply-author">{esc(reply["author"])}{reply_suffix}</span>'
                    f'<span class="reply-time">{esc(reply["time"])}</span>'
                    f'<div class="reply-body">{text_block(reply["content"])}</div>'
                    "</div>"
                )
            reply_html = '<div class="replies">' + "".join(reply_items) + "</div>"
        parts.append(
            '<li class="comment">'
            '<div class="head">'
            f'<img class="avatar" src="{esc(comment["avatar"])}" alt="">'
            f'<span class="{author_class}">{esc(comment["author"])}</span>'
            f'<span class="time">{esc(comment["time"])}</span>'
            f'<span class="likes">赞 {esc(comment["like_num"])}</span>'
            "</div>"
            f'<div class="body">{text_block(comment["content"])}</div>'
            f"{reply_html}"
            "</li>"
        )

    css = """
:root{--bg:#ffffff;--fg:#1f2328;--muted:#6b7280;--line:#e5e7eb;--accent:#b45309;--reply:#f9fafb}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;line-height:1.75}
.wrap{max-width:760px;margin:40px auto;padding:0 20px}
h1{font-size:24px;line-height:1.4;margin:0 0 12px}
.meta{display:flex;flex-wrap:wrap;gap:12px;color:var(--muted);font-size:14px;margin-bottom:20px}
.source-url{word-break:break-all}
.article-body{margin:24px 0 40px;font-size:16px}
.article-body img{max-width:100%;height:auto;display:block;margin:14px auto}
.article-body p{margin:16px 0}
.comments h2{font-size:18px;margin:0 0 8px}
ol{list-style:none;padding:0;margin:0}
.comment{padding:18px 0;border-top:1px solid var(--line)}
.avatar{width:32px;height:32px;border-radius:50%;object-fit:cover;vertical-align:middle}
.head{display:flex;flex-wrap:wrap;gap:12px;align-items:baseline;font-size:14px}
.author{font-weight:600}
.author.is-author{color:var(--accent)}
.time,.likes{color:var(--muted)}
.body{margin-top:8px;word-break:break-word}
.replies{margin-top:12px;padding:10px 14px;background:var(--reply);border-radius:8px}
.reply{margin:8px 0;font-size:14px}
.reply:first-child{margin-top:0}
.reply:last-child{margin-bottom:0}
.reply-author{font-weight:600}
.reply-time{color:var(--muted);margin-left:10px}
.reply-body{margin-top:4px;word-break:break-word}
footer{margin-top:40px;padding-top:16px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
@media(max-width:600px){.wrap{margin:24px auto}h1{font-size:20px}}
""".strip()

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} - 静态还原</title>
<style>
{css}
</style>
</head>
<body>
<main class="wrap">
<header>
<h1>{title}</h1>
<div class="meta">
{('<span>' + author + '</span>') if author else ''}
{('<span>发布时间：' + published_at + '</span>') if published_at else ''}
{('<span>IP 属地：' + ip_location + '</span>') if ip_location else ''}
<span>抓取时间：{fetched_at}</span>
<span>留言 {total}</span>
</div>
<div class="meta"><span class="source-url">原文：{url}</span></div>
</header>
<article class="article-body">
{body_html}
</article>
<section class="comments">
<h2>留言 {total}</h2>
<ol>
{''.join(parts)}
</ol>
</section>
<footer>由 fetch_comments.py 生成 · 已移除 {removed_count} 个广告/小程序/嵌入块 · 仅供静态展示，不含交互{(' · 评论抓取失败：' + esc(comment_error)) if comment_error else ''}</footer>
</main>
</body>
</html>
"""


def append_to_archive(path: Path, block: str) -> None:
    """把评论块追加到归档 md；若已有标记则替换，先备份原文件。"""
    if not path.exists():
        raise FetchError(f"归档文件不存在：{path}")
    original = path.read_text(encoding="utf-8")
    backup = path.with_name(path.name + ".bak")
    shutil.copy2(path, backup)
    if MARK_START in original and MARK_END in original:
        before, rest = original.split(MARK_START, 1)
        _, after = rest.split(MARK_END, 1)
        updated = before + block + after
    elif MARK_START in original or MARK_END in original:
        raise FetchError("归档文件只有单个评论标记，结构异常；已备份原文件，未修改。")
    else:
        updated = original.rstrip() + "\n\n" + block + "\n"
    path.write_text(updated, encoding="utf-8")
    print(f"已更新归档：{path}（备份：{backup}）")


def safe_filename(title: str) -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", title).strip("_") or "article"
    return f"{stamp}_{base[:50]}"


# ---------- 命令 ----------

def cmd_login(args: argparse.Namespace) -> None:
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise FetchError("login 命令需要 playwright：python3 -m pip install playwright") from exc

    profile = Path(args.profile).expanduser().resolve()
    profile.mkdir(parents=True, exist_ok=True)
    target = args.url or "https://mp.weixin.qq.com/"

    with sync_playwright() as p:
        launch_options = {
            "user_data_dir": str(profile),
            "headless": False,
            "args": ["--disable-blink-features=AutomationControlled"],
        }
        try:
            context = p.chromium.launch_persistent_context(channel="chrome", **launch_options)
        except PlaywrightError:
            context = p.chromium.launch_persistent_context(**launch_options)
        page = context.pages[0] if context.pages else context.new_page()
        page.goto(target, wait_until="domcontentloaded", timeout=60000)
        print("已在浏览器中打开页面。请完成验证/登录。")
        try:
            input("完成后回到这里按 Enter 保存 Cookie：")
        except EOFError as exc:
            raise FetchError("非交互终端无法完成登录，请在终端中直接运行 login 命令。") from exc
        cookies = context.cookies()
        context.close()

    cookie_file = Path(args.cookie_file).expanduser().resolve()
    cookie_file.parent.mkdir(parents=True, exist_ok=True)
    cookie_file.write_text(
        json.dumps({
            "saved_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "cookies": cookies,
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"已保存 {len(cookies)} 条 Cookie 到 {cookie_file}")
    print("Cookie 是登录凭据，请勿提交到 Git 或分享给他人。")


# ---------- prepare：一键准备登录态 ----------

PROXY_SERVICE = "Wi-Fi"
CAPTURE_LOG = "/tmp/wx_capture_auth.log"


def _proxy_state(service: str) -> tuple[dict[str, str], dict[str, str]]:
    """读取当前 HTTP/HTTPS 代理状态，用于结束后恢复。"""
    def read(cmd: str) -> dict[str, str]:
        try:
            out = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10).stdout
        except subprocess.SubprocessError:
            return {}
        state: dict[str, str] = {}
        for line in out.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                state[k.strip()] = v.strip()
        return state

    return read(f"networksetup -getwebproxy '{service}'"), read(f"networksetup -getsecurewebproxy '{service}'")


def _restore_proxy(service: str, web: dict[str, str], secure: dict[str, str]) -> None:
    """尽力把代理恢复成准备前的状态。"""
    for kind, state in (("web", web), ("secureweb", secure)):
        enabled = state.get("Enabled", "No")
        setter = "networksetup -setwebproxystate" if kind == "web" else "networksetup -setsecurewebproxystate"
        subprocess.run(f"{setter} '{service}' {'on' if enabled == 'Yes' else 'off'}", shell=True,
                       capture_output=True, timeout=10)
        if enabled == "Yes":
            host = state.get("Server", "")
            port = state.get("Port", "")
            if host and port:
                cfg = "networksetup -setwebproxy" if kind == "web" else "networksetup -setsecurewebproxy"
                subprocess.run(f"{cfg} '{service}' {host} {port}", shell=True, capture_output=True, timeout=10)


def _find_mitmdump() -> str:
    path = shutil.which("mitmdump")
    if path:
        return path
    raise FetchError(
        "未找到 mitmdump。请先安装抓包依赖：python3 -m pip install mitmproxy"
    )


def _cert_installed() -> bool:
    for keychain in ("/Library/Keychains/System.keychain",):
        result = subprocess.run(
            ["security", "find-certificate", "-c", "mitmproxy", keychain],
            capture_output=True, text=True,
        )
        if result.returncode == 0 and "mitmproxy" in result.stdout:
            return True
    return False


def probe_auth(
    session: requests.Session,
    biz: str,
    auth: dict[str, str],
    source: dict[str, str],
) -> tuple[str, str]:
    """探测某个公众号的登录态是否仍有效。返回 (状态, 说明)。
    状态：ok / expired / captcha / no_source / error
    """
    if not all(k in source for k in ("__biz", "mid", "idx", "sn")):
        return "no_source", "缓存里没有探测用的文章标识"
    article_url = "https://mp.weixin.qq.com/s?" + urlencode(
        {k: source[k] for k in ("__biz", "mid", "idx", "sn")} | auth
    )
    try:
        resp = session.get(article_url, timeout=30)
        if "wappoc_appmsgcaptcha" in resp.url or "环境异常" in resp.text[:2000]:
            return "captcha", "触发了微信验证"
        cid = extract_comment_id(resp.text)
        if not cid:
            return "expired", "文章页拿不到 comment_id，登录态可能已失效"
        params = parse_params_from_html(resp.text) or {k: source[k] for k in ("__biz", "mid", "idx", "sn")}
        raw = fetch_comment_pages(session, {**params, **auth}, cid, limit=1, max_pages=1)
        # fetch_comment_pages 成功返回即代表 ret=0，登录态有效。
        return "ok", f"有效（探测到 {len(raw)} 条评论）"
    except FetchError as exc:
        msg = str(exc)
        if "环境异常" in msg or "验证" in msg:
            return "captcha", msg
        if "ret=" in msg or "no session" in msg.lower():
            return "expired", msg
        return "error", msg
    except requests.RequestException as exc:
        return "error", f"网络错误：{exc}"


def _auth_age_hours(saved: str) -> float | None:
    """从 ISO 时间字符串算出距今天小时数；解析失败返回 None。"""
    if not saved or saved == "?":
        return None
    try:
        dt = datetime.fromisoformat(saved)
        delta = datetime.now(dt.tzinfo) - dt
        return max(0.0, delta.total_seconds() / 3600)
    except (ValueError, TypeError):
        return None


def _auth_age_days(saved: str) -> int | None:
    """从 ISO 时间字符串算出距今天数；解析失败返回 None。"""
    hours = _auth_age_hours(saved)
    return None if hours is None else int(hours // 24)


def cmd_check(args: argparse.Namespace) -> None:
    """检查 auth.json 里各公众号登录态是否仍有效。"""
    auth_path = auth_file_path(getattr(args, "auth_file", None))
    store = load_auth_store(auth_path)
    accounts = store.get("accounts") or {}
    if not accounts:
        print("auth.json 里还没有登录态。请先运行 prepare。")
        return

    label_pairs = getattr(args, "label", None) or []
    labels = {pair[0]: pair[1] for pair in label_pairs if len(pair) == 2}

    session = make_session("")
    expired = 0
    print(f"检查 {len(accounts)} 个公众号的登录态：\n")
    for biz, entry in accounts.items():
        if not isinstance(entry, dict):
            continue
        auth = get_auth_for_biz(store, biz)
        if not auth:
            print(f"  [{biz}] ✗ 登录参数不完整，需重新 prepare")
            expired += 1
            continue
        label = labels.get(biz, biz)
        saved = entry.get("saved_at", "?")
        if getattr(args, "probe", False):
            # 主动探测：会发真实请求，可能触发风控，只在用户明确要求时做。
            status, detail = probe_auth(session, biz, auth, entry.get("source") or {})
        else:
            # 默认离线检查：只看参数是否齐全、保存了多久，不发网络请求。
            # 微信 key 是短时效凭证，隔夜（十几小时）就可能失效；离线无法判定，
            # 因此保存超过 1 天即标为 stale，不能因为"参数齐全"就说有效。
            age_days = _auth_age_days(saved)
            age_hours = _auth_age_hours(saved)
            if age_hours is None:
                status, detail = "unknown", "保存时间未知，无法离线判断（加 --probe 实测）"
            elif age_hours >= 12:
                status, detail = "stale", f"已保存约 {int(age_hours)} 小时，微信 key 短时效，很可能已失效（加 --probe 实测）"
            elif age_hours >= 1:
                status, detail = "ok", f"参数齐全，已保存约 {int(age_hours)} 小时（离线判断，非实测；加 --probe 验证）"
            else:
                status, detail = "ok", f"参数齐全，已保存不到 1 小时（离线判断，非实测；加 --probe 验证）"
        icons = {"ok": "✓", "expired": "✗", "captcha": "!", "no_source": "?", "error": "!", "stale": "!", "unknown": "?"}
        print(f"  [{label}] {icons.get(status, '?')} {status}: {detail}（保存于 {saved}）")
        if status in ("expired", "captcha", "no_source", "error", "stale", "unknown"):
            expired += 1

    print()
    if expired:
        print(f"有 {expired} 个号状态异常。建议：")
        print("  1) 先直接试一次 fetch '文章链接' —— 有时只是临时风控，实际仍能抓到。")
        print("  2) 若 fetch 确实抓不到评论，再运行 prepare，")
        print("     然后在微信电脑版打开对应公众号的一篇文章重新准备登录态。")
    else:
        print("全部登录态有效。")


def cmd_prepare(args: argparse.Namespace) -> None:
    """一键准备登录态：起抓包代理 → 用户在微信打开一篇文章 → 自动提取参数存 auth.json。"""
    port = int(args.port)
    service = args.service or PROXY_SERVICE
    auth_path = auth_file_path(getattr(args, "auth_file", None))
    mitmdump = _find_mitmdump()

    if not _cert_installed():
        raise FetchError(
            "抓包证书未安装到系统钥匙串。请在「终端」App 手动运行下面这条命令并输入电脑密码：\n"
            "  sudo security add-trusted-cert -d -r trustRoot \\\n"
            "    -k /Library/Keychains/System.keychain ~/.mitmproxy/mitmproxy-ca-cert.pem\n"
            "装好后重新运行 prepare。"
        )

    addon = Path(__file__).with_name("capture_addon.py")
    log_path = Path(CAPTURE_LOG)
    # 清空旧日志 + 置环境变量供 addon 使用
    log_path.write_text("", encoding="utf-8")
    env = dict(os.environ, WX_CAPTURE_LOG=str(log_path))

    proc: subprocess.Popen | None = None
    web_state: dict[str, str] = {}
    secure_state: dict[str, str] = {}
    proxy_changed = False
    try:
        # 1) 启动抓包代理
        print(f"正在启动抓包代理（端口 {port}）…")
        proc = subprocess.Popen(
            [mitmdump, "-p", str(port), "-s", str(addon)],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        time.sleep(2)
        if proc.poll() is not None:
            raise FetchError("抓包代理启动失败，请检查 mitmdump 是否被占用或证书是否损坏。")

        # 2) 记录并设置系统代理
        web_state, secure_state = _proxy_state(service)
        subprocess.run(f"networksetup -setwebproxy '{service}' 127.0.0.1 {port}",
                       shell=True, capture_output=True, timeout=10)
        subprocess.run(f"networksetup -setsecurewebproxy '{service}' 127.0.0.1 {port}",
                       shell=True, capture_output=True, timeout=10)
        proxy_changed = True

        print("\n" + "=" * 60)
        print("请在【微信电脑版】里打开任意一篇公众号文章，滚动到评论区。")
        print("脚本会自动抓取登录态；抓到后自动完成，无需回到终端按任何键。")
        print(f"最多等待 {args.timeout} 秒。目标公众号最好是你想抓的那个号。")
        print("=" * 60 + "\n")

        # 3) 轮询日志，抓到含登录态的 URL 即解析保存
        deadline = time.time() + args.timeout
        saved = 0
        seen: set[str] = set()
        while time.time() < deadline:
            if log_path.exists():
                for line in log_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if not line.startswith("AUTH "):
                        continue
                    url = line[5:].strip()
                    if url in seen:
                        continue
                    seen.add(url)
                    try:
                        save_auth_from_url(url, auth_path)
                        params = parse_params_from_url(url) or {}
                        print(f"  ✓ 已保存公众号 {params.get('__biz', '?')} 的登录态")
                        saved += 1
                    except FetchError as exc:
                        print(f"  ! 跳过一条链接：{exc}", file=sys.stderr)
            if saved:
                # 抓到至少一条就继续等几秒，尽量多抓几个公众号
                time.sleep(3)
                break
            time.sleep(1)

        if not saved:
            raise FetchError(
                "等待超时，没抓到登录态。请确认：①微信文章是在代理开启期间新打开的；"
                "②证书已信任；③尝试关掉文章重新打开一次。"
            )

        store = load_auth_store(auth_path)
        print(f"\n完成：auth.json 里现有 {len(store.get('accounts', {}))} 个公众号的登录态。")
        print("登录态有有效期，失效后重新运行 prepare 即可。")
        print("auth.json 是登录凭据，请勿提交 Git 或分享给他人。")
    finally:
        # 4) 无论如何都恢复网络、停抓包
        if proxy_changed:
            _restore_proxy(service, web_state, secure_state)
            print("已恢复系统代理设置。")
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            print("已停止抓包代理。")


def collect_article(session, url, auth_store, *, limit=100, max_pages=10, allow_missing_comments=False):
    """Fetch one article and its visible comments without writing a snapshot."""
    params, html, final_url = resolve_article(session, url)
    initial_ip_location = extract_ip_location(html)
    # 链接未带登录参数时，按 __biz 从缓存补齐；补齐后用登录态重新取一次页面，
    # 因为匿名请求可能落到验证页，拿不到 comment_id 和正文。
    biz = params.get("__biz", "")
    if not all(k in params for k in AUTH_REQUIRED) and biz:
        cached = get_auth_for_biz(auth_store, biz)
        if cached:
            params.update(cached)
            authed_url = "https://mp.weixin.qq.com/s?" + urlencode(
                {k: params[k] for k in ("__biz", "mid", "idx", "sn") if k in params} | cached
            )
            try:
                authed_resp = session.get(authed_url, timeout=30)
                if authed_resp.status_code == 200 and "wappoc_appmsgcaptcha" not in authed_resp.url:
                    html = authed_resp.text
                    final_url = authed_resp.url
                    comment_id_check = extract_comment_id(html)
                    if comment_id_check:
                        params_from_page = parse_params_from_html(html)
                        if params_from_page:
                            params = {**params, **params_from_page, **cached}
            except requests.RequestException:
                pass  # 用第一次拿到的页面继续尝试
    comment_id = extract_comment_id(html)
    if not comment_id and not allow_missing_comments:
        raise FetchError(
            "未找到 comment_id：可能是登录态失效、触发了验证，或文章没有评论区。"
            "请运行 prepare 重新准备登录态后重试。"
        )
    title, nick = extract_meta(html)
    raw = []
    comment_error = ""
    if comment_id:
        try:
            raw = fetch_comment_pages(session, params, comment_id, limit=limit, max_pages=max_pages)
        except FetchError as exc:
            comment_error = str(exc)
    else:
        comment_error = "未识别留言区，可能未开启留言或需要重新准备微信登录态"
    data = normalize_comments(raw, title, nick, final_url, comment_id or "")
    if comment_error:
        data["comment_error"] = comment_error
    body_html, article_meta = extract_article_body(html)
    data["article"].update(article_meta)
    data["article"]["ip_location"] = article_meta.get("ip_location") or initial_ip_location
    data["article"]["account"] = nick
    data["article"]["real_author"] = html_lib.unescape(_first([
        r'var\s+author\s*=\s*htmlDecode\(\s*["\']([^"\']*)["\']',
        r'var\s+author\s*=\s*["\']([^"\']*)["\']',
    ], html) or "").strip()
    data["article"]["biz"] = biz
    data["article"]["body_html"] = body_html
    # 落盘前脱敏：快照/md/html 里的原文链接都不带 key/pass_ticket/uin/exportkey
    public_url = sanitize_url(final_url)
    data["article"]["url"] = public_url
    return data


def cmd_fetch(args: argparse.Namespace) -> None:
    urls: list[str] = []
    urls.extend(args.urls)
    if args.url_file:
        url_file = Path(args.url_file).expanduser()
        urls.extend(line.strip() for line in url_file.read_text(encoding="utf-8").splitlines() if line.strip())
    if not urls:
        raise FetchError("请提供文章链接，或用 --url-file 指定链接列表文件。")
    if args.append_to and len(urls) != 1:
        raise FetchError("--append-to 只能与单篇文章一起使用。")

    # 优先用 auth.json 缓存的登录态（按 __biz 匹配）；链接自带登录参数则直接用。
    # 两者都没有时才退回 cookies.json，缺失时仍生成正文还原页。
    auth_store = load_auth_store(auth_file_path(getattr(args, "auth_file", None)))
    has_auth_url = any(
        all(auth_key in (parse_params_from_url(u) or {}) for auth_key in AUTH_REQUIRED)
        for u in urls
    )
    has_cached_auth = bool(auth_store.get("accounts"))
    cookie = ""
    if not has_auth_url and not has_cached_auth:
        try:
            cookie = resolve_cookie(Path(args.cookie_file).expanduser() if args.cookie_file else None)
        except FetchError as exc:
            print(
                f"提示：{exc}。可运行 prepare 准备登录态，或传入微信「复制链接」得到的完整链接。",
                file=sys.stderr,
            )
    session = make_session(cookie)
    out_dir = Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    for index, url in enumerate(urls, 1):
        print(f"[{index}/{len(urls)}] {sanitize_url(url)}")
        data = collect_article(session, url, auth_store, limit=args.limit, max_pages=args.max_pages)
        title = data["article"]["title"]
        public_url = data["article"]["url"]
        comment_error = data.get("comment_error", "")
        if comment_error:
            print(f"警告：评论抓取失败：{comment_error}；已生成无评论版本。", file=sys.stderr)
            if "no session" in comment_error.lower() or "ret=" in comment_error:
                print(
                    "  登录态已失效（微信 key 是短时效凭证，隔夜通常就过期）。恢复方式：\n"
                    "  A) 推荐：先 `Command + Q` 完全退出微信（点红叉只是关窗口，进程还在），"
                    "再运行 `prepare`，然后重新打开微信、打开该公众号一篇文章并滚到评论区；"
                    "脚本会自动抓新参数存入 auth.json，之后再 fetch。\n"
                    "  B) 若手里已有带 key/pass_ticket/uin 的完整链接（如从抓包记录取得），"
                    "可直接 `fetch \"完整链接\"`，无需 prepare。\n"
                    "  C) 只想确认是否过期：`check --probe` 会发真实请求实测。\n"
                    "  注意：微信「复制链接」现在只给短链，不带 key，不能用于免 prepare 抓取。",
                    file=sys.stderr,
                )
        account = choose_account(data["article"])
        article_out = out_dir if account == GOLD else out_dir / account.directory
        stem = safe_filename(title or "article")
        snapshot = article_out / f"{stem}.json"
        any_output = any((article_out / f"{stem}{ext}").exists() for ext in (".json", ".md", ".html"))
        if any_output:
            try:
                old = json.loads(snapshot.read_text(encoding="utf-8"))
                same = bool(public_url and sanitize_url(old.get("article", {}).get("url", "")) == sanitize_url(public_url))
            except (OSError, ValueError):
                same = False
            if comment_error:
                raise FetchError("留言获取失败，保留已有快照")
            if same:
                old_ip = clean_location(old.get("article", {}).get("ip_location"))
                new_ip = clean_location(data["article"].get("ip_location"))
                if not new_ip:
                    data["article"]["ip_location"] = old_ip
                elif old_ip and old_ip != new_ip:
                    if not confirm_warning(f"同一文章快照 IP 属地从「{old_ip}」变为「{new_ip}」，是否继续？"):
                        raise FetchError("已取消保存快照")
            if not same:
                if not confirm_warning(f"检测到同名快照 {stem}，原文链接不同或无法核实。是否保留旧快照并另存新副本？"):
                    raise FetchError("已取消保存快照")
                original_stem = stem
                number = 2
                while any((article_out / f"{stem}{ext}").exists() for ext in (".json", ".md", ".html")):
                    stem = f"{original_stem}_{number}"
                    number += 1
        article_out.mkdir(parents=True, exist_ok=True)
        reader_avatars.save_avatars(data["comments"], article_out, "network")
        md_block = render_markdown(data)

        if args.format in ("json", "both", "all"):
            json_path = article_out / f"{stem}.json"
            json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  JSON: {json_path}")
        if args.format in ("md", "both", "all"):
            md_path = article_out / f"{stem}.md"
            ip_location = clean_location(data["article"].get("ip_location"))
            ip_line = f"- IP 属地：{ip_location}\n" if ip_location else ""
            md_path.write_text(
                f"# {title or '微信文章评论'}\n\n- 原文：{public_url}\n{ip_line}- 抓取时间：{data['fetched_at']}\n\n---\n\n{md_block}\n",
                encoding="utf-8",
            )
            print(f"  Markdown: {md_path}")
        if args.format in ("html", "all"):
            for asset in (reader_avatars.AUTHOR, reader_avatars.DEFAULT):
                target = article_out / asset
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(Path(__file__).parent / asset, target)
            html_path = article_out / f"{stem}.html"
            html_path.write_text(render_html(data), encoding="utf-8")
            print(f"  HTML: {html_path}")
        if args.append_to and not comment_error:
            append_to_archive(Path(args.append_to).expanduser().resolve(), md_block)

        print(f"  评论数：{data['total']}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="按需抓取微信公众号文章评论（不后台监控，不抓取已删除评论）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "【推荐流程】一次准备，之后输入链接直接用：\n"
            "  1) python3 fetch_comments.py prepare\n"
            "     然后在微信电脑版打开任意一篇公众号文章，脚本自动抓取登录态存到 auth.json。\n"
            "  2) python3 fetch_comments.py fetch '文章链接'      # 普通短链即可，自动匹配登录态\n"
            "登录态过期后，重跑一次 prepare 即可。\n"
            "\n"
            "示例：\n"
            "  python3 fetch_comments.py fetch 'https://mp.weixin.qq.com/s/xxxx'\n"
            "  python3 fetch_comments.py fetch --url-file urls.txt --format html\n"
            "  python3 fetch_comments.py fetch '链接' --format both\n"
            "  python3 fetch_comments.py fetch '链接' --append-to '/path/to/archive.md'\n"
            "\n"
            "其他方式：\n"
            "  短链需已有登录态缓存（auth.json）；无缓存时先 prepare（运行前请 Cmd+Q 完全退出微信）。\n"
            "  若手头有带 key/pass_ticket/uin 的完整链接，可直接传给 fetch，无需 prepare。\n"
            "  login 命令为浏览器 Cookie 备选方案，一般无需使用。\n"
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check", help="检查缓存的登录态是否过期")
    check.add_argument("--auth-file", help="登录态文件路径（默认项目下 auth.json）")
    check.add_argument("--probe", action="store_true",
                       help="发真实请求探测登录态（会触发网络请求，可能引起风控；默认只做离线检查）")
    check.add_argument("--label", action="append", nargs=2, metavar=("BIZ", "NAME"),
                       help="给公众号标注名称，如 --label MzA== 金渐成（可多次）")
    check.set_defaults(func=cmd_check)

    prepare = sub.add_parser("prepare", help="一键准备登录态（推荐，抓一次可长期用）")
    prepare.add_argument("--port", default="8899", help="抓包代理端口（默认 8899）")
    prepare.add_argument("--service", default=PROXY_SERVICE, help="系统网络服务名（默认 Wi-Fi）")
    prepare.add_argument("--timeout", type=int, default=120, help="等待打开文章的秒数（默认 120）")
    prepare.add_argument("--auth-file", help="登录态文件路径（默认项目下 auth.json）")
    prepare.set_defaults(func=cmd_prepare)

    login = sub.add_parser("login", help="[备选] 打开 Chrome 完成验证并保存 Cookie")
    login.add_argument("--url", help="要打开的文章链接（可选）")
    login.add_argument("--profile", default="./browser_profile", help="Chrome 用户数据目录")
    login.add_argument("--cookie-file", default="./cookies.json", help="Cookie 输出文件")
    login.set_defaults(func=cmd_login)

    fetch = sub.add_parser("fetch", help="抓取指定文章的评论")
    fetch.add_argument("urls", nargs="*", help="一个或多个文章链接")
    fetch.add_argument("--url-file", help="每行一个文章链接的文件")
    fetch.add_argument("--cookie-file", help="[备选] Cookie 文件，默认读取项目下 cookies.json 或环境变量 WX_COOKIE")
    fetch.add_argument("--auth-file", help="登录态文件路径（默认项目下 auth.json）")
    fetch.add_argument("--out-dir", default="./comments", help="输出目录")
    fetch.add_argument(
        "--format",
        choices=["all", "both", "json", "md", "html"],
        default="all",
        help="输出格式：all=JSON+MD+HTML（默认），both=JSON+MD，html/md/json=仅一种",
    )
    fetch.add_argument("--append-to", help="把评论块写入指定归档 md（自动备份，替换已有标记）")
    fetch.add_argument("--limit", type=int, default=100, help="每页评论数")
    fetch.add_argument("--max-pages", type=int, default=10, help="最多翻页数")
    fetch.set_defaults(func=cmd_fetch)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        args.func(args)
        return 0
    except FetchError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except requests.RequestException as exc:
        print(f"网络错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

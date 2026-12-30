#!/usr/bin/env python3
"""Local browser interface for fetching and reviewing a WeChat article."""
import venv_bootstrap  # noqa: F401  # 自动切换到同目录 .venv，无需手动激活

import secrets
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import requests

import fetch_comments
import reader_avatars

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / '截图读取'))
from web_editor import (  # noqa: E402
    Editor, EditorError, Handler, article_url, checked_text, clean_body,
    editor_paragraphs, serve_editor,
)

WECHAT_HOST = 'mp.weixin.qq.com'
AUTH_HELP = '打开微信完成登录或验证后，点击「已完成，重新抓取」。'


class WeChatSession(requests.Session):
    def get_redirect_target(self, response):
        target = super().get_redirect_target(response)
        if target is not None:
            try:
                redirect = urlsplit(urljoin(response.url, target))
            except ValueError:
                raise fetch_comments.FetchError('无效的微信跳转地址') from None
            if redirect.scheme != 'https' or redirect.netloc != WECHAT_HOST:
                raise fetch_comments.FetchError('抓取中遇到站外跳转')
        return target


def public_article_url(value):
    public = article_url(value)
    target = urlsplit(public)
    if target.path != '/s':
        return public
    query = parse_qs(target.query)
    fields = ('__biz', 'mid', 'idx', 'sn')
    if not all(query.get(field) for field in fields):
        raise EditorError('请粘贴微信文章短链，或包含完整文章定位参数的公开链接')
    return target._replace(query=urlencode({field: query[field][0] for field in fields})).geturl()


def collect(url):
    try:
        store = fetch_comments.load_auth_store(fetch_comments.auth_file_path())
        cookie = ''
        if not store.get('accounts'):
            try:
                cookie = fetch_comments.resolve_cookie(None)
            except fetch_comments.FetchError:
                pass  # A public article can still be previewed without login.
        with fetch_comments.make_session(cookie, session=WeChatSession()) as session:
            session.max_redirects = 5
            return fetch_comments.collect_article(session, url, store, allow_missing_comments=True)
    except requests.HTTPError as exc:
        status = exc.response.status_code if exc.response is not None else None
        if status in (401, 403):
            raise EditorError('微信当前要求登录或验证。' + AUTH_HELP, 422) from None
        if status == 404:
            raise EditorError('微信没有返回这篇文章。请检查链接是否有效。', 404) from None
        raise EditorError('微信返回请求错误，请稍后重试。', 502) from None
    except requests.RequestException:
        raise EditorError('无法连接微信，请检查网络后重试。', 502) from None
    except fetch_comments.FetchError:
        raise EditorError('没有拿到可解析的文章，可能需要微信登录或验证。' + AUTH_HELP, 422) from None


def editor_comment(comment, prefix):
    author = comment.get('is_author', False)
    avatar = comment['avatar']
    return {
        'nick': comment['author'], 'text': comment['content'], 'time': comment['time'], 'loc': '',
        'like': str(comment['like_num']) if comment['like_num'] else '',
        'is_author': author, 'avatar': avatar, 'preview_avatar': prefix + avatar,
    }


class NetworkEditor(Editor):
    def fetch(self, url):
        public = public_article_url(url)
        fetched = collect(public)
        article = fetched['article']
        body = clean_body(article['body_html'])
        missing_body = not body.get_text(strip=True) and not body.find('img')
        if missing_body and not article['title']:
            raise EditorError('微信没有返回可预览的文章。' + AUTH_HELP, 422)
        ident = secrets.token_hex(16)
        prefix = '/draft/' + ident + '/'
        meta = {
            'title': article['title'], 'date': article.get('published_at', '')[:10],
            'author': article.get('author', ''), 'account': article.get('account', ''),
            'real_author': article.get('real_author', ''), 'biz': article.get('biz', ''),
            'ip_location': article.get('ip_location', ''), 'url': public, 'body_html': str(body),
            'paragraphs': editor_paragraphs(body),
        }
        reader_avatars.save_avatars(fetched['comments'], self.work / ident, 'undated')
        items = []
        for comment in fetched['comments']:
            row = editor_comment(comment, prefix)
            row['replies'] = [editor_comment(reply, prefix) for reply in comment['replies']]
            items.append(row)
        warning = ''
        if fetched.get('comment_error'):
            warning = ('没有取得留言数据。文章可能未开启留言，或微信登录态需要更新。'
                       if not fetched['comment_id'] else '微信未返回可用的留言数据。' + AUTH_HELP)
        elif not items:
            warning = '微信返回了 0 条留言。若原文可见留言，请准备登录态后重试。'
        data = {'items': items, 'source': 'network', 'comment_warning': warning,
                'comment_error': bool(fetched.get('comment_error'))}
        (self.work / ident).mkdir(exist_ok=True)
        self.drafts[ident] = (meta, data, 'undated')
        return {'id': ident, 'meta': meta, 'comments': data, 'comment_warning': warning,
                'missing_body': missing_body}


class NetworkHandler(Handler):
    index_page = HERE / 'web' / 'index.html'

    def parse_article_input(self, editor):
        payload = self.read_json(8192)
        url = checked_text(payload, 'url', 4096, required=True).strip()
        with editor.lock:
            return editor.fetch(url)

    def handle_extra_post(self):
        if self.path != '/api/open-wechat':
            return super().handle_extra_post()
        if self.read_json(128) != {}:
            raise EditorError('打开微信不需要额外参数')
        try:
            result = subprocess.run(
                ['/usr/bin/open', '-b', 'com.tencent.xinWeChat'],
                capture_output=True, timeout=8, check=False,
            )
        except subprocess.TimeoutExpired:
            raise EditorError('启动微信超时，可从 Finder 手动打开微信', 504) from None
        if result.returncode:
            raise EditorError('macOS 未能打开微信，请在 Finder 确认已安装微信电脑版并手动打开', 503)
        return {'message': '已请求打开微信。完成登录或验证后，回到此页点击「已完成，重新抓取」。'}


if __name__ == '__main__':
    serve_editor('网络抓包', NetworkEditor, NetworkHandler)

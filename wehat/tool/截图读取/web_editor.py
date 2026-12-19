#!/usr/bin/env python3
"""Local browser interface for reviewing and archiving screenshot OCR."""
import argparse
import copy
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup, Comment, NavigableString
from PIL import Image, UnidentifiedImageError

import run

pipeline = run.pipeline
archive = pipeline.archive
ROOT = Path(__file__).resolve().parent
WEB = ROOT / 'web'
MAX_IMAGE = 24 * 1024 * 1024
MAX_EDIT = 2 * 1024 * 1024
ARTICLE_PATH = re.compile(r'/s(?:/[A-Za-z0-9_-]+)?')
DRAFT_FILE = re.compile(
    r'/draft/([0-9a-f]{32})/(source|page\.html|assets/(?:style\.css|author_avatar\.jpg|'
    r'default_avatar\.svg|avatars/(?:undated|\d{4}-\d{2}-\d{2})/[mr][0-9_]+\.jpg))'
)
BODY_TAGS = set(('p section div span br hr img a strong b em i u s strike del sub sup '
                 'h1 h2 h3 h4 h5 h6 blockquote ul ol li pre code small mark '
                 'figure figcaption table thead tbody tfoot tr th td').split())
DROP_TAGS = {'script', 'style', 'template', 'iframe', 'object', 'embed', 'svg', 'math'}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
       "img-src 'self' https://mmbiz.qpic.cn https://mmbiz.qlogo.cn; "
       "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class EditorError(ValueError):
    def __init__(self, message, status=400, action=None):
        super().__init__(message)
        self.status = status
        self.action = action


def article_url(value):
    try:
        parsed = urlsplit(value)
    except ValueError:
        raise EditorError('请输入有效的微信公众号文章链接') from None
    if (parsed.scheme != 'https' or parsed.netloc != 'mp.weixin.qq.com'
            or not ARTICLE_PATH.fullmatch(parsed.path) or len(value) > 4096):
        raise EditorError('请输入 https://mp.weixin.qq.com 的文章直达链接')
    public = parsed._replace(query='', fragment='').geturl()
    if parsed.path == '/s':
        public = archive.sanitize_url(parsed._replace(fragment='').geturl())
    return public


def clean_body(html):
    soup = BeautifulSoup(html, 'html.parser')
    for comment in soup.find_all(string=lambda node: isinstance(node, Comment)):
        comment.extract()
    for tag in soup.find_all(DROP_TAGS):
        if tag.parent is not None:
            tag.decompose()
    for tag in soup.find_all(True):
        if tag.name not in BODY_TAGS:
            tag.unwrap()
            continue
        keep = {}
        if tag.name in {'a', 'img'}:
            key = 'href' if tag.name == 'a' else 'src'
            url = tag.get(key, '').strip()
            if url.startswith('//'):
                url = 'https:' + url
            try:
                parsed = urlsplit(url)
                allowed = parsed.scheme == 'https' and parsed.netloc and not parsed.username
                if tag.name == 'img':
                    allowed = allowed and parsed.netloc in {'mmbiz.qpic.cn', 'mmbiz.qlogo.cn'}
            except ValueError:
                allowed = False
            if allowed:
                keep[key] = url
        if tag.name == 'img':
            if 'src' not in keep:
                tag.decompose()
                continue
            keep['alt'] = tag.get('alt', '')
            keep['referrerpolicy'] = 'no-referrer'
        tag.attrs = keep
    return soup


def checked_text(payload, name, limit, required=False):
    value = payload.get(name)
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise EditorError('字段内容或长度无效：' + name)
    return value


def editor_paragraphs(body):
    text = copy.copy(body)
    for node in text.find_all(pipeline.fetch_body.BLOCK_TAGS):
        node.insert_before(NavigableString('\n\n'))
        node.insert_after(NavigableString('\n\n'))
    for node in text.find_all('br'):
        node.replace_with(NavigableString('\n'))
    return [part.strip() for part in re.split(r'\n\s*\n', text.get_text()) if part.strip()]


class Editor:
    def __init__(self, work):
        self.work = work
        self.drafts = {}
        self.lock = Lock()

    def parse(self, url, upload, modified):
        public_url = article_url(url)
        ident = secrets.token_hex(16)
        folder = self.work / ident
        folder.mkdir()
        try:
            self.save_image(upload, folder)
            try:
                meta = pipeline.fetch_meta(url, verbose=False, redirect_host='mp.weixin.qq.com')
            except requests.RequestException:
                meta = pipeline.fetch_meta('', verbose=False)
            meta['url'] = public_url
            meta['body_html'] = str(clean_body(meta['body_html']))
            lines = folder / 'lines.json'
            result = subprocess.run(
                [sys.executable, str(run.TOOLS / 'ocr_image.py'), str(folder / 'source.png'), str(lines)],
                capture_output=True, text=True, timeout=180,
                env={**os.environ, 'OCR_CACHE': str(folder / 'chunks'), 'OCR_KEEP_CHUNKS': ''},
            )
            if result.returncode:
                detail = result.stderr.strip().splitlines()
                raise EditorError('截图文字识别失败。' + (detail[-1] if detail else ''), 422)
            avatar_key = meta['date'] or 'undated'
            try:
                data = pipeline.parse_comments.parse(str(folder / 'source.png'), str(lines),
                                                     str(folder), avatar_key)
            except SystemExit as exc:
                raise EditorError(str(exc), 422) from None
            try:
                anchor = datetime.fromtimestamp(int(modified) / 1000)
            except (ValueError, OverflowError, OSError):
                anchor = None
            run.time_fix.apply(data, folder / 'source.png', meta['title'], anchor=anchor, meta=meta)
            prefix = '/draft/' + ident + '/'
            for item in data['items']:
                for row in [item, *item['replies']]:
                    avatar = row.get('avatar') or 'assets/default_avatar.svg'
                    row['preview_avatar'] = prefix + avatar
            draft = (meta, data, avatar_key)
        except BaseException:
            shutil.rmtree(folder)
            raise
        self.drafts[ident] = draft
        return {'id': ident, 'meta': {key: meta[key] for key in ('title', 'date', 'body_html', 'author', 'account', 'ip_location')},
                'comments': data, 'source': prefix + 'source', 'missing_body': not meta['body_html']}

    @staticmethod
    def save_image(upload, folder):
        original = folder / 'upload'
        original.write_bytes(upload)
        try:
            with Image.open(original, formats=('JPEG', 'PNG', 'WEBP')) as image:
                if image.width * image.height > 65_000_000:
                    raise EditorError('图片像素过多，请使用较小的长截图')
                image.convert('RGB').save(folder / 'source.png')
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError):
            raise EditorError('无法读取图片，请选择 JPG、PNG 或 WebP 截图') from None
        finally:
            original.unlink()

    def save(self, payload):
        ident = checked_text(payload, 'id', 32, required=True)
        if ident not in self.drafts:
            raise EditorError('草稿已失效，请重新解析截图', 404)
        meta, data, avatar_key = copy.deepcopy(self.drafts[ident])
        title = checked_text(payload, 'title', 120, required=True).strip()
        if re.search(r'[\x00-\x1f\x7f]', title):
            raise EditorError('文章标题请使用单行文字')
        raw_date = checked_text(payload, 'date', 10, required=True)
        try:
            if date.fromisoformat(raw_date).isoformat() != raw_date:
                raise ValueError
        except ValueError:
            raise EditorError('请选择有效的文章发布日期') from None
        from ip_location import clean_location, reconcile_location, LocationConflict
        if 'ip_location' in payload:
            meta['ip_location'] = clean_location(checked_text(payload, 'ip_location', 80))
        body = clean_body(checked_text(payload, 'body', MAX_EDIT))
        paragraphs = meta['paragraphs'] if str(body) == meta['body_html'] else editor_paragraphs(body)
        meta.update(title=title, date=raw_date, body_html=str(body),
                    paragraphs=paragraphs)
        rows = [row for item in data['items'] for row in [item, *item['replies']]]
        edits = payload.get('comments')
        if not isinstance(edits, list) or len(edits) != len(rows):
            raise EditorError('留言数量已变化，请重新解析后编辑')
        for row, text in zip(rows, edits):
            if not isinstance(text, str) or len(text) > 12000:
                raise EditorError('单条留言须为文本且不超过 12000 字符')
            row['text'] = text.strip()
            row.pop('preview_avatar', None)
        if payload.get('confirmed') is not True:
            raise EditorError('请先确认归档')
        slug = raw_date + '_' + pipeline.safe_name(title)
        from accounts import assign_account
        try:
            try:
                account = archive.resolve_account(meta)
            except ValueError:
                account = assign_account(meta, payload.get('account', ''))
            if payload.get('account') and payload['account'] != account.directory:
                raise ValueError('指定公众号与原文公众号不一致')
            try:
                paths = archive.archive_paths(raw_date, title, slug, account, meta.get("url", ""))
            except archive.ArchiveConflict as exc:
                if data.get('comment_error'):
                    raise EditorError('留言获取失败，保留已有归档', 422) from None
                if payload.get('replace') is not True:
                    raise EditorError(str(exc), 409) from None
                paths = archive.archive_paths(raw_date, title, slug, account, meta.get("url", ""), allow_conflict=True)
        except EditorError:
            raise
        except ValueError as exc:
            raise EditorError(str(exc), 422) from None
        if any(path.exists() for path in paths):
            if data.get('comment_error'):
                raise EditorError('留言获取失败，请重新获取留言后再覆盖已有归档', 422)
            if payload.get('replace') is not True:
                raise EditorError('已有同日期同标题的归档，是否覆盖？', 409)

        try:
            meta['ip_location'] = reconcile_location(meta.get('ip_location'), paths, accept_change=payload.get('accept_ip_change') is True)
        except LocationConflict as exc:
            raise EditorError(str(exc), 409, action='accept_ip_change') from None

        folder = self.work / ident
        output = folder / 'review'
        if output.exists():
            shutil.rmtree(output)
        source_avatars = folder / 'assets' / 'avatars' / avatar_key
        target_avatars = output / 'assets' / 'avatars' / raw_date
        if source_avatars.is_dir():
            shutil.copytree(source_avatars, target_avatars)
        for row in rows:
            avatar = row.get('avatar') or ''
            if avatar.startswith('assets/avatars/'):
                row['avatar'] = 'assets/avatars/' + raw_date + '/' + Path(avatar).name
        pipeline.emit(meta, data, slug, output, ROOT, run.HTML_DIR, ROOT / 'assets',
                      no_archive=True, write_snapshot=False, no_doc=True, verbose=False)
        result = archive.archive(meta, data, slug, output, paths=paths)
        if not result['ok']:
            raise EditorError(result['reason'], 500)
        return {'html': result['html'], 'md': result['md'],
                'preview': '/draft/' + ident + '/page.html'}


class Handler(BaseHTTPRequestHandler):
    index_page = WEB / 'index.html'

    def log_message(self, *_):
        pass

    def send_bytes(self, data, kind, status=200, *, preview=False):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        policy = CSP if not preview else (
            "sandbox; default-src 'none'; style-src 'self'; img-src 'self' "
            "https://mmbiz.qpic.cn https://mmbiz.qlogo.cn; frame-ancestors 'none'; base-uri 'none'"
        )
        self.send_header('Content-Security-Policy', policy)
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, data, status=200):
        self.send_bytes(json.dumps(data, ensure_ascii=False).encode(), 'application/json', status)

    def check_host(self):
        if self.headers.get('Host') != self.server.host:
            raise EditorError('无效的访问地址，请使用启动窗口显示的本机网址', 403)

    def do_GET(self):
        try:
            self.check_host()
            if self.path == '/':
                html = self.index_page.read_text(encoding='utf-8')
                self.send_bytes(html.replace('__SESSION_TOKEN__', self.server.token).encode(),
                                'text/html; charset=utf-8')
                return
            if self.path in {'/editor.css', '/editor.js'}:
                file = WEB / self.path[1:]
                self.send_bytes(file.read_bytes(), mimetypes.guess_type(file)[0])
                return
            match = DRAFT_FILE.fullmatch(self.path)
            if match:
                ident, name = match.groups()
                if ident in self.server.editor.drafts:
                    folder = self.server.editor.work / ident
                    candidates = [folder / 'review' / name, folder / name]
                    if name == 'source':
                        candidates = [folder / 'source.png']
                    elif name in {'assets/default_avatar.svg', 'assets/author_avatar.jpg'}:
                        candidates.append(ROOT / name)
                    for file in candidates:
                        if file.is_file():
                            self.send_bytes(file.read_bytes(), mimetypes.guess_type(file)[0],
                                            preview=name == 'page.html')
                            return
            raise EditorError('未找到页面或文件', 404)
        except EditorError as exc:
            self.send_json({'error': str(exc), 'action': exc.action}, exc.status)

    def read_request(self, maximum):
        if self.headers.get('Transfer-Encoding') or not (length := self.headers.get('Content-Length', '')).isdigit():
            raise EditorError('请求缺少有效的文件大小')
        size = int(length)
        if not 0 < size <= maximum:
            raise EditorError('上传或编辑内容超过大小限制', 413)
        data = self.rfile.read(size)
        if len(data) != size:
            raise EditorError('上传中断，请重试')
        return data

    def read_json(self, maximum=MAX_EDIT):
        try:
            payload = json.loads(self.read_request(maximum))
        except (UnicodeError, json.JSONDecodeError):
            raise EditorError('无法读取请求内容') from None
        if not isinstance(payload, dict):
            raise EditorError('无法读取请求内容')
        return payload

    def parse_article_input(self, editor):
        upload = self.read_request(MAX_IMAGE)
        url = self.headers.get('X-Article-URL', '')
        with editor.lock:
            return editor.parse(url, upload, self.headers.get('X-Image-Modified', ''))

    def handle_extra_post(self):
        raise EditorError('未找到操作', 404)

    def do_POST(self):
        try:
            self.check_host()
            if (self.headers.get('Origin') != self.server.origin or not secrets.compare_digest(
                    self.headers.get('X-Local-Editor', '').encode(), self.server.token.encode())):
                raise EditorError('请求未通过本机页面校验，请重新打开网页', 403)
            editor = self.server.editor
            if self.path == '/api/parse':
                result = self.parse_article_input(editor)
            elif self.path == '/api/archive':
                payload = self.read_json()
                with editor.lock:
                    result = editor.save(payload)
            else:
                result = self.handle_extra_post()
            self.send_json(result)
        except EditorError as exc:
            self.send_json({'error': str(exc), 'action': exc.action}, exc.status)
        except PermissionError as exc:
            self.send_json({'error': '写入或读取被 macOS 拒绝，请检查运行终端的「文件与文件夹」权限。'
                                     f'受限位置：{exc.filename or "归档目录"}'}, 500)
        except subprocess.TimeoutExpired:
            self.send_json({'error': '识别超时，请重新解析截图'}, 504)
        except (OSError, RuntimeError) as exc:
            self.send_json({'error': '操作失败：' + str(exc)}, 500)


def serve_editor(label, editor_type, handler_type):
    cli = argparse.ArgumentParser(description=label)
    cli.add_argument('--port', type=int, default=0)
    cli.add_argument('--no-open', action='store_true')
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix='wechat-web-editor-') as work:
        with ThreadingHTTPServer(('127.0.0.1', args.port), handler_type) as server:
            server.host = '127.0.0.1:%d' % server.server_port
            server.origin = 'http://' + server.host
            server.token = secrets.token_hex(32)
            server.editor = editor_type(Path(work))
            address = server.origin + '/'
            print(label + '已启动 ' + address, flush=True)
            print('保留此窗口即可使用，按 Control-C 退出。', flush=True)
            if not args.no_open:
                subprocess.run(['open', address], check=False)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


def main():
    serve_editor('截图读取', Editor, Handler)


if __name__ == '__main__':
    main()

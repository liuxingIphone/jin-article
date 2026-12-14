import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from PIL import Image

import fetch_comments
import generate_archive
import reader_avatars as avatars
import web_capture
import web_editor

URL = 'https://mp.weixin.qq.com/s/example'
CDN = 'https://wx.qlogo.cn/mmhead/'


def sample():
    replies = [{'head_img': CDN + 'reader'}, {'is_from': 2, 'logo_url': CDN + 'author'},
               {'logo_url': CDN + 'bad'}, {'logo_url': CDN + 'slow'}, {}]
    data = fetch_comments.normalize_comments(
        [{'logo_url': CDN + 'reader', 'reply_new': {'reply_list': replies}}],
        '测试', '公众号', URL, '1')
    data['article']['body_html'] = '<p>测试</p>'
    return data


def response(url, **kwargs):
    if url.endswith('slow'):
        raise requests.Timeout()
    result = requests.Response()
    result.status_code = 200
    result._content_consumed = True
    result._content = ((Path(__file__).parent / avatars.AUTHOR).read_bytes()
                       if url.endswith('reader') else b'not an image')
    return result


class ReaderAvatars(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    @patch('requests.get', side_effect=response)
    def test_preview_and_archive(self, get):
        editor = web_capture.NetworkEditor(self.root)
        with patch.object(web_capture, 'collect', return_value=sample()):
            draft = editor.fetch(URL)
        row = draft['comments']['items'][0]
        self.assertEqual(get.call_count, 3)
        self.assertTrue(web_editor.DRAFT_FILE.fullmatch(row['preview_avatar']))
        self.assertEqual([r['avatar'] for r in row['replies']],
                         [row['avatar'], avatars.AUTHOR] + [avatars.DEFAULT] * 3)
        self.assertNotIn(CDN, json.dumps(draft))
        html = self.root / 'html'
        with patch.multiple(web_editor.archive, HTML_DIR=html, MD_DIR=self.root / 'md',
                            AV_DIR=html / 'assets/avatars'), patch.object(
                                generate_archive, 'INDEX_OUT', html / 'index.html'):
            saved = editor.save(dict(id=draft['id'], title='测试', date='2026-12-14',
                                     body='<p>测试</p>', comments=['测试'] * 6, confirmed=True))
        path = row['avatar'].replace('undated', '2026-12-14')
        self.assertIn(path, Path(saved['html']).read_text())
        with Image.open(html / path) as image:
            image.verify()

    @patch('requests.get', side_effect=response)
    def test_snapshot_and_old_archive(self, get):
        data = sample()
        avatars.save_avatars(data['comments'], self.root, 'network')
        self.assertNotIn(CDN, json.dumps(data))
        row = data['comments'][0]
        self.assertIn(row['avatar'], fetch_comments.render_html(data))
        with patch.object(generate_archive, 'HTML_DIR', self.root / 'archive'):
            path = generate_archive.archive_avatar(row, self.root)
            self.assertTrue((generate_archive.HTML_DIR / path).is_file())
            self.assertEqual(generate_archive.archive_avatar({}, self.root), avatars.DEFAULT)

    def test_url(self):
        self.assertEqual(avatars.avatar_url({'logo_url': '//wx.qlogo.cn/mmhead/1'}), CDN + '1')
        for bad in ('http://127.0.0.1/a', 'https://wx.qlogo.cn.example.com/', 'https://['):
            self.assertFalse(avatars.avatar_url({'logo_url': bad}))

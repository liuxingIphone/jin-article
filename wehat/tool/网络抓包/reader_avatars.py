"""Download reader portraits without sending the article session to the CDN."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from time import monotonic
from urllib.parse import urlsplit
import re

import requests
from PIL import Image

AUTHOR = 'assets/author_avatar.jpg'
DEFAULT = 'assets/default_avatar.svg'
MAX_BYTES = 2 * 1024 * 1024


def avatar_url(item):
    for field in ('logo_url', 'head_img', 'head_img_url', 'headimgurl', 'headimg_url',
                  'user_logo_url', 'user_logo', 'avatar_url', 'avatar', 'headimg', 'headImgUrl'):
        value = item.get(field)
        if not isinstance(value, str) or not value:
            continue
        try:
            parts = urlsplit('https:' + value if value.startswith('//') else value)
        except ValueError:
            continue
        if parts.scheme in ('https', 'http') and re.fullmatch(
                r'(?:[a-z0-9-]+\.)+(?:qlogo|qpic)\.cn', parts.netloc.lower()):
            return parts._replace(scheme='https', fragment='').geturl()
    return ''


def download(url, root, directory, deadline):
    if monotonic() >= deadline:
        return None
    try:
        with requests.get(url, stream=True, timeout=(3, 4), allow_redirects=False) as response:
            if response.status_code != 200:
                return None
            raw = BytesIO()
            for chunk in response.iter_content(65536):
                if raw.tell() + len(chunk) > MAX_BYTES or monotonic() >= deadline:
                    return None
                raw.write(chunk)
        with Image.open(raw, formats=('JPEG', 'PNG', 'WEBP', 'GIF')) as image:
            if image.width * image.height > 4096 ** 2:
                return None
            image.thumbnail((128, 128))
            output = BytesIO()
            image.convert('RGB').save(output, 'JPEG', quality=90)
        content = output.getvalue()
        # Numeric filenames match the shared editor's draft URL whitelist.
        key = int.from_bytes(sha256(content).digest()[:16], 'big')
        path = f'assets/avatars/{directory}/m{key}.jpg'
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(content)
        return path
    except (requests.RequestException, OSError, ValueError, SyntaxError, OverflowError,
            Image.DecompressionBombError):
        return None


def save_avatars(comments, root, directory):
    pending = {}
    for comment in comments:
        for row in (comment, *comment['replies']):
            url = row.pop('_avatar_url', '')
            row['avatar'] = AUTHOR if row['is_author'] else DEFAULT
            if url and not row['is_author']:
                pending.setdefault(url, []).append(row)
    if not pending:
        return
    deadline = monotonic() + 20
    with ThreadPoolExecutor(max_workers=6) as pool:
        paths = pool.map(lambda url: download(url, root, directory, deadline), pending)
        for rows, path in zip(pending.values(), paths):
            if path:
                for row in rows:
                    row['avatar'] = path

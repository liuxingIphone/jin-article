"""公众号归档配置。金渐成目录同时提供两套归档共用的模板和静态资源。"""
from dataclasses import dataclass
from pathlib import Path
import shutil
import re

WECHAT = Path(__file__).resolve().parents[2]
SHARED_HTML = WECHAT / 'html' / '金渐成'


@dataclass(frozen=True)
class Account:
    directory: str
    name: str
    author: str
    aliases: tuple[str, ...]
    sync_doc: bool = False
    biz: str = ''

    @property
    def md_dir(self):
        return WECHAT / 'md' / '天玑全集' / self.directory

    @property
    def html_dir(self):
        return WECHAT / 'html' / self.directory

    def attribution(self, meta):
        return self.name, meta.get('real_author') or self.author

    def prepare_assets(self):
        assets = self.html_dir / 'assets'
        assets.mkdir(parents=True, exist_ok=True)
        if self.html_dir != SHARED_HTML:
            for name in ('style.css', 'toc.css', 'author_avatar.jpg', 'default_avatar.svg'):
                shutil.copy2(SHARED_HTML / 'assets' / name, assets / name)


GOLD = Account('金渐成', '天玑', '金渐成', ('天玑', '金渐成'), True)
TALK = Account('天机奇谈', '天机奇谈', '奇谈Sir', ('天机奇谈', '天玑奇谈', '奇谈Sir'), biz='Mzg2OTkwNzE4MA==')
ACCOUNTS = (GOLD, TALK)


def resolve_account(meta, *, legacy=False):
    name = (meta.get('account') or meta.get('author') or '').strip()
    biz = meta.get('biz') or ''
    for account in ACCOUNTS:
        if account.biz and biz == account.biz:
            if name and name not in account.aliases:
                raise ValueError('公众号名称与 __biz 不一致：' + name)
            return account
    for account in ACCOUNTS:
        if name in account.aliases:
            if account.biz and biz and biz != account.biz:
                raise ValueError('公众号名称与 __biz 不一致：' + name)
            return account
    if not name and legacy:
        return GOLD
    raise ValueError('无法识别公众号：%s，请确认文章所属公众号' % (name or '未获取名称'))


def preserve_manual_comments(path, text):
    if path.is_file():
        old = path.read_text(encoding='utf-8')
        appendix = re.search(r'<!-- manual-blocked-comments:start -->.*?<!-- manual-blocked-comments:end -->', old, re.S)
        if appendix:
            return text.rstrip() + '\n\n' + appendix.group() + '\n'
    return text


def article_paths(account, date, title, slug, url=''):
    """Reuse files for the same public link, and avoid same-day title collisions."""
    safe_title = re.sub(r'[\\/:*?"<>|]+', '_', title or '').strip()[:60] or 'untitled'
    md = account.md_dir / f'[{date}]{safe_title}.md'
    page = account.html_dir / f'{slug}.html'
    if not url:
        return md, page

    def contains_link(path):
        if not path.is_file():
            return False
        content = path.read_text(encoding='utf-8')
        # The source link is in the front matter, before the article body.
        if path.suffix == '.md':
            header = re.search(r'(?m)^.*(?:原文地址|原文)[：:][^\n]*$', content[:4096])
        else:
            header = re.search(r'<div class="article-source">.*?</div>', content[:4096], re.S)
        return bool(header and (url in header.group() or url.replace('&', '&amp;') in header.group()))

    matching_md = next((p for p in account.md_dir.glob('*.md') if contains_link(p)), None)
    matching_page = next((p for p in account.html_dir.glob('*.html')
                          if p.name != 'index.html' and contains_link(p)), None)
    if matching_md or matching_page:
        # Recover the counterpart by its conventional name if it is missing.
        if matching_md and not matching_page:
            stem = re.sub(r'^\[(\d{4}-\d{2}-\d{2})\]', r'\1_', matching_md.stem)
            matching_page = account.html_dir / (stem + '.html')
        if matching_page and not matching_md:
            stem = re.sub(r'^(\d{4}-\d{2}-\d{2})_', r'[\1]', matching_page.stem)
            matching_md = account.md_dir / (stem + '.md')
        return matching_md, matching_page
    number = 2
    while md.exists() or page.exists():
        md = account.md_dir / f'[{date}]{safe_title}_{number}.md'
        page = account.html_dir / f'{slug}_{number}.html'
        number += 1
    return md, page

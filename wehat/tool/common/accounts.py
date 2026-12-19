"""公众号归档配置。金渐成目录同时提供两套归档共用的模板和静态资源。"""
from dataclasses import dataclass
from pathlib import Path
import shutil
import re
import sys
from html import unescape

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
    if not name and not biz and legacy:
        return GOLD
    raise ValueError('无法识别公众号：%s，请确认文章所属公众号' % (name or '未获取名称'))


def choose_account(meta, *, legacy=False):
    """Prompt on uncertain classification in a command-line workflow."""
    try:
        return resolve_account(meta, legacy=legacy)
    except ValueError as exc:
        print(f'{exc}。请选择公众号：1 金渐成 / 2 天机奇谈 / 其他取消', file=sys.stderr, flush=True)
        try:
            choice = input().strip()
        except (EOFError, KeyboardInterrupt):
            choice = ''
        if choice not in ('1', '2'):
            raise SystemExit('已取消归档')
        selected = ACCOUNTS[int(choice) - 1]
        return assign_account(meta, selected.directory)


def assign_account(meta, directory):
    selected = next((a for a in ACCOUNTS if a.directory == directory), None)
    if selected is None:
        raise ValueError('请选择有效公众号')
    if any(a.biz and a.biz == meta.get('biz') and a != selected for a in ACCOUNTS):
        raise ValueError('指定公众号与原文 __biz 不一致')
    if selected.biz and meta.get('biz') and selected.biz != meta['biz']:
        raise ValueError('指定公众号与原文 __biz 不一致')
    meta['account'] = selected.directory
    return selected


def preserve_manual_comments(path, text):
    if path.is_file():
        old = path.read_text(encoding='utf-8')
        appendix = re.search(r'<!-- manual-blocked-comments:start -->.*?<!-- manual-blocked-comments:end -->', old, re.S)
        if appendix:
            return text.rstrip() + '\n\n' + appendix.group() + '\n'
    return text


class ArchiveConflict(ValueError):
    """Article identity is ambiguous; saving a separate copy requires consent."""


def confirm_warning(message):
    print(message + '（输入 y 继续，其他键取消）：', file=sys.stderr, flush=True)
    try:
        return input().strip().lower() == 'y'
    except (EOFError, KeyboardInterrupt):
        return False


def source_link(path):
    if not path.is_file():
        return ''
    with path.open(encoding='utf-8') as file:
        head = file.read(4096)
    if path.suffix == '.md':
        match = re.search(r'(?m)^.*(?:原文地址|原文)[：:][^\n]*$', head)
    else:
        match = re.search(r'<div class="article-source">.*?</div>', head, re.S)
    if not match:
        return ''
    link = re.search(r'https?://mp\.weixin\.qq\.com/[^\s)\]<>"]+', unescape(match.group()))
    return link.group() if link else ''


def article_paths(account, date, title, slug, url='', *, allow_conflict=False):
    """Reuse an exact article link; ask before creating a separate ambiguous copy."""
    safe_title = re.sub(r'[\\/:*?"<>|]+', '_', title or '').strip()[:60] or 'untitled'
    md = account.md_dir / f'[{date}]{safe_title}.md'
    page = account.html_dir / f'{slug}.html'

    matching_md = [p for p in account.md_dir.glob('*.md') if url and source_link(p) == url]
    matching_page = [p for p in account.html_dir.glob('*.html')
                     if p.name != 'index.html' and url and source_link(p) == url]
    conflict = ''
    if len(matching_md) > 1 or len(matching_page) > 1:
        conflict = '同一链接已存在多份归档'
    elif matching_md or matching_page:
        old_md = matching_md[0] if matching_md else None
        old_page = matching_page[0] if matching_page else None
        if old_md and not old_page:
            stem = re.sub(r'^\[(\d{4}-\d{2}-\d{2})\]', r'\1_', old_md.stem)
            old_page = account.html_dir / (stem + '.html')
            if old_page.exists():
                conflict = '已有 MD 对应的 HTML 链接不同或缺失'
        elif old_page and not old_md:
            stem = re.sub(r'^(\d{4}-\d{2}-\d{2})_', r'[\1]', old_page.stem)
            old_md = account.md_dir / (stem + '.md')
            if old_md.exists():
                conflict = '已有 HTML 对应的 MD 链接不同或缺失'
        if not conflict:
            return old_md, old_page
    elif md.exists() or page.exists():
        conflict = '已有同日期同标题文件，但原文链接不同或缺失（可能是同一文章的长短链接）'

    if conflict and not allow_conflict:
        raise ArchiveConflict(f'{account.directory}：{conflict}（{md.name} / {page.name}）。是否保留旧文件并另存新副本？')
    if conflict:
        number = 2
        while True:
            md = account.md_dir / f'[{date}]{safe_title}_{number}.md'
            page = account.html_dir / f'{slug}_{number}.html'
            if not md.exists() and not page.exists():
                break
            number += 1
    return md, page

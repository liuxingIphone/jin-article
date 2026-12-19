# -*- coding: utf-8 -*-
"""两条入口共用的尾段：链接取正文、出稿、快照、归档。

截图链（run.py）和 PDF 链（run_pdf.py）只在「留言区怎么来」上不同：
  - 截图：单张长图直接 OCR
  - PDF ：先渲染 300DPI → 找留言页 → 拼长图 → 标定 → OCR → 行校正
拿到 data 之后的所有事情（正文、出稿、快照、归档）完全一样，都走这里，
避免两份入口各写一套、改一处漏一处。
"""
import json
import os
import re
import shutil
import time
from pathlib import Path

import requests

import archive
from accounts import GOLD, resolve_account, choose_account, confirm_warning
from ip_location import LocationConflict, reconcile_location
import fetch_body
import parse_comments
import render_comments
import sync_tencent_doc


def safe_name(s, limit=60):
    s = re.sub(r'[\\/:*?"<>|]+', '_', s or '').strip()
    return (s[:limit] or 'untitled')


def fetch_meta(url, title='', author='', date='', verbose=True, *, redirect_host=None):
    """正文只从链接取。取不到不中断，返回空正文的 meta（可只出留言区）。"""
    meta = dict(title=title, author=author, account='', date=date, url=url, publish_at='',
                body_html='', paragraphs=[], ip_location='')
    if url:
        if verbose:
            print('取正文：%s' % url)
        try:
            got = fetch_body.fetch(url, redirect_host=redirect_host)
            meta.update(title=title or got['title'], author=author or got['author'],
                        account=got['author'], real_author=author or got.get('real_author') or '', biz=got.get('biz') or '',
                        ip_location=got.get('ip_location') or '',
                        date=date or got['date'], publish_at=got.get('publish_at', ''),
                        body_html=got['body_html'],
                        paragraphs=got['paragraphs'], url=url)
            if verbose:
                print('      %s | %s %s | %d 段 %d 字'
                      % (meta['title'], meta['author'], meta['date'],
                         len(got['paragraphs']), sum(len(p) for p in got['paragraphs'])))
        except (SystemExit, requests.RequestException) as e:
            if verbose:
                print('      正文没取到：%s' % e)
                print('      继续跑留言区（正文留空）')
    elif verbose:
        print('未给链接，正文留空（只出留言区）')
    return meta


def emit(meta, data, slug, out_dir, here, html_dir, assets_dir,
         source_path=None, keep_source=False, no_archive=False, verbose=True,
         write_snapshot=True, no_doc=False):
    """写正文/留言/元数据 → 复制样式与固定头像 → 渲染 → 存快照 → 归档。

    here       —— 入口脚本所在目录（截图读取/），快照写它的 comments/
    html_dir   —— wehat/html/金渐成
    assets_dir —— 入口自带的 assets/（归档目录缺文件时回退用）
    source_path—— 原始输入（截图或 PDF），keep_source 时才存进快照
    """
    meta = dict(meta, url=archive.sanitize_url(meta.get('url') or ''))
    account = choose_account(meta, legacy=not meta.get('url') or "account" not in meta)
    date, title = meta.get('date') or 'undated', meta.get('title') or 'untitled'
    paths = None
    if not no_archive:
        try:
            paths = archive.archive_paths(date, title, slug, account, meta['url'])
        except archive.ArchiveConflict as exc:
            if data.get('comment_error') or not confirm_warning(str(exc)):
                raise SystemExit('已取消归档，保留已有文件')
            paths = archive.archive_paths(date, title, slug, account, meta['url'], allow_conflict=True)
        if data.get('comment_error') and any(path.exists() for path in paths):
            raise SystemExit('留言获取失败，保留已有归档')
        try:
            meta['ip_location'] = reconcile_location(meta.get('ip_location'), paths)
        except LocationConflict as exc:
            if not confirm_warning(str(exc)):
                raise SystemExit('已取消归档')
            meta['ip_location'] = reconcile_location(meta.get('ip_location'), paths, accept_change=True)
        count = data.get('count_check') or {}
        if count.get('status') == 'mismatched' and not confirm_warning('留言识别数量与原文不一致，是否继续归档已识别的内容？'):
            raise SystemExit('已取消归档')
        if data.get('time_warning') and not confirm_warning(data['time_warning'] + '，是否继续归档？'):
            raise SystemExit('已取消归档')
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    count_check = data.get('count_check')
    if verbose and count_check:
        expected, actual = count_check['expected'], count_check['actual']
        if expected is None:
            print('  留言数量未校验：标题数字未识别，已解析 %d 条' % actual)
        elif actual == expected:
            print('  留言数量校验通过：标题 %d 条，解析 %d 条' % (expected, actual))
        else:
            print('  留言数量待复核：标题 %d 条，解析 %d 条（差值 %+d）'
                  % (expected, actual, actual - expected))

    if meta.get('body_html'):
        (out_dir / 'body.html').write_text(meta['body_html'], encoding='utf-8')
        (out_dir / 'body.md').write_text(fetch_body.to_markdown(meta), encoding='utf-8')
    (out_dir / 'comments.json').write_text(
        json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    (out_dir / 'comments.md').write_text(
        parse_comments.to_markdown(data), encoding='utf-8')
    (out_dir / 'meta.json').write_text(
        json.dumps({k: meta.get(k) for k in ('title', 'author', 'account', 'real_author', 'biz', 'date', 'url', 'paragraphs', 'ip_location')},
                   ensure_ascii=False, indent=1), encoding='utf-8')

    dst_assets = out_dir / 'assets'
    dst_assets.mkdir(parents=True, exist_ok=True)
    for name in ('style.css', 'author_avatar.jpg', 'default_avatar.svg'):
        src = html_dir / 'assets' / name
        if not src.exists():
            src = assets_dir / name
        if src.exists():
            shutil.copy2(src, dst_assets / name)

    r = render_comments.render(meta, data, str(out_dir))

    # 原始快照：与网络抓包 comments/ 同规格；按文章名覆盖，同一篇只留最新
    snap_dir = Path(here) / 'comments'
    if account != GOLD:
        snap_dir = snap_dir / account.directory
    stem = paths[1].stem if paths and meta.get('title') else (slug if meta.get('title') else '')
    if stem and write_snapshot:
        snap_path = snap_dir / (stem + '.json')
        if snap_path.exists() or (snap_dir / (stem + '.md')).exists():
            try:
                old = json.loads(snap_path.read_text(encoding='utf-8'))
                old_url = old.get('article', {}).get('url')
            except (OSError, ValueError):
                old_url = None
            if data.get('comment_error'):
                raise SystemExit('留言获取失败，保留已有快照')
            if not old_url or archive.sanitize_url(old_url) != meta['url']:
                if not confirm_warning('同名快照的原文链接无法确认，是否保留旧快照并另存新副本？'):
                    raise SystemExit('已取消归档')
                original_stem = stem
                number = 2
                while any((snap_dir / (stem + ext)).exists() for ext in ('.json', '.md')):
                    stem = '%s_%d' % (original_stem, number)
                    number += 1
        snap_dir.mkdir(parents=True, exist_ok=True)
        snap = dict(data, article={k: meta.get(k) for k in ('title', 'account', 'author', 'date', 'url', 'biz', 'ip_location')}, fetched_at=time.strftime('%Y-%m-%d %H:%M:%S'),
                    input_kind=Path(source_path).suffix.lower() if source_path else '')
        (snap_dir / (stem + '.json')).write_text(
            json.dumps(snap, ensure_ascii=False, indent=1), encoding='utf-8')
        shutil.copy2(out_dir / 'comments.md', snap_dir / (stem + '.md'))
        if keep_source and source_path and os.path.exists(source_path):
            ext = os.path.splitext(source_path)[1].lower()
            shutil.copy2(source_path, snap_dir / (stem + ext))

    res = None
    if not no_archive:
        res = archive.archive(meta, data, slug, str(out_dir), paths=paths)

    # 归档成功后，把正文添加到腾讯文档《2026年》（只添加、不修改；失败不影响归档）
    doc_res = None
    if res and res.get('ok') and not no_doc and resolve_account(meta, legacy=True).sync_doc:
        if verbose:
            print('  同步腾讯文档...')
        doc_res = sync_tencent_doc.sync(
            meta.get('title') or '', meta.get('date') or '',
            meta.get('url') or '', meta.get('paragraphs') or [])
        if verbose and doc_res and doc_res.get('reason'):
            print('     %s' % doc_res['reason'])

    if verbose:
        print('\n完成：留言 %d 条（主评 %d / 回复 %d）' % (r['total'], r['main'], r['rep']))
        print('  整篇      %s' % r['page'])
        print('  只留言区  %s' % r['comments_only'])
        print('  快照      %s' % ((snap_dir / stem) if (stem and write_snapshot)
                                  else '未写（--no-snapshot 或没拿到标题）'))
        if res is None:
            print('  （--no-archive，未写入归档）')
        elif not res.get('ok'):
            print('  归档失败：%s' % res['reason'])
        else:
            if res.get('overwritten'):
                print('  归档覆盖 %s' % '、'.join(res['overwritten']))
            print('  归档 md   %s' % res['md'])
            print('  归档 html %s' % res['html'])
            print('  头像 %d 张 → %s' % (res['avatars'], res['avatar_dir']))
    return dict(render=r, archive=res, tencent_doc=doc_res,
                snapshot=str(snap_dir / stem) if (stem and write_snapshot) else '')

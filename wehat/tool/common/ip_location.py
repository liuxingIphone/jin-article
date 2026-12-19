"""微信文章发布时的公开 IP 属地及历史归档兼容。"""
import re
from html import escape, unescape


def clean_location(value):
    if not isinstance(value, str):
        return ''
    value = ' '.join(value.split())
    return value if value and len(value) <= 80 and value not in ('undefined', 'null', '未知') else ''


def extract_ip_location(html):
    # 微信页面自己的 getIpWoridng：国家编号 156 展示省份，其余展示国家。
    for match in re.finditer(r'["\']?ip_wording["\']?\s*:\s*\{([^{}]*)\}', html):
        fields = {}
        for field in ('country_id', 'country_name', 'province_name'):
            value = re.search(r'["\']?' + field + r'["\']?\s*:\s*(["\'])(.*?)\1', match[1])
            if value:
                fields[field] = unescape(value[2])
        country_id = fields.get('country_id', '')
        if not country_id:
            numeric = re.search(r'["\']?country_id["\']?\s*:\s*(\d+)', match[1])
            country_id = numeric[1] if numeric else ''
        if not country_id:
            continue
        return clean_location(fields.get('province_name') if country_id == '156' else fields.get('country_name'))
    return ''


def location_suffix(value):
    value = clean_location(value)
    return ' ' + value if value else ''


def location_html(value):
    value = clean_location(value)
    return '　<span class="meta-ip">' + escape(value) + '</span>' if value else ''


def location_after_date(line):
    match = re.search(r'\d{4}[-年]\d{1,2}[-月]\d{1,2}日?(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?\s*(.+)?$', line)
    if not match or not match[1]:
        return ''
    return clean_location(re.sub(r'^IP\s*属地\s*[：:]?\s*', '', match[1], flags=re.I))


def markdown_location(text):
    lines = text.splitlines()[:20]
    source_seen = False
    before_source = []
    for line in lines:
        stripped = line.strip()
        if source_seen and stripped and not stripped.startswith('- '):
            break
        explicit = re.match(r'^\s*(?:[-*>]\s*)?IP\s*属地\s*[：:]\s*(.*)$', line, re.I)
        if explicit:
            return clean_location(explicit[1])
        if re.match(r'^\s*-\s*日期[：:]', line):
            value = location_after_date(line)
            if value:
                return value
        if re.match(r'^\s*(?:[-*>]\s*)?原文(?:地址)?[：:]', line):
            previous = next((item.strip() for item in reversed(before_source) if item.strip()), '')
            if previous and not previous.startswith(('#', '-', '>')):
                value = location_after_date(previous)
                if value:
                    return value
            source_seen = True
        elif not source_seen:
            before_source.append(line)
    # 少数历史文章没有来源链接，但保留了标题下方的元数据行。
    if not source_seen:
        content = [line.strip() for line in before_source if line.strip()]
        if len(content) >= 2 and content[0].startswith('# ') and not content[1].startswith(('#', '-', '>')):
            return location_after_date(content[1])
    return ''


def html_location(text):
    match = re.search(r'<div\b[^>]*class=["\']article-meta["\'][^>]*>(.*?)</div>', text, re.S)
    if not match:
        return ''
    value = re.search(r'<span\b[^>]*class=["\']meta-ip["\'][^>]*>(.*?)</span>', match[1], re.S)
    if value:
        return clean_location(unescape(re.sub(r'<[^>]+>', '', value[1])))
    return location_after_date(unescape(re.sub(r'<[^>]+>', ' ', match[1])).strip())


def update_page_location(text, value):
    """补齐旧版出稿模板中的属地，仅用于本次确认归档的新页面。"""
    def replace(match):
        content = re.sub(r'[\s　]*<span\b[^>]*class=["\']meta-ip["\'][^>]*>.*?</span>', '', match[2], flags=re.S)
        # 旧版模板若已经在日期后显示属地，则不重复添加。
        if value and location_after_date(unescape(re.sub(r'<[^>]+>', ' ', content)).strip()) == value:
            return match[0]
        return match[1] + content + location_html(value) + '</div>'
    return re.sub(r'(<div\b[^>]*class=["\']article-meta["\'][^>]*>)(.*?)</div>', replace, text, count=1, flags=re.S)


class LocationConflict(ValueError):
    pass


def reconcile_location(value, paths, *, accept_change=False):
    incoming = clean_location(value)
    old = []
    for path, reader in zip(paths, (markdown_location, html_location)):
        if path.is_file():
            with path.open(encoding='utf-8') as file:
                existing = reader(file.read(8192))
            if existing and existing not in old:
                old.append(existing)
    selected = incoming or (old[0] if old else '')
    if old and any(existing != selected for existing in old) and not accept_change:
        raise LocationConflict('IP 属地不一致（已归档：%s，本次：%s），是否确认使用「%s」？'
                               % ('、'.join(old), incoming or '未获取', selected))
    return selected

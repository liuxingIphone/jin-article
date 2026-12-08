"""mitmproxy addon：抓取微信客户端打开文章时 URL 里带的登录态参数。

由 `fetch_comments.py prepare` 自动调用，用户只需在微信里打开一篇文章。
抓到带 key/pass_ticket/uin 的文章 URL 就写入日志，prepare 负责解析并存入 auth.json。
"""

from urllib.parse import parse_qs, urlparse

# prepare 启动时会用环境变量覆盖这个路径。
import os

LOG = os.environ.get("WX_CAPTURE_LOG", "/tmp/wx_capture_auth.log")


def _append(line: str) -> None:
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def request(flow) -> None:
    url = flow.request.pretty_url
    if "mp.weixin.qq.com" not in url:
        return
    qs = parse_qs(urlparse(url).query)
    # 微信客户端打开文章时的完整链接：带 __biz/mid/idx/sn 和登录态参数。
    if all(qs.get(k) and qs[k][0] for k in ("__biz", "mid", "idx", "sn")) and \
       all(qs.get(k) and qs[k][0] for k in ("key", "pass_ticket", "uin")):
        _append("AUTH " + url)

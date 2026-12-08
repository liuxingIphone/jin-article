# 实现方式 B：网络抓包微信评论

用本地 **mitmproxy 抓包**截获微信客户端打开文章时 URL 自带的登录参数（`key` / `pass_ticket` / `uin`），再调评论接口 `appmsg_comment` 抓取评论，输出静态还原页（正文 + 评论）、JSON 与 Markdown。

## 来源

| 项 | 值 |
|---|---|
| 原始项目 | `/Users/00393998/Documents/WorkBuddy/微信评论按需抓取/` |
| 复制日期 | 2026-12-08 |
| 复制方式 | 原样复制代码与说明文档，未修改内容 |
| 纳入文件 | `fetch_comments.py`、`capture_addon.py`、`requirements.txt`、四份说明 `.md` |
| 未纳入 | `auth.json`、`cookies.json`、`browser_profile/`、`comments/`、`__pycache__/`（登录凭据与运行产物） |

2026-12-08 转移完成后，上述 7 个实现文件已从原路径移入系统废纸篓，本目录是这些代码的唯一留存副本。原项目仅保留凭据与数据（`auth.json`、`cookies.json`、`browser_profile/`、`comments/`、`tests/`）。

## 核心原理

微信客户端打开文章时，链接 URL 自带 `key` / `pass_ticket` / `uin` 登录参数，评论接口 `appmsg_comment` 认这组参数即可返回评论。`prepare` 用本地抓包在用户打开文章时截获参数存入 `auth.json`；`fetch` 读取缓存拼进请求。

- 登录态按公众号 `__biz` 隔离：同号跨文章可复用，跨号不通用，有有效期，失效重跑 `prepare`。
- 回复字段 `reply_new.reply_list`，作者判定 `identity_type==1` / `is_from==2`，分页用 `continue_flag` / `buffer`。
- 只在主动运行时抓评论；抓不到已删除/屏蔽的历史评论。
- 能自动的是检测、起代理抓包、存储恢复网络；「在微信里点开一篇文章」必须本人做，任何程序无法代替。

## 文件说明

| 文件 | 作用 |
|---|---|
| `fetch_comments.py` | 主脚本（prepare / check / fetch / login） |
| `capture_addon.py` | mitmproxy 抓包提取器 |
| `requirements.txt` | Python 依赖 |
| `微信公众号文章抓包工具说明.md` | 总说明：用途、用法、原理、安装与权限、安全 |
| `使用方案.md` | 日常用法与批量/写回归档 |
| `过期检测与恢复.md` | 登录态检查与恢复 |
| `本机安装与权限说明.md` | 本机安装与系统级改动清单、清理命令 |

## 安全提示

`auth.json`、`cookies.json` 是登录凭据，**未**随本归档复制，也不要提交到 Git 或外发。证书、代理、Python 包等本机安装记录见 `本机安装与权限说明.md`。

本目录为归档副本，脚本内可能含原项目路径与本机环境信息。实际运行请回原项目，或先核对路径、补齐依赖并自行准备登录态后再用；本归档不承担可运行保证。

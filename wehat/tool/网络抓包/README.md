# 微信文章抓包工具（可直接运行）

用本地 **mitmproxy 抓包**截获微信客户端打开文章时 URL 自带的登录参数（`key` / `pass_ticket` / `uin`），再调评论接口 `appmsg_comment` 抓取评论，输出静态还原页（正文 + 评论）、JSON 与 Markdown；配套 `generate_archive.py` 把抓包快照转成统一归档格式的 md + html。

这是**可运行的工具包**，位于 `wehat/tool/网络抓包/`，与 `截图读取/` 并列。登录凭据（`auth.json`）刻意不随包提供，按需生成。

## 独立抓取网页

在 Finder 双击 `一键抓取.command`，浏览器会打开本机「微信文章抓取」页面。粘贴文章短链或公开的完整链接，点击「开始抓取」。页面显示已取得的正文、主评和回复，并支持修改正文和留言，确认后保存到本地归档。

读者留言和回复优先使用微信返回的头像，下载失败或没有头像时显示灰色默认图。作者统一使用本地作者头像。网页预览和 HTML 归档使用本地图片，Markdown 保持纯文字。旧快照没有头像，需要重新抓取文章才能补充。

如果微信要求登录或验证，页面会保留链接。点击「打开微信」，在微信中完成后回到页面点击「已完成，重新抓取」。若重试后仍缺少本机登录态，展开页面的补充说明，按原有 `prepare` 流程准备。网页只监听本机地址，抓取和打开微信都不会改系统代理或写正式归档。网页版确认归档也只写本地。

在核对页点击「确认归档」→「保存归档」，将编辑后的内容写入 HTML、Markdown 并更新文章目录。出现同日期、同标题的文章时，页面会再次询问是否覆盖。归档后可点「查看归档成稿」。按启动窗口中的 Control-C 正常退出服务会清理网页草稿。

## 快速开始

```bash
# 在仓库根目录（jin-article/）下执行；也可以直接双击本目录的「一键抓取.command」
cd wehat/tool/网络抓包
# 不用手动激活 venv：以下脚本启动时会自动切换到同目录 .venv（按脚本位置定位，无绝对路径）

# 1) 抓一篇：可先尝试微信短链。若无法解析，再使用含 __biz/mid/idx/sn 的公开完整链接
python3 fetch_comments.py fetch "https://mp.weixin.qq.com/s?__biz=...&mid=...&idx=...&sn=..."
# 输出到 comments/：*.html 静态还原页、*.json 结构化数据、*.md 评论
# 注意：快照与产物里的原文链接会先自动脱敏，不含 key/pass_ticket/uin

# 2) 转成归档 md + html（原文地址只写短链，就是微信「复制链接」那条）
python3 generate_archive.py comments/<快照>.json <发布日期> "https://mp.weixin.qq.com/s/xxxx" [标题]
# 第 3 个参数若误传长链接，脚本会自动剥掉凭据、只留 __biz/mid/idx/sn；
# 也可显式指定展示用短链：... "<长链接>" --short-url "https://mp.weixin.qq.com/s/xxxx"
# → wehat/md/天玑全集/金渐成/[日期]标题.md（纯文本无图）
# → wehat/html/金渐成/日期_标题.html（固定模板 + 相对路径头像，自动更新 index.html 目录）
# 归档成功后会自动把正文添加到腾讯文档《2026年》（只添加不修改，按日期_标题去重）；
# 不想同步加 --no-doc（wxrun.py 也支持该开关）
```

> **环境**：本目录自带 `.venv`（用 Homebrew Python 3.13 创建，依赖已装齐）。直接 `python3 fetch_comments.py ...` / `wxrun.py` / `generate_archive.py` 即可：脚本（`venv_bootstrap.py`）会按自身位置自动切换到同目录 `.venv` 并把它加入 PATH，所以能找到 `mitmdump`，项目搬家后也不用改任何路径。若要在终端直接使用 `mitmdump`、`pip` 等命令，再执行 `export PATH="$PWD/.venv/bin:$PATH"`；**不要用 `source .venv/bin/activate`**（activate 里写死了创建时的绝对路径，项目搬家后会指向旧目录）。双击 `一键抓取.command` 同样会自动定位 `.venv`，并修正 pip/mitmdump 等脚本里的旧 shebang。`.venv/` 已 gitignore，换机重建：`/opt/homebrew/bin/python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`。
>
> 若不想用 `.venv`，也可改用 WorkBuddy 自带 Python（`~/.workbuddy/binaries/python/.../bin/python3`，依赖也已装好），但路径随应用升级会变。

登录态过期（`no session` / 0 条评论）时见 `过期检测与恢复.md`；完整用法见 `使用方案.md`。

## 一键抓取（fetch + 归档合并）

```bash
python3 wxrun.py "<完整链接>"
```

- 登录态可用：抓取 + 生成 md/html + 更新目录，一条命令完成。
- 登录态失效：只提示你先单独跑 `prepare`，**不会**在一条命令里自动改系统代理（避免中途中断后代理没恢复）。
- 双击 `一键抓取.command` 打开独立网页。命令行可继续使用 `wxrun.py`。

短链能否直接解析取决于微信对该链接返回的页面。短链能解析时可直接抓取，遇到验证页或空壳页时需要先处理微信验证。

## 文件清单

| 文件 | 作用 |
|---|---|
| `fetch_comments.py` | 主脚本：`prepare`（抓登录态）/ `check`（检查）/ `fetch`（抓取） |
| `capture_addon.py` | mitmproxy 抓包提取器，截获 URL 中的登录参数 |
| `generate_archive.py` | 归档生成器：读快照填固定模板，产出 md + 文章页并更新 `html/金渐成/index.html` 目录 |
| `wxrun.py` | 一键脚本：fetch + 归档两步合并（登录态检查失败会提示先跑 prepare） |
| `一键抓取.command` | 双击打开独立抓取网页 |
| `requirements.txt` | Python 依赖 |
| `使用方案.md` | 日常用法、批量、写回归档、原理与限制 |
| `过期检测与恢复.md` | 登录态检查与三种恢复方式 |
| `本机安装与权限说明.md` | 本机安装与系统级改动清单、清理命令 |
| `assets/` | 头像源图（`author_avatar.jpg` 96×96、`default_avatar.svg`）；实体随脚本运行落在 `html/金渐成/assets/` |
| [仓库根目录 `.gitignore`](../../../.gitignore) | 排除本机凭据、抓取快照、运行缓存和 Python 环境 |

## 临时文件与 Git

- `auth.json`、`cookies.json`、`browser_profile/` 和 `/tmp/wx_capture_auth.log` 是本机登录数据或日志。退出相关任务后可清理，下一次抓取需要重新准备登录态。
- `comments/` 是命令行保留的本机抓取快照。`.venv/` 是本机依赖，日常清理保留。
- 网页草稿默认位于仓库外的系统临时目录 `wechat-web-editor-*`，正常退出服务时清理。
- 正式归档使用 `wehat/html/金渐成/` 和 `wehat/md/天玑全集/金渐成/`，可按仓库流程提交。

## 核心原理

微信客户端打开文章时，URL 自带 `key` / `pass_ticket` / `uin`，评论接口 `appmsg_comment` 认这组参数即可返回评论。`prepare` 本地抓包截获参数存入 `auth.json`；`fetch` 读缓存拼进请求。

- 登录态按公众号 `__biz` 隔离：同号跨文章可复用，跨号不通用，有有效期，失效重跑 `prepare`。
- 回复字段 `reply_new.reply_list`，作者判定 `identity_type==1` / `is_from==2`，分页用 `continue_flag` / `buffer`。
- 只能抓当前可见评论，抓不到已删除/屏蔽的历史评论。
- 能自动的是检测、起代理抓包、存储恢复网络；「在微信里点开一篇文章」必须本人操作。

## 来源与迁移

| 项 | 值 |
|---|---|
| 原始项目 | `/Users/00393998/Documents/WorkBuddy/微信评论按需抓取/`（git 之前的临时管理目录，**2026-12-09 已删除**） |
| 复制入库 | 2026-12-08 从原始项目复制到 `wehat/tool/网络抓包/` |
| 现位置 | `wehat/tool/网络抓包/`（本目录） |

2026-12-09 在本目录就地升级为**可运行版本**：修正 `generate_archive.py` 的输出路径（指向 `wehat/`）、把各文档的旧路径换成当前目录、命令统一用 WorkBuddy 自带 Python，并新增 `.gitignore` 排除凭据与运行产物。（中途曾短暂外移到仓库根层，同日已移回本目录。）同日精简文档：删除纯重复的旧总备注 `微信公众号文章抓包工具说明.md`（内容已被本 README 及各专题文档覆盖），从 5 份说明文档减为 4 份。原始项目目录已整体删除，备份在 `/Users/00393998/Documents/WorkBuddy/.workbuddy/backups/temp-dirs-cleanup-2026-12-09/`。

## 凭据说明（重要）

- 归档和快照中的原文地址使用公开短链，或只包含文章定位参数的公开完整链接。准备登录态的本机文件和日志可能包含临时凭据，均作为敏感文件处理。
- `auth.json` 由本机按需生成，已被 Git 忽略，不随仓库分发。每次抓取前按日常流程准备本次登录态。
- 首次使用需先生成登录态：`python3 fetch_comments.py prepare`，**运行前先 `Command + Q` 完全退出微信**，再重新打开，然后在微信电脑版打开一篇对应公众号的文章（必须本人操作）。
- 微信「复制链接」可用于网页输入。正文能解析时会先显示，留言是否可见取决于微信返回的数据。
- 原项目目录已删除，旧 `auth.json` 不再可用，不要再用 `--auth-file` 指向旧路径。

## 安全提示

`auth.json`、`cookies.json` 是登录凭据，由仓库根目录的 [`.gitignore`](../../../.gitignore) 排除，只保存在本机。证书、代理、Python 包等本机安装记录见 `本机安装与权限说明.md`。

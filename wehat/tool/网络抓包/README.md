# 微信文章抓包工具（可直接运行）

用本地 **mitmproxy 抓包**截获微信客户端打开文章时 URL 自带的登录参数（`key` / `pass_ticket` / `uin`），再调评论接口 `appmsg_comment` 抓取评论，输出静态还原页（正文 + 评论）、JSON 与 Markdown；配套 `generate_archive.py` 把抓包快照转成统一归档格式的 md + html。

这是**可运行的工具包**，位于 `wehat/tool/网络抓包/`，与 `截图读取/` 并列。登录凭据（`auth.json`）刻意不随包提供，按需生成。

## 快速开始

```bash
cd /Users/00393998/Desktop/jin-article/wehat/tool/网络抓包
source .venv/bin/activate        # 每开一个新终端先激活（环境已建好，见下方"环境"）

# 1) 抓一篇：要带 __biz/mid/idx/sn 的完整链接（短链在微信外解析不出 __biz）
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

> **环境**：本目录自带 `.venv`（用 Homebrew Python 3.13 创建，依赖已装齐）。用前 `source .venv/bin/activate` 激活即可，脚本一律用 `python3` 调用。不要用 `.venv/bin/python3 脚本.py` 的直接形式——脚本靠 PATH 找 `mitmdump`，不激活会找不到。`.venv/` 已 gitignore，换机重建：`/opt/homebrew/bin/python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`。
>
> 若不想用 `.venv`，也可改用 WorkBuddy 自带 Python（`~/.workbuddy/binaries/python/.../bin/python3`，依赖也已装好），但路径随应用升级会变。

登录态过期（`no session` / 0 条评论）时见 `过期检测与恢复.md`；完整用法见 `使用方案.md`。

## 一键抓取（fetch + 归档合并）

```bash
python3 wxrun.py "<完整链接>"
```

- 登录态可用：抓取 + 生成 md/html + 更新目录，一条命令完成。
- 登录态失效：只提示你先单独跑 `prepare`，**不会**在一条命令里自动改系统代理（避免中途中断后代理没恢复）。
- 双击 `一键抓取.command` 等效（自动激活 venv），运行后粘贴链接即可。

**只能给完整链接，不能只给短链**：短链在微信外无法解析（2026-12-09 实测返回空壳页、`ret=-2`），拿不到 `__biz`，`auth.json` 有效也没用。完整链接就是 `prepare` 抓包时截到的那条 `.../s?__biz=...&mid=...&idx=...&sn=...&key=...`。

## 文件清单

| 文件 | 作用 |
|---|---|
| `fetch_comments.py` | 主脚本：`prepare`（抓登录态）/ `check`（检查）/ `fetch`（抓取） |
| `capture_addon.py` | mitmproxy 抓包提取器，截获 URL 中的登录参数 |
| `generate_archive.py` | 归档生成器：读快照填固定模板，产出 md + 文章页并更新 `html/金渐成/index.html` 目录 |
| `wxrun.py` | 一键脚本：fetch + 归档两步合并（登录态检查失败会提示先跑 prepare） |
| `一键抓取.command` | 双击入口：自动 cd + 激活 venv + 运行 `wxrun.py`，适合不记命令时用 |
| `requirements.txt` | Python 依赖 |
| `使用方案.md` | 日常用法、批量、写回归档、原理与限制 |
| `过期检测与恢复.md` | 登录态检查与三种恢复方式 |
| `本机安装与权限说明.md` | 本机安装与系统级改动清单、清理命令 |
| `assets/` | 头像源图（`author_avatar.jpg` 96×96、`default_avatar.svg`）；实体随脚本运行落在 `html/金渐成/assets/` |
| `.gitignore` | 排除 `auth.json` / `cookies.json` / `comments/` / `__pycache__/`，凭据与运行产物不入库 |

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

- **归档与快照里的原文链接只写短链**：`md` / `html` 的「原文地址」一律是 `https://mp.weixin.qq.com/s/xxxx`，不含 `key` / `pass_ticket` / `uin` / `exportkey`。抓取用的完整链接属于登录凭据，只存在于内存和 `auth.json`；写快照与归档前都会先脱敏，即使误传长链接也会被剥离成 `__biz/mid/idx/sn`（2026-12-09 修正此前把长链接写进归档的问题）。
- **本目录不含 `auth.json`**：它是短时效登录凭据（隔夜即失效、随时可重建），属敏感文件，按约定不入库、不随包分发。
- 首次使用需先生成登录态：`python3 fetch_comments.py prepare`，**运行前先 `Command + Q` 完全退出微信**，再重新打开，然后在微信电脑版打开一篇对应公众号的文章（必须本人操作）。
- 微信「复制链接」现在只给短链（不带 `key`），短链在无登录态时解析不出 `__biz`，所以只能靠 prepare 截获；具体见 `使用方案.md`。
- 原项目目录已删除，旧 `auth.json` 不再可用，不要再用 `--auth-file` 指向旧路径。

## 安全提示

`auth.json`、`cookies.json` 是登录凭据，已列入本目录 `.gitignore`，只保存在本机，不要提交 Git 或发给他人。证书、代理、Python 包等本机安装记录见 `本机安装与权限说明.md`。

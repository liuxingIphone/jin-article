# 微信文章归档

独立保存微信公众号文章正文与评论，供采集工作台写入、[tomcattravel.com](https://tomcattravel.com) 只读构建。当前位于 `jin-article` 仓库的 `wehat/` 子目录，实际包含下列全部文章源，不仅限于金渐成。

## 目录

- `md/汤姆喵的奇妙旅行/`
- `md/天玑全集/金渐成/`
- `md/天玑全集/天机奇谈/`
- `md/天玑全集/生玑伯伯/`
- `md/猫笔刀/`
- `html/金渐成/`：抓取产出的 HTML 归档目录。`index.html` 左侧目录、右侧 iframe 加载文章页；排版为一套固定模板（`template/` + `assets/`），改版只动模板与 CSS。对应的 Markdown 仍写入 `md/天玑全集/金渐成/`，md 纯文本不插图，**只有 HTML 含图像**（头像放在 `assets/`，用相对路径引用）
- `pdf/`：后续手动导出 PDF 的保存目录（当前基线没有 PDF）
- `tool/`：文章采集与还原的实现方式（见下方「实现方式」），仅存代码与说明，不含登录凭据

Markdown 保留正文、原文链接、现有评论与回复以及已有的消失标记，不修改原始导出措辞。文件名沿用 `[发布日期]标题.md`；初始迁移额外保留一份已归档 DOCX。文章条目数与去重后的网页数可能不同。

## 数据流

```text
wechat-article-monitor → 本仓库 md/、pdf/ → GitHub main
                                            ↓
                                 tomcatTravel 导入与网站构建
```

采集工作台默认保存到 `~/Documents/git/jinjiancheng-articles`，可用服务端环境变量 `ARTICLE_REPO_PATH` 配置绝对路径。保存、Git 推送和 Markdown 历史恢复使用同一目标；推送默认分支为 `main`。网站默认读取同级仓库，生产部署固定文章 commit 进行构建，并在文章更新后自动重建。

人工补录由采集工作台的「补录被盾评论」入口管理：本机草稿 → 预览 → 确认公开 → 自动提交推送。支持历史文章、主评论与回复，以及编辑和撤回。

确认发布后，同时更新文章 Markdown 和相邻的 `<文章文件名>.md.manual.json`。JSON（`version: 1`）保存稳定评论 ID、线程关系、正文、可选原评论时间，以及发布版本；它是人工补录的权威源。Markdown 的 `manual-blocked-comments:start/end` 注释间是可直接阅读的合并附录。自动导出会保留并重新合并补录；网站从 JSON 读取，避免附录重复展示。请勿单独删除补录 JSON 或只修改网站生成文件。

补录草稿仅保存在采集端 `.data/`，不进入本仓库。网站把被盾评论集中在评论区顶部、默认折叠，仅保留「被盾评论」抽屉，不在每条评论旁显示被盾徽标。只有回复被盾时，可保留未标记的主评论作为上下文。撤回会更新当前归档，但不能删除公开 Git 历史。

## 图片与网站缓存

Markdown 中的图片链接沿用原始文件；网站生成的 WebP 图片、Astro 页面和评论 JSON 仍由 `tomcatTravel` 管理，不是本仓库的原始输入。克隆本仓库不等于获得完整离线图片包。请修改原始文章或经审核发布的补录数据，不要用网站生成文件反向覆盖原始归档。

网站部署同时跟踪两个仓库；文章仓库更新不要求网站代码新增提交。可访问 [article-revision.txt](https://tomcattravel.com/article-revision.txt) 核对网站当前采用的文章 commit，不能仅凭 Git 推送成功就认定网站已更新。

## 初始迁移

从 `tomczhang/tomcatTravel` 的 `a3e1ad0` 对应工作区迁移 **894 份 Markdown 和 1 份 DOCX**。完整源提交号及逐文件 SHA-256 见 [`migration-manifest.json`](./migration-manifest.json)。此清单仅记录初始迁移基线，后续修改以 Git 提交历史为准。

迁移采用干净的初始提交，不导入旧网站仓库完整 Git 历史，不含网站代码、账户数据库、Cookie 或运行密钥。正文与现有评论原样复制；仅存在于旧 Git 中间版本、没有出现在当前文件的内容需回溯旧仓库历史。

### 本目录来源

本 `wehat/` 目录于 **2026-12-08** 从原仓库 `jinjiancheng-articles` 原样复制而来，逐文件路径与内容未改动：

| 项 | 值 |
|---|---|
| 原目录 | `/Users/00393998/Desktop/jinjiancheng-articles` |
| 原仓库 | `https://github.com/bobbyleu/jinjiancheng-articles.git` |
| 原提交 | `50178be75f01eefef3ae31c2e3d937d7132f865b` |
| 现目录 | `/Users/00393998/Desktop/git-other/jin-article/wehat` |
| 现仓库 | `https://github.com/liuxingIphone/jin-article.git` |

更早的初始迁移来源仍为 `tomczhang/tomcatTravel@a3e1ad0`，两段来源都记录在 [`migration-manifest.json`](./migration-manifest.json) 的 `sourceRevision` 与 `provenance` 字段中。清单里的 SHA-256 是初始迁移基线哈希，未因本次目录转移重新计算。

## 实现方式（`tool/`）

文章采集与还原的两套实现方式分开放置，均只含代码与说明文档，不含任何登录凭据、Cookie 或浏览器配置：

- `tool/截图读取/`：以**长截图**为评论区的唯一结构来源，配合文章链接还原正文。本地实现来自 `公众号HTML归档` 项目，核心规格为 `微信文章还原方案.html`；2026-12-09 重写为可运行的 `run.py`（`tools/fetch_body.py` 取正文 + Vision 分块 OCR + 头像锚点分条 + 套本目录 `template/` 出稿），产物按与网络抓包相同的口径写入 `md/天玑全集/金渐成/`、`html/金渐成/` 并更新目录清单。不依赖网络抓包或客户端登录态。
- `tool/网络抓包/`：用 **mitmproxy 抓包**截获微信客户端打开文章时 URL 自带的 `key` / `pass_ticket` / `uin`，再调评论接口 `appmsg_comment` 抓取。原实现来自 `微信评论按需抓取` 项目，主脚本 `fetch_comments.py`、抓包提取器 `capture_addon.py`、归档生成器 `generate_archive.py`。2026-12-09 就地升级为可运行版本，可直接运行；登录态按 `__biz` 隔离、有有效期，凭据文件不随本仓库分发。

两套方式的原理与选用见 [`tool/README.md`](./tool/README.md)；网络抓包的完整用法见 [`tool/网络抓包/README.md`](./tool/网络抓包/README.md)。各实现均注明原始项目路径与来源。

## 来源与权属

文章、评论及相关资源的权利归各自权利人所有。归档与公开访问不代表获得转载或再分发许可；本仓库不对第三方文章、评论统一授予开源许可。请保留原文链接及署名，并自行确认使用授权。历史消失标记只反映采集记录，不确认删除原因。

这是公开 Git 仓库：不要提交草稿中的私密说明、登录信息或其他敏感数据。删除当前文件不能自动移除公开 Git 历史或他人的克隆副本。

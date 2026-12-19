# 实现方式工具集

本目录收录两种把微信公众号文章搬到本地归档的实现方式，按方式分放在两个子目录。只含代码与说明文档，不含登录凭据、Cookie、浏览器配置或抓取结果。

## 公众号识别与归档

现行工具支持金渐成（公众号天玑）和天机奇谈（作者奇谈Sir）。网络抓包、截图读取和 PDF 读取均从文章元数据识别公众号，天机奇谈另以已验证的 `__biz` 校验。公共配置位于 `common/accounts.py`。

| 公众号 | Markdown | HTML |
| --- | --- | --- |
| 金渐成 | `md/天玑全集/金渐成/` | `html/金渐成/` |
| 天机奇谈 | `md/天玑全集/天机奇谈/` | `html/天机奇谈/` |

两个公众号共用金渐成目录内的 HTML 模板、CSS 和作者头像。天机奇谈归档时复制共用静态资源到自己的 assets 目录，可独立打开 index.html。正文与评论仍按原规则采集。截图和 PDF 命令支持 `--account 金渐成` 或 `--account 天机奇谈` 手动指定公众号；成功识别原文时会校验指定值。腾讯文档同步目前仅对金渐成启用。网络留言接口失败时保留已有完整归档，新文章页会标明留言未取得。

以下各工具说明中原有金渐成路径示例继续有效，天机奇谈使用上面的对应目录。

## 一、截图读取（[`截图读取/`](./截图读取/)）

> 2026-12-09：`截图读取/` 已就地升级为**可运行工具包**，一条 `run.py` 跑完并直接写进 `wehat/` 归档（md + html + `index.html` 目录），落盘口径与「网络抓包」一致。原先那批 `wx2html.py` / `tools/*.py` 只作存档，跑不动。

**思路：正文取自文章链接，评论取自人工截取的评论区长截图。** 链接本身不返回评论正文，所以评论只能靠 OCR 从截图还原。

实现分两条独立链路，最后合流成一篇 HTML：

- **正文链**（现为 `tools/fetch_body.py`）：带微信 iPhone UA 取页 → 解析标题/作者/时间 → 取 `js_content` → 只删脚本、广告块、工具条，不重排 → 懒加载图的 `data-src` 提到 `src`。被风控拦成验证页时退避重试 3 次。原 `wx2html.py` 的做法（div 深度配平、图片下载到本地）已弃用：正文图片直接引原 CDN。
- **评论链**（`tools/ocr_image.py` + `ocr_lines.swift` + `parse_comments.py`）：几何自校准和门禁（不通过就停）→ 分块送 macOS Vision 做行级 OCR（整图直送会返回 0 行）→ 合并同一视觉行的识别框 → **用头像纵坐标作条目分隔**（不靠语义猜归属）→ 按行起点横坐标区分主评与回复 → 拆昵称/地区/相对时间/点赞 → 清理表情与误识别符号 → 从截图裁读者头像。
- **出稿归档**（`tools/render_comments.py` + `tools/archive.py`）：套 `html/金渐成/template/article.html` 与 `assets/style.css`，与抓包链产出同一套 `cm-*` 标记；归档时复制页面、按文章分目录存头像、写 md、更新目录清单。

完整规格见 [`微信文章还原方案.html`](./截图读取/微信文章还原方案.html)（v2.1，早期方案存档）；现行用法见 [`截图读取/README.md`](./截图读取/README.md)。

## 二、网络抓包（[`网络抓包/`](./网络抓包/)）

> 2026-12-09：`网络抓包/` 已就地升级为**可运行工具包**（脚本、文档、assets 齐全，修正了路径与 Python 命令，可直接使用），与 `截图读取/` 并列。登录态按需 `prepare` 生成，不随仓库分发。

**思路：拿到微信客户端的登录参数，直接调评论接口取结构化数据。** 客户端打开文章时 URL 自带 `key` / `pass_ticket` / `uin`，评论接口 `appmsg_comment` 认这组参数即可返回评论。

实现三步：

1. **`prepare`**：本地起 mitmproxy 代理，本人在微信客户端打开一篇对应公众号的文章，抓包提取器 `capture_addon.py` 截获 URL 中的登录参数，存入 `auth.json`。参数按公众号 `__biz` 隔离，同一公众号跨文章可复用，有有效期。
2. **`check`**：离线检查登录态是否过期；`--probe` 可发真实请求精确探测，但可能触发风控，慎用。
3. **`fetch <链接>`**：读取缓存参数拼进请求，调 `appmsg_comment` 抓评论与回复（`reply_new.reply_list`，按 `continue_flag` / `buffer` 分页），同时抓正文 HTML，输出静态还原 HTML + JSON + Markdown。

只有「在微信里点开一篇文章」必须本人操作，其余步骤全自动；只能抓当前可见评论，抓不到已删除或屏蔽的评论。用法与原理详见子目录内各说明文档。

## 统一输出约定

两种抓取方式的最终产出保持一致：每篇文章生成**两份文件**（md + html）——

- **Markdown** → [`md/天玑全集/金渐成/`](../md/天玑全集/金渐成/)。沿用现有 `[发布日期]标题.md` 命名与正文、评论格式，**格式不变**。
- **HTML** → [`html/金渐成/`](../html/金渐成/)：`index.html` 左侧目录、右侧 iframe 加载文章页；文章页为正文 + 评论。

### 固定需求：图像只在 HTML，md 不插图

- **md 是纯文本**，不含任何图像、图片链接或 base64。
- **只有 HTML 含图像**，且有两处：
  - 作者头像：`assets/author_avatar.jpg`（用户提供的图，已压到 96×96）。
  - 读者头像：`assets/default_avatar.svg` 灰色默认图标，**固定使用，不尝试抓取真实头像**。原因：微信 `appmsg_comment` 快照的评论数据不含头像字段（`logo_url` 未被脚本解析），且登录态失效后重试抓取仍返回 `no session`、无法取到真实头像；按约定抓不到就用默认，读者头像一律显示该图标。
- 图片一律用**相对路径**引用（`assets/…`），**不用 `data:base64` 内联**——超长内联图片在部分预览环境（含 WorkBuddy 预览面板）不会渲染。图片实体放在 `html/金渐成/assets/`。

### HTML 是一套固定模板

排版与资源全部集中在 `html/金渐成/`，改版只动模板/CSS，不用改生成脚本：

```
html/金渐成/
├── index.html               ← 目录入口（由 template/index.html 生成）
├── 2026-12-07_乡音难改~.html ← 文章页（由 template/article.html 生成）
├── template/
│   ├── article.html         ← 文章页模板，占位符 __TITLE__/__DATE__/__BODY__/__URL__/__TOTAL__/__COMMENTS__
│   └── index.html           ← 目录页模板，占位符 __ARTICLES__
└── assets/
    ├── style.css            ← 文章页样式
    ├── toc.css              ← 目录页样式
    ├── author_avatar.jpg    ← 作者头像（96×96）
    └── default_avatar.svg   ← 读者默认头像
```

- 模板细节：标题区无「原创」；正文字号 17px / 行高 1.75、靠微信原生空段落撑开间距；评论去表情与点赞、回复缩进、作者带绿色「作者」标识并配猫图头像。
- 生成脚本：[`网络抓包/generate_archive.py`](./网络抓包/generate_archive.py)——读抓包快照，填模板产出 md + 文章页，并自动往 `index.html` 的 `ARTICLES` 清单追加条目（新增文章不用手改目录）。
- 用法：`python3 generate_archive.py <快照.json> <发布日期> <干净短链> [标题]`（`assets` 与 `template` 已就位，脚本依赖 Python 3 + beautifulsoup4）。

## 来源说明

两套实现于 2026-12-08 从本机项目原样复制：截图读取 ← `/Users/00393998/Documents/WorkBuddy/公众号HTML归档/`，网络抓包 ← `/Users/00393998/Documents/WorkBuddy/微信评论按需抓取/`。复制时刻意排除了 `auth.json`、`cookies.json`、`browser_profile/`、`comments/`、抓取结果等凭据与运行产物。

原路径下这 16 个实现文件已于 2026-12-08 移入系统废纸篓（备份：`/Users/00393998/Documents/WorkBuddy/.workbuddy/backups/tool-migration-2026-12-08/`）；**2026-12-09 两个原始项目目录已整体删除**（备份：`/Users/00393998/Documents/WorkBuddy/.workbuddy/backups/temp-dirs-cleanup-2026-12-09/`）。两套实现（截图读取、网络抓包）以本目录为唯一留存副本；网络抓包于 2026-12-09 就地升级为可运行版本。运行脚本需自行准备依赖与凭据。

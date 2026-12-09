# tdl-bot · Telegram 私人媒体管理助手

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![Debian](https://img.shields.io/badge/Debian-13-A81D33?logo=debian&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-Bot-26A5E4?logo=telegram&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-Persistent-003B57?logo=sqlite&logoColor=white)
![systemd](https://img.shields.io/badge/systemd-User%20Service-555555)

基于 Telegram Bot、tdl 和 Python 标准库构建的轻量级私人媒体下载与管理助手。在手机或电脑上发送 Telegram 消息链接，即可远程下载、命名、浏览、搜索、重命名和删除服务器中的媒体文件。

**无需 Docker · 无需 Redis · 无第三方 Python 依赖**

> v2 核心功能已实现。据[升级记录](docs/upgrade-v2.md)，26 项自动化测试通过，且已完成 Debian 实际环境日常功能及 /archive 验收。现已补充单文件永久删除及二次确认；删除功能的实机验收请参考使用指南。此处的 v2 指功能代际，不代表已经创建正式 Release。

[核心功能](#核心功能) · [使用指南](#使用指南) · [系统架构](#系统架构) · [工作流程](#工作流程) · [快速部署](#快速部署) · [日常维护](#日常维护) · [项目文档](#项目文档)

## 核心功能

| 模块 | 能力 |
| --- | --- |
| 📥 媒体下载 | 链接下载、自定义名称、多文件编号、持久化队列、结果通知 |
| 📂 媒体管理 | 实时浏览已有视频、分页、搜索、排序、详情、安全重命名及二次确认删除 |
| 📦 文件归档 | 独立任务目录、无覆盖移动、冲突保留、继续归档而不重新下载 |
| 💾 存储管理 | 挂载检查、磁盘容量及剩余空间、视频数量及占用统计 |
| 🛡️ 安全可靠 | 白名单、路径检查、文件身份校验、数据库迁移备份、操作恢复 |
| ⚙️ 常驻服务 | systemd 用户服务、一键安装升级、可配置代理和存储目录 |

无论视频是由旧版 Bot 下载、新版 Bot 下载，还是手动存入媒体根目录，只要属于支持的视频格式，都可以直接浏览和管理，无须补录数据库。

## 使用指南

🎮 在 Telegram 中与 Bot 私聊。仅允许配置的个人 User ID 操作。

### 主菜单与命令

```text
👋 下载助手在线。发送 Telegram 消息链接即可排队。

[ 📂 我的视频 ]   [ 🔍 搜索视频 ]
[ 📋 下载状态 ]   [ 💾 存储状态 ]
[          📖 使用帮助          ]
```

| 命令 | 功能 |
| --- | --- |
| `/start` | 打开按钮式主菜单 |
| `/help` | 查看帮助 |
| `/status` | 查看下载/归档队列、累计完成及失败任务、待处理归档与存储状态 |
| `/files` | 浏览视频，分页、排序、详情、重命名、删除 |
| `/search 关键词` | 按文件名搜索；省略关键词则进入输入流程 |
| `/rename` | 选择已有视频并重命名 |
| `/delete` | 选择视频，详情页二次确认后永久删除 |
| `/storage` | 查看磁盘容量、根目录及一级子目录的视频数量及大小 |
| `/archive 任务编号 新名称` | 继续待处理归档；省略新名称则进入输入流程 |
| `/cancel` | 取消当前交互，不取消下载任务 |

### 1. 下载与命名

只发送 Telegram 消息链接，沿用 tdl 默认文件名：

```text
https://t.me/example/123
```

自定义名称：第一行仅放链接，第二行填写名称（推荐不带扩展名）。

```text
https://t.me/example/123
篮球训练
```

示意回复（文件及任务号为示例）：

```text
📥 已加入下载队列：任务 #26
⬇️ 开始下载任务 #26
✅ 下载完成：任务 #26
• 篮球训练.mp4 · 128.6 MiB
[ 文件详情：篮球训练.mp4 ]
[ 我的视频 ]
```

支持公开频道/群组消息链接、私有消息链接（例如 `https://t.me/c/123456789/123`），以及部分话题消息的数字路径。只提取首个有效链接，不支持任意网址或批量多链接；tdl 登录账号须有权访问并下载相应媒体。

多文件任务按原文件名排序后加序号，例如 `篮球训练_01.mp4`、`篮球训练_02.mp4`。

**命名不会转换格式。** 原文件为 MOV 时，输入 `demo` 得到 `demo.mov`；输入 `demo.mov` 仍得到 `demo.mov`；输入 `demo.mp4` 则得到 `demo.mp4.mov`。下载命名与重命名共用这一规则。

### 2. 浏览、搜索与管理

发送 `/files`，或在主菜单选择「我的视频」。每页显示 8 项，默认按修改时间倒序，可切换名称、大小排序。支持 MP4、MKV、MOV、AVI、WEBM、M4V、MPG、MPEG、TS、WMV 等后缀；支持根目录与一级子目录，不跟随符号链接或显示隐藏文件。

```mermaid
flowchart TD
    A["📂 我的视频 /files"] --> B["分页列表"]
    S["🔍 /search 关键词"] --> B
    B --> C["选择视频"]
    C --> D["详情：名称 / 大小 / 修改时间 / 路径"]
    D --> E["✏️ 重命名"]
    D --> DEL["🗑️ 删除"]
    DEL --> CONF{"确认永久删除？"}
    CONF -->|取消| B
    CONF -->|确认| UNLINK["校验身份、记录意图并删除"]
    UNLINK --> B
    E --> F["输入新名称"]
    F --> G{"确认修改？"}
    G -->|确认| H["核对文件身份并安全改名"]
    G -->|取消| B
    H --> I["显示当前名称"]
    D -->|返回| B
```

也可从下载完成通知中的文件详情入口进入重命名流程。按钮和交互默认 5 分钟有效，过期或服务重启后重新发送 `/files` 或 `/start` 即可。

### 3. 永久删除视频

发送 `/delete`（或从 `/files`、搜索、下载完成通知进入详情），选择「🗑️ 删除」，核对文件名和大小后点击「确认删除」。取消或过期不删除；不提供回收站、批量删除或撤销。

删除前检查挂载、权限、文件身份及未完成文件操作；仅删除根目录或一级子目录中的普通视频文件，不递归。空间不足仍可删除。删除不会抹去下载任务历史；多文件任务只要有一个产物被删除，就不再作为完整结果复用。重新发送链接可重新下载，剩余同名产物仍受无覆盖归档保护。

确认后的操作写入 SQLite，服务异常中断后可恢复；若同名文件已被替换，不会继续删除它。出现操作错误时先核对列表和日志，已持久化的确认操作可能在存储恢复后继续。

### 4. 处理重名冲突

如果新下载的目标名称已经存在，Bot 不会覆盖原文件，而是保留尚未归档的下载产物。可通过 `/status` 的「继续归档」按钮，或直接发送：

```text
/archive 26 篮球训练第二期
```

Bot 将重新安排归档，而不是重新下载。已经成功归档的文件保持原位；仍有冲突时需换一个可用名称。若源文件丢失、文件身份不符或磁盘不支持无覆盖移动，则需先核对实际存储情况。


### 📁 目录与下载设置

媒体根目录及其一级普通子目录均可存放视频；隐藏目录、符号链接、独立挂载和更深层级不参与管理。进入「我的视频」可新建目录、进入子目录、返回根目录；视频详情可移动、改名或删除。搜索覆盖根目录及一级子目录，显示相对路径。

| 输入（空格或换行分隔） | 保存方式 |
| --- | --- |
| `https://t.me/telegram/123` | 默认目录，保留原名 |
| `https://t.me/telegram/123 第01集.mp4` | 默认目录，自定义名称 |
| `https://t.me/telegram/123 繁花/第01集.mp4` | 指定目录和名称 |
| `https://t.me/telegram/123 繁花/` | 指定目录，保留原名 |

显式目录不存在时自动创建（需要磁盘在线），实际扩展名仍以下载文件为准。显式路径直接排队。通过主菜单「下载设置」或 /settings 选择快速模式（初始默认）或交互模式；交互模式可选择/新建目录、修改名称、确认下载，并可将所选目录设为默认。默认目录初始为根目录，可随时恢复；切换默认目录不影响已提交任务。交互草稿仅保存在内存，五分钟超时，重新发送链接会替换草稿。所有已确认任务保存在 SQLite。

不覆盖同名文件；归档冲突仍使用 /archive 原任务编号 新名称，在原目标目录内重试。当前不提供文件夹整体改名、删除或批量移动；禁止递归删除。历史复用要求全部产物仍位于本次目标目录且身份匹配。

## 系统架构

### 🌐 网络与部署拓扑

```mermaid
flowchart LR
    U["📱 Telegram 用户"] <-->|消息与按钮| API["Telegram Bot API"]
    subgraph CLOUD["Telegram 云端"]
        API
        TG["Telegram 媒体服务"]
    end
    subgraph HOST["Debian 13"]
        direction TB
        P["本地代理<br/>如 Throne"]
        B["tdl-bot<br/>systemd 用户服务"]
        T["tdl<br/>下载子进程"]
        DB[("SQLite<br/>系统盘")]
        FS[("媒体目录<br/>移动硬盘或本地磁盘")]
        B <-->|HTTP 代理| P
        T <-->|SOCKS5 代理| P
        B -->|subprocess| T
        B <--> DB
        T -->|下载| FS
        B <-->|浏览与归档| FS
    end
    P <--> API
    P <--> TG
```

Bot API 和 tdl 下载分别使用 HTTP、SOCKS5 代理配置。Bot 通过长轮询主动获取消息，不需要暴露额外的公网 Web 服务端口。tdl 使用已有的个人账号登录会话。

### 🏗️ 软件模块架构

```mermaid
flowchart TD
    U["Telegram 消息 / 回调"] --> B["bot.py<br/>交互路由与会话"]
    B --> A["telegram_api.py<br/>API 封装"]
    B --> D["downloader.py<br/>单 worker"]
    B --> M["media.py<br/>扫描与文件操作"]
    B --> DB["database.py<br/>任务与操作记录"]
    B --> S["storage.py<br/>挂载与容量"]
    D --> M
    D --> DB
    D --> S
    M --> DB
    M --> S
    D --> T["tdl 子进程"]
    DB --> Q[("SQLite")]
    M --> F[("文件系统")]
    S --> F
    T --> F
    C["config.py<br/>统一配置"] -.-> B
```

- SQLite 是下载任务与操作记录的事实来源，文件系统是真实媒体状态的事实来源。
- 下载模块与媒体管理模块独立，通过共享的存储检查与文件操作接口协作。
- 业务模块不直接调用 Telegram API，下载事件通过回调交由 Bot 交互层通知用户。

### 🗃️ 数据库关系

```mermaid
erDiagram
    jobs ||--o{ job_files : produces
    jobs o|--o{ file_ops : archives
    jobs {
        integer id PK
        integer update_id UK
        string url
        integer chat_id
        string status
        string requested_name
        string finalize_state
    }
    job_files {
        integer id PK
        integer job_id FK
        string relative_path
        integer size_bytes
        string identity
        integer created_at
        integer deleted_at
    }
    file_ops {
        integer id PK
        integer job_id FK
        string source
        string target
        string identity
        integer size_bytes
        integer applied
        string operation
    }
    state {
        string key PK
        string value
    }
```

| 表 | 职责 |
| --- | --- |
| jobs | 下载链接、任务状态、时间、命名请求及归档子状态 |
| job_files | 已完成任务的实际文件路径、大小、身份及删除时间 |
| file_ops | 归档/重命名/删除意图和执行进度；独立媒体操作的 job_id 可为空 |
| state | Telegram offset 等持久化状态 |

入队与 offset 更新在同一事务提交。数据库通过 PRAGMA user_version 管理结构版本，数据库迁移至 schema 3（任务目标目录）前自动备份旧库，并保留原有任务和 offset。

job_files 不是完整的媒体索引；文件列表直接读取硬盘。详细原理见[架构说明](docs/architecture.md)。

## 工作流程

### 🔄 下载与归档

```mermaid
flowchart TD
    A["接收链接及可选名称"] --> B["校验 / 去重 / SQLite 入队"]
    B --> C{"磁盘就绪且新下载空间充足？"}
    C -->|否| W["保留队列，等待存储恢复"]
    W --> C
    C -->|是| R{"默认命名且历史产物可核对？"}
    R -->|是| OK["记录复用结果并通知"]
    R -->|否| D["tdl 下载到独立 attempt 目录"]
    D --> E{"退出正常且存在可归档产物？"}
    E -->|否| F["failed：查看日志"]
    E -->|是| P["同步文件并持久化归档清单"]
    P --> G["逐项无覆盖移动并记录"]
    G --> H{"归档及身份核对成功？"}
    H -->|是| J["done：显示实际路径和大小"]
    H -->|否| K["blocked：保留剩余临时文件"]
    K -->|指定可用新名称 /archive| G
```

下载在媒体盘的 `.staging/任务编号/attempt-*/` 下执行。验证正常退出、非空普通文件及文件身份后记录归档计划。临时文件与目标文件位于同一媒体文件系统，避免重复复制大视频。使用 Linux `renameat2` 的无覆盖语义；不支持时拒绝操作，而不是退回可能覆盖文件的实现。

### 📋 任务状态机

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> downloading: worker 领取任务
    downloading --> queued: 重启且无归档计划
    downloading --> done: 已核对的历史产物可复用
    downloading --> failed: 下载或验证失败
    downloading --> ready: 持久化归档计划
    ready --> done: 归档成功
    ready --> blocked: 冲突或文件操作异常
    blocked --> ready: 继续归档
    done --> [*]
    failed --> [*]
```

图中的 downloading、ready、blocked 均对应数据库 status=running；后两者是 finalize_state 子状态，并非独立的 status 值。已持久化的 ready 任务重启后继续核对并归档；没有归档计划的中断下载会重新尝试。blocked 任务不会阻塞其他已排队任务，但仍计入 20 个待处理任务上限。

文件系统与 SQLite 并非同一个原子事务。程序持久化源、目标和文件身份，恢复时核对文件是否已移动，再补记数据库结果，而不是盲目重复操作。

## 目录结构

📁 本项目与 [tg-auto](https://github.com/Jankinsu/tg-auto) 采用一致的代码、配置、状态与服务目录规范。

```text
~/apps/tdl-bot/                       # GitHub 源码
├── bot.py                           # 入口及交互
├── config.py                        # 配置
├── database.py                      # SQLite
├── downloader.py                    # 下载与归档
├── media.py                         # 媒体操作
├── storage.py                       # 存储检查
├── telegram_api.py                  # Telegram API
├── scripts/                         # 安装、卸载
├── tests/                           # 自动化测试
├── docs/                            # 专题文档
├── settings.env.example
├── tdl-bot.service
└── README.md

~/.config/tdl-bot/                    # 本地配置与凭据
├── token
├── allowed_user_id
└── settings.env

~/.local/state/tdl-bot/               # 本地运行数据
├── jobs.sqlite3
├── downloads.log
└── offset                           # 旧版本可能留存

~/.config/systemd/user/
└── tdl-bot.service                  # 用户服务

/mnt/media/telegram/                  # 媒体目录示例
├── .staging/
│   └── 26/
│       └── attempt-*/
├── 篮球训练.mp4
└── 生活记录.mov
```

代码由 GitHub 管理；凭据、数据库、tdl 会话与媒体文件留在本机。媒体目录可以通过配置更改。

## 快速部署

🚀 推荐 Debian 13 / Linux、Python 3.9+（语法最低要求，实机验收环境为 Debian 13）、systemd 用户服务以及已安装并登录成功的 [tdl](https://github.com/iyear/tdl)。目标文件系统须支持无覆盖重命名。

### 1. 准备环境

- 使用同一个普通 Linux 用户运行 tdl login 和 tdl-bot，不要以 root 或 sudo bash 安装。
- 确认 tdl 能访问目标消息，本地 HTTP/SOCKS5 代理正常。
- 从 Telegram BotFather 获取 Bot Token，并准备个人 Telegram User ID（不是 Bot ID）。
- 若已有前台旧版 Bot，先等下载结束再停止，避免两个进程同时轮询同一个 Token。

### 2. 一键安装

新机器首次安装：

```bash
mkdir -p ~/apps
git clone https://github.com/Jankinsu/tdl-bot.git ~/apps/tdl-bot
cd ~/apps/tdl-bot
bash scripts/install.sh
```

已有仓库不必重复克隆；v1 升级请先阅读[升级与验收指南](docs/user-guide.md#debian-升级与验收)。

安装脚本会检查 Python 和 tdl、创建权限为 700 的本地配置和状态目录、按需交互输入凭据、检查 Python 模块语法、安装用户级 unit 并在 unit 内容变化时备份旧文件。现有配置、Token、白名单、SQLite、日志、tdl 会话与媒体不会被覆盖。脚本不会创建 tdl 登录会话或挂载磁盘。

**默认只安装或更新服务配置，不启动或重启服务。** 安装前检查与 unit 一致的 /usr/bin/python3（3.9+）、用户 systemd 管理器、凭据格式、配置路径及 tdl 可执行文件；磁盘未挂载只提示，不阻止安装。配置预检仅支持模板所示的单行 KEY=value（可整体加单引号或双引号），仅接受上述五个已记录的配置键，不执行 shell 展开。

可选：`bash scripts/install.sh --test` 在更新 unit 前运行自动化测试，失败则停止安装。`--enable-service` 与 `--restart` 不可同时使用。

### 3. 确认配置并启动

检查 `~/.config/tdl-bot/settings.env` 中的媒体目录、挂载与代理后：

```bash
systemctl --user enable --now tdl-bot.service
sudo loginctl enable-linger "$USER"
systemctl --user status tdl-bot.service --no-pager
```

也可以在配置确认后使用 `bash scripts/install.sh --enable-service` 显式启用并启动服务。

随后在 Telegram 发送 `/start` 和 `/status` 验证。用户服务启用后配合 linger 可在退出登录后继续运行及开机启动：

```bash
loginctl show-user "$USER" -p Linger
```

## 配置说明

⚙️ 服务读取 `~/.config/tdl-bot/settings.env`。路径请填写绝对路径，不依赖 shell 展开；配置在 .bashrc 中的代理不会自动传给 systemd 用户服务。

| 配置名 | 默认值 | 用途 |
| --- | --- | --- |
| TDL_BOT_MEDIA_DIR | 当前用户的 ~/Downloads/telegram | 媒体目录 |
| TDL_BOT_REQUIRED_MOUNT | 空（不检查） | 要求真实挂载的磁盘路径 |
| TDL_BOT_API_PROXY | http://127.0.0.1:2080 | Telegram Bot API 的 HTTP 代理 |
| TDL_PROXY | socks5://127.0.0.1:2080 | tdl 下载代理 |
| TDL_BOT_TDL_BIN | /usr/local/bin/tdl | tdl 可执行文件 |

凭据分别保存于 `~/.config/tdl-bot/token` 和 `~/.config/tdl-bot/allowed_user_id`，建议权限 600，禁止提交 GitHub。

### 💾 移动硬盘模式

先确认挂载：

```bash
findmnt -M /mnt/media
```

在 settings.env 中配置：

```ini
TDL_BOT_MEDIA_DIR=/mnt/media/telegram
TDL_BOT_REQUIRED_MOUNT=/mnt/media
```

通过合适的文件系统挂载选项确保普通用户拥有读写权限，例如 NTFS3 的 uid、gid、umask。未挂载时的底层挂载点应由 root 拥有且普通用户不可写（如 0755），不要在未挂载时 chown 给 Bot 用户，避免意外写入系统盘。

确认无正在进行的任务后使配置生效：

```bash
systemctl --user restart tdl-bot.service
```

磁盘未挂载时仍可接收默认目录的快速下载链接并排队，但不会建立媒体目录或进行媒体读写；挂载恢复后继续处理任务。新下载启动前要求至少 2 GiB 可用空间，空间不足不影响具备相应权限的浏览、改名、删除及已下载文件归档。原系统盘中的媒体可另行迁移。

## 日常维护

### 🔧 服务与日志

| 操作 | 命令 |
| --- | --- |
| 查看状态 | `systemctl --user status tdl-bot --no-pager` |
| 实时服务日志 | `journalctl --user -u tdl-bot -f` |
| 最近 60 行下载日志 | `tail -n 60 ~/.local/state/tdl-bot/downloads.log` |
| 启动服务 | `systemctl --user start tdl-bot` |
| 重启服务 | `systemctl --user restart tdl-bot` |
| 停止服务 | `systemctl --user stop tdl-bot` |

### ⬆️ 升级

升级前先检查 /status，尽量处理完待下载及待归档任务，确认工作区干净。跨版本升级前备份数据库与配置，并参考[Debian 升级与验收指南](docs/user-guide.md#debian-升级与验收)中的 SQLite Backup API 命令与回滚约束。

```bash
cd ~/apps/tdl-bot
git status --short
systemctl --user stop tdl-bot.service
# 在此按升级指南备份数据库及配置，确认成功后继续
git switch main
git pull --ff-only origin main
bash scripts/install.sh
systemctl --user start tdl-bot.service
systemctl --user status tdl-bot.service --no-pager
```

对已运行服务，也可在准备工作完成后通过 `bash scripts/install.sh --restart` 显式更新并重启。代码更新本身不等于服务重启。重启可能中断尚未下载完成的任务。

回滚前保留新版数据库及 .staging，核对新旧任务、offset 和归档结果；不能直接将带有未解决 v2 归档的任务交给旧 worker，也不要自动回退真实媒体文件名。schema 3 不可直接交给旧版程序；数据库备份无法恢复已永久删除的视频。

### 🧹 卸载

先预览删除范围及安全检查（不停止服务、不删除文件）：

```bash
bash scripts/uninstall.sh --dry-run
bash scripts/uninstall.sh --purge --dry-run
```

卸载必须能访问用户 systemd 管理器，并确认服务及控制组停止；失败则中止。彻底卸载还会检查配置的媒体目录、挂载路径、删除目录内的挂载点及未完成任务，停止服务后再次检查。

普通卸载（保留数据）：

```bash
cd ~/apps/tdl-bot
bash scripts/uninstall.sh
```

停止并禁用服务、移除 unit 并重新加载 systemd，保留源码、配置、凭据、数据库、日志、unit 备份、tdl 登录及媒体文件。

彻底卸载（需要显式确认）：

```bash
cd ~/apps/tdl-bot
bash scripts/uninstall.sh --purge
```

输入 DELETE tdl-bot 后删除本项目源码目录、本地配置目录、状态目录、unit 及其备份。非交互环境必须显式传入 `--purge --yes`。

存在等待下载、运行、待归档或未完成文件操作时默认拒绝 purge。完成任务或备份数据库后，如确实要放弃这些记录，才使用 `bash scripts/uninstall.sh --purge --discard-pending`。此参数不会绕过路径或挂载保护。若配置无法读取、媒体路径与删除范围重叠、存在嵌套挂载、systemd 管理器媒体环境变量或自定义服务 drop-in，须先解决风险，不能强制绕过。普通卸载保留全部任务与文件操作记录。

> ⚠️ 彻底卸载会永久删除待处理队列、任务历史及本地凭据，请先备份并处理未完成归档。不会删除 tdl 可执行文件及登录会话、媒体文件及磁盘上的临时下载、其他服务、系统软件包、GitHub 仓库、linger 设置或 systemd journal 历史。卸载不等于撤销 Bot Token；凭据泄露须通过 BotFather 轮换。

## 测试验证

🧪 使用 Python 标准库 unittest、unittest.mock、tempfile，不需要额外安装测试框架。

```bash
cd ~/apps/tdl-bot
python3 -m unittest discover -s tests -v
```

据[升级记录](docs/upgrade-v2.md)，v2 的 26 项自动化测试已通过，用户也在 Debian 上完成日常功能及 /archive 验收。测试记录不等同于所有磁盘、tdl 版本和异常场景均已验证。

实际部署后可按[验收指南](docs/user-guide.md)验证：旧用法、命名、已有视频管理、冲突与继续归档、重启及挂载保护。冲突测试使用专用测试文件，不操作重要媒体；不要直接拔正在使用的硬盘。

## 安全与边界

🛡️ 可靠性优先于自动化便利：

- 白名单和私聊鉴权覆盖消息与回调；不直接拼接 Shell 命令。
- 不覆盖已有文件，永久删除限单文件且须二次确认。禁止越界路径、符号链接和非法名称。
- 文件身份由 inode、大小、修改时间等核对，不等同于内容哈希；Bot 内部操作加锁，不能保证与外部程序并发改动时的原子身份校验，请避免同时修改同一文件。
- 单 worker 执行下载/归档；待处理任务上限为 20（queued + running，含 blocked）。相同进行中链接去重。
- 不指定名称时，仅在同一链接的新版历史产物均可核对时复用；不以旧文件同名判定重复。指定名称时不走历史复用路径。
- 下载阶段中断可能重新下载；不保证字节级断点续传。失败尝试的残留文件不会自动删除。
- 仅验证归档产物及文件属性，不保证媒体编码正确或内容完整性；不提供格式转换。
- 只管理根目录及一级子目录内支持的视频文件；无递归索引、在线视频播放、实时下载百分比或下载取消功能。
- 本地代理异常可能导致 Bot API 重试或下载失败，先检查服务与下载日志。
- TDL_BOT_REQUIRED_MOUNT 留空时不启用挂载保护；使用移动硬盘务必设置。
- 公共仓库不得包含真实 Token、个人 ID、tdl 会话、配置或数据库。提交前检查 git status 与 git diff --cached；.gitignore 不能清除已经进入 Git 历史的秘密。

## 项目文档

📚 按需深入阅读，避免在首页重复完整实现细节。

| 文档 | 内容 |
| --- | --- |
| [使用及验收指南](docs/user-guide.md) | 命令、日常操作、Debian 升级、实机验收和回滚 |
| [系统架构说明](docs/architecture.md) | 模块职责、状态及恢复机制 |
| [v2 升级实施计划](docs/upgrade-v2.md) | 需求、架构演进与原始实施规划 |
| [systemd 服务学习与项目复盘](docs/systemd-service-guide.md) | 从 Python 脚本到 Linux 用户级常驻服务的工程实践 |

---

轻量化 · 模块化 · 持久化 · 安全性与可靠性

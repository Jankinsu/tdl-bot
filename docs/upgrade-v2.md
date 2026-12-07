# tdl-bot v2.0 升级实施计划

> 状态：v2 已实现核心功能；26 项自动化测试通过，用户已在 Debian 完成日常功能及 /archive 验收。下文保留原始规划，以[使用指南](user-guide.md)和[架构说明](architecture.md)为准。此记录保留初次 v2 验收状态；后续单文件永久删除已补充，采用二次确认（不提供回收站），以现行使用及架构指南为准。

## 1. 升级目标与约束

将 Telegram 私人媒体下载助手升级为轻量级媒体下载与管理助手，支持下载前命名、已有视频浏览、搜索及重命名。

- 以本仓库作为唯一正式代码与文档目录，文档使用 Obsidian 兼容 Markdown。
- 渐进式重构，保留 Python 标准库、SQLite、tdl、systemd 用户服务，不增加第三方 Python 依赖。
- 兼容原有链接、命令、配置、凭据、tdl 登录会话、队列和媒体文件。
- 不改变现有部署方式，不覆盖或丢失已有媒体。
- 文件系统是真实媒体状态的事实来源；SQLite 是下载任务状态及关联记录的事实来源。

## 2. 功能范围

| 模块 | 功能 | 优先级 |
| --- | --- | --- |
| 下载 | 原有下载、状态、持久化队列 | 保留 |
| 下载 | 链接提交时指定名称、结果显示实际名称及大小、任务文件关联 | P0 |
| 媒体 | 浏览已有视频、分页、搜索、详情、重命名 | P0 |
| 交互 | 按钮主菜单、命令、取消及超时 | P0 |
| 工程 | 模块化、数据库迁移、测试及文档 | P0 |
| 媒体 | 名称/时间/大小排序、删除二次确认 | P1 |
| 存储 | 容量、剩余空间、视频数量及占用统计 | P1 |

P0 为核心交付，P1 在核心稳定后实施。

## 3. 总体架构

```mermaid
flowchart TD
    U[Telegram 用户] --> B[bot.py 消息路由与交互状态]
    B --> T[telegram_api.py]
    B --> D[downloader.py]
    B --> M[media.py]
    B --> S[storage.py]
    D --> M
    D --> DB[database.py]
    D --> S
    M --> S
    M --> DB
    D --> TD[tdl subprocess]
    DB --> SQL[(SQLite)]
    M --> FS[媒体文件系统]
    S --> FS
```

所有模块统一使用 config.py 提供的配置；业务模块不直接依赖 Telegram API，由交互层接收业务事件或结果并通知用户。避免循环依赖。

| 模块 | 职责 / 接口 |
| --- | --- |
| bot.py | 入口、消息分发、鉴权、交互状态；process_update() |
| config.py | load_config()，统一配置与路径 |
| database.py | init_db()、create_job()、update_job()、迁移与恢复 |
| telegram_api.py | send_message()、edit_message()、answer_callback() |
| downloader.py | worker()、execute_job()，下载生命周期 |
| media.py | list_media()、search_media()、get_media_info()、rename_media() |
| storage.py | check_mount()、check_media_access()、check_download_space()、get_storage_info() |

目标目录：

```text
tdl-bot/
├── bot.py
├── config.py
├── database.py
├── telegram_api.py
├── downloader.py
├── media.py
├── storage.py
├── tests/
│   ├── test_database.py
│   ├── test_downloader.py
│   ├── test_media.py
│   ├── test_storage.py
│   └── test_bot.py
├── docs/
│   ├── architecture.md
│   ├── upgrade-v2.md
│   ├── user-guide.md
│   └── systemd-service-guide.md
├── scripts/
│   ├── install.sh
│   └── uninstall.sh
├── settings.env.example
├── tdl-bot.service
├── .gitignore
└── README.md
```

## 4. 分阶段实施计划

```mermaid
flowchart TD
    A[Phase 1 基础重构] --> B[Phase 2 数据库升级]
    B --> C[Phase 3 媒体管理]
    C --> D[Phase 4 下载升级]
    D --> E[Phase 5 Telegram 交互]
    E --> F[Phase 6 扩展功能]
    F --> G[Phase 7 测试与发布]
```

### Phase 1：基础重构

目标：仅拆分代码，不改变原有业务行为。

- [ ] 提取配置、数据库、Telegram API、存储检查与下载线程模块。
- [ ] 保留 bot.py 作为入口，减少全局变量及循环依赖。
- [ ] 更新安装脚本语法检查范围。
- [ ] 建立现有行为回归测试。

验收：/start、/help、/status、链接下载、白名单、挂载保护、持久化队列及 offset 均保持正常。

Commit: `refactor: modularize existing bot architecture`

### Phase 2：数据库升级

在 jobs 表新增 requested_name（可空 TEXT）和 finalize_state（归档阶段状态）。新增 job_files 关联表以支持一个任务产生多个文件。

```mermaid
erDiagram
    jobs ||--o{ job_files : produces
    jobs {
        integer id PK
        integer update_id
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
        integer created_at
    }
```

job_files 不作为全部媒体的索引。外部导入和历史文件不需要补录即可管理。

- [ ] 使用 PRAGMA user_version 管理迁移版本，确保迁移幂等。
- [ ] 升级前使用 SQLite Backup API 备份。
- [ ] 保留旧任务、offset、状态与记录。
- [ ] 实现任务文件关联、持久化文件操作/归档计划及异常恢复。
- [ ] 开启外键约束，测试新旧数据库初始化和重复迁移。

验收：旧数据库无损升级，重启不重复添加字段，关联正确。

Commit: `feat: add versioned database migration and job file mapping`

### Phase 3：媒体管理

MediaFile 数据对象：relative_path、name、suffix、size_bytes、modified_at。

- [ ] 扫描媒体根目录，支持 MP4、MKV、MOV、AVI、WEBM、M4V 等常见格式。
- [ ] 排除隐藏目录、临时目录和符号链接；不跟随链接。
- [ ] 实现浏览、关键词搜索（英文不区分大小写）、文件详情。
- [ ] 实现 rename_media(relative_path, new_name)，统一命名校验并保留真实扩展名。
- [ ] 拒绝路径越界、非法文件名、目标冲突；不能覆盖已有文件。
- [ ] 重命名后同步相关 job_files 记录；中断后可恢复一致性。
- [ ] 使用稳定的短期文件标识与文件身份校验，避免过期列表操作错误文件。
- [ ] 下载归档与媒体变更共享文件操作保护机制。

验收：旧版下载文件、手动上传文件、新下载文件均可浏览、搜索、重命名，不要求事先存在数据库记录。

Commit: `feat: implement filesystem-based media management`

### Phase 4：下载功能升级

兼容仅发送链接，也支持第一行链接、第二行名称：

```text
https://t.me/example/123
篮球训练 - 运球技巧
```

```mermaid
flowchart TD
    A[解析链接与可选名称] --> B[SQLite 持久化排队]
    B --> C[tdl 下载至独立任务目录]
    C --> D[验证实际文件与生成归档计划]
    D --> E[安全移动至正式目录]
    E --> F[记录实际路径并通知]
```

- [ ] 兼容旧版普通文本中的链接提取逻辑，明确两行命名格式。
- [ ] 入队前校验并保存可选名称。
- [ ] 使用媒体目录内 .staging/<job_id>/ 下载，避免跨文件系统复制。
- [ ] tdl 成功退出后验证实际文件，不仅依赖退出码。
- [ ] 复用 media.py 命名及安全操作；无指定名称时保留 tdl 默认名称。
- [ ] 多文件采用名称加序号，例如 篮球训练_01.mp4、篮球训练_02.mp4。
- [ ] 归档前持久化源/目标清单，记录每项进度；重启时优先恢复归档。
- [ ] 重名时保留临时文件，提示重新命名，不覆盖、不重新下载；提供可恢复的冲突处理入口。
- [ ] 成功通知显示真实名称及文件大小，并提供文件操作入口。
- [ ] 检查历史关联及真实文件，弥补独立目录改变 --skip-same 去重范围的问题；无法验证旧文件来源时不凭同名认定内容相同。

验收：默认命名、自定义名称、多文件、重名和重启恢复均正常；归档完成前不标记任务 done。

Commit: `feat: support custom download names and recoverable file finalization`

### Phase 5：Telegram 交互

| 命令 | 行为 |
| --- | --- |
| /start | 主菜单 |
| /help | 完整帮助 |
| /status | 下载任务 |
| /files | 浏览已有视频 |
| /search 关键词 | 搜索 |
| /rename | 进入重命名流程 |
| /storage | 存储状态 |
| /cancel | 取消当前交互 |

主菜单：📂 我的视频、🔍 搜索视频、📋 下载状态、💾 存储状态、📖 使用帮助。

视频列表默认每页 8 项，可翻页；选择视频进入详情，显示名称、大小、修改时间、路径，并提供重命名及返回入口。下载完成通知可直接进入重命名。用户输入新名称后确认或取消，保留真实扩展名。

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> WAIT_SEARCH
    IDLE --> WAIT_RENAME
    IDLE --> WAIT_CONFIRM
    WAIT_SEARCH --> IDLE: 完成或取消
    WAIT_RENAME --> WAIT_CONFIRM: 输入有效名称
    WAIT_RENAME --> IDLE: 取消或超时
    WAIT_CONFIRM --> IDLE: 成功或取消或超时
```

- [ ] 支持 Inline Keyboard、callback_query、编辑消息和回答回调。
- [ ] 消息与按钮回调均执行白名单及私聊鉴权。
- [ ] 实现主菜单、分页、详情、搜索、重命名及下载完成快捷入口。
- [ ] 内存会话状态默认 5 分钟超时；重启后旧交互失效，不影响持久化下载队列。
- [ ] callback_data 使用短标识而非完整路径，执行前验证身份与文件当前状态。
- [ ] 处理过期按钮、重复点击、文件消失及取消；明确命令和链接优先级，防止误把链接当文件名。

验收：所有核心日常操作可在 Telegram 完成，无需 SSH。

Commit: `feat: add interactive Telegram media management menus`

### Phase 6：扩展管理功能

- [ ] 按名称、修改时间、大小排序，默认修改时间倒序。
- [ ] 删除视频须二次确认并重新验证文件身份。
- [ ] 删除后同步关联记录，不删除下载历史。
- [ ] 查询磁盘总容量、已用及可用容量。
- [ ] 统计媒体数量和总占用，完善 /storage 及帮助。

删除默认建议为二次确认后永久删除，是否改为 .trash 回收站仍待确认；确认前不实施删除功能。

Commit: `feat: add media sorting deletion and storage statistics`

### Phase 7：测试与发布

- [ ] 运行全部自动化测试，检查 diff 及敏感信息。
- [ ] 创建 Pull Request，完成 Debian 实际环境验收。
- [ ] 更新 README、架构、使用指南、升级说明及安装/卸载脚本。
- [ ] 验收通过后合并 main，创建 v2.0.0 tag 和 Release Notes。

## 5. 安全与异常处理

| 场景 | 策略 |
| --- | --- |
| 硬盘未挂载 | 禁止媒体读写；仍可接收并排队任务 |
| 剩余空间不足 2 GiB | 暂停新下载；允许安全浏览、重命名和清理 |
| 非法名称或越界 | 拒绝，限制在媒体根目录 |
| 同名冲突 | 禁止覆盖，要求重新命名 |
| 文件删除、替换、旧按钮 | 重新检查文件身份，拒绝失效操作 |
| 符号链接、正在下载文件 | 不纳入媒体操作 |
| 服务中断 | 恢复队列和持久化归档/文件操作计划 |
| Telegram 通知失败 | 不回滚已经成功的文件操作 |
| 非白名单消息或回调 | 拒绝，不泄露文件信息 |

拆分现有 storage_status()：check_mount()、check_media_access()、check_download_space()。挂载检查须在实际操作前执行，防止写入未挂载的系统盘。文件操作须考虑并发、路径校验与无覆盖语义；数据库和文件系统不是单一原子事务，应采用持久化意图及恢复检查，不盲目重试。

## 6. 测试与验收清单

使用 unittest、unittest.mock、tempfile；模拟 tdl 和 Telegram API，不操作真实账号及正式硬盘。

```bash
python3 -m unittest discover -s tests -v
```

### 基础兼容性

- [ ] 原有链接下载正常。
- [ ] 旧 SQLite 数据无损迁移。
- [ ] 重启恢复队列。
- [ ] 旧配置无需重新填写。

### 下载管理

- [ ] 仅链接保留默认名称。
- [ ] 中文名称正常。
- [ ] 英文、空格及 Unicode 名称正常。
- [ ] 多文件归档正常。
- [ ] 下载/归档中断可恢复。
- [ ] 重名不会覆盖且能重新归档。

### 媒体管理

- [ ] 浏览升级前已有视频。
- [ ] 识别外部存入视频。
- [ ] 分页、搜索、排序正常。
- [ ] 多次重命名仍可操作。
- [ ] 重命名更新任务关联。
- [ ] 删除必须二次确认（若实施）。

### 安全与异常

- [ ] 未挂载时禁止媒体读写。
- [ ] 低空间时仍可浏览和管理。
- [ ] 非法名称、越界路径和符号链接被拒绝。
- [ ] 过期按钮不会误操作文件。
- [ ] 非白名单消息及回调被拒绝。
- [ ] 文件系统与数据库不一致可恢复。

### 部署与发布

- [ ] 安装与升级脚本正常。
- [ ] systemd 用户服务正常。
- [ ] tdl 登录会话不受影响。
- [ ] 卸载不删除媒体文件。
- [ ] README 与使用指南同步。

### Debian 实际环境验收

自动化测试通过后，使用真实 Telegram Bot、tdl、Throne 代理及移动硬盘测试按钮、下载、重命名、挂载保护和 systemd 重启恢复。删除与冲突测试仅使用专门测试文件。

## 7. GitHub 开发与版本管理

待明确启动后，在独立分支开发：

```bash
git switch -c feature/media-management
```

按阶段提交，完成测试与 PR 审查后合并 main 并发布 v2.0.0。未验收前不发布正式版本。

## 8. 部署与回滚

等待当前下载完成 → 停止服务 → 备份数据库及配置 → 更新代码 → 执行安装脚本 → 启动服务并迁移数据库 → 实际环境验收。

```bash
systemctl --user status tdl-bot
journalctl --user -u tdl-bot -f
```

回滚时先保留新版数据库，再核对新旧任务及归档结果，恢复兼容代码和数据库。旧数据库可能缺少升级后的新任务，禁止自动删除或回退真实媒体文件的命名。

## 9. 最终交付物

- [ ] 模块化源码与 tests/。
- [ ] docs/architecture.md。
- [ ] docs/upgrade-v2.md（本文，持续更新进度）。
- [ ] docs/user-guide.md。
- [ ] 更新后的 README.md 和部署脚本。
- [ ] 自动数据库迁移及异常恢复机制。
- [ ] GitHub Release v2.0.0。

## 10. 默认设计与待确认事项

| 设计项 | 规划默认值 |
| --- | --- |
| 文件管理 | 实时扫描文件系统 |
| 数据库 | 任务、文件关联及恢复记录 |
| 命名 | Python 层统一管理，保留扩展名 |
| 下载 | 独立任务临时目录 |
| 交互 | 按钮与命令并存 |
| 分页 | 8 个/页 |
| 排序 | 修改时间倒序 |
| 扫描范围 | 第一版仅媒体根目录 |
| 会话 | 内存，5 分钟有效期 |
| 重名 | 禁止覆盖 |
| 删除 | 二次确认永久删除（待确认是否使用回收站） |
| 依赖 | 不新增 |
| 开发 | 独立分支、阶段性提交 |
| 版本 | v2.0.0 |

上述细节为实施基线，尚未进行真实环境验证。实施前需核对 Debian 上的 tdl 版本及实际输出、目标文件系统无覆盖操作能力，以及原有下载去重行为。

**当前状态：核心功能实机验收通过；仓库合并不等于 Debian 部署。**

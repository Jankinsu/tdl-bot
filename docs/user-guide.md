# tdl-bot v2 使用及验收指南

## 日常使用

| 输入 | 功能 |
| --- | --- |
| /start · /help | 主菜单 · 帮助 |
| /status | 队列、任务及待处理归档 |
| /files | 浏览第一层视频，分页、排序、详情和改名 |
| /search 关键词 | 搜索文件名 |
| /rename | 选择已有视频重命名，保留真实扩展名 |
| /storage | 磁盘空间及视频数量和大小 |
| /archive 任务编号 新名称 | 继续失败的归档，不重下 |
| /cancel | 取消当前交互，不中断下载 |

只发链接使用 tdl 默认名称；自定义名称用两行，第一行只放链接、第二行填写名称：

    https://t.me/example/123
    篮球训练

多个产物按原文件名排序后加 _01、_02 等。重名不覆盖：在 /status 选择继续归档，或发 /archive 加编号和新名称。已成功归档的文件保持原位。

## Debian 逐项验收

先确认没有下载或排队任务、工作区没有未提交改动。请使用你有权下载的测试消息和专用测试文件，不要让两个进程同时用同一个 Bot Token 轮询。

1. **备份、切分支并启动**：在 ~/apps/tdl-bot 执行下方步骤。旧配置、凭据、tdl 登录、媒体不动；数据库以新文件备份。若该分支已有本地跟踪分支，使用 git switch feature/media-management。
2. **旧用法**：检查 /start、/help、/status，再发普通链接；应正常入队并显示实际文件名和大小。
3. **命名与浏览**：发「链接换行＋中文名称」；用 /files、/search 找到新文件及手动放入的旧测试视频。详情 → 重命名 → 分别试取消和确认，核对真实扩展名和文件名。
4. **冲突与重启**：用测试文件制造同名冲突，核对既有文件内容未变。重启后从 /status 给待处理任务指定新名，确认继续归档且没有重新下载。
5. **硬盘与多文件**：有多文件测试链接时，核对序号和格式。插拔保护仅在专用测试环境或安全卸载后验证；不要拔正在使用的硬盘。失败请记下命令、任务号、日志和磁盘文件系统类型，不转发凭据。

在仓库路径执行：

    git fetch origin && git status --short
    systemctl --user stop tdl-bot.service
    # 旧数据库存在时执行备份；失败先排查，不要启动新版。
    python3 -c 'import pathlib,sqlite3,time; p=pathlib.Path.home()/".local/state/tdl-bot/jobs.sqlite3"; assert p.is_file(),p; out=p.with_name(p.name+f".before-v2-{time.time_ns()}.bak"); out.touch(mode=0o600,exist_ok=False); a=sqlite3.connect(p); b=sqlite3.connect(out); a.backup(b); b.close(); a.close(); print(out)'
    git switch --track origin/feature/media-management
    bash scripts/install.sh
    systemctl --user start tdl-bot.service
    systemctl --user status tdl-bot.service --no-pager
    journalctl --user -u tdl-bot.service -n 60 --no-pager

迁移前 v2 也会自动备份旧 SQLite 库。如果需要回滚，先停服并保留新版库及 .staging；若已收到新任务或执行归档/改名，先核对新旧库的队列、offset 及文件，不直接覆盖数据库或回退媒体名。未解决的 v2 归档不能直接交给旧 worker，否则可能被重新下载。

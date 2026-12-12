# 一次性测试栈的磁盘预检与收尾

2026-12-12 的磁盘事件中，12 套以上测试栈构建占用约 7.5 GB。ToA 指标冒烟、本机生产 Compose 冒烟和 T-184 PostgreSQL 门禁均通过 `scripts/test-stack-lib.sh` 执行磁盘预检。以后新增的一次性演示或联验入口复用同一预检，并为本轮 Compose 项目注册退出收尾。

- 启动前对仓库、用户主目录、本轮工作目录所在文件系统及 Docker 数据根目录运行 `LC_ALL=C df -kP`。任一路径可用空间低于 15 GiB（15,728,640 KiB）或读取失败就报错停止。恰好 15 GiB 可以启动。入口要求本机 Linux Docker 引擎、Unix socket、匹配的 daemon 主机名及可访问的 Docker 数据根目录。Docker Desktop、远程引擎和数据目录无法确认的环境会拒绝启动。ToA 的 `down` 可在预检无法通过时关闭已有演示。
- 用 `new_test_stack_dir` 在 `TMPDIR`（默认 `/tmp`）下创建带日期和随机后缀的工作目录。成功、失败、INT 和 TERM 都走退出收尾。启动 Compose 前就注册收尾，部分启动失败也会尝试关闭。使用同一项目名和配置执行 `down --volumes`，构建型冒烟额外删除本轮构建镜像标签。清理最后释放本轮临时目录。
- 镜像层及 Docker 构建缓存由 Docker 管理，测试栈收尾只操作本轮资源。若 Docker 无响应、进程被强制杀死或机器断电，恢复后按本轮项目名检查并收尾。磁盘预检在每次启动时读取当前水位，并行任务仍会消耗同一份空间。
- ToA 的 `seed/reset` 是需要人工操作的演示入口。就绪后继续服务，演示结束时用原演示目录执行 `demo.sh down`，保留重置所需的状态、卷和镜像。一次性运行请使用 `smoke.sh`，它使用独立的 Compose 项目，显式删除本轮构建的四个镜像标签。开发栈与依赖它的 `scripts/qa/run.sh` 继续使用常驻项目。
- 自动化回归运行 `python3 scripts/test_stack_lifecycle.py` 和 `python3 docs/demo/toa-metrics/test_demo.py`。常驻 Web 可用 `curl --noproxy '*' -fsS -o /dev/null -w '%{http_code}\n' http://localhost:5173/` 复核，预期 HTTP 200。

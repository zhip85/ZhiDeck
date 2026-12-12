# ToA 指标闭环演示

## 对外演示材料

- [10 分钟讲稿](./presenter-script.md)
- [BC-03 指标三卡总览](./screenshots/bc03-overview.png)
- [BC-03 缺源披露特写](./screenshots/bc03-disclosure.png)

两张图均裁切自同一次 Chromium 实跑截图。缺源披露显示在 BC-03 总览的续保与转化卡内。

## 导入与重置

在 ZhiDeck 仓库根目录运行。首次导入会构建镜像、加载样例，并保留运行中的隔离栈。请提前完成这一步。

```bash
./docs/demo/toa-metrics/demo.sh seed
```

记下终端打印的「演示目录」并保留原路径。新目录保存在仓库的 `.local/toa-demo/YYYY-MM-DD-toa-demo.*`，供同一仓库及 Docker 实例上的重置和关闭命令复用。演示前执行终端打印的重置命令，把下面的路径替换为实际演示目录。

```bash
./docs/demo/toa-metrics/demo.sh reset /path/to/YYYY-MM-DD-toa-demo.XXXXXXXX
```

重置关闭当前演示栈，只删除卷名及归属标签均与本轮匹配的演示卷，然后使用本机缓存镜像重建并重新导入原始数据。镜像和依赖准备好后，目标是 60 秒内重新就绪。目录内的 `metrics.json` 刷新为本轮指标响应。脚本结束时复核常驻 `http://localhost:5173/` 返回 HTTP 200。

就绪后访问终端打印的页面地址（默认 `http://127.0.0.1:15173/app-management/toa`），用 `admin@beework.dev` 和演示目录中 `admin-password` 文件里的密码登录。在「指标总览」将统计月份选为 **2026-10** 并查询。每次重置都会废弃已有的演示会话，请重新登录。密码文件仅当前用户可读，请勿随演示材料分享。

演示结束后，可关闭服务并保留卷供排查。下次仍可用 `reset` 恢复。

```bash
./docs/demo/toa-metrics/demo.sh down /path/to/YYYY-MM-DD-toa-demo.XXXXXXXX
```

## 数据及指标

[seed-data.json](./seed-data.json) 随仓版本化，含 1 个合成机构、1 个团队、2 位代理人和 7 张保单。导入使用真实 ToA API，两位代理人通过演示专用微信及腾讯实名回执激活。保单经匹配后，脚本使用 ToA 仓库 FX-METRIC-1 v1.1 的时间与单据去重键上报 8 条查保单事件，然后逐项比对 ToA 08-D 查询与 ZhiDeck 代理响应。

| BC-03 指标 | 2026 年 10 月预期结果（上海时间） |
| --- | --- |
| 代理人助手使用率 | 50.0%（1 / 2），激活 2 / 2，8 条上报归并为 7 条 |
| 续保率差值 | N/A，披露续保结果、到期时点保单台账、保单归属快照缺失 |
| 加保／升档转化率 | N/A，披露保单归属快照、可归因触达、已确认的加保及升档结果缺失 |

续保差值和转化率的数值级对账由 JA-06 跟踪，待 08-B 权威快照接线。

## 136 冒烟与环境要求

需要通过本机 Unix socket 连接 Docker，以及 Docker Compose 2.24.4 或以上版本、Git、Node.js 20 或以上版本、npm、curl 和 OpenSSL。首次运行需要下载未缓存的容器依赖。默认使用兄弟仓库 `../ToA-Agent-Assistant`，也可在 `seed` 或 `smoke.sh` 之后传入仓库路径。脚本从该仓提交 `23df1ac04c34fb028c89cbda7e3e073402db1348` 导出 ToA 服务及指标夹具。默认 Web 端口被占用时可用 `TOA_DEMO_WEB_PORT=15174 ./docs/demo/toa-metrics/demo.sh seed`。端口 5173 保留给常驻 Web。导入前会验证两个回环地址确实由本轮演示服务响应。

每台 Docker 实例同时只运行一个交互式 `zhideck-toa-metrics-demo` 项目。启动下一轮交互演示前，请先用原演示目录执行 `down`。每轮有独立数据卷和镜像标签，关闭项目时保留，已有演示目录仍沿用原有镜像标签。冒烟使用本轮专属的 Compose 项目和镜像标签。默认 Web 端口为 15173，端口占用时可通过 `TOA_DEMO_WEB_PORT` 指定空闲端口。

```bash
./docs/demo/toa-metrics/smoke.sh
```

冒烟命令创建隔离栈，复用同一数据包，并通过 Chromium 检查 BC-03 页面。Linux 还需要浏览器系统依赖。退出时关闭栈、删除本轮卷和镜像标签，并清理日期前缀的工作目录（含 ToA 源码、Playwright 和 Chromium）。失败时最近的容器日志写入标准错误。需要截图和指标 JSON 时，将 `TOA_DEMO_EVIDENCE_DIR` 指向一个已有目录，脚本会在其中创建本次的证据子目录。

`seed`、`reset` 和冒烟启动前执行 [15 GiB 磁盘预检](../../ops/test-stacks.md)，要求数据根目录可测量的本机 Linux Docker 引擎。`down` 跳过磁盘预检。用 `python3 docs/demo/toa-metrics/test_demo.py` 复查磁盘守卫、收尾、Docker 连接、目标地址及重置边界。测试使用替代命令，适用于 Python 3.9 及以上版本。

# ToA 指标闭环演示

在 ZhiDeck 仓库根目录执行一条命令。

```bash
./docs/demo/toa-metrics/smoke.sh
```

需要本机 Docker Engine 和 Docker Compose 2.24.4 或以上版本、Git、Node.js 20 或以上版本、npm、curl 和 OpenSSL。首次运行需要下载容器依赖及 Playwright Chromium。Linux 主机还需要 Chromium 的系统依赖。常驻 ZhiDeck Web 须在 `http://localhost:5173/` 正常响应，脚本会在清理后复核。

默认使用同目录下的兄弟仓库 `../ToA-Agent-Assistant`。有其他路径时，将仓库路径作为第一个参数传入。脚本从该仓的提交 `23df1ac04c34fb028c89cbda7e3e073402db1348` 导出 ToA 服务和样例，当前 ToA 工作区可以保留本地改动。演示 Web 默认使用回环端口 15173。端口被占用时可用 `TOA_DEMO_WEB_PORT=15174 ./docs/demo/toa-metrics/smoke.sh`。

脚本新建独立 Compose 项目及数据卷，启动真实 ToA 和 ZhiDeck 服务。它经 ToA API 创建演示机构、团队和两位代理人，用两位合成代理人的固定身份回执完成真实激活流程（微信和腾讯实名请求由演示容器内的适配器提供回执），随后导入和匹配合成保单，沿用 FX-METRIC-1 v1.1 使用样例的代理人、时间和单据去重键，通过 08-A 上报 8 条可核验的查保单事件。随后比较 08-D 查询、ZhiDeck 代理响应和 Chromium 中 BC-03 页面的三项指标。统计窗口为上海时间 2026 年 10 月。

| BC-03 指标 | 预期结果 |
| --- | --- |
| 代理人助手使用率 | 50.0%（1 / 2），激活 2 / 2，8 条上报按业务键归并为 7 条 |
| 续保率差值 | N/A，披露续保结果、到期时点保单台账、保单归属快照缺失 |
| 加保／升档转化率 | N/A，披露保单归属快照、可归因触达、已确认的加保及升档结果缺失 |

本演示基线以 08-B 权威快照缺失时的披露为验收口径。续保差值和转化率的数值级对账由 JA-06 跟踪。

成功时，终端打印三项指标、`bc03-disclosure.png` 截图和 `metrics.json` 的绝对路径。容器启动或断言失败时，脚本以非零状态退出，并在开始启动容器后发生失败时保存 `compose.log`。隔离项目在退出时执行 `docker compose down` 并保留数据卷，随后检查常驻 5173 返回 HTTP 200。可在服务退出后直接打开截图作为演示材料。

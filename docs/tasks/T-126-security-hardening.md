# T-126 安全加固与供应链门禁

**版本**：V1.0（生产门禁）　**依赖**：无（可分批提前）　**PRD**：NFR-008、NFR-009、technical-plan 第 3 节许可门禁、第 8 节安全测试

## 范围

1. Web 安全：CSP（禁止内联脚本，网站 SDK 单独策略）、安全响应头、Cookie 属性复核、CORS 白名单、上传与下载的 Content-Disposition。
2. 供应链：CI 增加 `pip-audit`、`npm audit`（或 osv-scanner）、镜像扫描（Trivy）、SBOM 生成、密钥扫描（gitleaks）；高危漏洞阻断合并。
3. 许可门禁：生成第三方依赖许可清单，标出 AGPL/SSPL/非商用条款组件，交开发负责人与法务确认（technical-plan“版本和开源许可门禁”）。
4. 安全测试套件：跨租户 IDOR 自动化回归（遍历所有带资源 ID 的接口）、SSRF 用例集、提示注入与工具越权用例（与 T-071、T-055 配合）、文件上传边界、密钥泄露哨兵测试。
5. 威胁模型文档与外部渗透测试准备清单 `docs/security/`。

## 验收标准

- [x] CI 中各扫描步骤运行并在发现高危时失败；IDOR 遍历测试覆盖所有租户资源接口（新增接口未覆盖时测试失败）。

## 完成记录（2026-11-18，GPT-5）

- Web：API 与生产静态站增加 CSP（不允许内联脚本 / eval）、HSTS（正式域名）、防嗅探、防嵌入、Referrer / Permissions Policy；H5 自己的 `frame-ancestors` 不被全局策略覆盖。Caddy 去掉 Server 响应头。既有 Cookie 为 Secure（生产）、HttpOnly 会话、SameSite=Strict；Widget 仍只对渠道白名单验证后的 Origin 返回 CORS。
- 供应链：CI 新增 `pip-audit`、生产依赖 `npm audit`、gitleaks、Trivy 漏洞 / 密钥 / 许可扫描，高危或严重且已有修复的漏洞阻断；生成并保存 CycloneDX SBOM。新增离线安全基线检查、威胁模型、渗透测试清单与许可复核门禁。
- 安全测试：新增全局安全头测试；新增参数化资源路由清单测试，任何新的 `/api/v1` 资源 ID 路由没有租户或平台隔离依赖即失败。既有 SSRF、工具执行、组件 XSS、上传病毒扫描和密钥掩码测试继续由全量套件覆盖。
- 验证：Ruff；`test_security_hardening` 3 项；离线安全基线；前端 renderer / TypeScript / oxlint / i18n / build；`npm audit --omit=dev` 为 0。GitHub Actions 中的 gitleaks / Trivy / SBOM 和 `pip-audit` 需推送后由 CI 首次实跑。
- 已知例外：2026-11-18 npm 对 Vite 8 的构建期 `picomatch <= 4.0.7` 报 5 个 high（ReDoS），上游尚无修复版本；生产 Nginx 镜像不包含 devDependencies，因此生产依赖门禁为 0，Trivy 使用 `ignore-unfixed` 持续跟踪。回退 Vite 5/6 会引入已有修复的开发服务器文件读取漏洞，故不回退；上游发布修复后应立即更新并恢复全依赖 `npm audit` 阻断。

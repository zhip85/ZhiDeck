# 开发 ZhiDeck 场景包

[English](./scene-pack-guide.md)

场景包描述智能体的一项版本化能力，包含工作流、提示词、工具白名单、知识范围、表单字段和确认规则。本仓库提供用于编写和评审的离线格式，该格式暂无 ZhiDeck 上传端点。运行、租户启用、灰度和版本下架分别由 [WB-06](./tasks/T-191-wb-scene-execution.md) 与 [BC-05](./tasks/T-207-bc-partner-scene-content.md) 跟踪。

## 创建与校验

在仓库根目录使用 Python 3.10 或更新版本。

```bash
cp -R examples/scene-packs/template examples/scene-packs/my-scene
python3 scripts/validate_scene_pack.py examples/scene-packs/my-scene
python3 scripts/validate_scene_pack.py examples/scene-packs/expense-policy
```

[模板](../examples/scene-packs/template/manifest.json)提供最小起点。[报销制度示例](../examples/scene-packs/expense-policy/manifest.json)包含只读检索步骤和三个合成数据评审用例。所指定的包中有任一个无效时，脚本返回退出码 1，并向标准错误输出失败字段。

## 描述工作流

| 字段 | 填写要求 |
| --- | --- |
| `format_version` | 此离线格式填整数 `1`。 |
| `namespace`、`scene_id`、`version`、`title` | 使用小写连字符标识符、数字形式的 `MAJOR.MINOR.PATCH` 版本和易于理解的标题。保持标识符稳定，每轮评审的修订使用新版本号。 |
| `prompt`、`inputs`、`outputs` | 提示词放在 `prompt.md`，其余两项列出表单字段标识符。在提示词中说明目标、允许的数据来源和缺少资料时的处理。 |
| `knowledge`、`tools` | 列出知识源别名，为每个工具别名指定确认级别。集成时按目标租户已授权的资源解析别名。 |
| `steps` | 步骤 ID 唯一。`retrieve` 或 `tool` 步骤引用同类已声明别名，最后一个步骤使用 `respond`。 |
| `review_cases` | 每个用例填写名称、每个输入字段的样例字符串及预期行为。示例包含正常答复、缺源和写操作请求三种情况。 |

确认级别 L0 适用于可自动执行的只读动作。L1 是低风险动作，须保留事后记录。L2 须事前确认，例如命令执行、删除和对外发送。L3 动作超出授权，必须拒绝，禁止加入工具白名单。接入时遵循[授权策略与数据边界](./tasks/PLAN-beework-workbench-portal-console.md)。

交接前请评审提示词、数据分级、引用资源的租户权限和预期结果。入仓文件使用合成数据，凭证、真实保单号和个人信息保留在获授权的系统。校验器检查文件结构与引用一致性。租户授权、审批、脱敏和输出结果由集成测试验证。

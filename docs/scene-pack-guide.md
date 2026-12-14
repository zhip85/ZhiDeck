# Develop a ZhiDeck scene pack

[简体中文](./scene-pack-guide.zh-CN.md)

A scene pack describes a versioned scenario for an assistant: its workflow, prompt, allowed tools and knowledge, form fields, and confirmation rules. This repository provides an offline format for authoring and reviewing that design. The format has no ZhiDeck upload endpoint. Runtime execution, tenant activation, staged rollout, and version withdrawal are tracked in [WB-06](./tasks/T-191-wb-scene-execution.md) and [BC-05](./tasks/T-207-bc-partner-scene-content.md).

## Create and validate a pack

From the repository root, use Python 3.10 or later.

```bash
cp -R examples/scene-packs/template examples/scene-packs/my-scene
python3 scripts/validate_scene_pack.py examples/scene-packs/my-scene
python3 scripts/validate_scene_pack.py examples/scene-packs/expense-policy
```

The [template](../examples/scene-packs/template/manifest.json) is a minimal starting point. The [expense policy example](../examples/scene-packs/expense-policy/manifest.json) shows a read-only retrieval step and three review cases with synthetic data. Validation returns exit code 1 if any specified pack is invalid and prints the failing field to stderr.

## Describe the workflow

| Field | What to provide |
| --- | --- |
| `format_version` | Integer `1` for this offline format. |
| `namespace`, `scene_id`, `version`, `title` | Use lowercase hyphenated identifiers, a numeric `MAJOR.MINOR.PATCH` version, and a human-readable title. Keep the identifier stable and change the version for each reviewed revision. |
| `prompt`, `inputs`, `outputs` | Put the prompt in `prompt.md`. List the form field identifiers. Describe intent, source boundaries, and missing-data behavior in the prompt. |
| `knowledge`, `tools` | List knowledge aliases and map tool aliases to confirmation levels. Resolve aliases against resources authorized for the target tenant during integration. |
| `steps` | Use unique step IDs. A `retrieve` or `tool` step references a matching alias. End with a single `respond` step. |
| `review_cases` | Give each case a name, a sample string for every input field, and the expected behavior. The example covers an answered request, missing source data, and a request to perform a write. |

Confirmation level L0 is for automatic read-only actions. L1 actions are low risk and require a record for later review. L2 requires approval before execution, including command execution, deletion, and external sending. L3 actions exceed authorization and must be denied. Keep these actions out of the tool allowlist. Follow the [authorization and data-boundary rules](./tasks/PLAN-beework-workbench-portal-console.md) when integrating a pack.

Before handing off a version, have reviewers check the prompt, verify the data classification and the tenant's permissions for each referenced resource, and review the expected outcomes. Use synthetic data in the committed files. Keep credentials, raw policy numbers and personal data in their authorized systems. The validator checks file structure and reference consistency. Tenant authorization, approval enforcement, data redaction, and actual outputs require integration tests.

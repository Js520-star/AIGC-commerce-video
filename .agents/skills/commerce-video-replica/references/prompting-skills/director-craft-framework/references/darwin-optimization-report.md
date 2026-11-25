# Darwin 优化报告（2026-06-16）

## 范围

- Skill：`director-craft-framework`
- 分支：`auto-optimize/20260616-1554`
- Baseline commit：`00ab9e4`
- Keep commit：`73f6404`

## Phase 0 / 0.5

- 已初始化 git 仓库。
- 已创建优化分支。
- 已初始化 `results.tsv`。
- 已复用并扩展 `test-prompts.json` 到 7 条，覆盖：
  1. 剧情转分镜
  2. 打斗镜头
  3. 工具式提示词改写
  4. 打光 + 微表演
  5. 多工具导出
  6. 信息缺失负例
  7. 信息已足够的单镜头直达路由

## Phase 1 基线

| 项 | 值 |
|---|---|
| baseline score | 86.2 |
| eval_mode | dry_run |
| runtime_warn | 0 |
| missing_refs | 0 |
| 独立 dim8 dry-run | 8.4 |

独立 dim8 评审结论：7 条测试 prompt 均优于无 skill baseline；主要风险是输出可能偏长、混合场景切分可能失衡、空泛 prompt 会诚实降级但体感不一定更爽快。

## Phase 2 优化轮

| round | 目标维度 | 改动 | old | new | status |
|---|---|---|---:|---:|---|
| 1 | dim3 失败模式编码 | 将两列表升级为 8 行三段式 `if -> first fix -> fallback` 表 | 86.2 | 88.6 | keep |

## 棘轮决策

新分数严格高于旧分数，保留改动并提交：

- `73f6404 Strengthen failure handling for director prompt evolution`

未触发 revert。

## 验证

- `quick_validate.py`：PASS，输出 `Skill is valid!`
- runtime-neutral scan：0 命中
- missing refs：0
- `test-prompts.json`：7 条，可 JSON 解析
- PDF 审计：已记录在 `references/pdf-extraction-audit.md`

## 剩余边界

1. PDF 图片型素材未 OCR 全量吸收。
2. 复杂 VFX / MG / 粒子合成仍是导演语言层面，不是制作管线。
3. AI 视频工具能力表是 2026-06 快照，后续需要复测。
4. 本轮 dim8 是独立 dry-run，不是真实工具出片测试。


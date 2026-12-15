# 研究时间线

| 日期 | 研究问题与实测 | 对当前设计的影响 |
|---|---|---|
| 2026-10 | [开题](../research_archive/01_feasibility/README.md)提出在有限预算下选择修改、验证、恢复和停止 | 同状态比较，按组留出 |
| 11-18 | [Framework24](../research_archive/02_framework24/README.md)覆盖 608 条七动作分支 | 留组评估仍弱于固定策略，保留对照 |
| 12-08 至 12-12 | [API 费用及修复复核](../research_archive/03_single_repair/README.md) | 将取证、修改与测试拆成可选步骤 |
| 12-13 至 12-14 | [稀疏分支、VERIFY 与停止](../research_archive/04_multistep/README.md) | 失败后补读有机会救回，自动检查需要独立诊断 |
| 12-14 至 12-15 | [路由与重复采样](../research_archive/05_action_routing/README.md) | 简单路由节省费用，正确数提升未稳定复现 |
| 12-15 | [条件升级与分类器设计](../research_archive/06_controller/README.md) | 156 道新题上从 52 题正确到 58 题，仍只覆盖部分决策点 |
| 12-15 | [001 五题三轮 Beam](../experiments/001_beam5/README.md) | 30 个决策点全有备选边，0 个有正确性分歧 |
| 12-15 | [002 Prompt 与检索对照](../experiments/002_prompt_ablation/README.md) | 检索改变部分代码结构，没有新增成功题 |
| 12-15 | [003 失败状态补测](../experiments/003_failure_focus/README.md) | 24 次动作未减少已记录的公开失败数，进入证据质量复核 |

历史阶段的样本可能重叠，数据口径也不同。表中行与行之间不能直接计算提升幅度。新增实验应独立给出任务分组、对照基线、冻结时点、实际调用和不确定性。

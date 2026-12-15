# AIMS5701 · 预算约束下的代码修复决策

**当前版本 v0.1-beam**　2026-12-15　·　[三轮搜索树](experiments/001_beam5/tree.html)　·　[最新研究报告](experiments/001_beam5/README.md)　·　[历史研究](research_archive/INDEX.md)　·　[发布审核](REVIEW.md)

项目目标是在修复过程的每个决策点，由一个小分类器根据当前代码、已读证据、公开反馈和剩余预算选择下一步。当前版本完成了三轮 Beam 采集、轨迹重放和训练接口，分类器尚未训练。

## 五题试验的结论

| 指标 | 结果 |
|---|---|
| 首轮局部修、首轮综合修、三轮 Beam | 各正确 1/5，均为 TinyDB 条件计数 |
| 每轮可选边数 | 15、75、30，共 120 条 |
| 有正确性分歧的状态 | 0/30。6 个状态全成，24 个状态全败 |
| 涉及的模型调用 | 268 次，含验证与对照。主树主动搜索 106 次 |
| 历史实验费 | 本批含断连预留 ¥1.146739，累计 ¥25.357538 |
| 本次工程复核 | 未新增模型调用。42 个版本均可还原，84 次完整判分相符，公开测试 40/41 组完全一致 |

**暂缓扩大采集。** 这批数据适合作为流程回归样例。相同状态下正确性没有分开，不能支撑成功动作分类器的训练。下一轮优先检查有效语法树变化，以及少量公开失败下补读、直接修和升级能否提供可重复的独胜样本。保留自然抽样组验证迁移性。

## 快速运行

在项目根目录使用 Python 3.10 或以上。以下命令只用标准库及本地 Git，不读取密钥，不连接模型服务。第一条直接重算主树选择并与封存结果逐条比较。

```bash
python3 run.py
python3 -m unittest discover -s tests -v
python3 run.py replay --out review/my-replay
```

第三条可选，将重算的 `beam.json`、`states.jsonl`、`returns.jsonl`、`summary.json` 写到新的 `local/review/my-replay/`。每次使用新目录。离线查看树时请用浏览器打开下载后的 HTML 文件。

## 从哪里开始读

| 目的 | 入口 |
|---|---|
| 判断哪些实验支持当前目标 | [研究目标](docs/research_goal.md) · [研究时间线](docs/experiment_log.md) |
| 改搜索或 Prompt | [模块关系](docs/architecture.md) · [动作定义](docs/action_space.md) · [配置](configs/beam_v1.json) · [原指令](prompts/v1/repair.json) |
| 接入训练器 | [字段说明](docs/training_data.md) · [状态样例](datasets/samples/decision.json) · [标签样例](datasets/samples/outcomes.json) |
| 查看分叉和评分 | [采集规则](docs/rollout_protocol.md) · [测试与复跑](docs/evaluation.md) · [原始数据索引](datasets/README.md) |
| 比较不同实验 | [主树](experiments/001_beam5/README.md) · [提示词与检索](experiments/002_prompt_ablation/README.md) · [第三轮失败补测](experiments/003_failure_focus/README.md) |
| 审查 GitHub 内容 | [审核清单](REVIEW.md) · [上游许可](datasets/manifests/licenses/) |

`src/beam5701/` 维护共用实现。各实验目录只放研究说明和结果。快照、私有评测、付费调用日志和机器环境放在被 Git 忽略的 `local/`。本地题目内容及 API 输出仍需要在发布前审核。

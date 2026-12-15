# 给分类器的数据接口

训练连接键为 `state_id`，候选标签主键为 `(state_id, action)`。一个状态下全部合法动作共用完全相同的决策前输入。特征放在 [states.jsonl](../experiments/001_beam5/states.jsonl)，结果放在 [returns.jsonl](../experiments/001_beam5/returns.jsonl)。

| 字段 | 用法 |
|---|---|
| `x` | 轮次、题面、历史、当前可见源码、差异、补读证据、公开反馈、编辑错误和预算 |
| `actions` | 合法动作掩码 |
| `task`、`group`、`split`、`state_id` | 只用于追踪和按组切分 |
| `source_changed`、`ast_changed` | 相对父版本的文本变化和语法树变化。两者都不保证行为改变 |
| `after_resolved` | 直接动作后代码的离线结果，可能继承自父状态 |
| `continuation`、`terminal` | 估计该动作价值时用的固定后续动作与终点 |
| `y.correct`、`y.wrong` | 正确提交、错误提交。未提交时二者皆为假 |
| `y.uncertain` | 评测不稳定或异常。不要生成硬偏好标签 |
| `immediate_cny`、`total_cny` | 该步成本、从本步开始到固定终局的累计增量 |

`after`、`y`、终点、费用结果和其他分支的选择结果都不能回填进本步特征。按任务抽样，按同源组切分。即使两个动作形成不同补丁，如果正确性相同，也不能仅据此生成正确性偏好。

```python
import json
from pathlib import Path

folder = Path("experiments/001_beam5")
states = {r["state_id"]: r for r in map(json.loads, (folder / "states.jsonl").read_text().splitlines())}
for label in map(json.loads, (folder / "returns.jsonl").read_text().splitlines()):
    state = states[label["state_id"]]
    assert label["action"] in state["actions"]
    model_input = (state["x"], state["actions"])
    target = label["y"]
```

可先读[一个真实失败状态](../datasets/samples/decision.json)及其[三个动作的结果](../datasets/samples/outcomes.json)。全量状态的监督分歧见 [contrast.json](../experiments/001_beam5/contrast.json)。本批可测试加载和掩码逻辑，不足以独立训练控制器。

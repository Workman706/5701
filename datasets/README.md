# 五题中间数据

原始训练题来自 SWE-smith-py 的 sqlparse、Click、TinyDB。题号、仓库和同源分组见[选题清单](manifests/selection.json)。[快照清单](manifests/snapshots.json)记录输入源与内容摘要。[原导出校验清单](manifests/original.SHA256SUMS)仅用于追溯迁移前的文件，路径对应原目录。新版数据按 [manifest.json](rollouts/beam5/manifest.json) 校验。

| 数据 | 记录 | 含义 |
|---|---:|---|
| [tasks.jsonl](rollouts/beam5/tasks.jsonl) | 5 | 题面、可见测试与源码标识 |
| [trajectories.jsonl](rollouts/beam5/trajectories.jsonl) | 473 | 决策、读操作、编辑、内部候选和测试节点 |
| [patches.jsonl](rollouts/beam5/patches.jsonl) | 42 | 按题和源码哈希去重，含五个起点 |
| [model_calls.jsonl](rollouts/beam5/model_calls.jsonl) | 268 | 模型、回复、用量、费用和请求引用 |
| [requests.jsonl](rollouts/beam5/requests.jsonl) | 176 | 完整去重的消息、模型设置及可编辑行 |
| [public_tests.jsonl](rollouts/beam5/public_tests.jsonl) | 41 | 可见测试目标、失败项和反馈摘录 |
| [endpoints.jsonl](rollouts/beam5/endpoints.jsonl) | 95 | 主树末轮、自动保留与额外收尾 |
| [blind.jsonl](rollouts/beam5/blind.jsonl) | 5 | 题面检查的资格审查结果 |
| [grades.jsonl](rollouts/beam5/grades.jsonl) | 42 | 两次离线判分的布尔结果，不含隐藏测试正文 |

节点通过 `id + key` 定位。用 `id + sha` 查补丁，用 `calls` 查 `model_calls.ref`，再用 `request_id` 查 `requests.key`。测试通过 `test_ref` 查 `public_tests.ref`。相同请求的不同抽样保留各自的调用费用。三份 `*_decisions.json` 提供收尾、重放和补测位置索引。

训练器直接读取[输入](../experiments/001_beam5/states.jsonl)和[结果](../experiments/001_beam5/returns.jsonl)。[字段说明](../docs/training_data.md)给出读取示例，`samples/` 是同一批数据中的一个状态，不能作为额外样本。

材料中包括第三方题面、模型回复、公开测试和产品源码摘录，三个仓库的许可与署名保存在 [licenses](manifests/licenses/)。完整仓库及可信评测文件均未加入发布候选。发布前仍需审阅这些材料的公开范围。

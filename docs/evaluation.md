# 如何复跑和理解结果

## 第一层　普通电脑离线重算

项目根目录运行以下命令。Python 3.10 及以上可读数据，单元测试还会调用 Git。无需安装 Python 第三方依赖或提供 API 凭据。复核环境为 Linux，Python 3.10.12。

```bash
python3 run.py replay
python3 -m unittest discover -s tests -v
```

重算实际选中的路径、固定收尾、三轮特征和标签。对照已封存的 5 题、30 个状态、120 条动作、70 条提示词实验记录、20 份配对、18 条末轮重放和 24 条补充记录。程序还检查内容哈希、调用费用和路径 token 合计。结果应为 1 题正确、0 题误交、0 个状态出现正确性分歧。该层使用归档的公开反馈和判分摘要。

## 第二层　从数据重新生成提示与代码

需要本机受信的 Linux 隔离环境、`bwrap`、`libseccomp.so.2`、Git、`/usr/bin/python3.10` 以及包含 pytest 的隔离依赖目录。复核用 pytest 8.3.5、tokenizers 0.21.4、pytz 2025.2。准备两个分词器文件，名称见[模型配置](../configs/models.json)。`DATA_DIR`、`TOKENIZER_DIR` 和 `PY` 分别指向已下载的数据目录、分词器目录和安装了依赖的 Python 解释器。目录需要的数据表与源码归档共六份，名称与哈希均列在[快照清单](../datasets/manifests/snapshots.json)。

```bash
python3 run.py prepare --data "$DATA_DIR" --out prepared/public
"$PY" run.py regenerate --public local/prepared/public --tokenizers "$TOKENIZER_DIR"
```

每次构建选未使用的输出目录。已备好公开快照时可略过第一条。第二条基于题目和当前源码实际生成请求，逐字匹配保存的两条消息，并核对模型、阶段和输出上限。成功匹配才取回模型回复，重新应用行编辑、构建三路候选和第三轮收尾。五份题面盲检会重新审查，符合语法的检查会在沙盒运行。测试反馈沿用原文字段。已在干净副本复核 268 次模型输入、473 个过程节点、41 个公开反馈引用和 5 个盲检状态。不会联网。

## 第三层　独立重跑测试

`SNAPSHOTS` 之下需要 `public/<题号>/`。使用 `--full` 时还需要与原实验一致的可信 `private/<题号>/`、`private_tasks.json`、`validation/<题号>.json`。这些判分材料只保存在本机。命令的输出路径相对 `local/`，不覆盖旧文件。

```bash
"$PY" run.py recheck --snapshots "$SNAPSHOTS" --full --out review/recheck-new.json
```

该命令对每份源码检查 SHA-256，再执行匹配的公开测试和两次完整判分。完整判分必须满足必过项、运行正常及原先稳定通过测试无回归。完整复跑在 42 个源码版本上的 84 次判分全部与历史成功、异常、回归标志一致。41 组公开测试中 40 组失败项集合与原始记录完全一致。

**严格复验会报告差异并返回非零退出码。** Click 参数处理题 `8c22a08` 的公开失败数从 186 变成 184，差异是 `test_echo_via_pager` 的两个参数化用例。单独复跑三次均为 184。它仍未通过，主树选择未受影响。未忽略测试或覆盖原值。见[记录](../experiments/001_beam5/reproduction.json)。

## 独立的付费采集入口

`python3 run.py collect --help` 可查看参数。本版没有发起新的付费请求。正式采集要求训练题清单、只含公开用例的快照、分词器、本地环境变量 `SILICONFLOW_API_KEY`、明确的运行名、预算和 `--allow-paid`。它会把题面、可见源码和公开反馈发给配置的模型服务。现有费用上限按本机记录核算，不会同步其他副本。新批次的公开结果只写在 `local/raw_runs/`，不得把该目录原样发布。

五题以外的新数据需要重新确定同源分组、可见测试划分和基线。当前命令没有自动执行新批次的私有终局判分、晋升为基准或训练分类器。

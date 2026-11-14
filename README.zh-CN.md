# TryMoe LLM Audit

用于检测模型 API **可验算答案交付变化**的研究阶段命令行工具。先独立校准正常参考，再用固定回答预算测试新生成的任务，并保留可以离线复算的记录。

[English](README.md) · [方法](docs/method.md) · [配置](docs/configuration.md) · [实验结果](docs/study-2026-11-14.md) · [MIT 许可证](LICENSE)

结果只适用于指定任务与配置。工具不能认证底层模型权重、推断隐藏推理预算或证明供应商可信。报警可能来自答案错误、输出截断或接口失败；未报警表示在本次检测预算内没有检出异常。

## 无需 API 密钥即可试用

需要 Python 3.12 或更新版本。在源码目录执行：

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
llm-audit verify-benchmark data/study-2026-11-14
```

这个命令不会调用模型 API。它重新生成合成题目，重评 1,840 条参考与待测记录，并复算 22 轮待测审计。仓库同时提供 KBF 和 relaycheck 的汇总数据，但这份导出材料不足以独立重放两者的原生判定。

当前使用源码安装，不假定已有包仓库发布版本。

## 检测一个端点

复制并修改 [reference.json](examples/reference.json) 与 [candidate.json](examples/candidate.json)，填写端点 URL 和请求的模型标识。密钥通过配置中指定的环境变量 `AUDIT_REFERENCE_KEY`、`AUDIT_CANDIDATE_KEY` 提供。

```sh
llm-audit calibrate examples/reference.json runs/reference-01
llm-audit audit examples/candidate.json runs/audit-01 --profile runs/reference-01/audit-profile.json
llm-audit replay runs/audit-01
```

默认校准发起 **576 次请求**：512 道短题与 64 道长文题。完整审计使用 64 次短请求及 3–32 次长请求，可以在预定检查点提前停止。长文提示约 36,000 字符。调用可能产生 API 费用；`max_requests` 限制请求尝试数，不是金额或总输入 token 上限。

每轮审计使用新的整数种子，校准后保持输出参数一致。默认参数是 `max_tokens=256` 和 `temperature=0`；供应商专用的思考控制参数必须在校准前显式配置。仓库附带的历史实验通过其上游扩展显式关闭了思考。

输出目录必须不存在，失败请求不会自动重试。运行中断时保留原记录，并以新目录、新种子重新发起一轮；部分记录不能产生已验证的完整审计。详见[配置与输出语义](docs/configuration.md)。

## 当前证据

2026-11-14 的实验使用 Tuzi 返回的真实回答，并由测试程序**主动注入故障**；不是发现服务商实际作弊。请求的模型标识没有获得底层权重认证。

| 条件 | 本方法 | KBF | relaycheck |
|---|---:|---:|---:|
| 全量替换模型标识 | 3/3 | 3/3 | 3/3 |
| 20% 请求替换 | 2/3 | 2/3 | 0/3 |
| 20% 请求删除输入前半段 | 3/3* | 0/3 | 0/3 |
| 仅保留末尾 32,000 字符 | 3/3 | 未覆盖 | 3/3 |
| 正常对照严格报警 | 0/10 | 0/10 | 0/10 |

*将已记录接口错误视为成功后，删前半段的报警仅剩 1/3。这是对已采集前缀的保守事后敏感性复算，不是新的独立能力实验。*

全量替换时，本方法用了 8 次在线请求，KBF 为 38 次，relaycheck 为 189 次；本方法的信号来自回答耗尽 256 token 输出预算。正常巡检平均分别为 68、38.4、189 次；本方法还需要 576 次参考准备、634,396 个返回用量 token。目前未证明普遍的准确率或总成本优势。

每个故障条件仅三轮，原生零假设与门槛不同。relaycheck 使用 23 个兼容探针、每题 8 次审计采样，而非默认的 24 次；正常对照中另有 5/10 出现警告。长文覆盖长度也不同。解读结果前请阅读[完整比较与限制](docs/study-2026-11-14.md)。

## 开发

```sh
python -m unittest discover -s tests -v
python scripts/check_repository.py
python -m build
python scripts/smoke_wheel.py
```

测试只使用本地合成 HTTP 服务与已导出的记录，无需付费模型调用。CI 配置覆盖 Python 3.12 与 3.14。参见[贡献说明](CONTRIBUTING.md)和[第三方说明](docs/third-party-notices.md)。

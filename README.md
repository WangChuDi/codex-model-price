# Codex Model Price

**[GitHub Pages · 价格与接口首页](https://wangchudi.github.io/codex-model-price/)** · [New API 同步数据](https://wangchudi.github.io/codex-model-price/api/ratio_config) · [通用价格表](https://wangchudi.github.io/codex-model-price/prices.json) · [同步记录](https://github.com/WangChuDi/codex-model-price/actions/workflows/sync.yml)

为 New API 和其他程序提供 Codex 模型价格、长上下文阈值与服务档位倍率。所有端点均可通过 HTTP GET 读取，无需 API 密钥。

> **这是按 Pro 200 使用情况校准的社区价格表，不是 OpenAI 官方报价。** 单价按每百万 Token 的美元等效金额表示。模型倍率已计入单价，导入后请勿再次叠加。

## 接入 New API

在上游价格同步页面添加自定义来源。按输入框要求选择地址：

| 输入框要求 | 填写内容 |
| --- | --- |
| 上游基础地址，程序会自动拼接接口路径 | `https://wangchudi.github.io/codex-model-price` |
| 完整的倍率配置 URL | `https://wangchudi.github.io/codex-model-price/api/ratio_config` |
| 完整的模型价格列表 URL | `https://wangchudi.github.io/codex-model-price/api/pricing` |

同步前先预览差异，确认要覆盖的模型及计费表达式。若已有 GPT-6 系列的自定义附加倍率，请先检查是否会重复计费。仓库更新不会主动修改你的 New API 实例。

## 选择数据格式

| 端点 | 内容与用途 |
| --- | --- |
| [`/api/ratio_config`](https://wangchudi.github.io/codex-model-price/api/ratio_config) | 按模型 ID 查询 `data.billing_mode` 和 `data.billing_expr`。另有 [`.json` 路径](https://wangchudi.github.io/codex-model-price/api/ratio_config.json) 和 [`/codex.json`](https://wangchudi.github.io/codex-model-price/codex.json)，内容相同。 |
| [`/api/pricing`](https://wangchudi.github.io/codex-model-price/api/pricing) | `data` 为模型列表，每项含模型名、计费模式和表达式。另有 [`.json` 路径](https://wangchudi.github.io/codex-model-price/api/pricing.json)。 |
| [`/prices.json`](https://wangchudi.github.io/codex-model-price/prices.json) | 文本输入、输出、缓存读写、长上下文阈值及服务倍率。适合自行计算费用。 |
| [`/models.json`](https://wangchudi.github.io/codex-model-price/models.json) | models.dev V2 格式，提供模型能力与详细价格。 |

例如，使用 `curl` 和 `jq` 查看 GPT-6.2 Sol 的价格与档位：

```sh
curl -fsSL https://wangchudi.github.io/codex-model-price/prices.json \
  | jq '.models["gpt-6.2-sol"]'
```

## 计费规则

| 模型 | 系列倍率 | 额外调整 | 已计入单价的最终倍率 |
| --- | ---: | ---: | ---: |
| GPT-5 系列 | 1× | — | 1× |
| GPT-6 系列（下列例外除外） | 2× | — | 2× |
| GPT-6.3 Astra | 2× | 0.33× | **0.66×** |

- **单价**：模型倍率适用于文本和音频的输入、输出、缓存读写，包括长上下文档。搜索工具费不变。
- **上下文**：以 Codex 模型目录的默认 `context_window` 为阈值，不使用最大窗口。长度等于阈值时仍用 `standard`，超过才切换到 `long_context`。
- **服务档位**：`priority` 和 `fast` 使用同一 Fast 倍率。`ultrafast` 仅在价格表有对应条目时生成。New API 表达式已包含档位判断；自行读取 `prices.json` 时，按 `service_tier_multipliers` 对所选档位乘一次即可。未匹配的档位不加价，不代表上游支持该档位。

## 自动同步

[GitHub Actions](.github/workflows/sync.yml) 每 6 小时检查一次上游，也可从 [Actions 页面](https://github.com/WangChuDi/codex-model-price/actions/workflows/sync.yml) 手动运行。生成器读取 [Codex 模型目录](https://github.com/openai/codex/blob/main/codex-rs/models-manager/models.json)、[OpenAI 价格表](https://developers.openai.com/api/docs/pricing.md) 和 [models.dev 元数据](https://models.dev/experimental/v2.0/providers/openai.json)，仅在导出文件变化时提交，并检查 GitHub Pages 部署结果。

GPT-6.2 Astra 和 Sol 的 Ultrafast 优惠另设到期检查：从 **2027 年 3 月 1 日 08:00 UTC（北京时间 16:00）** 起，如果价格表仍为 3×，且脚本未检测到新的优惠说明，则按 6× 导出。若检测到疑似延期说明，则保留表中倍率并在工作流中告警。实际生效时间以同步和部署完成为准。

## 本地生成

在仓库根目录使用 Python 3.10 或更高版本，无需第三方依赖：

```sh
# 从上游刷新模型和价格，重新生成全部端点
python sync.py

# 仅使用现有 models.json 离线导出，不重新应用模型倍率
python sync.py --export-only
```

要调整模型倍率，请修改 [`sync.py`](sync.py) 中的 `apply_pro_pricing` 后执行完整刷新。直接修改生成的 JSON 会在下次同步时被覆盖。

## 🙏 致谢

本项目已在 [LINUX DO 社区](https://linux.do/) 发布，感谢社区的支持与反馈。

# cronotify

通用定时通知服务：按 cron 计划将消息推送到配置的通知渠道（飞书、钉钉、企业微信、通用 Webhook），支持 CLI 手动发送与 HTTP 触发。

## 功能

- **多任务**：一份 `config.yaml` 定义多条定时任务，各自独立的 cron、消息、渠道。
- **渠道可插拔**：内置 4 个 Webhook 渠道，统一 `Channel` 接口，渠道类型由配置决定。
- **标准 cron 调度**：5 字段 cron 表达式 + IANA 时区。
- **配置与密钥分离**：`config.yaml` 可提交 git，密钥用 `${ENV_VAR}` 引用 `.env`（不提交）。
- **两种触发方式**：CLI 与 HTTP API，共享同一条发送链路。
- **瞬时故障重试**：网络错误 / 429 / 5xx / 平台繁忙响应自动重试（指数退避）。

## 项目结构

```
cronotify/
├── config.yaml              # 任务定义（可提交，密钥用 ${VAR} 引用）
├── .env                     # 密钥（gitignored）
├── src/cronotify/
│   ├── config.py            # 配置加载、${VAR} 插值、校验
│   ├── channels/
│   │   ├── base.py          # Channel 抽象、ChannelError、共享 HTTP 重试
│   │   ├── feishu.py        # 飞书自定义机器人
│   │   ├── dingtalk.py      # 钉钉自定义机器人
│   │   ├── wecom.py         # 企业微信群机器人
│   │   ├── webhook.py       # 通用 JSON Webhook
│   │   └── __init__.py      # 注册表与工厂 create_channel()
│   ├── scheduler.py         # 多任务 cron 调度
│   ├── http_server.py       # HTTP API
│   └── cli.py               # 命令行入口
└── tests/
```

## 安装

```bash
cd cronotify
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## 快速开始

1. 在 `.env` 中配置渠道密钥（示例为飞书）：

```env
FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/your-token
FEISHU_WEBHOOK_SECRET=your-secret
```

2. 在 `config.yaml` 中定义任务：

```yaml
defaults:
  timezone: Asia/Shanghai

jobs:
  - name: weekly-report
    cron: "0 15 * * 5"        # 周五 15:00
    message: 请及时更新周报：https://your-wiki-link
    channel:
      type: feishu
      webhook_url: ${FEISHU_WEBHOOK_URL}
      webhook_secret: ${FEISHU_WEBHOOK_SECRET}
```

3. 验证配置并启动：

```bash
cronotify jobs   # 检查任务是否按预期解析
cronotify send   # 立即发送一次，验证渠道连通性
cronotify run    # 启动常驻调度器
```

## 配置参考

加载顺序：读取 `.env`（优先 `config.yaml` 同目录，其次当前工作目录）→ 读取 `config.yaml` → `${VAR}` 插值 → 校验（启动即失败，报错指明具体问题）。

### defaults 段

| 字段 | 说明 | 默认值 |
|---|---|---|
| `timezone` | 所有 job 的默认时区（IANA 名称） | `Asia/Shanghai` |
| `channel` | 所有 job 的默认渠道；job 未写 `channel` 时使用 | 无 |

### job 字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `name` | 是 | 任务名，唯一，用作 `--job` / HTTP `job` 参数与调度器 job id |
| `cron` | 是 | 5 字段标准 cron 表达式 |
| `message` | 是 | 通知内容；`format: markdown` 时为 markdown 语法文本 |
| `format` | 否 | `text`（默认）或 `markdown`（富文本） |
| `title` | 否 | 通知标题；markdown 格式下飞书渲染为卡片标题头，钉钉用作通知标题，企微加粗置于首行 |
| `timezone` | 否 | 覆盖 `defaults.timezone` |
| `channel` | 否 | 覆盖 `defaults.channel` |

### 富文本（markdown）

```yaml
jobs:
  - name: weekly-report
    cron: "0 15 * * 5"
    format: markdown
    title: 周报提醒
    message: |
      **请及时更新周报**：[点击打开周报表格](https://your-wiki-link)
      <at id=all></at>
```

各渠道的渲染方式：

| 渠道 | markdown 渲染 |
|---|---|
| `feishu` | 消息卡片（`msg_type: interactive`），标题渲染为卡片头；语法见[飞书自定义机器人文档](https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot?lang=zh-CN) |
| `dingtalk` | 原生 `markdown` 消息（标题未配置时取消息首行） |
| `wecom` | 原生 `markdown` 消息（标题加粗置于首行） |
| `webhook` | body 中附带 `"format": "markdown"` 透传 |

常用语法：`**加粗**`、`[链接文字](URL)`、`<at id=all></at>`（@所有人）、`\n` 换行；飞书卡片还支持 `<at id=ou_xxx></at>`（@指定人）、有序/无序列表、引用、代码块等。

### `${ENV_VAR}` 插值

- `${VAR}`：引用环境变量，未设置时报配置错误（防止静默用空值）。
- `${VAR:-default}`：未设置时使用默认值。
- 密钥放在 `.env`（已被 .gitignore 忽略），`config.yaml` 只保留引用，可安全提交。

### cron 表达式

标准 5 字段：`分 时 日 月 星期`，例：`"0 15 * * 5"`（周五 15:00）。

星期字段建议用英文名（`mon`/`fri`…）避免数字歧义；若写数字，按经典 cron 语义解析（`0`/`7`=周日、`5`=周五），加载时会自动转换为 APScheduler 的星期命名。

### 渠道配置

| type | 必填 options | 可选 options | 说明 |
|---|---|---|---|
| `feishu` | `webhook_url` | `webhook_secret`（加签安全设置） | 群内「自定义机器人」Webhook；text 与卡片消息均支持加签 |
| `dingtalk` | `webhook_url` | `secret`（加签安全设置） | 群内「自定义机器人」Webhook，含 access_token 参数 |
| `wecom` | `webhook_url` | — | 企业微信群机器人 Webhook，含 key 参数 |
| `webhook` | `url` | — | 通用渠道：POST `{"text": "<消息>"}`，任意 2xx 视为成功 |

options 支持 `snake_case` 和 `kebab-case` 两种键名（`webhook_url` / `webhook-url`）。

## CLI

```
cronotify [--config PATH] [-v] <command>
  run    [--job NAME ...]           启动常驻调度器（默认全部任务；--job 可多次传入）
  send   [--job NAME] [--message]   立即发送一次通知（仅一条任务时可省略 --job）
  serve  [--host] [--port]          启动 HTTP 服务
  jobs                              列出已配置任务
```

- `--config` 指定配置文件路径（默认当前目录 `config.yaml`）。
- 配置错误退出码 2，发送失败退出码 1，成功 0。

## HTTP API

启动：`cronotify serve --host 0.0.0.0 --port 8000`

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 健康检查，返回 `{"status": "ok"}` |
| POST | `/notify` | 立即发送一次通知 |

`POST /notify` 请求体（均可选）：

```json
{"job": "weekly-report", "message": "覆盖任务配置的消息"}
```

- 配置了多条任务时必须传 `job`；省略 `message` 时发送任务配置的消息。
- 响应：`{"ok": true, "job": "...", "message": "..."}`
- 错误码：`400` 未指定任务且配置了多条；`404` 任务不存在；`502` 渠道发送失败（含渠道返回详情）。

```bash
curl http://localhost:8000/health
curl -X POST http://localhost:8000/notify
curl -X POST http://localhost:8000/notify -H 'Content-Type: application/json' -d '{"job":"weekly-report"}'
```

## 新增渠道

1. 在 `src/cronotify/channels/` 新增一个文件，继承 `Channel` 并实现 `send_text(text)`（成功静默，失败抛 `ChannelError`）；构造函数用 `require_option()` 校验必填项。
2. 在 `channels/__init__.py` 的 `_REGISTRY` 中注册（或用 `@register` 装饰器）。
3. 在 `tests/test_channels.py` 中补充 payload 与成功/失败判定测试。

## 测试

```bash
python -m pytest -v
```

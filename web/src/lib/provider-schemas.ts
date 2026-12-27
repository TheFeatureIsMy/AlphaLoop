/**
 * Provider Schema 映射(与后端 ProviderConfigSchema 对齐):
 * 每个 provider 的 config/credentials 字段、默认值、标签。
 * 用于连接页动态渲染表单。字段名与后端 adapter 的 config / credentials 对齐。
 *
 * 默认目录仅保留「必要 + 权威 + 后端已真实注册」的核心连接，降低配置决策成本；
 * 其余兼容/历史连接收敛在 LEGACY_PROVIDER_SCHEMAS，仅当租户库中已配置时自动展示管理。
 */

export interface FieldDef {
  key: string;
  label: string;
  type: "text" | "password" | "number" | "url" | "boolean";
  defaultValue?: string;
  placeholder?: string;
  required?: boolean;
  hint?: string;
}

export interface ProviderBadge {
  text: string;
  tone: "recommended" | "free" | "optional";
}

export interface ProviderSchema {
  category: string;
  name: string;
  label: string;
  configFields: FieldDef[];
  credentialFields: FieldDef[];
  badge?: ProviderBadge;
  legacy?: boolean;
}

/* ---------- Core LLM (6 权威源) ---------- */

const LLM_PROVIDERS: ProviderSchema[] = [
  {
    category: "llm", name: "openrouter", label: "OpenRouter",
    badge: { text: "推荐 · OAuth 一键", tone: "recommended" },
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://openrouter.ai/api/v1", hint: "一次授权使用全模型" },
      { key: "model", label: "模型", type: "text", defaultValue: "anthropic/claude-sonnet-4", placeholder: "anthropic/claude-sonnet-4 / openai/gpt-4o" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key（或用上方 OAuth 一键登录）", type: "password", required: true, placeholder: "sk-or-v1-..." },
    ],
  },
  {
    category: "llm", name: "packyapi", label: "PackyAPI",
    badge: { text: "推荐 · 多协议聚合", tone: "recommended" },
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://www.packyapi.ai/v1", hint: "推荐 packyapi.ai 或 cf.api.fan（自动适配 Claude/GPT/Gemini 原生协议）" },
      { key: "model", label: "模型", type: "text", defaultValue: "claude-sonnet-5-5", placeholder: "claude-sonnet-5-5 / gpt-6.2-astra / gemini-3.8-flash" },
      { key: "group", label: "令牌分组", type: "text", defaultValue: "default", placeholder: "default / slb / cc / aws", hint: "需与 PackyAPI 令牌所属分组一致" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key（粘贴 sk-... 自动拉取全量模型）", type: "password", required: true, placeholder: "sk-..." },
    ],
  },
  {
    category: "llm", name: "deepseek", label: "DeepSeek",
    badge: { text: "高性价比", tone: "recommended" },
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://api.deepseek.com/v1", hint: "API 端点地址" },
      { key: "model", label: "模型", type: "text", defaultValue: "deepseek-chat", placeholder: "deepseek-chat / deepseek-reasoner" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true, placeholder: "sk-..." },
    ],
  },
  {
    category: "llm", name: "openai", label: "OpenAI",
    badge: { text: "主流", tone: "optional" },
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://api.openai.com/v1", hint: "支持官方或 OpenAI 兼容网关" },
      { key: "model", label: "模型", type: "text", defaultValue: "gpt-4o", placeholder: "gpt-4o / gpt-4o-mini / o3-mini", hint: "默认使用的模型" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true, placeholder: "sk-..." },
    ],
  },
  {
    category: "llm", name: "anthropic", label: "Anthropic (Claude)",
    badge: { text: "主流", tone: "optional" },
    configFields: [
      { key: "model", label: "模型", type: "text", defaultValue: "claude-sonnet-4-20250514", placeholder: "claude-sonnet-4-20250514", hint: "默认使用的模型" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true, placeholder: "sk-ant-..." },
    ],
  },
  {
    category: "llm", name: "gemini", label: "Google Gemini",
    badge: { text: "含免费额度", tone: "free" },
    configFields: [
      { key: "model", label: "模型", type: "text", defaultValue: "gemini-2.0-flash", placeholder: "gemini-2.0-flash / gemini-2.5-pro" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true },
    ],
  },
];

/* ---------- Core Trade: CEX + DEX (6 权威通道) ---------- */

const CEX_PROVIDERS: ProviderSchema[] = [
  {
    category: "cex", name: "binance", label: "Binance",
    badge: { text: "推荐 · 模拟/实盘", tone: "recommended" },
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://api.binance.com" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true },
      { key: "api_secret", label: "API Secret", type: "password", required: true },
    ],
  },
  {
    category: "cex", name: "okx", label: "OKX",
    badge: { text: "推荐 · 现货/合约实盘与模拟", tone: "recommended" },
    configFields: [
      { key: "mode", label: "交易环境 (live 实盘 / demo 模拟盘)", type: "text", defaultValue: "live", placeholder: "live 或 demo", hint: "实盘 Key 填 live；模拟盘 Key 需在 OKX 模拟交易页单独创建并填 demo（自动带 x-simulated-trading: 1）" },
      { key: "td_mode", label: "默认交易模式 (cash / cross / isolated)", type: "text", defaultValue: "cash", placeholder: "cash / cross / isolated", hint: "现货默认 cash；永续合约自动切换为 cross(全仓) 或 isolated(逐仓)" },
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://www.okx.com", hint: "主站 https://www.okx.com 或 AWS 加速 https://aws.okx.com" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true },
      { key: "api_secret", label: "API Secret", type: "password", required: true },
      { key: "passphrase", label: "Passphrase", type: "password", required: true, hint: "创建 OKX V5 API 时设置的密码（必填）" },
    ],
  },
  {
    category: "cex", name: "bybit", label: "Bybit",
    badge: { text: "主流", tone: "optional" },
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://api.bybit.com" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true },
      { key: "api_secret", label: "API Secret", type: "password", required: true },
    ],
  },
  {
    category: "cex", name: "alpaca", label: "Alpaca 美股",
    badge: { text: "推荐 · 美股模拟/实盘", tone: "free" },
    configFields: [
      { key: "base_url", label: "自定义 Base URL（可选）", type: "url", placeholder: "留空自动按模拟/实盘切换" },
    ],
    credentialFields: [
      { key: "api_key", label: "API Key ID", type: "password", required: true, placeholder: "PK..." },
      { key: "api_secret", label: "API Secret Key", type: "password", required: true },
    ],
  },
  {
    category: "cex", name: "futu", label: "富途牛牛 (Futu OpenAPI)",
    badge: { text: "OAuth 免 OpenD · 港/美股", tone: "recommended" },
    configFields: [
      { key: "auth_mode", label: "连接模式 (oauth_mcp 免OpenD / opend)", type: "text", defaultValue: "oauth_mcp", placeholder: "oauth_mcp 或 opend", hint: "推荐 oauth_mcp（点击上方一键登录，无需部署 OpenD 守护进程）" },
      { key: "mode", label: "交易环境 (simulate 模拟 / real 实盘)", type: "text", defaultValue: "simulate", placeholder: "simulate 或 real" },
      { key: "trd_market", label: "默认交易市场", type: "text", defaultValue: "HK", placeholder: "HK / US / CN" },
      { key: "opend_host", label: "OpenD Host（仅 opend 模式）", type: "text", defaultValue: "127.0.0.1", placeholder: "127.0.0.1" },
      { key: "opend_port", label: "OpenD Port（仅 opend 模式）", type: "number", defaultValue: "11111", placeholder: "11111" },
    ],
    credentialFields: [
      { key: "access_token", label: "OAuth Bearer Token（一键登录自动填充）", type: "password", placeholder: "点击上方「富途 OAuth 2.1 一键登录」自动获取" },
      { key: "login_account", label: "牛牛号 / 账号（仅 OpenD 模式）", type: "text", placeholder: "OAuth 模式留空" },
      { key: "trd_pwd_md5", label: "交易解锁密码 MD5（仅 OpenD 实盘）", type: "password", placeholder: "32 位小写 MD5" },
    ],
  },
];

const DEX_PROVIDERS: ProviderSchema[] = [
  {
    category: "dex", name: "hyperliquid", label: "Hyperliquid",
    badge: { text: "免密钥行情 · 代理钱包下单", tone: "free" },
    configFields: [
      { key: "network", label: "网络 (mainnet / testnet)", type: "text", defaultValue: "mainnet", placeholder: "mainnet 或 testnet", hint: "主网最低需 Arbitrum 充值 5 USDC；测试网水龙头也要求同地址曾有主网充值记录" },
      { key: "wallet_address", label: "主钱包地址 0x...（可选 · 只读查仓）", type: "text", placeholder: "0x...", hint: "仅填公开地址即可实时校验账户权益与持仓，无需主钱包私钥" },
      { key: "base_url", label: "自定义 Base URL（可选）", type: "url", placeholder: "留空自动按 mainnet / testnet 切换" },
    ],
    credentialFields: [
      { key: "private_key", label: "API Agent 代理钱包私钥（严禁填主钱包私钥）", type: "password", placeholder: "在 app.hyperliquid.xyz/API 授权生成的纯交易代理私钥" },
    ],
  },
];

/* ---------- Core Market Data (4 免密钥公开源) ---------- */

const MARKET_DATA_PROVIDERS: ProviderSchema[] = [
  {
    category: "market_data", name: "kline", label: "Crypto 公开 K 线",
    badge: { text: "免密钥", tone: "free" },
    configFields: [
      { key: "symbols", label: "标的", type: "text", defaultValue: "BTC/USDT,ETH/USDT", hint: "逗号分隔" },
    ],
    credentialFields: [],
  },
  {
    category: "market_data", name: "orderbook", label: "实时订单簿深度",
    badge: { text: "免密钥", tone: "free" },
    configFields: [
      { key: "symbols", label: "标的", type: "text", defaultValue: "BTC/USDT,ETH/USDT", hint: "逗号分隔" },
    ],
    credentialFields: [],
  },
  {
    category: "market_data", name: "funding", label: "永续资金费率",
    badge: { text: "免密钥", tone: "free" },
    configFields: [
      { key: "symbols", label: "标的", type: "text", defaultValue: "BTC/USDT,ETH/USDT", hint: "逗号分隔" },
    ],
    credentialFields: [],
  },
  {
    category: "market_data", name: "oi", label: "全网合约持仓量",
    badge: { text: "免密钥", tone: "free" },
    configFields: [
      { key: "symbols", label: "标的", type: "text", defaultValue: "BTC/USDT,ETH/USDT", hint: "逗号分隔" },
    ],
    credentialFields: [],
  },
];

/* ---------- Core Feed: News + Social (4 权威源) ---------- */

const NEWS_PROVIDERS: ProviderSchema[] = [
  {
    category: "news", name: "cls_cn", label: "东方财富 / 财联社 7×24",
    badge: { text: "免密钥 · 中文", tone: "free" },
    configFields: [
      { key: "limit", label: "每次拉取条数", type: "number", defaultValue: "25", placeholder: "25" },
    ],
    credentialFields: [],
  },
  {
    category: "news", name: "crypto_rss", label: "CoinTelegraph 加密快讯",
    badge: { text: "免密钥 · 英文", tone: "free" },
    configFields: [
      { key: "feed_url", label: "RSS Feed URL", type: "url", defaultValue: "https://cointelegraph.com/rss" },
      { key: "limit", label: "每次拉取条数", type: "number", defaultValue: "20", placeholder: "20" },
    ],
    credentialFields: [],
  },
  {
    category: "news", name: "finnhub", label: "Finnhub 美股财经新闻",
    badge: { text: "美股免费档", tone: "optional" },
    configFields: [],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true, placeholder: "Finnhub Free 60/min Token" },
    ],
  },
  {
    category: "news", name: "bocha_search", label: "博查 Bocha AI 全网搜索（中文强推）",
    badge: { text: "AI 深度全网调研", tone: "optional" },
    configFields: [
      { key: "timeout_s", label: "超时秒数", type: "number", defaultValue: "8", placeholder: "8" },
    ],
    credentialFields: [
      { key: "api_key", label: "Bocha API Key", type: "password", required: true, placeholder: "sk-..." },
    ],
  },
  {
    category: "news", name: "tavily_search", label: "Tavily AI 全网搜索（全球中英）",
    badge: { text: "AI 深度全网调研", tone: "optional" },
    configFields: [
      { key: "timeout_s", label: "超时秒数", type: "number", defaultValue: "8", placeholder: "8" },
    ],
    credentialFields: [
      { key: "api_key", label: "Tavily API Key", type: "password", required: true, placeholder: "tvly-..." },
    ],
  },
  {
    category: "news", name: "brave_search", label: "Brave Web Search API",
    badge: { text: "全球开放索引", tone: "optional" },
    configFields: [
      { key: "timeout_s", label: "超时秒数", type: "number", defaultValue: "8", placeholder: "8" },
    ],
    credentialFields: [
      { key: "api_key", label: "Brave Subscription Token", type: "password", required: true, placeholder: "BSA..." },
    ],
  },
];

const SOCIAL_PROVIDERS: ProviderSchema[] = [
  {
    category: "social", name: "fear_greed", label: "恐慌与贪婪指数",
    badge: { text: "免密钥", tone: "free" },
    configFields: [
      { key: "limit", label: "历史天数", type: "number", defaultValue: "7", placeholder: "7" },
    ],
    credentialFields: [],
  },
];

/* ---------- Core Onchain (2 权威源) ---------- */

const ONCHAIN_PROVIDERS: ProviderSchema[] = [
  {
    category: "onchain", name: "defillama", label: "DefiLlama + Mempool",
    badge: { text: "免密钥", tone: "free" },
    configFields: [
      { key: "base_url", label: "DefiLlama Base URL", type: "url", defaultValue: "https://api.llama.fi" },
      { key: "mempool_url", label: "Mempool Base URL", type: "url", defaultValue: "https://mempool.space" },
    ],
    credentialFields: [],
  },
  {
    category: "onchain", name: "glassnode", label: "Glassnode",
    badge: { text: "专业进阶", tone: "optional" },
    configFields: [],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true },
    ],
  },
];

/* ---------- Core Notification (5 主流渠道) ---------- */

const NOTIFICATION_PROVIDERS: ProviderSchema[] = [
  {
    category: "notification", name: "dingtalk", label: "钉钉群机器人",
    badge: { text: "推荐 · 个人免认证", tone: "recommended" },
    configFields: [
      { key: "msg_type", label: "消息格式", type: "text", defaultValue: "markdown", placeholder: "markdown / text" },
    ],
    credentialFields: [
      { key: "webhook_url", label: "Webhook URL", type: "url", required: true, placeholder: "https://oapi.dingtalk.com/robot/send?access_token=..." },
      { key: "secret", label: "加签密钥（推荐）", type: "password", placeholder: "SEC..." },
    ],
  },
  {
    category: "notification", name: "wxpusher", label: "个人微信 (WxPusher)",
    badge: { text: "个人微信直收", tone: "free" },
    configFields: [
      { key: "topic_ids", label: "主题 Topic IDs（可选 · 群发逗号分隔）", type: "text", placeholder: "如 12345（填写后可不填单人 UID）" },
      { key: "detail_url", label: "卡片点击跳转链接（可选）", type: "url", placeholder: "https://app.novspaceai.xyz/research?tab=signals" },
    ],
    credentialFields: [
      { key: "app_token", label: "App Token", type: "password", required: true, placeholder: "AT_..." },
      { key: "uid", label: "微信 UID（多个逗号分隔）", type: "text", required: false, placeholder: "UID_...（与 topic_ids 至少填一个）" },
    ],
  },
  {
    category: "notification", name: "wecom", label: "企业微信",
    badge: { text: "企微内部群", tone: "optional" },
    configFields: [
      { key: "msg_type", label: "消息格式", type: "text", defaultValue: "markdown", placeholder: "markdown / text" },
    ],
    credentialFields: [
      { key: "webhook_url", label: "Webhook URL", type: "url", required: true, placeholder: "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..." },
    ],
  },
  {
    category: "notification", name: "telegram", label: "Telegram",
    badge: { text: "海外私聊直发", tone: "optional" },
    configFields: [
      { key: "dry_run", label: "仅演练不真实发送（调试用）", type: "boolean", defaultValue: "false", hint: "打开后仅记录日志，不向 Telegram 发消息" },
    ],
    credentialFields: [
      { key: "bot_token", label: "Bot Token", type: "password", required: true, placeholder: "123456:ABC-DEF..." },
      { key: "chat_id", label: "Chat ID", type: "text", required: true, placeholder: "-1001234567890" },
    ],
  },
  {
    category: "notification", name: "webhook", label: "自定义 Webhook",
    badge: { text: "飞书 / 通用", tone: "optional" },
    configFields: [
      { key: "url", label: "Webhook URL", type: "url", required: true, placeholder: "https://example.com/hook" },
    ],
    credentialFields: [
      { key: "auth_header", label: "Authorization（可选）", type: "password", placeholder: "Bearer ..." },
    ],
  },
];

/* ---------- Legacy / Extended Schemas (仅对已配置租户自动显示) ---------- */

export const LEGACY_PROVIDER_SCHEMAS: ProviderSchema[] = [
  {
    category: "llm", name: "ollama", label: "Ollama (本机)", legacy: true,
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "http://localhost:11434", hint: "Ollama 服务地址" },
      { key: "model", label: "模型", type: "text", defaultValue: "qwen2.5:7b", placeholder: "qwen2.5:7b / llama3:8b" },
    ],
    credentialFields: [],
  },
  {
    category: "llm", name: "local_bridge", label: "本地 AI 网关", legacy: true,
    configFields: [
      { key: "base_url", label: "网关地址", type: "url", defaultValue: "http://127.0.0.1:4000/v1", hint: "LiteLLM / OneAPI / 本机兼容端口" },
      { key: "model", label: "模型名", type: "text", defaultValue: "default", placeholder: "default / qwen2.5" },
    ],
    credentialFields: [
      { key: "api_key", label: "Bearer Key（无鉴权留空）", type: "password", placeholder: "可选" },
    ],
  },
  {
    category: "llm", name: "qwen", label: "通义千问", legacy: true,
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://dashscope.aliyuncs.com/compatible-mode/v1" },
      { key: "model", label: "模型", type: "text", defaultValue: "qwen-plus" },
    ],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true, placeholder: "sk-..." }],
  },
  {
    category: "llm", name: "zhipu", label: "智谱 GLM", legacy: true,
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://open.bigmodel.cn/api/paas/v4" },
      { key: "model", label: "模型", type: "text", defaultValue: "glm-4" },
    ],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true }],
  },
  {
    category: "llm", name: "moonshot", label: "Moonshot (Kimi)", legacy: true,
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://api.moonshot.cn/v1" },
      { key: "model", label: "模型", type: "text", defaultValue: "moonshot-v1-8k" },
    ],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true, placeholder: "sk-..." }],
  },
  {
    category: "llm", name: "groq", label: "Groq", legacy: true,
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://api.groq.com/openai/v1" },
      { key: "model", label: "模型", type: "text", defaultValue: "llama-3.3-70b-versatile" },
    ],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true, placeholder: "gsk_..." }],
  },
  {
    category: "llm", name: "azure_openai", label: "Azure OpenAI", legacy: true,
    configFields: [
      { key: "endpoint", label: "Endpoint", type: "url", placeholder: "https://your-resource.openai.azure.com", required: true },
      { key: "deployment", label: "部署名", type: "text", placeholder: "gpt-4o", required: true },
      { key: "model", label: "模型", type: "text", defaultValue: "gpt-4o" },
    ],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true }],
  },
  {
    category: "llm", name: "xai_grok", label: "Grok (xAI)", legacy: true,
    configFields: [
      { key: "base_url", label: "Base URL", type: "url", defaultValue: "https://api.x.ai/v1" },
      { key: "model", label: "模型", type: "text", defaultValue: "grok-3-mini" },
    ],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true, placeholder: "xai-..." }],
  },
  {
    category: "cex", name: "bitget", label: "Bitget", legacy: true,
    configFields: [{ key: "base_url", label: "Base URL", type: "url", defaultValue: "https://api.bitget.com" }],
    credentialFields: [
      { key: "api_key", label: "API Key", type: "password", required: true },
      { key: "api_secret", label: "API Secret", type: "password", required: true },
      { key: "passphrase", label: "Passphrase", type: "password", required: true },
    ],
  },
  {
    category: "cex", name: "longport", label: "LongPort 长桥", legacy: true,
    configFields: [
      { key: "base_url", label: "OpenAPI URL", type: "url", defaultValue: "https://openapi.longportapp.com" },
      { key: "region", label: "区域", type: "text", defaultValue: "hk" },
    ],
    credentialFields: [
      { key: "app_key", label: "App Key", type: "password", required: true },
      { key: "app_secret", label: "App Secret", type: "password", required: true },
      { key: "access_token", label: "Access Token", type: "password", required: true },
    ],
  },
  {
    category: "cex", name: "qmt_bridge", label: "miniQMT A 股本地桥", legacy: true,
    configFields: [
      { key: "base_url", label: "Bridge URL", type: "url", defaultValue: "http://127.0.0.1:18810", required: true },
      { key: "account_id", label: "资金账号（可选）", type: "text" },
    ],
    credentialFields: [{ key: "bridge_token", label: "Bridge Token（可选）", type: "password" }],
  },
  {
    category: "market_data", name: "ths_ifind", label: "同花顺 iFinD", legacy: true,
    configFields: [{ key: "base_url", label: "iFinD HTTP Base URL", type: "url", defaultValue: "https://quantapi.51ifind.com" }],
    credentialFields: [{ key: "refresh_token", label: "iFinD Refresh Token", type: "password", required: true }],
  },
  {
    category: "onchain", name: "cryptoquant", label: "CryptoQuant", legacy: true,
    configFields: [],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true }],
  },
  {
    category: "onchain", name: "whale_alert", label: "Whale Alert", legacy: true,
    configFields: [],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true }],
  },
  {
    category: "news", name: "tiingo", label: "Tiingo News", legacy: true,
    configFields: [],
    credentialFields: [{ key: "api_key", label: "API Token", type: "password", required: true }],
  },
  {
    category: "news", name: "cryptocompare_news", label: "CryptoCompare News", legacy: true,
    configFields: [],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true }],
  },
  {
    category: "news", name: "cryptopanic", label: "CryptoPanic", legacy: true,
    configFields: [],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true }],
  },
  {
    category: "social", name: "x", label: "X", legacy: true,
    configFields: [],
    credentialFields: [{ key: "api_key", label: "Bearer Token", type: "password", required: true }],
  },
  {
    category: "social", name: "cryptocompare_social", label: "CryptoCompare Social", legacy: true,
    configFields: [],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true }],
  },
  {
    category: "social", name: "lunarcrush", label: "LunarCrush", legacy: true,
    configFields: [],
    credentialFields: [{ key: "api_key", label: "API Key", type: "password", required: true }],
  },
  {
    category: "notification", name: "discord", label: "Discord", legacy: true,
    configFields: [],
    credentialFields: [{ key: "webhook_url", label: "Webhook URL", type: "url", required: true }],
  },
  {
    category: "notification", name: "email", label: "邮件 SMTP", legacy: true,
    configFields: [
      { key: "host", label: "SMTP 服务器", type: "text", required: true },
      { key: "port", label: "SMTP 端口", type: "number", defaultValue: "587" },
    ],
    credentialFields: [
      { key: "username", label: "用户名", type: "text", required: true },
      { key: "password", label: "密码", type: "password", required: true },
    ],
  },
];

/* ---------- 汇总 ---------- */

/** 默认展示的必要且权威的核心连接（26 项） */
export const ALL_PROVIDER_SCHEMAS: ProviderSchema[] = [
  ...LLM_PROVIDERS,
  ...CEX_PROVIDERS,
  ...DEX_PROVIDERS,
  ...MARKET_DATA_PROVIDERS,
  ...NEWS_PROVIDERS,
  ...SOCIAL_PROVIDERS,
  ...ONCHAIN_PROVIDERS,
  ...NOTIFICATION_PROVIDERS,
];

/** 按 category 分组 */
export function providersByCategory(category: string): ProviderSchema[] {
  return ALL_PROVIDER_SCHEMAS.filter((s) => s.category === category);
}

/** 按 category + name 查找（包含历史/兼容 schema，确保已配置行不丢失） */
export function findProviderSchema(category: string, name: string): ProviderSchema | undefined {
  return (
    ALL_PROVIDER_SCHEMAS.find((s) => s.category === category && s.name === name) ??
    LEGACY_PROVIDER_SCHEMAS.find((s) => s.category === category && s.name === name)
  );
}

/** 分类中文名 */
export const CATEGORY_LABELS: Record<string, string> = {
  llm: "模型",
  cex: "交易所",
  dex: "DEX",
  notification: "通知",
  market_data: "行情",
  onchain: "链上",
  news: "新闻",
  social: "情绪",
};

/** 连接页分组（按新用户接入顺序排列：先模型，再交易/行情/消息/链上/通知） */
export const CONNECTION_GROUPS: { id: string; label: string; categories: string[] }[] = [
  { id: "model", label: "模型", categories: ["llm"] },
  { id: "trade", label: "交易", categories: ["cex", "dex"] },
  { id: "market", label: "行情", categories: ["market_data"] },
  { id: "feed", label: "消息", categories: ["news", "social"] },
  { id: "chain", label: "链上", categories: ["onchain"] },
  { id: "notify", label: "通知", categories: ["notification"] },
];

export interface ConnectionMeta {
  purpose: string;
  href?: string;
  hrefLabel?: string;
}

/** 一句话权威说明与官方密钥入口 */
export const CONNECTION_META: Record<string, ConnectionMeta> = {
  // LLM
  "llm/openrouter": {
    purpose: "新手首选：支持 OAuth 一键登录并自动拉取全量模型目录，单个连接即可调用 Claude、GPT、Gemini、DeepSeek。",
    href: "https://openrouter.ai/keys",
    hrefLabel: "打开 OpenRouter",
  },
  "llm/packyapi": {
    purpose: "国内直连聚合网关：粘贴 PackyAPI 令牌后自动拉取实时可用模型与分组，覆盖 Claude、GPT、Gemini、DeepSeek。",
    href: "https://www.packyapi.com/console/token",
    hrefLabel: "去 PackyAPI 取令牌",
  },
  "llm/deepseek": {
    purpose: "高性价比中文与深度推理主力模型，适合高频扫描与多轮策略辩论。",
    href: "https://platform.deepseek.com/api_keys",
    hrefLabel: "去 DeepSeek 取 Key",
  },
  "llm/openai": {
    purpose: "GPT-4o / o 系列官方接口，同时支持填写任意 OpenAI 协议兼容中转 Base URL。",
    href: "https://platform.openai.com/api-keys",
    hrefLabel: "去 OpenAI 取 Key",
  },
  "llm/anthropic": {
    purpose: "Claude Sonnet 官方接口，适合复杂 Rule DSL 合成与深度风控研判。",
    href: "https://console.anthropic.com/settings/keys",
    hrefLabel: "去 Anthropic 取 Key",
  },
  "llm/gemini": {
    purpose: "Google Gemini 官方接口（提供免费调用额度），适合快速扫盘与长上下文分析。",
    href: "https://aistudio.google.com/apikey",
    hrefLabel: "去 Google AI Studio",
  },

  // Trade (CEX + DEX)
  "cex/binance": {
    purpose: "全球最大现货/合约所，支持 Demo 模拟盘与主站实盘隔离切换；API 仅开交易权限，切勿开提现。",
    href: "https://demo.binance.com/en/my/settings/api-management",
    hrefLabel: "去模拟盘 API 管理",
  },
  "cex/okx": {
    purpose: "OKX V5 统一账户（现货 + 永续合约），支持实盘(live)与模拟盘(demo)隔离、账户模式/双向持仓自动适配及步长对齐。创建 API 仅勾选「读取 + 交易」，绑定上方服务器出口 IP，严禁勾选提币。",
    href: "https://www.okx.com/docs-v5/zh/",
    hrefLabel: "查看 OKX V5 官方文档",
  },
  "cex/bybit": {
    purpose: "主流永续合约与现货交易所，仅开启只读/交易权限即可接入持仓与自动执行。",
    href: "https://www.bybit.com/app/user/api-management",
    hrefLabel: "去 Bybit 创建密钥",
  },
  "cex/alpaca": {
    purpose: "美股与 ETF 官方开发者券商，自带免费 Paper 实时模拟盘及零佣金实盘通道。",
    href: "https://app.alpaca.markets/paper/dashboard/overview",
    hrefLabel: "去 Alpaca 免费开模拟盘",
  },
  "cex/futu": {
    purpose: "富途牛牛官方 OAuth 2.1 + 云端 MCP（https://mcp.futunn.com/mcp），彻底免 OpenD 守护进程！授权后自动同步 130+ 港美A股行情与交易工具。",
    href: "https://open.futunn.com/zh-cn/api/overview/",
    hrefLabel: "查看富途官方 API 文档",
  },
  "dex/hyperliquid": {
    purpose: "头部链上永续 DEX：公开行情免私钥；填主钱包地址可只读查仓；链上下单请仅在官网授权纯交易 API Agent 代理私钥（严禁填主钱包私钥，无提现风险）。",
    href: "https://app.hyperliquid.xyz/API",
    hrefLabel: "去 Hyperliquid API 授权",
  },

  // Market Data
  "market_data/kline": {
    purpose: "Crypto 公开 K 线行情源，免密钥即用，支撑全市场扫描、图表与历史回测。",
  },
  "market_data/orderbook": {
    purpose: "实时订单簿盘口深度，免密钥即用，解锁防操纵雷达 L1 盘口异动检测。",
  },
  "market_data/funding": {
    purpose: "主流永续合约资金费率，免密钥即用，解锁全市场「费率挤压」过热监控。",
  },
  "market_data/oi": {
    purpose: "全网未平仓合约持仓量变化，免密钥即用，识别主力资金增减仓趋势。",
  },

  // Feed (News + Social)
  "news/cls_cn": {
    purpose: "东方财富 / 财联社 7×24 A 股、港股与全球宏观实时中文快讯，免密钥开箱即用。",
    href: "https://kuaixun.eastmoney.com/",
    hrefLabel: "查看 7×24 快讯",
  },
  "news/crypto_rss": {
    purpose: "CoinTelegraph 官方 RSS 全球加密快讯流，免密钥实时进入热点中心与 AI 投研。",
    href: "https://cointelegraph.com/",
    hrefLabel: "查看 CoinTelegraph",
  },
  "social/fear_greed": {
    purpose: "Alternative.me 全球加密恐慌与贪婪指数，免密钥零配置驱动市场情绪仪表盘。",
    href: "https://alternative.me/crypto/fear-and-greed-index/",
    hrefLabel: "查看官方指数",
  },
  "news/finnhub": {
    purpose: "美股公司财报、公告与英文财经快讯源（免费档 60 次/分钟），做美股投研时按需接入。",
    href: "https://finnhub.io/dashboard",
    hrefLabel: "去 Finnhub 免费拿 Key",
  },
  "news/bocha_search": {
    purpose: "博查 Web Search API（/v1/web-search + summary 长摘要 + freshness 时效过滤）：中文公司官网、招投标、扩产与产业链调研主力，自动与 Tavily 英文金融检索双引擎并行融合。",
    href: "https://docs.bocha.cn/api-reference/web-search",
    hrefLabel: "查看博查 Web Search 文档",
  },
  "news/tavily_search": {
    purpose: "Tavily AI 专为多智能体打造的全球实时全网搜索（每月 1000 次免费额度），支持美股/港股/Crypto 全网官网与深度报道检索。",
    href: "https://app.tavily.com/",
    hrefLabel: "去 Tavily 免费拿 Key",
  },
  "news/brave_search": {
    purpose: "Brave 独立全球网页索引 API，适合补充海外项目官网、公告、链上与英文研报线索。",
    href: "https://brave.com/search/api/",
    hrefLabel: "去 Brave Search API",
  },

  // Onchain
  "onchain/defillama": {
    purpose: "DefiLlama 全链 TVL 与 Mempool.space 比特币链上费率/拥堵度，免密钥开箱即用。",
    href: "https://defillama.com/",
    hrefLabel: "查看 DefiLlama",
  },
  "onchain/glassnode": {
    purpose: "权威机构级链上指标（SOPR、交易所净流入等），适合深度链上量化进阶选配。",
    href: "https://studio.glassnode.com/settings/api",
    hrefLabel: "去 Glassnode",
  },

  // Notification
  "notification/dingtalk": {
    purpose: "个人免企业认证免费直用：建一个单人群加自定义机器人即可秒收挂单与部署进度，支持 SEC 加签防伪。",
    href: "https://open.dingtalk.com/document/robots/custom-robot-access",
    hrefLabel: "查看钉钉机器人文档",
  },
  "notification/wxpusher": {
    purpose: "合规个人微信服务号推送（官方 /api/send/message，支持 Markdown、多 UID 及 Topic 主题群发），已校验逐条接收状态避免假成功。",
    href: "https://wxpusher.zjiecode.com/docs/#/",
    hrefLabel: "查看 WxPusher 官方文档",
  },
  "notification/wecom": {
    purpose: "企业微信内部群机器人 Webhook（消息收在企业微信 App 内，适合已使用企微团队的用户）。",
    href: "https://developer.work.weixin.qq.com/document/path/91770",
    hrefLabel: "查看企业微信文档",
  },
  "notification/telegram": {
    purpose: "Telegram Bot 群聊或私聊秒级推送信号与挂单指令；保存后立即生效（如需调试可开启「仅演练」）。",
    href: "https://t.me/BotFather",
    hrefLabel: "去 BotFather",
  },
  "notification/webhook": {
    purpose: "通用 HTTP POST 回调通道，兼容飞书、Discord 及任意自建通知服务。",
  },

  // Legacy descriptions (for already-configured rows)
  "llm/ollama": {
    purpose: "本机 Ollama 模型服务，无需密钥。",
    href: "https://ollama.com/download",
    hrefLabel: "下载 Ollama",
  },
  "llm/local_bridge": {
    purpose: "本机兼容 AI 网关或代理（LiteLLM / OneAPI）。",
  },
  "cex/bitget": { purpose: "Bitget 交易账户（已保留扩展配置）。" },
  "cex/longport": { purpose: "长桥证券 OpenAPI（已保留扩展配置）。" },
  "cex/qmt_bridge": { purpose: "A 股 miniQMT 本机桥接（已保留扩展配置）。" },
  "market_data/ths_ifind": { purpose: "同花顺 iFinD 机构数据接口（已保留扩展配置）。" },
  "notification/discord": { purpose: "Discord 频道 Webhook 告警（已保留扩展配置）。" },
  "notification/email": { purpose: "SMTP 邮件告警（已保留扩展配置）。" },
};

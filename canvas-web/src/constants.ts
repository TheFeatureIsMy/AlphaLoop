export const INDICATORS = [
  { value: 'rsi', label: 'RSI' },
  { value: 'ema', label: 'EMA' },
  { value: 'sma', label: 'SMA' },
  { value: 'macd', label: 'MACD' },
  { value: 'macd_signal', label: 'MACD Signal' },
  { value: 'bb_upper', label: 'BB Upper' },
  { value: 'bb_lower', label: 'BB Lower' },
  { value: 'atr', label: 'ATR' },
  { value: 'volume', label: 'Volume' },
  { value: 'volume_sma', label: 'Volume SMA' },
  { value: 'close', label: 'Close' },
  { value: 'open', label: 'Open' },
  { value: 'high', label: 'High' },
  { value: 'low', label: 'Low' },
] as const

export const OPERATORS = [
  { value: '>', label: '>' },
  { value: '>=', label: '>=' },
  { value: '<', label: '<' },
  { value: '<=', label: '<=' },
  { value: '==', label: '==' },
  { value: '!=', label: '!=' },
  { value: 'crosses_above', label: 'Crosses Above' },
  { value: 'crosses_below', label: 'Crosses Below' },
  { value: 'between', label: 'Between' },
  { value: 'not_between', label: 'Not Between' },
] as const

export const SCALAR_OPERATORS = ['>', '>=', '<', '<=', '==', '!=']
export const RANGE_OPERATORS = ['between', 'not_between']
export const CROSS_OPERATORS = ['crosses_above', 'crosses_below']

export const TIMEFRAMES = [
  '1m', '3m', '5m', '15m', '30m',
  '1h', '2h', '4h', '6h', '8h', '12h',
  '1d', '3d', '1w', '1M',
] as const

export const FILTER_TYPES = [
  { value: 'volume_filter', label: '成交量过滤' },
  { value: 'volatility_filter', label: '波动率过滤' },
  { value: 'manipulation_score_filter', label: '操控评分过滤' },
  { value: 'cooldown_filter', label: '冷却过滤' },
  { value: 'portfolio_exposure_filter', label: '组合敞口过滤' },
  { value: 'signal_confirmation', label: '信号确认' },
  { value: 'sentiment_filter', label: '情绪过滤' },
  { value: 'news_heat_filter', label: '新闻热度过滤' },
  { value: 'funding_filter', label: '资金费率过滤' },
  { value: 'onchain_filter', label: '链上数据过滤' },
  { value: 'circuit_breaker_filter', label: '熔断过滤' },
  { value: 'structure_signal_filter', label: '结构信号过滤' },
  { value: 'ai_growth_filter', label: 'AI 成长过滤' },
] as const

/** Display name for a v3 `stop_policy.mode`; the raw enum stays in the node tooltip. */
export const STOP_MODE_LABELS: Record<string, string> = {
  structure_invalidated: '结构失效',
  fixed_pct: '固定百分比',
  trailing: '追踪止损',
}

export const INDICATORS_REQUIRING_PERIOD = new Set([
  'rsi', 'ema', 'sma', 'macd', 'macd_signal',
  'bb_upper', 'bb_lower', 'atr', 'volume_sma',
])

import { useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Bell, CheckCircle2, Cpu, KeyRound, Sparkles, Wallet, X } from "lucide-react";
import { useAdminProviders } from "@/lib/hooks";
import { cn } from "@/lib/utils";

const DISMISS_KEY = "alphaloop_onboarding_dismissed_v1";

/**
 * First-run onboarding guide shown automatically to newly invited tenants
 * who haven't configured an LLM provider yet. Disappears automatically once
 * an LLM key is bound or when manually dismissed.
 */
export function FirstRunOnboardingBanner() {
  const { data: providers, isFetched } = useAdminProviders();
  const [dismissed, setDismissed] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(DISMISS_KEY) === "1";
    } catch {
      return false;
    }
  });

  if (dismissed || !isFetched) return null;

  const list = providers ?? [];
  const hasLlm = list.some(
    (p) =>
      String(p.category) === "llm" &&
      p.enabled !== false &&
      (p.credential_status === "configured" || p.status === "active")
  );
  const hasBroker = list.some(
    (p) =>
      String(p.category) === "cex" &&
      p.enabled !== false &&
      (p.credential_status === "configured" || p.provider_name === "futu" || p.provider_name === "qmt_bridge")
  );
  const hasNotif = list.some(
    (p) =>
      String(p.category) === "notification" &&
      p.enabled !== false &&
      (p.credential_status === "configured" || Boolean((p.config as Record<string, unknown> | undefined)?.webhook_url))
  );

  // Auto-hide once the tenant has completed the essential AI model setup
  if (hasLlm) return null;

  const handleDismiss = () => {
    setDismissed(true);
    try {
      window.localStorage.setItem(DISMISS_KEY, "1");
    } catch {
      // ignore storage quota errors
    }
  };

  const steps = [
    {
      id: "ready",
      done: true,
      badge: "已开箱就绪",
      title: "免费全市场行情 & $100,000 模拟盘",
      desc: "Crypto / 美股 / 港股 / A 股行情、7×24 热点、策略回测与 Paper 模拟账本无需任何密钥，现在即可直接体验。",
      to: "/factory",
      cta: "去试策略回测",
      icon: Sparkles,
      primary: false,
    },
    {
      id: "llm",
      done: hasLlm,
      badge: "唯一必配",
      title: "1. 绑定 1 个 AI 大模型密钥",
      desc: "解锁 AI 策略生成、多智体投研辩论与智能诊断。推荐 OpenRouter 一键登录或 PackyAPI 粘贴令牌。",
      to: "/settings?tab=connections&group=model",
      cta: "立即配置大模型",
      icon: Cpu,
      primary: true,
    },
    {
      id: "broker",
      done: hasBroker,
      badge: "按需可选",
      title: "2. 绑定交易所 / 券商（可选）",
      desc: "前期可用内置 Paper 模拟盘练手；上实盘再绑 OKX / Alpaca / 富途（支持交易所端原生止盈止损，禁开提币权限）。",
      to: "/settings?tab=connections&group=cex",
      cta: "去绑定券商",
      icon: Wallet,
      primary: false,
    },
    {
      id: "notif",
      done: hasNotif,
      badge: "按需可选",
      title: "3. 绑定告警推送通道（可选）",
      desc: "配置钉钉 / 企微 / WxPusher / Telegram，第一时间接收价格突破、策略成交与风控告警。",
      to: "/settings?tab=connections&group=notification",
      cta: "配置推送",
      icon: Bell,
      primary: false,
    },
  ];

  return (
    <div className="mx-4 mt-4 rounded-2xl border border-accent/35 bg-card/90 p-4 shadow-card lg:mx-6">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-3">
        <div className="flex items-center gap-2.5">
          <span className="inline-flex size-7 items-center justify-center rounded-lg bg-accent-soft text-accent-text">
            <KeyRound className="size-4" />
          </span>
          <div>
            <div className="font-display text-[13.5px] font-bold text-text">
              欢迎进入你的独立 AlphaLoop 量化空间 · 3 分钟快速启航指南
            </div>
            <div className="text-[11.5px] text-text-3">
              你的数据、策略与密钥均按租户独立加密隔离。公共行情与模拟盘已自动就绪，只需绑定 1 个大模型即可解锁全部 AI 功能。
            </div>
          </div>
        </div>
        <button
          type="button"
          onClick={handleDismiss}
          className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2.5 py-1 text-[11px] text-text-2 hover:text-text"
        >
          <X className="size-3" /> 收起引导
        </button>
      </div>

      <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2 xl:grid-cols-4">
        {steps.map((step) => {
          const Icon = step.icon;
          return (
            <div
              key={step.id}
              className={cn(
                "flex flex-col justify-between gap-2.5 rounded-xl border p-3 transition",
                step.done
                  ? "border-ok/30 bg-ok-soft/35"
                  : step.primary
                  ? "border-accent/45 bg-accent-soft/20"
                  : "border-border bg-surface/65"
              )}
            >
              <div>
                <div className="mb-1.5 flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 text-[12px] font-semibold text-text">
                    {step.done ? (
                      <CheckCircle2 className="size-3.5 text-ok" />
                    ) : (
                      <Icon className={cn("size-3.5", step.primary ? "text-accent-text" : "text-text-2")} />
                    )}
                    {step.title}
                  </span>
                  <span
                    className={cn(
                      "shrink-0 rounded px-1.5 py-0.5 font-mono text-[9.5px] font-semibold",
                      step.done
                        ? "bg-ok-soft text-ok"
                        : step.primary
                        ? "bg-accent text-on-accent"
                        : "bg-card text-text-3"
                    )}
                  >
                    {step.badge}
                  </span>
                </div>
                <p className="text-[11.5px] leading-relaxed text-text-2">{step.desc}</p>
              </div>
              <Link
                to={step.to}
                className={cn(
                  "inline-flex w-fit items-center gap-1 rounded-lg px-2.5 py-1 text-[11.5px] font-semibold transition",
                  step.primary
                    ? "bg-accent text-on-accent hover:bg-accent-light"
                    : "border border-border bg-card text-text-2 hover:border-accent/40 hover:text-text"
                )}
              >
                {step.cta}
                <ArrowRight className="size-3" />
              </Link>
            </div>
          );
        })}
      </div>
    </div>
  );
}

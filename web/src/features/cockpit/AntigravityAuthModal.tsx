import { useEffect, useState } from "react";
import {
  Check,
  Copy,
  ExternalLink,
  KeyRound,
  Loader2,
  Lock,
  LogOut,
  RefreshCw,
  ShieldCheck,
  Terminal,
  X,
} from "lucide-react";
import {
  useAntigravityAuthStatus,
  useCancelAntigravityLogin,
  useLogoutAntigravity,
  useStartAntigravityLogin,
  useSubmitAntigravityCode,
} from "@/lib/copilotHooks";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";

export function AntigravityAuthModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const { notify } = useToast();
  const { data: status, isLoading, refetch } = useAntigravityAuthStatus();
  const startLogin = useStartAntigravityLogin();
  const submitCode = useSubmitAntigravityCode();
  const cancelLogin = useCancelAntigravityLogin();
  const logout = useLogoutAntigravity();

  const [sessionId, setSessionId] = useState<string | null>(null);
  const [authUrl, setAuthUrl] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [copied, setCopied] = useState(false);

  // Sync any existing active session for this tenant
  useEffect(() => {
    if (open && status?.active_session && !sessionId) {
      setSessionId(status.active_session.session_id);
      setAuthUrl(status.active_session.auth_url);
    }
  }, [open, status?.active_session, sessionId]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;

  const handleStart = async () => {
    try {
      const res = await startLogin.mutateAsync();
      setSessionId(res.session_id);
      setAuthUrl(res.auth_url);
      setCode("");
      notify("已生成 Google OAuth 授权链接", "请点击前往授权，完成后粘贴授权码", "amber");
    } catch (err) {
      notify("发起授权失败", err instanceof Error ? err.message : "请检查服务器 agy CLI 安装", "bear");
    }
  };

  const handleCopy = async () => {
    if (!authUrl) return;
    try {
      await navigator.clipboard.writeText(authUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      notify("复制失败", "请手动选中链接复制", "amber");
    }
  };

  const handleSubmit = async () => {
    if (!sessionId || !code.trim()) return;
    try {
      const res = await submitCode.mutateAsync({ session_id: sessionId, code: code.trim() });
      setSessionId(null);
      setAuthUrl(null);
      setCode("");
      notify(
        "Antigravity CLI 授权成功",
        res.warning || (res.persisted_in_db ? "凭证已通过租户独立 HKDF 密钥加密持久化" : "当前租户已就绪"),
        "bull"
      );
      void refetch();
    } catch (err) {
      notify("授权码验证失败", err instanceof Error ? err.message : "请重新获取授权链接", "bear");
    }
  };

  const handleCancel = async () => {
    if (sessionId) {
      await cancelLogin.mutateAsync(sessionId).catch(() => {});
    }
    setSessionId(null);
    setAuthUrl(null);
    setCode("");
  };

  const handleLogout = async () => {
    try {
      await logout.mutateAsync();
      setSessionId(null);
      setAuthUrl(null);
      setCode("");
      notify("已解除 Antigravity CLI 授权", "当前租户的隔离目录与加密凭证均已清除", "amber");
    } catch (err) {
      notify("解绑失败", err instanceof Error ? err.message : "请稍后重试", "bear");
    }
  };

  const installed = Boolean(status?.installed);
  const authenticated = Boolean(status?.authenticated);

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center p-4">
      <div
        className="fixed inset-0 bg-black/65 backdrop-blur-xs"
        onClick={onClose}
        aria-hidden="true"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Antigravity CLI 远程租户授权"
        className="relative z-10 w-full max-w-[520px] overflow-hidden rounded-2xl border border-border bg-card shadow-modal"
      >
        {/* Header */}
        <div className="flex items-center justify-between gap-2 border-b border-border bg-surface/75 px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <span className="grid size-8 place-items-center rounded-xl bg-accent-soft text-accent-text">
              <Terminal className="size-4" />
            </span>
            <div>
              <div className="font-display text-[14px] font-extrabold text-text">
                Antigravity CLI (`agy`) 远程授权
              </div>
              <div className="font-mono text-[10.5px] text-text-3">
                每租户独立隔离 HOME · HKDF Fernet 加密落库 · 无需服务器浏览器
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭窗口"
            className="inline-flex size-7 items-center justify-center rounded-lg text-text-3 hover:bg-card hover:text-text"
          >
            <X className="size-4" />
          </button>
        </div>

        {/* Body */}
        <div className="space-y-4 p-5">
          {/* Status Summary Strip */}
          <div className="grid grid-cols-3 gap-2 rounded-xl border border-border/80 bg-surface/60 p-3 font-mono text-[11px]">
            <div>
              <div className="text-[10px] text-text-3">服务端 CLI</div>
              <div className={cn("mt-0.5 font-bold", installed ? "text-bull" : "text-bear")}>
                {isLoading ? "检测中…" : installed ? "已安装 agy" : "未安装"}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-text-3">当前租户登录态</div>
              <div className={cn("mt-0.5 font-bold", authenticated ? "text-bull" : "text-warn")}>
                {isLoading ? "检测中…" : authenticated ? "已授权登录" : "未授权"}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-text-3">跨重启持久化</div>
              <div className="mt-0.5 font-bold text-text">
                {status?.persisted_in_db ? "PostgreSQL 加密" : "本地隔离目录"}
              </div>
            </div>
          </div>

          {!installed && !isLoading ? (
            <div className="rounded-xl border border-bear/40 bg-bear-soft p-3.5 text-[12px] text-bear">
              远程服务器尚未检测到 <code className="font-mono font-bold">agy</code> 可执行文件。请在服务器镜像中安装 Antigravity CLI，或继续使用 Built-in Native 引擎。
            </div>
          ) : authenticated && !authUrl ? (
            <div className="space-y-3">
              <div className="flex items-start gap-2.5 rounded-xl border border-bull/35 bg-bull-soft p-3.5">
                <ShieldCheck className="mt-0.5 size-4 shrink-0 text-bull" />
                <div className="text-[12px] leading-relaxed text-text">
                  <div className="font-bold text-bull">当前租户已完成 Antigravity CLI 授权</div>
                  <p className="mt-0.5 text-text-2">
                    悬浮 AI 管家现在会以当前租户的独立隔离环境调用 <code className="font-mono">agy</code>，并自动挂载 AlphaLoop Control MCP 与 3 套运维 Skills。
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <button
                  type="button"
                  disabled={startLogin.isPending}
                  onClick={() => void handleStart()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-text-2 hover:text-text"
                >
                  <RefreshCw className="size-3.5" />
                  <span>切换账号 / 重新授权</span>
                </button>
                <button
                  type="button"
                  disabled={logout.isPending}
                  onClick={() => void handleLogout()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-bear/45 bg-bear-soft px-3 py-1.5 text-[12px] font-semibold text-bear hover:opacity-90"
                >
                  {logout.isPending ? <Loader2 className="size-3.5 animate-spin" /> : <LogOut className="size-3.5" />}
                  <span>解除授权并清除凭证</span>
                </button>
              </div>
            </div>
          ) : !authUrl ? (
            <div className="space-y-3">
              <div className="rounded-xl border border-border/80 bg-surface/50 p-3.5 text-[12px] leading-relaxed text-text-2">
                <p className="font-semibold text-text">远程服务器 OAuth PKCE 两步授权：</p>
                <ol className="mt-1.5 list-decimal space-y-1 pl-4">
                  <li>点击下方按钮，远程服务端启动隔离的 <code className="font-mono text-text">agy login --no-browser</code> 并生成 Google 授权链接。</li>
                  <li>在你本地浏览器完成 Google 登录，将回调页面显示的<strong>授权码（或完整回调 URL）</strong>粘贴回下方提交即可。</li>
                </ol>
              </div>

              <button
                type="button"
                disabled={startLogin.isPending}
                onClick={() => void handleStart()}
                className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-[13px] font-bold text-on-accent transition hover:bg-accent-light disabled:opacity-50"
              >
                {startLogin.isPending ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <KeyRound className="size-4" />
                )}
                <span>获取 Google OAuth 授权链接</span>
              </button>
            </div>
          ) : (
            <div className="space-y-3.5">
              {/* Step 1: Open OAuth URL */}
              <div className="rounded-xl border border-accent/40 bg-accent-soft/45 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-bold text-accent-text">
                    STEP 1 · 在你的浏览器打开授权链接
                  </span>
                  <span className="font-mono text-[10px] text-text-3">5 分钟内有效</span>
                </div>
                <div className="mt-2 flex items-center gap-2">
                  <a
                    href={authUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg bg-accent px-3 py-2 text-[12px] font-bold text-on-accent no-underline transition hover:bg-accent-light"
                  >
                    <span>前往 Google 完成授权</span>
                    <ExternalLink className="size-3.5" />
                  </a>
                  <button
                    type="button"
                    onClick={() => void handleCopy()}
                    className="inline-flex items-center gap-1 rounded-lg border border-border bg-card px-2.5 py-2 font-mono text-[11px] font-semibold text-text-2 hover:text-text"
                  >
                    {copied ? <Check className="size-3.5 text-bull" /> : <Copy className="size-3.5" />}
                    <span>{copied ? "已复制" : "复制链接"}</span>
                  </button>
                </div>
              </div>

              {/* Step 2: Paste Code */}
              <div className="space-y-2">
                <label className="block font-mono text-[11px] font-bold text-text">
                  STEP 2 · 粘贴 Google 回调页返回的授权码（或完整 URL）
                </label>
                <textarea
                  rows={2}
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  placeholder="粘贴 authorization code 或 https://antigravity.google/oauth-callback?code=..."
                  className="w-full resize-none rounded-xl border border-border bg-surface px-3 py-2 font-mono text-[12px] text-text placeholder:text-text-3 focus:border-accent focus:outline-none"
                />
              </div>

              <div className="flex items-center justify-between gap-2">
                <button
                  type="button"
                  onClick={() => void handleCancel()}
                  className="rounded-lg border border-border bg-surface px-3 py-1.5 text-[12px] font-semibold text-text-2 hover:text-text"
                >
                  取消本次授权
                </button>
                <button
                  type="button"
                  disabled={!code.trim() || submitCode.isPending}
                  onClick={() => void handleSubmit()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-4 py-1.5 text-[12px] font-bold text-on-accent transition hover:bg-accent-light disabled:opacity-45"
                >
                  {submitCode.isPending ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <Lock className="size-3.5" />
                  )}
                  <span>完成授权并加密保存</span>
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/** Compact Settings Card for managing per-tenant Antigravity CLI OAuth */
export function AntigravityAuthCard() {
  const { data: status } = useAntigravityAuthStatus();
  const [open, setOpen] = useState(false);

  const authenticated = Boolean(status?.authenticated);
  const installed = Boolean(status?.installed);

  return (
    <>
      <div className="mx-auto mt-4 w-full max-w-[1340px] px-4 lg:px-6">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-border bg-card px-4 py-3 shadow-card">
          <div className="flex min-w-0 items-center gap-3">
            <span
              className={cn(
                "grid size-9 shrink-0 place-items-center rounded-xl",
                authenticated
                  ? "bg-bull-soft text-bull"
                  : "bg-accent-soft text-accent-text"
              )}
            >
              <Terminal className="size-4" />
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13px] font-bold text-text">
                  Antigravity CLI (`agy`) 租户授权
                </span>
                <span
                  className={cn(
                    "rounded-full px-2 py-0.5 font-mono text-[10px] font-bold",
                    authenticated
                      ? "bg-bull-soft text-bull"
                      : installed
                        ? "bg-warn/15 text-warn"
                        : "bg-surface text-text-3"
                  )}
                >
                  {authenticated ? "已授权 · 独立隔离" : installed ? "待授权登录" : "服务端未安装"}
                </span>
              </div>
              <p className="mt-0.5 truncate text-[11.5px] text-text-3">
                远程无头 OAuth PKCE 授权；凭证按当前租户 HKDF 密钥加密存入 PostgreSQL，容器重启自动恢复。
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setOpen(true)}
            className={cn(
              "inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-[12px] font-bold transition",
              authenticated
                ? "border border-border bg-surface text-text-2 hover:text-text"
                : "bg-accent text-on-accent hover:bg-accent-light"
            )}
          >
            <KeyRound className="size-3.5" />
            <span>{authenticated ? "管理 / 解除授权" : "去授权 Antigravity CLI"}</span>
          </button>
        </div>
      </div>

      <AntigravityAuthModal open={open} onClose={() => setOpen(false)} />
    </>
  );
}

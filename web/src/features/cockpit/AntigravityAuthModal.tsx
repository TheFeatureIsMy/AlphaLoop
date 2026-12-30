import { useEffect, useState } from "react";
import {
  Check,
  Copy,
  ExternalLink,
  KeyRound,
  Lock,
  LogOut,
  RefreshCw,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import { ObsidianModal } from "@/components/shell/ObsidianModal";
import { VoltButton } from "@/components/shell/VoltButton";
import { VoltCard } from "@/components/shell/VoltCard";
import {
  useAntigravityAuthStatus,
  useCancelAntigravityLogin,
  useLogoutAntigravity,
  useStartAntigravityLogin,
  useSubmitAntigravityCode,
} from "@/lib/copilotHooks";
import { useToast } from "@/lib/toast";
import { cn } from "@/lib/utils";
import { useTheme } from "@/theme/ThemeProvider";

export function AntigravityAuthModal({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const { notify } = useToast();
  const { isCyber } = useTheme();
  const { data: status, isLoading, refetch } = useAntigravityAuthStatus();
  const startLogin = useStartAntigravityLogin();
  const submitCode = useSubmitAntigravityCode();
  const cancelLogin = useCancelAntigravityLogin();
  const logout = useLogoutAntigravity();

  const [sessionId, setSessionId] = useState<string | null>(null);
  const [authUrl, setAuthUrl] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (open && status?.active_session && !sessionId) {
      setSessionId(status.active_session.session_id);
      setAuthUrl(status.active_session.auth_url);
    }
  }, [open, status?.active_session, sessionId]);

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
  const boxRadius = isCyber ? "rounded-[4px]" : "rounded-[10px]";

  return (
    <ObsidianModal
      open={open}
      onClose={onClose}
      tone={authenticated ? "bull" : "amber"}
      maxWidth="max-w-[520px]"
      eyebrow="AGENT CLI · PER-TENANT OAUTH PKCE"
      title={
        <span className="flex items-center gap-2">
          <Terminal className="size-4 text-accent-text" />
          <span>Antigravity CLI (`agy`) 远程授权</span>
        </span>
      }
      subtitle="每租户独立 0700 隔离 HOME · HKDF Fernet 加密落库 · 无需远程服务器浏览器"
      footer={
        authUrl ? (
          <>
            <VoltButton size="sm" variant="secondary" onClick={() => void handleCancel()}>
              取消本次授权
            </VoltButton>
            <VoltButton
              size="sm"
              variant="accent"
              icon={<Lock />}
              disabled={!code.trim()}
              loading={submitCode.isPending}
              onClick={() => void handleSubmit()}
            >
              完成授权并加密保存
            </VoltButton>
          </>
        ) : (
          <VoltButton size="sm" variant="secondary" onClick={onClose}>
            关闭
          </VoltButton>
        )
      }
    >
      <div className="space-y-4">
        {/* Status Summary Strip */}
        <div className={cn("grid grid-cols-3 gap-2 border border-border bg-surface p-3 font-mono text-[11px]", boxRadius)}>
          <div>
            <div className="text-[10px] text-text-3">服务端 CLI</div>
            <div className={cn("mt-0.5 font-bold", installed ? "text-bull" : "text-bear")}>
              {isLoading ? "检测中…" : installed ? "已安装 agy" : "未安装"}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-text-3">租户登录态</div>
            <div className={cn("mt-0.5 font-bold", authenticated ? "text-bull" : "text-warn")}>
              {isLoading ? "检测中…" : authenticated ? "已授权登录" : "未授权"}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-text-3">持久化存储</div>
            <div className="mt-0.5 font-bold text-text">
              {status?.persisted_in_db ? "PG 加密持久化" : "本地隔离目录"}
            </div>
          </div>
        </div>

        {!installed && !isLoading ? (
          <div className={cn("border border-bear/40 bg-bear-soft p-3.5 text-[12px] text-bear", boxRadius)}>
            远程服务器尚未检测到 <code className="font-mono font-bold">agy</code> 可执行文件。请在服务器镜像中开启 <code className="font-mono">INSTALL_AGY_CLI=true</code> 重新构建，或继续使用 Built-in Native 引擎。
          </div>
        ) : authenticated && !authUrl ? (
          <div className="space-y-3">
            <div className={cn("flex items-start gap-2.5 border border-bull/35 bg-bull-soft p-3.5", boxRadius)}>
              <ShieldCheck className="mt-0.5 size-4 shrink-0 text-bull" />
              <div className="text-[12px] leading-relaxed text-text">
                <div className="font-display font-bold text-bull">当前租户已完成 Antigravity CLI 授权</div>
                <p className="mt-0.5 text-text-2">
                  悬浮 AI 管家将以当前租户独立隔离环境调用 <code className="font-mono">agy</code>，自动挂载 AlphaLoop Control MCP 与 3 套运维 Skills。
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <VoltButton
                size="sm"
                variant="secondary"
                icon={<RefreshCw />}
                loading={startLogin.isPending}
                onClick={() => void handleStart()}
              >
                切换账号 / 重新授权
              </VoltButton>
              <VoltButton
                size="sm"
                variant="danger"
                icon={<LogOut />}
                loading={logout.isPending}
                onClick={() => void handleLogout()}
              >
                解除授权并清除凭证
              </VoltButton>
            </div>
          </div>
        ) : !authUrl ? (
          <div className="space-y-3">
            <div className={cn("border border-border bg-surface/65 p-3.5 text-[12px] leading-relaxed text-text-2", boxRadius)}>
              <p className="font-display font-bold text-text">远程服务器 OAuth PKCE 两步授权：</p>
              <ol className="mt-1.5 list-decimal space-y-1 pl-4">
                <li>点击下方按钮，远程服务端启动隔离的 <code className="font-mono text-text">agy login --no-browser</code> 并生成 Google 授权链接。</li>
                <li>在你本地浏览器完成 Google 登录，将回调页面显示的<strong>授权码（或完整回调 URL）</strong>粘贴回下方提交即可。</li>
              </ol>
            </div>

            <VoltButton
              size="lg"
              variant="accent"
              icon={<KeyRound />}
              loading={startLogin.isPending}
              onClick={() => void handleStart()}
              className="w-full"
            >
              获取 Google OAuth 授权链接
            </VoltButton>
          </div>
        ) : (
          <div className="space-y-3.5">
            <div className={cn("border border-accent/40 bg-accent-soft/45 p-3.5", boxRadius)}>
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[11px] font-bold text-accent-text">
                  STEP 1 · 在本地浏览器完成授权
                </span>
                <span className="font-mono text-[10px] text-text-3">5 分钟内有效</span>
              </div>
              <div className="mt-2.5 flex items-center gap-2">
                <a
                  href={authUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex-1 no-underline"
                >
                  <VoltButton size="md" variant="accent" className="w-full">
                    <span>前往 Google 完成授权</span>
                    <ExternalLink className="size-3.5" />
                  </VoltButton>
                </a>
                <VoltButton
                  size="md"
                  variant="secondary"
                  icon={copied ? <Check className="text-bull" /> : <Copy />}
                  onClick={() => void handleCopy()}
                >
                  {copied ? "已复制" : "复制"}
                </VoltButton>
              </div>
            </div>

            <div className="space-y-2">
              <label className="block font-mono text-[11px] font-bold text-text">
                STEP 2 · 粘贴 Google 回调页返回的授权码（或完整 URL）
              </label>
              <textarea
                rows={2}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="粘贴 authorization code 或 https://antigravity.google/oauth-callback?code=..."
                className={cn(
                  "w-full resize-none border border-border bg-surface px-3 py-2 font-mono text-[12px] text-text placeholder:text-text-3 focus:border-accent focus:outline-none",
                  boxRadius
                )}
              />
            </div>
          </div>
        )}
      </div>
    </ObsidianModal>
  );
}

/** Authentic VOLT/Cyber Settings Card for managing per-tenant Antigravity CLI OAuth */
export function AntigravityAuthCard() {
  const { data: status } = useAntigravityAuthStatus();
  const [open, setOpen] = useState(false);

  const authenticated = Boolean(status?.authenticated);
  const installed = Boolean(status?.installed);

  return (
    <>
      <div className="mx-auto mt-4 w-full max-w-[1360px] px-4 lg:px-6">
        <VoltCard voltBorder={!authenticated} className="px-4 py-3.5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <span
                className={cn(
                  "grid size-9 shrink-0 place-items-center rounded-[8px]",
                  authenticated ? "bg-bull-soft text-bull" : "bg-accent-soft text-accent-text"
                )}
              >
                <Terminal className="size-4" />
              </span>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-display text-[13.5px] font-bold text-text">
                    Antigravity CLI (`agy`) 租户授权
                  </span>
                  <span
                    className={cn(
                      "rounded-[5px] px-2 py-0.5 font-mono text-[10px] font-bold",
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

            <VoltButton
              size="sm"
              variant={authenticated ? "secondary" : "accent"}
              icon={<KeyRound />}
              onClick={() => setOpen(true)}
            >
              {authenticated ? "管理 / 解除授权" : "去授权 Antigravity CLI"}
            </VoltButton>
          </div>
        </VoltCard>
      </div>

      <AntigravityAuthModal open={open} onClose={() => setOpen(false)} />
    </>
  );
}

import { useEffect, useState } from "react";
import { ArrowUpRight, Loader2, ShieldCheck } from "lucide-react";
import { VoltButton } from "@/components/shell/VoltButton";
import { api, login } from "@/lib/api";

interface InvitePreview {
  valid: boolean;
  email: string;
  requires_email: boolean;
  role: string;
  invite_mode: "new_tenant" | "join_tenant";
  tenant_name: string;
}

/** Public page for accepting a tenant invite link (?invite_token=...). */
export function InviteAcceptPage({ token, onDone }: { token: string; onDone: (loggedIn?: boolean) => void }) {
  const [preview, setPreview] = useState<InvitePreview | null>(null);
  const [previewErr, setPreviewErr] = useState("");
  const [loadingPreview, setLoadingPreview] = useState(true);

  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  useEffect(() => {
    let active = true;
    setLoadingPreview(true);
    setPreviewErr("");
    api
      .get<InvitePreview>(`/auth/invites/preview?token=${encodeURIComponent(token)}`)
      .then((res) => {
        if (!active) return;
        setPreview(res);
        if (res.email) setEmail(res.email);
      })
      .catch((err) => {
        if (!active) return;
        setPreviewErr(err instanceof Error ? err.message : "邀请链接无效或已过期");
      })
      .finally(() => {
        if (active) setLoadingPreview(false);
      });
    return () => {
      active = false;
    };
  }, [token]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const cleanUser = username.trim();
      const cleanEmail = email.trim();
      await api.post("/auth/invites/accept", {
        token,
        username: cleanUser,
        email: cleanEmail || undefined,
        password,
      });
      // Auto-login immediately so the invited user enters the workspace in 1 step
      try {
        await login(cleanUser, password);
        onDone(true);
        return;
      } catch {
        setDone(true);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "注册失败，请检查邀请链接或用户名是否已存在");
    } finally {
      setBusy(false);
    }
  }

  const isIndependent = (preview?.invite_mode ?? "join_tenant") === "new_tenant";
  const needsEmail = preview ? preview.requires_email : true;

  return (
    <div className="flex min-h-screen items-center justify-center bg-bg px-6 py-10 text-text">
      <div className="w-full max-w-[420px]">
        <form onSubmit={submit} className="w-full rounded-[20px] border border-border bg-card p-7 shadow-elevated">
          <div className="mb-5 flex items-center gap-3">
            <span className="inline-flex size-10 items-center justify-center rounded-xl bg-accent-soft text-accent-text">
              <ArrowUpRight size={22} strokeWidth={2.5} />
            </span>
            <div>
              <div className="font-display text-[18px] font-bold tracking-tight text-text">AlphaLoop</div>
              <div className="font-mono text-[11px] uppercase tracking-[0.14em] text-text-3">
                {isIndependent ? "INVITE · CREATE WORKSPACE" : "INVITE · JOIN WORKSPACE"}
              </div>
            </div>
          </div>

          {loadingPreview ? (
            <div className="flex items-center justify-center gap-2 py-8 text-[13px] text-text-2">
              <Loader2 className="size-4 animate-spin text-accent-text" />
              正在验证邀请链接…
            </div>
          ) : previewErr ? (
            <>
              <div className="mb-5 rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-3 text-[13px] text-danger">
                {previewErr}
              </div>
              <VoltButton type="button" variant="secondary" size="md" className="w-full" onClick={() => onDone(false)}>
                返回登录页
              </VoltButton>
            </>
          ) : done ? (
            <>
              <p className="mb-5 text-[13.5px] leading-relaxed text-text-2">
                {isIndependent
                  ? "账号与独立工作空间已创建完成，现在可以直接登录使用。"
                  : "账号已创建并加入团队工作空间，现在可以登录使用。"}
              </p>
              <VoltButton type="button" variant="primary" size="md" className="w-full" onClick={() => onDone(false)}>
                去登录
              </VoltButton>
            </>
          ) : (
            <>
              {preview && (
                <div className="mb-4 flex items-start gap-2 rounded-xl border border-ok/30 bg-ok-soft px-3.5 py-2.5 text-[12px] text-ok">
                  <ShieldCheck className="mt-0.5 size-4 shrink-0" />
                  <div>
                    {isIndependent ? (
                      <span>
                        受邀注册 <strong>独立个人量化空间</strong>（数据、策略与 API 密钥完全独立隔离）
                      </span>
                    ) : (
                      <span>
                        受邀加入 <strong>{preview.tenant_name}</strong> 团队空间（角色：<code>{preview.role}</code>）
                      </span>
                    )}
                  </div>
                </div>
              )}

              <label className="mb-1.5 block text-xs font-medium text-text-2" htmlFor="invite-username">
                用户名
              </label>
              <input
                id="invite-username"
                autoComplete="username"
                placeholder="设置登录用户名"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="mb-3.5 w-full rounded-xl border border-border bg-surface px-3.5 py-2.5 text-[13.5px] text-text transition focus:border-accent"
              />

              <label className="mb-1.5 block text-xs font-medium text-text-2" htmlFor="invite-email">
                邮箱
              </label>
              <input
                id="invite-email"
                type="email"
                autoComplete="email"
                placeholder="you@example.com"
                disabled={!needsEmail && Boolean(preview?.email)}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="mb-3.5 w-full rounded-xl border border-border bg-surface px-3.5 py-2.5 text-[13.5px] text-text transition focus:border-accent disabled:opacity-65"
              />

              <label className="mb-1.5 block text-xs font-medium text-text-2" htmlFor="invite-password">
                设置密码（至少 6 位）
              </label>
              <input
                id="invite-password"
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mb-4 w-full rounded-xl border border-border bg-surface px-3.5 py-2.5 text-[13.5px] text-text transition focus:border-accent"
              />

              {error && (
                <div className="mb-4 rounded-xl border border-danger/30 bg-danger-soft px-3.5 py-2 text-[12px] text-danger">
                  {error}
                </div>
              )}

              <VoltButton
                type="submit"
                variant="primary"
                size="md"
                disabled={busy || username.trim().length < 2 || password.length < 6 || !email.trim()}
                className="w-full"
              >
                {busy && <Loader2 className="size-4 animate-spin" />}
                {isIndependent ? "完成注册并进入工作台 →" : "接受邀请并进入工作台 →"}
              </VoltButton>
            </>
          )}
        </form>
      </div>
    </div>
  );
}

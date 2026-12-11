import { AlertCircle, Bot, KeyRound, Lock, LogIn } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useWorkPilot } from "../context/WorkPilotContext";
import { ApiError } from "../services/apiClient";
import { Badge } from "./StatusBadge";

export function LoginScreen() {
  const { sessionInfo, loginWithPassword, startGoogleLogin } = useWorkPilot();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const googleReady = Boolean(sessionInfo?.google_oauth_configured);
  const passwordReady = Boolean(sessionInfo?.password_login_configured);

  const handlePasswordSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password) return;
    setSubmitting(true);
    setError(null);
    try {
      await loginWithPassword(email.trim(), password);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Sign-in failed."
      );
    } finally {
      setSubmitting(false);
    }
  };

  const handleGoogleSignIn = async () => {
    setError(null);
    setSubmitting(true);
    try {
      await startGoogleLogin();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Unable to initiate Google sign-in."
      );
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#0B0D12] px-4 py-12 text-slate-100">
      <div className="w-full max-w-md rounded-2xl border border-[#252C39] bg-[#121722] p-7 shadow-2xl">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#7C5CFF] text-white">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-semibold text-white">WorkPilot AI</h1>
            <p className="text-xs text-slate-400">
              Authenticated Workspace Control Plane
            </p>
          </div>
          <Badge tone="amber" className="ml-auto">
            {(sessionInfo?.environment ?? "development").toUpperCase()}
          </Badge>
        </div>

        <p className="mt-4 text-xs leading-relaxed text-slate-300">
          Sign in with your authorized Google Workspace owner account or configured owner credentials to access workflows, approvals, and encrypted integrations.
        </p>

        {error && (
          <div className="mt-4 flex items-start gap-2 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <span>{error}</span>
          </div>
        )}

        <div className="mt-5 space-y-4">
          <button
            type="button"
            disabled={!googleReady || submitting}
            onClick={() => void handleGoogleSignIn()}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#7C5CFF] px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-[#6D4AFF] disabled:cursor-not-allowed disabled:opacity-50"
          >
            <LogIn className="h-4 w-4" />
            {googleReady
              ? "Sign in with Google Workspace"
              : "Google Sign-In (NOT_CONFIGURED)"}
          </button>

          {!googleReady && (
            <p className="rounded-lg border border-amber-500/25 bg-amber-500/5 px-3 py-2 text-[11px] text-amber-200/90">
              Google OAuth is <strong className="font-mono">NOT_CONFIGURED</strong>. Set{" "}
              <code className="font-mono">GOOGLE_CLIENT_ID</code>,{" "}
              <code className="font-mono">GOOGLE_CLIENT_SECRET</code>, and{" "}
              <code className="font-mono">TOKEN_ENCRYPTION_KEY</code> in{" "}
              <code className="font-mono">backend/.env</code> (see{" "}
              <code className="font-mono">docs/CREDENTIAL_SETUP.md</code>).
            </p>
          )}

          {passwordReady && (
            <>
              <div className="relative flex items-center py-1">
                <div className="flex-grow border-t border-[#252C39]" />
                <span className="mx-3 text-[11px] text-slate-500">
                  or owner credentials
                </span>
                <div className="flex-grow border-t border-[#252C39]" />
              </div>

              <form onSubmit={(e) => void handlePasswordSubmit(e)} className="space-y-3">
                <div>
                  <label
                    htmlFor="owner-email"
                    className="block text-[11px] font-medium text-slate-300"
                  >
                    Owner Email
                  </label>
                  <input
                    id="owner-email"
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="owner@example.com"
                    className="mt-1 w-full rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-2 text-xs text-white placeholder-slate-500 focus:border-[#7C5CFF] focus:outline-none"
                  />
                </div>
                <div>
                  <label
                    htmlFor="owner-password"
                    className="block text-[11px] font-medium text-slate-300"
                  >
                    Owner Password
                  </label>
                  <input
                    id="owner-password"
                    type="password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-[#252C39] bg-[#0B0D12] px-3 py-2 text-xs text-white placeholder-slate-500 focus:border-[#7C5CFF] focus:outline-none"
                  />
                </div>
                <button
                  type="submit"
                  disabled={submitting}
                  className="flex w-full items-center justify-center gap-2 rounded-xl border border-[#252C39] bg-[#0B0D12] px-4 py-2 text-xs font-semibold text-slate-100 hover:border-[#343E50] disabled:opacity-50"
                >
                  <KeyRound className="h-3.5 w-3.5 text-[#22D3EE]" />
                  Sign In with Owner Credentials
                </button>
              </form>
            </>
          )}

          {!googleReady && !passwordReady && (
            <div className="flex items-start gap-2 rounded-xl border border-[#252C39] bg-[#0B0D12] p-3 text-[11px] text-slate-300">
              <Lock className="mt-0.5 h-4 w-4 shrink-0 text-[#22D3EE]" />
              <span>
                No interactive sign-in credentials are configured yet. Configure either Google OAuth credentials or <code className="font-mono">OWNER_EMAIL</code> + <code className="font-mono">OWNER_PASSWORD</code> in <code className="font-mono">backend/.env</code> and restart the backend.
              </span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

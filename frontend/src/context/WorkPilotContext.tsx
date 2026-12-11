import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type PropsWithChildren
} from "react";
import { ApiError, apiClient } from "../services/apiClient";
import {
  getSeededUserByRole,
  isDevRoleSwitcherEnabled,
  loadStoredDevUser,
  saveStoredDevRole,
  type DevUserIdentity
} from "../services/devAuth";
import type {
  AuthSessionResponse,
  HealthResponse,
  IntegrationsStatusResponse,
  UserRole
} from "../types/api";

export interface ToastNotice {
  id: string;
  tone: "info" | "success" | "warning" | "error";
  title: string;
  message?: string;
}

export type DensityPreference = "comfortable" | "compact";

interface WorkPilotContextValue {
  currentUser: DevUserIdentity;
  sessionInfo: AuthSessionResponse | null;
  sessionLoading: boolean;
  authenticated: boolean;
  devAuthEnabled: boolean;
  switchDevRole: (role: UserRole) => void;
  loginWithPassword: (email: string, password: string) => Promise<void>;
  startGoogleLogin: () => Promise<void>;
  logout: () => Promise<void>;
  health: HealthResponse | null;
  backendReachable: boolean;
  integrationsStatus: IntegrationsStatusResponse | null;
  pendingApprovalsCount: number;
  refreshGlobalStatus: () => Promise<void>;
  density: DensityPreference;
  setDensity: (density: DensityPreference) => void;
  toasts: ToastNotice[];
  pushToast: (toast: Omit<ToastNotice, "id">) => void;
  dismissToast: (id: string) => void;
}

const WorkPilotContext = createContext<WorkPilotContextValue | null>(null);

export function WorkPilotProvider({ children }: PropsWithChildren) {
  const buildDevFallback = isDevRoleSwitcherEnabled();
  const [sessionInfo, setSessionInfo] = useState<AuthSessionResponse | null>(null);
  const [sessionLoading, setSessionLoading] = useState<boolean>(true);
  const [authenticated, setAuthenticated] = useState<boolean>(false);

  const [currentUser, setCurrentUser] = useState<DevUserIdentity>(() =>
    buildDevFallback
      ? loadStoredDevUser()
      : {
          id: "",
          email: "",
          fullName: "Not signed in",
          role: "viewer",
          description: "Authenticated session required."
        }
  );
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [backendReachable, setBackendReachable] = useState<boolean>(true);
  const [integrationsStatus, setIntegrationsStatus] =
    useState<IntegrationsStatusResponse | null>(null);
  const [pendingApprovalsCount, setPendingApprovalsCount] = useState<number>(0);
  const [density, setDensity] = useState<DensityPreference>("comfortable");
  const [toasts, setToasts] = useState<ToastNotice[]>([]);

  const devAuthEnabled = Boolean(
    buildDevFallback &&
      sessionInfo?.local_dev_auth_enabled &&
      sessionInfo?.environment !== "production"
  );

  // Sync API client headers only when explicit backend local_dev_auth is active
  useEffect(() => {
    if (devAuthEnabled && currentUser.id) {
      apiClient.setAuthProvider(() => ({
        userId: currentUser.id,
        userRole: currentUser.role
      }));
    } else {
      apiClient.setAuthProvider(() => null);
    }
  }, [currentUser, devAuthEnabled]);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const pushToast = useCallback(
    (toast: Omit<ToastNotice, "id">) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      setToasts((prev) => [...prev, { ...toast, id }]);
      setTimeout(() => {
        dismissToast(id);
      }, 5000);
    },
    [dismissToast]
  );

  const applySessionPayload = useCallback((sess: AuthSessionResponse) => {
    setSessionInfo(sess);
    apiClient.setCsrfToken(sess.csrf_token);
    if (sess.authenticated && sess.user) {
      setAuthenticated(true);
      setCurrentUser({
        id: sess.user.id,
        email: sess.user.email,
        fullName: sess.user.full_name,
        role: sess.user.role,
        description: `Authenticated via ${sess.user.auth_mode}`
      });
    } else if (sess.local_dev_auth_enabled && sess.environment !== "production" && isDevRoleSwitcherEnabled()) {
      const stored = loadStoredDevUser();
      setAuthenticated(true);
      setCurrentUser(stored);
      apiClient.setAuthProvider(() => ({
        userId: stored.id,
        userRole: stored.role
      }));
    } else {
      setAuthenticated(false);
    }
  }, []);

  const refreshGlobalStatus = useCallback(async () => {
    try {
      const sess = await apiClient.getAuthSession();
      applySessionPayload(sess);

      const isSignedIn =
        sess.authenticated ||
        (sess.local_dev_auth_enabled &&
          sess.environment !== "production" &&
          isDevRoleSwitcherEnabled());

      if (!isSignedIn) {
        const healthRes = await apiClient.getHealth();
        setHealth(healthRes);
        setIntegrationsStatus(null);
        setPendingApprovalsCount(0);
        setBackendReachable(true);
        return;
      }

      const [healthRes, integrationsRes, approvalsRes] = await Promise.all([
        apiClient.getHealth(),
        apiClient.getIntegrationsStatus(),
        apiClient.listApprovals({ status: "PENDING", limit: 20 })
      ]);
      setHealth(healthRes);
      setIntegrationsStatus(integrationsRes);
      setPendingApprovalsCount(approvalsRes.total);
      setBackendReachable(true);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthenticated(false);
        setBackendReachable(true);
      } else {
        setBackendReachable(false);
      }
    } finally {
      setSessionLoading(false);
    }
  }, [applySessionPayload]);

  const loginWithPassword = useCallback(
    async (email: string, password: string) => {
      const sess = await apiClient.ownerLogin({ email, password });
      applySessionPayload(sess);
      await refreshGlobalStatus();
    },
    [applySessionPayload, refreshGlobalStatus]
  );

  const startGoogleLogin = useCallback(async () => {
    const res = await apiClient.startGoogleAuthLogin();
    window.location.assign(res.authorization_url);
  }, []);

  const logout = useCallback(async () => {
    try {
      await apiClient.logout();
    } finally {
      apiClient.setCsrfToken(null);
      setAuthenticated(false);
      setIntegrationsStatus(null);
      setPendingApprovalsCount(0);
      await refreshGlobalStatus();
    }
  }, [refreshGlobalStatus]);

  const switchDevRole = useCallback(
    (role: UserRole) => {
      if (!devAuthEnabled) {
        return;
      }
      const next = getSeededUserByRole(role);
      apiClient.setAuthProvider(() => ({
        userId: next.id,
        userRole: next.role
      }));
      setCurrentUser(next);
      saveStoredDevRole(role);
      pushToast({
        tone: "info",
        title: `Switched dev role to ${next.role}`,
        message: `${next.fullName} (${next.email})`
      });
      void refreshGlobalStatus();
    },
    [devAuthEnabled, pushToast, refreshGlobalStatus]
  );

  useEffect(() => {
    void refreshGlobalStatus();
  }, [refreshGlobalStatus]);

  const value = useMemo<WorkPilotContextValue>(
    () => ({
      currentUser,
      sessionInfo,
      sessionLoading,
      authenticated,
      devAuthEnabled,
      switchDevRole,
      loginWithPassword,
      startGoogleLogin,
      logout,
      health,
      backendReachable,
      integrationsStatus,
      pendingApprovalsCount,
      refreshGlobalStatus,
      density,
      setDensity,
      toasts,
      pushToast,
      dismissToast
    }),
    [
      currentUser,
      sessionInfo,
      sessionLoading,
      authenticated,
      devAuthEnabled,
      switchDevRole,
      loginWithPassword,
      startGoogleLogin,
      logout,
      health,
      backendReachable,
      integrationsStatus,
      pendingApprovalsCount,
      refreshGlobalStatus,
      density,
      toasts,
      pushToast,
      dismissToast
    ]
  );

  return (
    <WorkPilotContext.Provider value={value}>
      {children}
    </WorkPilotContext.Provider>
  );
}

export function useWorkPilot(): WorkPilotContextValue {
  const ctx = useContext(WorkPilotContext);
  if (!ctx) {
    throw new Error("useWorkPilot must be used within a WorkPilotProvider");
  }
  return ctx;
}

import type { UserRole } from "../types/api";

export interface DevUserIdentity {
  id: string;
  email: string;
  fullName: string;
  role: UserRole;
  description: string;
}

/**
 * Seeded local development users matching backend/app/db/session.py DEFAULT_SEED_USERS.
 * Used exclusively when local development header auth is enabled.
 */
export const SEEDED_DEV_USERS: readonly DevUserIdentity[] = [
  {
    id: "00000000-0000-4000-8000-000000000001",
    email: "viewer@workpilot.local",
    fullName: "Local Viewer",
    role: "viewer",
    description: "Read-only workspace inspection; cannot trigger runs, drafts, or approvals."
  },
  {
    id: "00000000-0000-4000-8000-000000000002",
    email: "operator@workpilot.local",
    fullName: "Alex Chen (Operator)",
    role: "operator",
    description: "Can launch AI workflows, read data, and create drafts; cannot approve sensitive writes."
  },
  {
    id: "00000000-0000-4000-8000-000000000003",
    email: "approver@workpilot.local",
    fullName: "Elena Vance (Approver)",
    role: "approver",
    description: "Authorized to review and approve/reject pending sensitive workspace actions."
  },
  {
    id: "00000000-0000-4000-8000-000000000004",
    email: "admin@workpilot.local",
    fullName: "WorkPilot Admin",
    role: "admin",
    description: "Full administrative access across runs, tools, approvals, and audit logs."
  }
];

const DEV_ROLE_STORAGE_KEY = "workpilot.dev.role";

export function isDevRoleSwitcherEnabled(): boolean {
  if (import.meta.env.VITE_ENABLE_DEV_AUTH === "true") {
    return true;
  }
  return Boolean(import.meta.env.DEV);
}

export function getSeededUserByRole(role: UserRole): DevUserIdentity {
  return (
    SEEDED_DEV_USERS.find((user) => user.role === role) ?? SEEDED_DEV_USERS[1]
  );
}

export function loadStoredDevUser(): DevUserIdentity {
  if (typeof window === "undefined") {
    return SEEDED_DEV_USERS[1];
  }
  const storedRole = window.localStorage.getItem(DEV_ROLE_STORAGE_KEY) as UserRole | null;
  if (storedRole) {
    return getSeededUserByRole(storedRole);
  }
  return SEEDED_DEV_USERS[1]; // Default: operator
}

export function saveStoredDevRole(role: UserRole): void {
  if (typeof window !== "undefined") {
    window.localStorage.setItem(DEV_ROLE_STORAGE_KEY, role);
  }
}

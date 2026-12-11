import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { LoadingState } from "./components/DataState";
import { LoginScreen } from "./components/LoginScreen";
import { WorkPilotProvider, useWorkPilot } from "./context/WorkPilotContext";
import { ApprovalsPage } from "./features/approvals/ApprovalsPage";
import { AuditLogsPage } from "./features/audit/AuditLogsPage";
import { OverviewPage } from "./features/overview/OverviewPage";
import { WorkflowRunsPage } from "./features/runs/WorkflowRunsPage";
import { SettingsPage } from "./features/settings/SettingsPage";
import { ToolsIntegrationsPage } from "./features/tools/ToolsIntegrationsPage";
import { AIWorkspacePage } from "./features/workspace/AIWorkspacePage";

function ProtectedControlPlane() {
  const { sessionLoading, authenticated } = useWorkPilot();

  if (sessionLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#0B0D12] p-6">
        <LoadingState label="Verifying authenticated WorkPilot session..." />
      </div>
    );
  }

  if (!authenticated) {
    return <LoginScreen />;
  }

  return (
    <AppShell>
      <Routes>
        <Route path="/" element={<OverviewPage />} />
        <Route path="/workspace" element={<AIWorkspacePage />} />
        <Route path="/runs" element={<WorkflowRunsPage />} />
        <Route path="/approvals" element={<ApprovalsPage />} />
        <Route path="/tools" element={<ToolsIntegrationsPage />} />
        <Route path="/audit" element={<AuditLogsPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppShell>
  );
}

export function AppRoutes() {
  return (
    <WorkPilotProvider>
      <ProtectedControlPlane />
    </WorkPilotProvider>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  );
}

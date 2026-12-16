import { Outlet } from "react-router-dom";
import { ReportAlertsProvider } from "../context/ReportAlerts";
import { TideActionsProvider } from "../context/TideActions";
import { Sidebar } from "./Sidebar";
import { TidePanel } from "./TidePanel";
import "./Layout.css";

export function Layout() {
  return (
    <ReportAlertsProvider>
      <TideActionsProvider>
        <div className="app-shell">
          <Sidebar />
          <main className="app-main">
            <Outlet />
          </main>
          <TidePanel />
        </div>
      </TideActionsProvider>
    </ReportAlertsProvider>
  );
}

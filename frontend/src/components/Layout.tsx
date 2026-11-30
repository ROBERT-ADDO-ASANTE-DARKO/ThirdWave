import { Outlet } from "react-router-dom";
import { ReportAlertsProvider } from "../context/ReportAlerts";
import { Sidebar } from "./Sidebar";
import "./Layout.css";

export function Layout() {
  return (
    <ReportAlertsProvider>
      <div className="app-shell">
        <Sidebar />
        <main className="app-main">
          <Outlet />
        </main>
      </div>
    </ReportAlertsProvider>
  );
}

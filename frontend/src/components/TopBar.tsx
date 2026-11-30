import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useReportAlerts } from "../context/ReportAlerts";
import { hazardLabel } from "./PendingQueue";
import { BellIcon, SearchIcon } from "./icons";
import "./TopBar.css";

interface SearchProps {
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
}

interface TopBarProps {
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  // Opt-in and page-owned: search filters whatever that page already has
  // loaded (see Reports Queue), never navigates elsewhere or queries the
  // backend on its own. Omitted entirely -- not shown disabled -- on a
  // page that doesn't implement filtering yet, so there's never a search
  // box that looks live but does nothing.
  search?: SearchProps;
}

function timeAgo(iso: string): string {
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

function NotificationBell() {
  const { unreadCount, recentReports, markAllRead } = useReportAlerts();
  const [open, setOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function onClickOutside(e: MouseEvent) {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener("mousedown", onClickOutside);
    return () => document.removeEventListener("mousedown", onClickOutside);
  }, [open]);

  function toggle() {
    const next = !open;
    setOpen(next);
    if (next) markAllRead();
  }

  return (
    <div className="topbar-bell-wrap" ref={wrapRef}>
      <button type="button" aria-label="Notifications" className="topbar-bell" onClick={toggle}>
        <BellIcon />
        {unreadCount > 0 && (
          <span className="topbar-bell-badge">{unreadCount > 9 ? "9+" : unreadCount}</span>
        )}
      </button>
      {open && (
        <div className="topbar-notif-panel">
          <div className="topbar-notif-head">New flood reports</div>
          {recentReports.length === 0 ? (
            <p className="topbar-notif-empty">No new reports yet -- this updates live as citizens submit them.</p>
          ) : (
            <ul className="topbar-notif-list">
              {recentReports.map((r) => (
                <li key={r.id}>
                  <Link to="/operations/reports-queue" className="topbar-notif-item" onClick={() => setOpen(false)}>
                    <span className="topbar-notif-hazard">{hazardLabel(r.hazard_type)}</span>
                    <span className="topbar-notif-location">{r.location_label ?? r.district ?? "Unknown location"}</span>
                    <span className="topbar-notif-time">{timeAgo(r.submitted_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <Link to="/operations/reports-queue" className="topbar-notif-footer-link" onClick={() => setOpen(false)}>
            View Reports Queue →
          </Link>
        </div>
      )}
    </div>
  );
}

export function TopBar({ title, subtitle, actions, search }: TopBarProps) {
  return (
    <header className="topbar">
      <div>
        <h1 className="topbar-title">{title}</h1>
        {subtitle && <p className="topbar-subtitle">{subtitle}</p>}
      </div>
      <div className="topbar-actions">
        {actions}
        {search && (
          <label className="topbar-search">
            <span className="topbar-search-icon">
              <SearchIcon />
            </span>
            <input
              type="search"
              placeholder={search.placeholder ?? "Search…"}
              aria-label="Search"
              value={search.value}
              onChange={(e) => search.onChange(e.target.value)}
            />
          </label>
        )}
        <NotificationBell />
      </div>
    </header>
  );
}

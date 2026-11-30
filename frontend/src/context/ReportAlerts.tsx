import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { fetchPendingReports } from "../api/incidents";
import type { PendingReport } from "../api/types";
import { playAlertSound } from "../notificationSound";

// Global "new flood report just came in" alert -- lives above react-router's
// <Outlet> (see Layout.tsx) so it keeps polling and remembers what it's
// already alerted on across page navigation, not just within one page's
// lifetime. TopBar's bell (re-instantiated fresh on every page, since each
// page renders its own <TopBar>) reads this via useReportAlerts() instead
// of owning any state itself.
//
// Polls GET /reports/pending (cheap: no clustering, no confidence scoring,
// no Claude vision calls -- see api/incidents.ts's REPORT_LIST_TIMEOUT_MS
// comment for why /reports/clusters is deliberately NOT what this polls).

const POLL_INTERVAL_MS = 15_000;
const MAX_RECENT = 20;

interface ReportAlertsValue {
  unreadCount: number;
  recentReports: PendingReport[];
  markAllRead: () => void;
}

const ReportAlertsContext = createContext<ReportAlertsValue | null>(null);

export function ReportAlertsProvider({ children }: { children: ReactNode }) {
  const [recentReports, setRecentReports] = useState<PendingReport[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const seenIds = useRef<Set<string> | null>(null); // null = first poll not done yet

  useEffect(() => {
    let cancelled = false;

    async function poll() {
      try {
        const pending = await fetchPendingReports();
        if (cancelled) return;

        if (seenIds.current === null) {
          // First poll this session: seed from whatever's already pending
          // rather than treating the existing backlog as "new" and
          // alerting on all of it at once.
          seenIds.current = new Set(pending.map((r) => r.id));
          return;
        }

        const freshlyArrived = pending.filter((r) => !seenIds.current!.has(r.id));
        if (freshlyArrived.length > 0) {
          seenIds.current = new Set(pending.map((r) => r.id));
          setRecentReports((prev) => [...freshlyArrived, ...prev].slice(0, MAX_RECENT));
          setUnreadCount((n) => n + freshlyArrived.length);
          playAlertSound();
        }
      } catch {
        // A failed poll just tries again next interval -- never surfaced
        // as a page-level error, since this runs silently in the background.
      }
    }

    poll();
    const handle = setInterval(poll, POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(handle);
    };
  }, []);

  const markAllRead = useCallback(() => setUnreadCount(0), []);

  return (
    <ReportAlertsContext.Provider value={{ unreadCount, recentReports, markAllRead }}>{children}</ReportAlertsContext.Provider>
  );
}

export function useReportAlerts(): ReportAlertsValue {
  const ctx = useContext(ReportAlertsContext);
  if (!ctx) throw new Error("useReportAlerts() must be used within a ReportAlertsProvider");
  return ctx;
}

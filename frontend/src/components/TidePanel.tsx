import { useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useTideChat } from "../hooks/useTideChat";
import { ChatThread } from "./ChatThread";
import { NavIcon } from "./icons";
import "./TidePanel.css";

// The floating, cross-screen Tide chat -- mounted once in Layout.tsx so
// it survives navigation (same "lives above <Outlet>" pattern as
// ReportAlertsProvider's notification bell) and can actually "control"
// whatever map/filter the page underneath it already owns, via
// TideActions.tsx's action bus. Hidden on /ai-assistant itself: that
// route renders the same conversation full-screen (AiAssistant.tsx,
// sharing this same useTideChat() state through localStorage), so
// showing both at once would just be two copies of one chat.
export function TidePanel() {
  const location = useLocation();
  const [open, setOpen] = useState(false);
  const [showGlossary, setShowGlossary] = useState(false);
  const chat = useTideChat();

  if (location.pathname === "/ai-assistant") return null;

  return (
    <div className="tide-panel-wrap">
      {open && (
        <div className="tide-panel">
          <div className="tide-panel-head">
            <span className="tide-panel-title">
              <NavIcon icon="assistant" color="#fff" size={14} /> Tide
            </span>
            <div className="tide-panel-head-actions">
              <button type="button" className="aa-topbar-button" onClick={() => setShowGlossary((v) => !v)}>
                {showGlossary ? "Hide glossary" : "Glossary"}
              </button>
              <button type="button" className="aa-topbar-button" onClick={chat.newChat} disabled={chat.messages.length === 0}>
                New chat
              </button>
              <Link to="/ai-assistant" className="aa-topbar-button" onClick={() => setOpen(false)}>
                Full screen
              </Link>
              <button type="button" className="tide-panel-close" aria-label="Close Tide" onClick={() => setOpen(false)}>
                ×
              </button>
            </div>
          </div>
          <div className="tide-panel-body">
            <ChatThread chat={chat} showGlossary={showGlossary} compact />
          </div>
        </div>
      )}
      <button type="button" className="tide-panel-fab" onClick={() => setOpen((v) => !v)} aria-label={open ? "Close Tide" : "Ask Tide"}>
        <NavIcon icon="assistant" color="#fff" size={22} />
      </button>
    </div>
  );
}

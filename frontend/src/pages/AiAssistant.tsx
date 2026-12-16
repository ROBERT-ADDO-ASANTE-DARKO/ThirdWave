import { useState } from "react";
import { ChatThread } from "../components/ChatThread";
import { TopBar } from "../components/TopBar";
import { useTideChat } from "../hooks/useTideChat";

// The full-screen view of Tide, for anyone who wants a large chat history
// view rather than the floating panel (TidePanel.tsx, mounted on every
// other screen) -- both share useTideChat()'s state (so it's one ongoing
// conversation either way) and ChatThread's rendering.

export function AiAssistant() {
  const chat = useTideChat();
  const [showGlossary, setShowGlossary] = useState(false);

  return (
    <>
      <TopBar
        title="AI Assistant"
        subtitle="Ask Tide about flood vulnerability in the pilot district and extended-coverage regions"
        actions={
          <div className="aa-topbar-actions">
            <button type="button" className="aa-topbar-button" onClick={() => setShowGlossary((v) => !v)}>
              {showGlossary ? "Hide glossary" : "Glossary"}
            </button>
            <button type="button" className="aa-topbar-button" onClick={chat.newChat} disabled={chat.messages.length === 0}>
              New chat
            </button>
          </div>
        }
      />
      <ChatThread chat={chat} showGlossary={showGlossary} />
    </>
  );
}

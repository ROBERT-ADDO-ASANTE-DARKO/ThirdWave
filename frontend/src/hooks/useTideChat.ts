import { useEffect, useState } from "react";
import { sendAssistantMessage } from "../api/assistant";
import type { AssistantMessage, AssistantToolCall } from "../api/types";
import { useTideActions } from "../context/TideActions";

// Shared chat state/logic behind both the full /ai-assistant page
// (AiAssistant.tsx) and the floating panel mounted on every other screen
// (TidePanel.tsx) -- one hook so the two hosts can't drift apart, and one
// localStorage key so it reads as a single ongoing conversation with Tide
// regardless of which UI you typed into. TidePanel hides itself on the
// /ai-assistant route (see that file) so the two are never both mounted
// at once, which would otherwise mean two independent copies of this
// state racing to write the same key.

export interface ChatMessage extends AssistantMessage {
  toolLog?: AssistantToolCall[];
}

const HISTORY_KEY = "thirdwave_tide_chat_history";

function loadHistory(): ChatMessage[] {
  try {
    const raw = localStorage.getItem(HISTORY_KEY);
    return raw ? (JSON.parse(raw) as ChatMessage[]) : [];
  } catch {
    return [];
  }
}

export function useTideChat() {
  const { dispatch } = useTideActions();
  const [messages, setMessages] = useState<ChatMessage[]>(loadHistory);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    try {
      if (messages.length > 0) localStorage.setItem(HISTORY_KEY, JSON.stringify(messages));
    } catch {
      // Persistence is a convenience, not critical -- ignore quota/availability errors.
    }
  }, [messages]);

  async function send(overrideText?: string) {
    const content = (overrideText ?? input).trim();
    if (!content || sending) return;
    const next: ChatMessage[] = [...messages, { role: "user", content }];
    setMessages(next);
    setInput("");
    setSending(true);
    setError(null);
    try {
      const res = await sendAssistantMessage(next.map((m) => ({ role: m.role, content: m.content })));
      if (res.error) {
        setError(res.error);
      } else {
        setMessages([...next, { role: "assistant", content: res.reply ?? "", toolLog: res.tool_log }]);
        res.actions?.forEach(dispatch);
      }
    } catch (err: unknown) {
      const e = err as { response?: { data?: { detail?: string } }; message?: string };
      setError(e?.response?.data?.detail ?? e?.message ?? "Could not reach the backend.");
    } finally {
      setSending(false);
    }
  }

  function newChat() {
    if (messages.length === 0) return;
    if (!window.confirm("Start a new chat? This clears your current conversation with Tide.")) return;
    setMessages([]);
    setError(null);
    try {
      localStorage.removeItem(HISTORY_KEY);
    } catch {
      // best-effort
    }
  }

  return { messages, input, setInput, sending, error, send, newChat };
}

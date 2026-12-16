import { api } from "./client";
import type { AssistantChatResponse, AssistantMessage } from "./types";

// A full tool-calling round trip (up to 6 rounds, each its own Claude call)
// can comfortably exceed the shared client's default 10s timeout.
const CHAT_TIMEOUT_MS = 60_000;

export async function sendAssistantMessage(messages: AssistantMessage[]): Promise<AssistantChatResponse> {
  const { data } = await api.post<AssistantChatResponse>(
    "/assistant/chat",
    // client: "dashboard" opts into ai_tools.py's DASHBOARD_ACTION_TOOLS
    // (navigate/filter/focus-map/overlay) -- this file is only used by the
    // React government dashboard, never the citizen app, so it's always on.
    { messages, client: "dashboard" },
    { timeout: CHAT_TIMEOUT_MS },
  );
  return data;
}

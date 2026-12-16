import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { useTideChat } from "../hooks/useTideChat";
import { NavIcon } from "./icons";
import { Card } from "./ui";
import "./ChatThread.css";

// The conversation UI shared by the full /ai-assistant page and the
// floating TidePanel -- lifted out of what used to be AiAssistant.tsx's
// own render so both hosts stay pixel-identical. Each host owns its own
// header (TopBar for the page, a compact drawer header for the panel)
// and passes down one shared useTideChat() instance.

export const EXAMPLE_QUESTIONS = [
  "What's the flood risk near Kwame Nkrumah Circle?",
  "Which zones should get drain maintenance priority?",
  "How many people live in high-risk zones?",
  "Compare Asuogyaman against the pilot district.",
  "What historical flood events have happened near Weija?",
];

export const GLOSSARY: { term: string; definition: string }[] = [
  {
    term: "Composite / vulnerability score",
    definition:
      "A single 0-100 number for a zone that blends several satellite and terrain layers into one flood-risk estimate -- the main number the assistant cites.",
  },
  {
    term: "SAR (radar water history)",
    definition:
      "Synthetic Aperture Radar -- a satellite (Sentinel-1) that detects standing water on the ground, even through cloud cover. Historical SAR water-occurrence is one input to the score.",
  },
  {
    term: "DEM (elevation)",
    definition:
      "Digital Elevation Model -- a map of ground height (Copernicus DEM) used to find low-lying terrain where water naturally collects.",
  },
  {
    term: "Land cover",
    definition: "What's physically on the ground (built-up, bare soil, vegetation, water), from the ESA WorldCover satellite dataset.",
  },
  {
    term: "Zone ID (e.g. grid_r12_c35)",
    definition: "An internal grid-cell label the risk engine uses for a small area of the pilot district or an extended-coverage region.",
  },
  {
    term: "Assembly",
    definition: "Ghana's term for a local government district (e.g. Weija Gbawe Municipal) -- the administrative area a zone falls within.",
  },
  {
    term: "Extended coverage",
    definition:
      "Ayawaso West, La-Nkwantanang-Madina, and the Lower Volta region are covered at reduced fidelity compared to the main pilot district -- the assistant flags this whenever it cites one.",
  },
  {
    term: "Contributing factors",
    definition: "The specific signals (e.g. 'near a waterway', 'low elevation') that pushed a particular zone's score up.",
  },
  {
    term: "Verified citizen report",
    definition:
      "A flood report submitted through the citizen app that an officer has reviewed and confirmed -- shown as live evidence alongside the computed score, not a replacement for it.",
  },
  {
    term: "Channel encroachment",
    definition:
      "How close buildings are to a drainage channel or waterway. A separate risk signal from the main score -- a building built right next to a channel can block water flow during heavy rain, something the score itself can't see.",
  },
];

function UserAvatar() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="#5C7384" strokeWidth={1.8} aria-hidden="true">
      <circle cx="12" cy="8" r="3.4" />
      <path d="M5 20C5 16 8 14 12 14C16 14 19 16 19 20" strokeLinecap="round" />
    </svg>
  );
}

interface ChatThreadProps {
  chat: ReturnType<typeof useTideChat>;
  showGlossary: boolean;
  compact?: boolean;
}

export function ChatThread({ chat, showGlossary, compact = false }: ChatThreadProps) {
  const { messages, input, setInput, sending, error, send } = chat;
  const [copiedIndex, setCopiedIndex] = useState<number | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, sending]);

  function copy(text: string, index: number) {
    navigator.clipboard
      ?.writeText(text)
      .then(() => {
        setCopiedIndex(index);
        setTimeout(() => setCopiedIndex((i) => (i === index ? null : i)), 1200);
      })
      .catch(() => {});
  }

  return (
    <>
      {showGlossary && (
        <Card>
          <h2 className="section-title">Terms Tide uses</h2>
          <dl className="aa-glossary">
            {GLOSSARY.map((g) => (
              <div className="aa-glossary-item" key={g.term}>
                <dt>{g.term}</dt>
                <dd>{g.definition}</dd>
              </div>
            ))}
          </dl>
        </Card>
      )}

      {error && (
        <Card>
          <p className="error-text">{error}</p>
        </Card>
      )}

      <Card className={compact ? "aa-panel aa-panel-compact" : "aa-panel"}>
        <div className="aa-messages" ref={scrollRef}>
          {messages.length === 0 ? (
            <div className="aa-empty">
              <div className="aa-avatar aa-avatar-lg">
                <NavIcon icon="assistant" color="#fff" size={24} />
              </div>
              <h2>Ask Tide</h2>
              <p>
                Answers are grounded in data already computed by the risk engine (SAR water occurrence, elevation,
                land cover, OSM buildings/waterways, WorldPop population, historical events) plus live
                officer-verified citizen reports -- this chat looks things up, it doesn't run new geospatial
                analysis or fetch live satellite imagery.
              </p>
              <span className="aa-try-label">Try asking</span>
              <div className="aa-examples">
                {EXAMPLE_QUESTIONS.map((q) => (
                  <button key={q} type="button" className="aa-example" onClick={() => send(q)}>
                    {q}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m, i) => (
              <div className="aa-row" key={i}>
                <div className={m.role === "assistant" ? "aa-avatar" : "aa-avatar aa-avatar-user"}>
                  {m.role === "assistant" ? <NavIcon icon="assistant" color="#fff" size={15} /> : <UserAvatar />}
                </div>
                <div className="aa-bubble">
                  <span className="aa-role-label">{m.role === "assistant" ? "Tide" : "You"}</span>
                  {m.role === "assistant" ? (
                    <div className="aa-markdown">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{m.content}</ReactMarkdown>
                    </div>
                  ) : (
                    <p className="aa-user-text">{m.content}</p>
                  )}

                  {m.toolLog && m.toolLog.length > 0 && (
                    <details className="aa-tool-log">
                      <summary>
                        🔧 {m.toolLog.length} tool call{m.toolLog.length === 1 ? "" : "s"} used
                      </summary>
                      {m.toolLog.map((call, j) => (
                        <div className="aa-tool-call" key={j}>
                          <code className="aa-tool-call-head">
                            {call.tool}({JSON.stringify(call.input)})
                          </code>
                          <pre className="aa-tool-call-result">{JSON.stringify(call.result, null, 2)}</pre>
                        </div>
                      ))}
                    </details>
                  )}

                  {m.role === "assistant" && (
                    <button type="button" className="aa-copy-button" onClick={() => copy(m.content, i)}>
                      {copiedIndex === i ? "Copied" : "Copy"}
                    </button>
                  )}
                </div>
              </div>
            ))
          )}
          {sending && <p className="aa-thinking">Tide is thinking…</p>}
        </div>

        <div className="aa-input-row">
          <input
            type="text"
            placeholder="Ask about flood risk in the pilot district..."
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && send()}
            disabled={sending}
          />
          <button type="button" onClick={() => send()} disabled={sending || !input.trim()}>
            Send
          </button>
        </div>
      </Card>
    </>
  );
}

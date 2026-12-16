import { createContext, useCallback, useContext, useEffect, useRef, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import type { TideAction } from "../api/types";

// Cross-page action bus so Tide's floating panel (TidePanel.tsx, mounted
// once in Layout.tsx) can drive whatever map/filter a page already owns,
// without that page's state having to live above the page itself. A
// map-bearing page registers a handler for the action type(s) it can
// service (useTideActionHandler, below) while it's mounted; dispatch()
// looks one up by the action's type, same idea as an event bus with one
// named channel per TideAction variant.

type Handler = (action: TideAction) => void;

interface TideActionsValue {
  registerHandler: (type: TideAction["type"], handler: Handler) => () => void;
  dispatch: (action: TideAction) => void;
}

const TideActionsContext = createContext<TideActionsValue | null>(null);

// Which screen a given action type needs to be handled on, so dispatch()
// can navigate there first when no handler is registered yet (i.e. the
// right page isn't mounted) -- the destination page's own registerHandler
// call then flushes the pending action once it mounts. Kept in sync with
// App.tsx's routes and each page's own useTideActionHandler call.
const ACTION_HOME_SCREEN: Partial<Record<TideAction["type"], string>> = {
  filter_by_district: "/operations/live-map",
  focus_map_on_assembly: "/operations/live-map",
  set_overlay_layer: "/planning/vulnerability",
};

export function TideActionsProvider({ children }: { children: ReactNode }) {
  const navigate = useNavigate();
  const handlers = useRef(new Map<TideAction["type"], Handler>());
  const pending = useRef<TideAction | null>(null);

  const registerHandler = useCallback((type: TideAction["type"], handler: Handler) => {
    handlers.current.set(type, handler);
    if (pending.current?.type === type) {
      const action = pending.current;
      pending.current = null;
      handler(action);
    }
    return () => {
      if (handlers.current.get(type) === handler) handlers.current.delete(type);
    };
  }, []);

  const dispatch = useCallback(
    (action: TideAction) => {
      if (action.type === "navigate_to_screen") {
        navigate(`/${action.path}`);
        return;
      }
      const handler = handlers.current.get(action.type);
      if (handler) {
        handler(action);
        return;
      }
      const home = ACTION_HOME_SCREEN[action.type];
      if (home) {
        pending.current = action;
        navigate(home);
      }
    },
    [navigate],
  );

  return <TideActionsContext.Provider value={{ registerHandler, dispatch }}>{children}</TideActionsContext.Provider>;
}

export function useTideActions(): TideActionsValue {
  const ctx = useContext(TideActionsContext);
  if (!ctx) throw new Error("useTideActions() must be used within a TideActionsProvider");
  return ctx;
}

// Convenience for a map/filter page: registers a handler for one action
// type for as long as the page is mounted. `handler` is read through a
// ref so passing a fresh inline function every render doesn't churn the
// registration (and doesn't risk double-flushing a pending action).
export function useTideActionHandler(type: TideAction["type"], handler: Handler) {
  const { registerHandler } = useTideActions();
  const handlerRef = useRef(handler);
  useEffect(() => {
    handlerRef.current = handler;
  });

  useEffect(() => registerHandler(type, (action) => handlerRef.current(action)), [registerHandler, type]);
}

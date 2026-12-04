/** Load data from the API, optionally refreshing it every few seconds. */

import { type DependencyList, useCallback, useEffect, useRef, useState } from "react";
import { isAbort } from "../api/client";

export interface Resource<T> {
  data: T | undefined;
  error: unknown;
  /** True until the first answer (or error) arrives. */
  loading: boolean;
  reload: () => void;
}

interface State<T> {
  data: T | undefined;
  error: unknown;
  loaded: boolean;
}

export function useResource<T>(
  load: (signal: AbortSignal) => Promise<T>,
  deps: DependencyList,
  pollMs?: number,
): Resource<T> {
  const [state, setState] = useState<State<T>>({ data: undefined, error: undefined, loaded: false });
  const [tick, setTick] = useState(0);
  const loadRef = useRef(load);
  useEffect(() => {
    loadRef.current = load;
  });

  useEffect(() => {
    const controller = new AbortController();
    loadRef.current(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setState({ data, error: undefined, loaded: true });
      },
      (error: unknown) => {
        if (!controller.signal.aborted && !isAbort(error)) {
          setState((previous) => ({ data: previous.data, error, loaded: true }));
        }
      },
    );
    return () => controller.abort();
    // `deps` are the caller's inputs (like useEffect); `tick` triggers refreshes.
  }, [...deps, tick]);

  useEffect(() => {
    if (!pollMs) return undefined;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") setTick((value) => value + 1);
    }, pollMs);
    return () => window.clearInterval(timer);
  }, [pollMs]);

  const reload = useCallback(() => setTick((value) => value + 1), []);
  return { data: state.data, error: state.error, loading: !state.loaded, reload };
}

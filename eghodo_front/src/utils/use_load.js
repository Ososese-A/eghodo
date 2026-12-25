import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "./api_action";

/** Loads one address, keeps the old answer on screen while reloading, and ignores late answers. */
export function useLoad(path) {
  const [state, setState] = useState({ data: null, error: "" });
  const latest = useRef(0);

  const load = useCallback(async () => {
    const number = ++latest.current;
    try {
      const { data } = await api(path);
      if (number === latest.current) setState({ data, error: "" });
    } catch (error) {
      if (number === latest.current) setState((old) => ({ ...old, error: error.message }));
    }
  }, [path]);

  useEffect(() => {
    load();
    return () => {
      latest.current += 1;
    };
  }, [load]);

  const setData = useCallback((change) => {
    latest.current += 1;
    setState((old) => ({ data: typeof change === "function" ? change(old.data) : change, error: "" }));
  }, []);
  return { ...state, load, setData };
}

/** Calls `action` again and again while `active` is true. */
export function useRepeat(action, active, everyMs = 2000) {
  useEffect(() => {
    if (!active) return undefined;
    const timer = setInterval(action, everyMs);
    return () => clearInterval(timer);
  }, [action, active, everyMs]);
}

/** Runs one thing at a time, such as a button press, and keeps what went wrong. */
export function useTask() {
  const [state, setState] = useState({ busy: false, error: "", fields: {} });
  const run = useCallback(async (action) => {
    setState({ busy: true, error: "", fields: {} });
    try {
      const result = await action();
      setState({ busy: false, error: "", fields: {} });
      return result;
    } catch (error) {
      const fields = error.fields || {};
      const message = Object.keys(fields).length ? "" : error.message;
      setState({ busy: false, error: message, fields });
      return undefined;
    }
  }, []);
  return { ...state, run };
}

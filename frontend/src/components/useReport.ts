import { useState } from "react";
import { errorMessage } from "../services/projects";

/** A report that is fetched when the user asks for it. */
export function useReport<T>() {
  const [state, setState] = useState<{ loading: boolean; data?: T; error?: string }>(
    { loading: false });

  async function load(request: () => Promise<T>) {
    setState({ loading: true });
    try {
      setState({ loading: false, data: await request() });
    } catch (failure) {
      setState({ loading: false, error: errorMessage(failure) });
    }
  }

  return { ...state, load };
}

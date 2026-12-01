import axios from "axios";
import type { HealthResponse } from "../types/health";

const client = axios.create({
  baseURL: "/api",
  timeout: 5000,
});

function isHealthResponse(data: unknown): data is HealthResponse {
  if (typeof data !== "object" || data === null) return false;
  const candidate = data as Record<string, unknown>;
  return (
    candidate.status === "ok" &&
    ["app_name", "version", "python_version", "timestamp"].every(
      (key) => typeof candidate[key] === "string",
    )
  );
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const { data } = await client.get<unknown>("/health", { signal });
  // TypeScript types vanish at runtime, so verify what the server really sent.
  if (!isHealthResponse(data)) {
    throw new Error("The server sent an unexpected response.");
  }
  return data;
}

/** Turn any request failure into a message a person can act on. */
export function describeError(error: unknown): string {
  if (axios.isAxiosError(error)) {
    if (error.response) {
      return `The backend request failed with HTTP ${error.response.status}. Check that the backend is running on port 8000.`;
    }
    return "No response from the server. Check that both servers are running.";
  }
  return error instanceof Error ? error.message : "Unknown error.";
}

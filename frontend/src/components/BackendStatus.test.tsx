import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as api from "../services/api";
import type { HealthResponse } from "../types/health";
import BackendStatus from "./BackendStatus";

const healthy: HealthResponse = {
  status: "ok",
  app_name: "CodeGraph AI",
  version: "0.1.0",
  python_version: "3.10.0",
  timestamp: "2026-01-01T00:00:00Z",
};

describe("BackendStatus", () => {
  it("shows a loading message while the request is pending", () => {
    vi.spyOn(api, "fetchHealth").mockReturnValue(new Promise(() => {}));

    render(<BackendStatus />);

    expect(screen.getByText("Checking backend…")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check again" })).toBeDisabled();
  });

  it("shows backend details when the check succeeds", async () => {
    vi.spyOn(api, "fetchHealth").mockResolvedValue(healthy);

    render(<BackendStatus />);

    expect(await screen.findByText(/Backend connected/)).toBeInTheDocument();
    expect(screen.getByText("3.10.0")).toBeInTheDocument();
  });

  it("shows an error and recovers when checked again", async () => {
    const spy = vi
      .spyOn(api, "fetchHealth")
      .mockRejectedValueOnce(new Error("Connection refused"))
      .mockResolvedValue(healthy);

    render(<BackendStatus />);

    expect(await screen.findByText("Connection refused")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Check again" }));

    expect(await screen.findByText(/Backend connected/)).toBeInTheDocument();
    expect(spy).toHaveBeenCalledTimes(2);
  });
});

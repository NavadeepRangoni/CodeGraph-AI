import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { api } from "../services/projects";
import SystemChecks from "./SystemChecks";

describe("SystemChecks", () => {
  it("shows what is missing and can check again", async () => {
    const load = vi.spyOn(api, "systemStatus").mockResolvedValue({
      version: "0.8.0", ready: false,
      checks: [{ name: "Language model", ready: false, detail: "Ollama is not running." }],
    });
    render(<SystemChecks />);

    expect(await screen.findByText("Ollama is not running.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Check" }));

    expect(await screen.findByText(/Language model/)).toBeInTheDocument();
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("explains a failed request", async () => {
    vi.spyOn(api, "systemStatus").mockRejectedValue(new Error("No response."));
    render(<SystemChecks />);

    expect(await screen.findByRole("alert")).toHaveTextContent("No response.");
  });
});

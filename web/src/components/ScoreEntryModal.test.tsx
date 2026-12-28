import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ScoreEntryModal } from "./ScoreEntryModal";
import type { ColumnView } from "../types";

const sampleColumn: ColumnView = {
  id: "col-1",
  name: "Mom",
  color: "#c6a6b0",
  members: [],
  total: 0,
  rank: 1,
  canEdit: true,
};

describe("ScoreEntryModal", () => {
  it("submits Golf rawScore and wentOut checkmark", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(
      <ScoreEntryModal
        preset="golf"
        roundLabel="Hole"
        roundNumber={1}
        column={sampleColumn}
        busy={false}
        onClose={vi.fn()}
        onSave={onSave}
      />,
    );

    fireEvent.change(screen.getByLabelText("Score value"), { target: { value: "6" } });
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "Save Score" }));

    expect(onSave).toHaveBeenCalledWith({
      round: 1,
      columnId: "col-1",
      rawScore: 6,
      wentOut: true,
    });
  });

  it("calculates and submits Hand & Foot Base + Card + Went out (+100)", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(
      <ScoreEntryModal
        preset="hand_and_foot"
        roundLabel="Round"
        roundNumber={2}
        column={sampleColumn}
        busy={false}
        onClose={vi.fn()}
        onSave={onSave}
      />,
    );

    fireEvent.change(screen.getByLabelText("Base score"), { target: { value: "500+300" } });
    fireEvent.change(screen.getByLabelText("Card score"), { target: { value: "420" } });
    fireEvent.click(screen.getByRole("checkbox"));

    // 800 + 420 + 100 = 1,320
    expect(screen.getByText("1,320")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Save Score" }));
    expect(onSave).toHaveBeenCalledWith({
      round: 2,
      columnId: "col-1",
      baseScore: 800,
      cardScore: 420,
      wentOut: true,
    });
  });

  it("exposes Shot the Moon shortcut in Hearts", () => {
    const onShootMoon = vi.fn().mockResolvedValue(undefined);
    render(
      <ScoreEntryModal
        preset="hearts"
        roundLabel="Hand"
        roundNumber={1}
        column={sampleColumn}
        canShootMoon={true}
        busy={false}
        onClose={vi.fn()}
        onSave={vi.fn()}
        onShootMoon={onShootMoon}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: /Shot the Moon/i }));
    expect(onShootMoon).toHaveBeenCalledTimes(1);
  });

  it("shows active Golf +10 penalty context and starts negative Hand & Foot entries cleanly without a custom numpad", () => {
    const { unmount } = render(
      <ScoreEntryModal
        preset="golf"
        roundLabel="Hole"
        roundNumber={1}
        column={sampleColumn}
        existing={{ rawScore: 8, wentOut: true, golfSetPenalty: 10, value: 18 }}
        busy={false}
        onClose={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    expect(screen.getByText(/Raw 8 \+ 10 set penalty/i)).toBeTruthy();
    expect(screen.queryByLabelText("Number pad")).toBeNull();
    unmount();

    render(
      <ScoreEntryModal
        preset="hand_and_foot"
        roundLabel="Round"
        roundNumber={1}
        column={sampleColumn}
        busy={false}
        onClose={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Subtract operator" }));
    expect((screen.getByLabelText("Base score") as HTMLInputElement).value).toBe("-");
  });

  it("displays mutation errors returned by onSave and onShootMoon inside the modal", async () => {
    const onSave = vi.fn().mockRejectedValue(new Error("Host has locked score editing."));
    const onShootMoon = vi.fn().mockRejectedValue(new Error("Moon locked."));

    render(
      <ScoreEntryModal
        preset="hearts"
        roundLabel="Hand"
        roundNumber={1}
        column={sampleColumn}
        canShootMoon={true}
        busy={false}
        onClose={vi.fn()}
        onSave={onSave}
        onShootMoon={onShootMoon}
      />,
    );

    fireEvent.change(screen.getByLabelText("Score value"), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Score" }));
    expect((await screen.findByRole("alert")).textContent).toContain(
      "Host has locked score editing.",
    );

    fireEvent.click(screen.getByRole("button", { name: /Shot the Moon/i }));
    expect((await screen.findByRole("alert")).textContent).toContain("Moon locked.");
  });

  it("preserves trailing +/- and lone '-' expressions when tapping quick chips", () => {
    const { unmount } = render(
      <ScoreEntryModal
        preset="hand_and_foot"
        roundLabel="Round"
        roundNumber={1}
        column={sampleColumn}
        busy={false}
        onClose={vi.fn()}
        onSave={vi.fn()}
      />,
    );

    const baseInput = screen.getByLabelText("Base score") as HTMLInputElement;

    // 500 -> tap "+" ("500+") -> tap "+300" => "800"
    fireEvent.change(baseInput, { target: { value: "500" } });
    fireEvent.click(screen.getByRole("button", { name: "Add operator" }));
    expect(baseInput.value).toBe("500+");
    fireEvent.click(screen.getByRole("button", { name: "+300" }));
    expect(baseInput.value).toBe("800");

    // 800 -> tap "−" ("800-") -> tap "+300" => "500"
    fireEvent.click(screen.getByRole("button", { name: "Subtract operator" }));
    expect(baseInput.value).toBe("800-");
    fireEvent.click(screen.getByRole("button", { name: "+300" }));
    expect(baseInput.value).toBe("500");

    // 500 -> tap "−" ("500-") -> tap "-100" => "400"
    fireEvent.click(screen.getByRole("button", { name: "Subtract operator" }));
    expect(baseInput.value).toBe("500-");
    fireEvent.click(screen.getByRole("button", { name: "-100" }));
    expect(baseInput.value).toBe("400");

    // Clear to empty -> tap "−" ("-") -> tap "+50" => "-50"
    fireEvent.change(baseInput, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Subtract operator" }));
    expect(baseInput.value).toBe("-");
    fireEvent.click(screen.getByRole("button", { name: "+50" }));
    expect(baseInput.value).toBe("-50");
    unmount();

    // Standard / Golf modal: lone "-" + "+5" => "-5", and "10+" + "+5" => "15"
    render(
      <ScoreEntryModal
        preset="golf"
        roundLabel="Hole"
        roundNumber={1}
        column={sampleColumn}
        busy={false}
        onClose={vi.fn()}
        onSave={vi.fn()}
      />,
    );
    const scoreInput = screen.getByLabelText("Score value") as HTMLInputElement;
    fireEvent.click(screen.getByRole("button", { name: "Subtract operator" }));
    expect(scoreInput.value).toBe("-");
    fireEvent.click(screen.getByRole("button", { name: "+5" }));
    expect(scoreInput.value).toBe("-5");

    fireEvent.change(scoreInput, { target: { value: "10" } });
    fireEvent.click(screen.getByRole("button", { name: "Add operator" }));
    expect(scoreInput.value).toBe("10+");
    fireEvent.click(screen.getByRole("button", { name: "+5" }));
    expect(scoreInput.value).toBe("15");

    fireEvent.click(screen.getByRole("button", { name: "Subtract operator" }));
    expect(scoreInput.value).toBe("15-");
    fireEvent.click(screen.getByRole("button", { name: "+5" }));
    expect(scoreInput.value).toBe("10");
  });
});

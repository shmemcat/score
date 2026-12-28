import React, { useEffect, useState } from "react";
import type { ColumnView, PresetId, RoundScoreEntry } from "../types";
import { evaluateScoreExpression } from "../lib/expression";

interface ScoreEntryModalProps {
  preset: PresetId;
  roundLabel: string;
  roundNumber: number;
  column: ColumnView;
  existing?: RoundScoreEntry;
  canShootMoon?: boolean;
  busy: boolean;
  onClose: () => void;
  onSave: (payload: Record<string, unknown>) => Promise<void>;
  onShootMoon?: () => Promise<void>;
}

export function ScoreEntryModal({
  preset,
  roundLabel,
  roundNumber,
  column,
  existing,
  canShootMoon,
  busy,
  onClose,
  onSave,
  onShootMoon,
}: ScoreEntryModalProps) {
  // Standard / Golf / Hearts expression state
  const initialNumber =
    preset === "golf"
      ? existing?.rawScore !== undefined
        ? String(existing.rawScore)
        : ""
      : existing?.value !== undefined
        ? String(existing.value)
        : "";

  const [expr, setExpr] = useState(initialNumber);
  const [wentOut, setWentOut] = useState(Boolean(existing?.wentOut));

  // Hand & Foot fields
  const [baseExpr, setBaseExpr] = useState(
    existing?.baseScore !== undefined ? String(existing.baseScore) : "0",
  );
  const [cardExpr, setCardExpr] = useState(
    existing?.cardScore !== undefined ? String(existing.cardScore) : "",
  );
  const [activeHfField, setActiveHfField] = useState<"base" | "card">("base");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        onClose();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  const parsedValue = evaluateScoreExpression(expr);
  const parsedBase = baseExpr.trim() === "" ? 0 : evaluateScoreExpression(baseExpr);
  const parsedCard = cardExpr.trim() === "" ? 0 : evaluateScoreExpression(cardExpr);
  const hfTotal =
    parsedBase !== null && parsedCard !== null
      ? parsedBase + parsedCard + (wentOut ? 100 : 0)
      : null;

  function applyOperatorKey(current: string, key: "+" | "-"): string {
    if (!current || current === "0") return key === "-" ? "-" : "";
    if (current === "-") return key === "-" ? "-" : "";
    if (current.endsWith("+") || current.endsWith("-")) {
      return current.slice(0, -1) + key;
    }
    return current + key;
  }

  function handleOperatorTap(key: "+" | "-") {
    setError(null);
    if (preset === "hand_and_foot") {
      if (activeHfField === "base") {
        setBaseExpr((prev) => applyOperatorKey(prev, key));
      } else {
        setCardExpr((prev) => applyOperatorKey(prev, key));
      }
      return;
    }
    setExpr((prev) => applyOperatorKey(prev, key));
  }

  function applyQuickDelta(prev: string, delta: number): string {
    const trimmed = prev.replace(/\s+/g, "");
    if (!trimmed || trimmed === "+") return String(delta);
    if (trimmed === "-") return String(delta > 0 ? -delta : delta);
    if (trimmed.endsWith("+") || trimmed.endsWith("-")) {
      const op = trimmed.slice(-1);
      const prefixVal = evaluateScoreExpression(trimmed.slice(0, -1));
      if (prefixVal !== null) {
        return String(op === "-" ? prefixVal - Math.abs(delta) : prefixVal + delta);
      }
    }
    const cur = evaluateScoreExpression(trimmed);
    if (cur === null) return String(delta);
    return String(cur + delta);
  }

  function addQuickDelta(delta: number) {
    setError(null);
    if (preset === "hand_and_foot") {
      const setter = activeHfField === "base" ? setBaseExpr : setCardExpr;
      setter((prev) => applyQuickDelta(prev, delta));
      return;
    }
    setExpr((prev) => applyQuickDelta(prev, delta));
  }

  async function runSave(payload: Record<string, unknown>) {
    try {
      await onSave(payload);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed. Please try again.");
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);

    if (preset === "hand_and_foot") {
      if (parsedBase === null || parsedCard === null) {
        setError("Enter valid whole numbers (or math like 500+300) for Base and Card scores.");
        return;
      }
      await runSave({
        round: roundNumber,
        columnId: column.id,
        baseScore: parsedBase,
        cardScore: parsedCard,
        wentOut,
      });
      return;
    }

    if (parsedValue === null) {
      setError("Enter a whole number (or math like 15+10).");
      return;
    }

    if (preset === "golf") {
      await runSave({
        round: roundNumber,
        columnId: column.id,
        rawScore: parsedValue,
        wentOut,
      });
      return;
    }

    await runSave({
      round: roundNumber,
      columnId: column.id,
      value: parsedValue,
    });
  }

  async function handleClear() {
    setError(null);
    await runSave({
      round: roundNumber,
      columnId: column.id,
      clear: true,
    });
  }

  async function handleShootMoon() {
    if (!onShootMoon) return;
    setError(null);
    try {
      await onShootMoon();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed. Please try again.");
    }
  }

  const quickChips =
    preset === "hand_and_foot"
      ? [50, 100, 300, 500, -100]
      : preset === "hearts"
        ? [0, 1, 5, 13]
        : [-5, -1, 1, 5, 10];

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={`Enter score for ${column.name}, ${roundLabel} ${roundNumber}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card score-entry-modal">
        <div className="modal-header">
          <div>
            <span className="modal-kicker">
              {roundLabel} {roundNumber}
            </span>
            <h2 className="modal-title">
              <span className="color-dot" style={{ background: column.color }} />
              {column.name}
            </h2>
          </div>
          <button
            type="button"
            className="icon-close-btn"
            onClick={onClose}
            aria-label="Close score entry"
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          {preset === "hand_and_foot" ? (
            <div className="hf-entry-group">
              <div className="hf-field-row">
                <label
                  className={`hf-field${activeHfField === "base" ? " is-active" : ""}`}
                  onClick={() => setActiveHfField("base")}
                >
                  <span>Base score</span>
                  <input
                    type="text"
                    inputMode="numeric"
                    enterKeyHint="done"
                    value={baseExpr}
                    onFocus={() => setActiveHfField("base")}
                    onChange={(e) => setBaseExpr(e.target.value)}
                    placeholder="0"
                    aria-label="Base score"
                    autoFocus
                  />
                </label>
                <label
                  className={`hf-field${activeHfField === "card" ? " is-active" : ""}`}
                  onClick={() => setActiveHfField("card")}
                >
                  <span>Card score</span>
                  <input
                    type="text"
                    inputMode="numeric"
                    enterKeyHint="done"
                    value={cardExpr}
                    onFocus={() => setActiveHfField("card")}
                    onChange={(e) => setCardExpr(e.target.value)}
                    placeholder="0"
                    aria-label="Card score"
                  />
                </label>
              </div>

              <label className="smart-checkbox">
                <input
                  type="checkbox"
                  checked={wentOut}
                  onChange={(e) => setWentOut(e.target.checked)}
                />
                <span>
                  <strong>Went out</strong>
                  <small>Automatically adds +100 points</small>
                </span>
              </label>

              <div className="hf-total-preview">
                <span>Round total</span>
                <strong>{hfTotal !== null ? hfTotal.toLocaleString() : "—"}</strong>
              </div>
            </div>
          ) : (
            <div className="expr-display-wrap">
              <input
                type="text"
                inputMode="numeric"
                enterKeyHint="done"
                className="expr-input"
                value={expr}
                onChange={(e) => {
                  setError(null);
                  setExpr(e.target.value);
                }}
                placeholder="0"
                aria-label="Score value"
                autoFocus
              />
              {expr.includes("+") || (expr.lastIndexOf("-") > 0) ? (
                <div className="expr-preview">
                  = {parsedValue !== null ? parsedValue : "?"}
                </div>
              ) : null}

              {preset === "golf" ? (
                <>
                  {existing?.golfSetPenalty ? (
                    <div className="golf-penalty-note">
                      Raw {existing.rawScore} + {existing.golfSetPenalty} set penalty ={" "}
                      <strong>{existing.value}</strong> (tied or beaten on this hole)
                    </div>
                  ) : null}
                  <label className="smart-checkbox">
                    <input
                      type="checkbox"
                      checked={wentOut}
                      onChange={(e) => setWentOut(e.target.checked)}
                    />
                    <span>
                      <strong>Went out</strong>
                      <small>Auto-adds +10 if anyone ties or beats this hole score</small>
                    </span>
                  </label>
                </>
              ) : null}
            </div>
          )}

          <div className="quick-chips" aria-label="Quick score adjustments">
            {quickChips.map((chip) => (
              <button
                key={chip}
                type="button"
                className="chip-btn"
                onClick={() =>
                  preset === "hearts" && chip === 0
                    ? setExpr("0")
                    : addQuickDelta(chip)
                }
              >
                {chip > 0 ? `+${chip}` : chip === 0 ? "0" : chip}
              </button>
            ))}
            <button
              type="button"
              className="chip-btn"
              onClick={() => handleOperatorTap("+")}
              aria-label="Add operator"
            >
              +
            </button>
            <button
              type="button"
              className="chip-btn"
              onClick={() => handleOperatorTap("-")}
              aria-label="Subtract operator"
            >
              −
            </button>
          </div>

          {preset === "hearts" && canShootMoon && onShootMoon ? (
            <button
              type="button"
              className="btn btn-secondary btn-full moon-btn"
              disabled={busy}
              onClick={() => void handleShootMoon()}
            >
              Shot the Moon (0 for {column.name}, +26 for everyone else)
            </button>
          ) : null}

          {error ? (
            <p className="form-error" role="alert">
              {error}
            </p>
          ) : null}

          <div className="modal-actions">
            {existing ? (
              <button
                type="button"
                className="btn btn-ghost-danger"
                disabled={busy}
                onClick={() => void handleClear()}
              >
                Clear
              </button>
            ) : (
              <button type="button" className="btn btn-ghost" onClick={onClose}>
                Cancel
              </button>
            )}
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Saving…" : "Save Score"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

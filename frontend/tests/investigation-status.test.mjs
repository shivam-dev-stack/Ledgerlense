import assert from "node:assert/strict";
import test from "node:test";

import {
  canGenerateInvestigationReport,
  getInvestigationStatusPresentation,
} from "../src/lib/investigation-status.mjs";

test("presents every backend investigation status without implying verification", () => {
  const expectedLabels = new Map([
    ["running", "Running"],
    ["completed_with_evidence", "Completed with evidence"],
    [
      "completed_insufficient_evidence",
      "Completed with insufficient evidence",
    ],
    ["partially_investigated", "Partially investigated"],
    ["failed", "Failed"],
    ["completed", "Completed (legacy status)"],
  ]);

  for (const [status, label] of expectedLabels) {
    const presentation = getInvestigationStatusPresentation(status);
    assert.equal(presentation.label, label);
    assert.ok(presentation.description.length > 0);
    assert.doesNotMatch(presentation.description, /discrepancy verified/i);
  }
});

test("only completed workflow outcomes can open a persisted report", () => {
  assert.equal(canGenerateInvestigationReport("completed_with_evidence"), true);
  assert.equal(
    canGenerateInvestigationReport("completed_insufficient_evidence"),
    true,
  );
  assert.equal(canGenerateInvestigationReport("completed"), true);
  assert.equal(canGenerateInvestigationReport("partially_investigated"), false);
  assert.equal(canGenerateInvestigationReport("failed"), false);
  assert.equal(canGenerateInvestigationReport("running"), false);
});

test("unknown statuses are not presented as successful", () => {
  assert.equal(
    getInvestigationStatusPresentation("unexpected").label,
    "Unknown status",
  );
});

import { expect, test } from "vitest";

import { cents, dollars } from "./money";

test("an amount reads as dollars", () => {
  expect(dollars(1250)).toBe("$12.50");
  expect(dollars(-5)).toBe("-$0.05");
});

test("dollars read back as cents", () => {
  expect(cents("$12.50")).toBe(1250);
});

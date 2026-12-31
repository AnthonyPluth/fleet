import { expect, test } from "vitest";

import { missing, total } from "./shelf";

test("the total counts each item", () => {
  expect(total([{ name: "mug", cents: 1250, count: 2 }, { name: "lamp", cents: 4000, count: 1 }])).toBe(6500);
});

test("an item with none left is missing", () => {
  expect(missing([{ name: "mug", cents: 1250, count: 0 }, { name: "lamp", cents: 4000, count: 1 }])).toEqual(["mug"]);
});

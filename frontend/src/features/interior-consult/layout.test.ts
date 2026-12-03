import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { checkBedroomPlan, type BedroomPlan } from "./layout";

interface Case {
  name: string;
  wanted: number | null;
  plan: BedroomPlan;
  status: string;
  passage_mm: number;
  reasons: string[];
}

const file = new URL("../../../../data/fixtures/interior_layout_cases.json", import.meta.url);
const { cases } = JSON.parse(readFileSync(file, "utf-8")) as { cases: Case[] };

describe("서버와 같은 배치 규칙", () => {
  it.each(cases.map((item) => [item.name, item] as const))("%s", (_, item) => {
    const { status, passage_mm, reasons } = item;
    expect(checkBedroomPlan(item.plan, item.wanted)).toEqual({ status, passage_mm, reasons });
  });
});

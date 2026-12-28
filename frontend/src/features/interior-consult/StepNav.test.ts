import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import snapshot from "./data/interiorSnapshot.json";
import { initialState, reducer, type ConsultAction, type ConsultState } from "./state";
import { BackStepButton, StepNav } from "./StepNav";
import { previousStep, stepHint, stepMode } from "./stepModes";
import type { Product } from "./types";

const products = snapshot as Product[];
const product = (sku: string) => products.find((item) => item.sku === sku)!;
const run = (actions: ConsultAction[], from: ConsultState = initialState()) =>
  actions.reduce(reducer, from);

const ready: ConsultAction[] = [
  { type: "ROOM", size: { width: 3000, depth: 4000 } },
  { type: "BUY", role: "bed", on: true },
  { type: "BUY", role: "desk", on: true },
];
const picked: ConsultAction[] = [
  ...ready,
  { type: "PICK", product: product("00228705") },
  { type: "PICK", product: product("19621919") },
];
const nav = (state: ConsultState) =>
  renderToStaticMarkup(createElement(StepNav, { state, dispatch: () => undefined }));
const back = (state: ConsultState) =>
  renderToStaticMarkup(createElement(BackStepButton, { state, dispatch: () => undefined }));

describe("가구 상담 단계 줄", () => {
  it("처음에는 방만 열려 있고 나머지는 막혀 있다", () => {
    const start = initialState();
    expect(stepMode(start, "room")).toBe("current");
    expect(stepMode(start, "pick")).toBe("locked");
    expect(stepMode(start, "place")).toBe("locked");
    expect(stepMode(start, "quote")).toBe("locked");
  });

  it("막힌 단계에는 왜 막혔는지를 단계별로 말한다", () => {
    const start = initialState();
    expect(stepHint(start, "pick")).toBe("방의 가로와 세로를 적으면 열려요.");
    const measured = run([{ type: "ROOM", size: { width: 3000, depth: 4000 } }]);
    expect(stepHint(measured, "pick")).toBe("살 가구를 하나 이상 정하면 열려요.");
    expect(stepHint(measured, "place")).toBe("가구를 하나 이상 정하면 열려요.");
    expect(stepHint(measured, "quote")).toBe("고른 가구가 하나 이상 있으면 열려요.");
  });

  it("지난 단계는 done, 아직 안 간 열린 단계는 open 이다", () => {
    const picking = run([...ready, { type: "GO", step: "pick" }]);
    expect(stepMode(picking, "room")).toBe("done");
    expect(stepMode(picking, "pick")).toBe("current");
    expect(stepMode(picking, "quote")).toBe("locked");
    const placing = run([...picked, { type: "GO", step: "place" }]);
    expect(placing.step).toBe("place");
    expect(stepMode(placing, "room")).toBe("done");
    expect(stepMode(placing, "pick")).toBe("done");
    expect(stepMode(placing, "place")).toBe("current");
    const returned = run([{ type: "GO", step: "room" }], placing);
    expect(stepMode(returned, "pick")).toBe("open");
    expect(stepMode(returned, "place")).toBe("open");
  });

  it("돌아갈 수 있는 단계의 설명은 고른 내용이 남는다고 알려 준다", () => {
    const picking = run([...ready, { type: "GO", step: "pick" }]);
    expect(stepHint(picking, "room")).toBe(
      "방 단계로 돌아가 고칠 수 있어요. 고른 내용은 그대로 남아요.",
    );
    expect(stepHint(picking, "pick")).toBe("지금 보고 있는 가구 단계예요.");
  });

  it("이전 단계는 열 수 있는 가장 가까운 앞 단계다", () => {
    expect(previousStep(initialState())).toBeNull();
    expect(previousStep(run([...ready, { type: "GO", step: "pick" }]))).toBe("room");
    const quoting = run([...picked, { type: "GO", step: "quote" }]);
    expect(quoting.step).toBe("quote");
    expect(previousStep(quoting)).toBe("place");
  });

  it("지난 단계가 없으면 안내 문구를 그리지 않는다", () => {
    const html = nav(initialState());
    expect(html).toContain('data-state="current"');
    expect(html).toContain('data-state="locked"');
    expect(html).not.toContain("ic-journey-note");
  });

  it("지난 단계가 있으면 누르면 돌아간다는 안내를 글자로 둔다", () => {
    const html = nav(run([...ready, { type: "GO", step: "pick" }]));
    expect(html).toContain('data-state="done"');
    expect(html).toContain("처음부터 다시 하지 않아도 되고");
    expect(html).toContain('title="방 단계로 돌아가 고칠 수 있어요. 고른 내용은 그대로 남아요."');
  });

  it("막힌 단계 단추만 비활성이고, 지금 단계에만 aria-current 가 붙는다", () => {
    const html = nav(run([...ready, { type: "GO", step: "pick" }]));
    const buttons = html.match(/<button[^>]*>/g) ?? [];
    expect(buttons).toHaveLength(4);
    expect(buttons.filter((tag) => tag.includes("disabled"))).toHaveLength(
      buttons.filter((tag) => tag.includes('data-state="locked"')).length,
    );
    expect(buttons.filter((tag) => tag.includes('aria-current="step"'))).toHaveLength(1);
  });
});

describe("이전 단계 단추", () => {
  it("첫 단계에는 그리지 않는다", () => {
    expect(back(initialState())).toBe("");
  });

  it("앞 단계가 있으면 이름이 이전 단계인 단추를 그린다", () => {
    const html = back(run([...ready, { type: "GO", step: "pick" }]));
    expect(html).toContain('aria-label="이전 단계"');
    expect(html).toContain('title="방 단계로 돌아가요. 고른 내용은 그대로 남아요."');
    expect(html).toContain("이전 단계</span>");
  });
});

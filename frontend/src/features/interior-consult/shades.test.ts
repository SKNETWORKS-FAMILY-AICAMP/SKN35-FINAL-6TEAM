import { describe, expect, it } from "vitest";
import snapshot from "./data/interiorSnapshot.json";
import { shadesOf, tonesOf } from "./shades";

describe("상품 색 이름 읽기", () => {
  it("두 색이 섞인 이름은 틀 색과 둘째 색으로 나눈다", () => {
    const [frame, top] = tonesOf("white white stained oak effect");
    expect(frame.rgb).toEqual([243, 241, 235]);
    expect(top.rgb).not.toEqual(frame.rgb);
    expect(tonesOf("white light beige")[1].rgb).toEqual([228, 216, 196]);
    expect(tonesOf("grey beige dark brown stained oak effect").map((s) => s.rgb)).toEqual([
      [188, 178, 162],
      [96, 68, 48],
    ]);
  });

  it("광택과 거울은 마감으로 남기고, 상품 이름 같은 낱말은 건너뛴다", () => {
    expect(tonesOf("high gloss white mirror glass").map((s) => s.finish)).toEqual([
      "gloss",
      "mirror",
    ]);
    expect(shadesOf("tallmyra medium grey")).toEqual([{ rgb: [140, 144, 147] }]);
    expect(shadesOf("grey green afjaell medium firm")).toEqual([{ rgb: [128, 144, 130] }]);
  });

  it("한 색뿐이면 둘째 색도 같고, 모르는 이름은 밝은 기본색이다", () => {
    const [a, b] = tonesOf("dark grey double sided dark grey");
    expect(a).toEqual(b);
    expect(tonesOf("fonnes")[0].rgb).toEqual([228, 222, 210]);
  });

  it("예시 상품의 색 이름은 모두 한 색 이상 읽힌다", () => {
    for (const { color } of snapshot as { color: string }[])
      expect(shadesOf(color).length, color).toBeGreaterThan(0);
  });
});

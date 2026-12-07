import { describe, expect, it } from "vitest";
import { namedParts, numberedLine, partPick, partsNamedIn, type PartPick } from "./partPick";
import type { Candidate } from "./types";

/** 시험 표를 짧게 쓰려고 결과를 한 줄로 줄입니다. */
const show = (pick: PartPick | null) =>
  pick &&
  [
    pick.kind,
    pick.order,
    pick.category && `@${pick.category}`,
    pick.names.length && `[${pick.names.join(" ")}]`,
    !pick.taking && "(가리키기만)",
  ]
    .filter(Boolean)
    .join(" ");

describe("부품을 고르는 말", () => {
  it.each([
    ["추천으로 할게", "recommended"],
    ["추천으로", "recommended"],
    ["추천으로 담아 줘", "recommended"],
    ["추천대로 해 주세요", "recommended"],
    ["추천 제품으로 담아 줘", "recommended"],
    ["추천 제품 담아 줘", "recommended"],
    ["추천하는 걸로 할게요", "recommended"],
    ["추천해 준 걸로 할게", "recommended"],
    ["추천한 제품으로 할게요", "recommended"],
    ["CPU는 추천으로 할게", "recommended @cpu"],
    ["그래픽카드 추천으로 담아 줘", "recommended @gpu"],
    ["알아서 골라 줘", "recommended"],
    ["알아서 해 주세요", "recommended"],
    ["남은 건 추천대로 담아 줘", "rest"],
    ["남은 건 다 추천으로 골라 줘", "rest"],
    ["나머지는 추천대로", "rest"],
    ["나머지 알아서 골라 줘", "rest"],
    ["나머지는 다 알아서 해 주세요", "rest"],
    ["전부 추천으로 해 줘", "rest"],
    ["다 추천대로 담아 줘", "rest"],
    ["끝까지 추천으로 골라 줘", "rest"],
    ["3번", "number 3 (가리키기만)"],
    ["3번으로 할게", "number 3"],
    ["3번이요", "number 3"],
    ["삼 번으로 할게요", "number 3"],
    ["3번 담아 줘", "number 3"],
    ["3번 제품 담아 주세요", "number 3"],
    ["그래픽카드는 3번으로 할게", "number 3 @gpu"],
    ["2번째 거로 할게", "nth 2"],
    ["첫 번째 거", "nth 1 (가리키기만)"],
    ["첫 번째로 할게요", "nth 1"],
    ["두 번째", "nth 2 (가리키기만)"],
    ["두 번째 걸로 담아 줘", "nth 2"],
    ["세번째꺼로 할게", "nth 3"],
    ["마지막 거로 할게", "nth -1"],
    ["맨 위에 있는 걸로 담아 줘", "nth 1"],
    ["그걸로 할게", "that"],
    ["그걸로 해 줘", "that"],
    ["이걸로 담아 주세요", "that"],
    ["그거로 할게요", "that"],
    ["이거요", "that"],
    ["그 제품으로 담아 줘", "that"],
    ["방금 말한 걸로 할게", "that"],
    ["좋아 그걸로 하자", "that"],
    ["네 그걸로 담아 주세요", "that"],
    ["제일 싼 걸로 담아 줘", "cheapest"],
    ["가장 저렴한 제품으로 할게요", "cheapest"],
    ["최저가로 해 줘", "cheapest"],
    ["RTX 5070 제일 싼 걸로 해 줘", "cheapest [rtx 5070]"],
    ["그대로 둘게", "keep (가리키기만)"],
    ["원래 걸로 할게", "keep"],
    ["안 바꿀래", "keep (가리키기만)"],
    ["그대로 할게", "keep"],
    ["라이젠 7 8700F로 할게", "named [ryzen 7 8700f]"],
    ["라이젠 7으로 할게", "named [ryzen 7]"],
    ["i5 14600K로 담아 줘", "named [i5 14600k]"],
    ["인텔 i5-14400F 담아 줘", "named [intel i5 14400f]"],
    ["엠에스아이 걸로 할게", "named [msi]"],
    ["지포스 5070으로 담아 주세요", "named [geforce 5070]"],
    ["7700XT 애즈락으로 할게", "named [7700xt asrock]"],
    ["화이트로 할게", "named [white]"],
    ["1테라짜리로 할게", "named [1000 gb]"],
    ["64기가로 할게", "named [64 gb]"],
    ["750와트로 담아 줘", "named [750 w]"],
    ["추천해 줘", "suggest (가리키기만)"],
    ["추천 좀", "suggest (가리키기만)"],
    ["추천 뭐야", "suggest (가리키기만)"],
    ["추천 제품이 뭐예요", "suggest"],
    ["뭐 추천해요", "suggest"],
    ["CPU 추천해 줘", "suggest @cpu (가리키기만)"],
    ["다음 부품 추천해 줘", "suggest (가리키기만)"],
    ["추천 제품 보여 줘", "suggest (가리키기만)"],
    ["다른 거 보여 줘", "others (가리키기만)"],
    ["다른 거 있어?", "others (가리키기만)"],
    ["다른 후보 보여 주세요", "others"],
    ["딴 거 없어요?", "others"],
    ["다른 걸로 할래", "others (가리키기만)"],
    ["다른 거 추천해 줘", "others (가리키기만)"],
    ["이전 단계로 가 줘", "back (가리키기만)"],
    ["뒤로 가 줘", "back (가리키기만)"],
    ["이전으로 돌아갈래요", "back"],
    ["그만", "stop"],
    ["멈춰 줘", "stop"],
    ["잠깐만요", "stop"],
    ["그만해", "stop"],
    ["네", "yes"],
    ["아니요", "no"],
    ["담아 주세요", "that"],
    ["네 담아 줘", "that"],
    ["CPU 담아 줘", "that @cpu"],
    ["3번 말고 5번으로 할게", "number 5"],
    ["추천 말고 두 번째로 할게", "nth 2"],
    ["QHD 144로 할게", "named [qhd 144]"],
    ["다른 CPU 보여 줘", "others @cpu (가리키기만)"],
    ["응 그럼 3번", "number 3 (가리키기만)"],
    ["램은 64기가로 하고 싶어", "named @ram [64 gb]"],
    ["다시 찾아 주세요", "again"],
    ["다시 시도해 줘", "again (가리키기만)"],
    ["다시 만들어 줘", "again (가리키기만)"],
    ["한 번 더 찾아 줘", "again (가리키기만)"],
    ["재시도", "again (가리키기만)"],
    ["이대로 확정할게", "approve (가리키기만)"],
    ["확정해 줘", "approve (가리키기만)"],
    ["승인할게요", "approve"],
    ["견적 승인해 주세요", "approve"],
    ["이걸로 결제할게요", "approve"],
    ["이걸로 살게요", "that"],
    ["주문할게요", "approve"],
    ["남은 건 추천대로 담아 주세요", "rest"],
    ["그대로 둘게요", "keep"],
    ["2번으로 할게요", "number 2"],
    ["그럼 담아 줘", "that"],
    ["네 담아 주세요", "that"],
    ["해 줘", "that"],
    ["이대로 할게요", "keep"],
    ["이대로 진행해 줘", "approve (가리키기만)"],
    ["그대로 가자", "keep"],
    ["두 번째 걸로", "nth 2"],
    ["남은 건 추천대로 다 골라 줘", "rest"],
  ])("%s → %s", (text, expected) => expect(show(partPick(text))).toBe(expected));

  it.each([
    "추천으로 하면 얼마야?",
    "추천대로 하면 안 돼?",
    "두 번째로 비싼 게 뭐야?",
    "이걸로 배그 돌아가?",
    "그걸로 할까 말까",
    "마지막으로 하나만 물어볼게",
    "추천 이유가 뭐예요?",
    "왜 추천해요?",
    "3번은 왜 비싸요?",
    "3번이랑 5번 차이가 뭐야",
    "3번 어때요",
    "이거 중고예요?",
    "제일 싼 게 뭐야",
    "더 싼 걸로 해 줘",
    "조용한 걸로 추천해 줘",
    "화이트 있어요?",
    "인텔이 좋아요 AMD가 좋아요?",
    "이번에는 좀 싸게 해 줘",
    "한 번 더 말해 줘",
    "다시 말해 줘",
    "배그 144프레임 나와요?",
    "남은 예산 얼마야",
    "지금까지 얼마야",
    "견적 내 줘",
    "CPU를 바꾸고 싶어",
    "메인보드 다시 골라 줘",
    "예산을 더 쓰고 싶어요",
    "보증 기간은요",
    "고마워요",
    "안녕하세요",
    "결제는 어떻게 해요",
    "구매하면 언제 와요",
    "이대로 시작해 줘",
  ])("묻는 말과 다른 부탁은 상담 직원에게 보낸다: %s", (text) => expect(partPick(text)).toBeNull());
});

const product = (name: string, brand = name.split(" ")[0]) =>
  ({ part: { name, brand, source_key: name } }) as unknown as Candidate;
const POWER = [
  product("Corsair RM750e (2025) · 750 W"),
  product("Montech TITAN GOLD 850W · 850 W"),
  product("Corsair RM850e (2025) · 850 W"),
];
const CPUS = [
  product("Intel Core i5-14600K"),
  product("Intel Core i5-14600KF"),
  product("AMD Ryzen 7 8700F"),
];
const names = (list: Candidate[]) => list.map(({ part }) => part.name);

describe("제품 이름 찾기", () => {
  it("말한 조각이 모두 들어 있는 후보를 고르고, 글자가 똑같은 모델을 앞세운다", () => {
    expect(names(namedParts(CPUS, ["14600k"]))).toEqual(["Intel Core i5-14600K"]);
    expect(names(namedParts(POWER, ["850", "w"]))).toEqual([
      "Montech TITAN GOLD 850W · 850 W",
      "Corsair RM850e (2025) · 850 W",
    ]);
    expect(namedParts(CPUS, ["9800x3d"])).toEqual([]);
  });

  it("상담 답에 나온 제품을 말한 순서대로 찾는다", () => {
    const answer = "8700F가 게임에서 조금 빠르고, 14600K는 작업용으로 낫습니다.";
    expect(names(partsNamedIn(answer, CPUS))).toEqual([
      "AMD Ryzen 7 8700F",
      "Intel Core i5-14600K",
    ]);
  });

  it("상담 답이 따로 매긴 번호의 줄을 읽는다", () => {
    const answer = "두 가지를 추천해요.\n1. Corsair RM850e (2025)\n2) Montech TITAN GOLD 850W";
    expect(numberedLine(answer, 2)).toBe("Montech TITAN GOLD 850W");
    expect(numberedLine(answer, -1)).toBe("Montech TITAN GOLD 850W");
    expect(numberedLine("번호 없는 답", 1)).toBeUndefined();
  });
});

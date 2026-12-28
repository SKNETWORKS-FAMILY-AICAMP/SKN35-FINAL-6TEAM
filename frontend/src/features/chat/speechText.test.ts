import { describe, expect, it } from "vitest";
import { sinoNumber, toSpoken, type ReadingEntry } from "./speechText";

// 백엔드 domains 사전의 일부. 실제 사전은 음성 경로가 내려 줍니다.
const DICT: ReadingEntry[] = [
  { text: "RTX", spoken: "알티엑스", prefix: true },
  { text: "RX", spoken: "알엑스", prefix: true },
  { text: "GeForce", spoken: "지포스" },
  { text: "Ti", spoken: "티아이" },
  { text: "XT", spoken: "엑스티" },
  { text: "Ryzen 7", spoken: "라이젠 세븐" },
  { text: "Ryzen", spoken: "라이젠" },
  { text: "Core Ultra 7", spoken: "코어 울트라 세븐" },
  { text: "i5", spoken: "아이파이브" },
  { text: "X3D", spoken: "엑스쓰리디" },
  { text: "DDR5", spoken: "디디알 파이브" },
  { text: "GDDR6X", spoken: "지디디알 식스엑스" },
  { text: "GDDR6", spoken: "지디디알 식스" },
  { text: "M.2", spoken: "엠닷투" },
  { text: "NVMe", spoken: "엔브이엠이" },
  { text: "SSD", spoken: "에스에스디" },
  { text: "PCIe", spoken: "피씨아이이" },
  { text: "80 PLUS", spoken: "팔십 플러스" },
  { text: "Gold", spoken: "골드" },
  { text: "Titanium", spoken: "티타늄" },
  { text: "4K", spoken: "포케이" },
  { text: "QHD", spoken: "큐에이치디" },
  { text: "Micro-ATX", spoken: "마이크로 에이티엑스" },
  { text: "ATX", spoken: "에이티엑스" },
  { text: "Wi-Fi", spoken: "와이파이" },
  { text: "HDMI", spoken: "에이치디엠아이" },
  { text: "SUPER", spoken: "슈퍼" },
  // 하드웨어 단위도 같은 사전으로 받습니다(reading.py _UNITS).
  { text: "GB/s", spoken: "기가바이트 퍼 세컨드", unit: true },
  { text: "MB/s", spoken: "메가바이트 퍼 세컨드", unit: true },
  { text: "GbE", spoken: "기가비트 이더넷", unit: true },
  { text: "fps", spoken: "프레임", unit: true },
];

const say = (text: string) => toSpoken(text, DICT);

describe("sinoNumber", () => {
  it.each([
    [0, "영"],
    [1, "일"],
    [10, "십"],
    [11, "십일"],
    [100, "백"],
    [1500, "천오백"],
    [10_000, "만"],
    [11_000, "만 천"],
    [1_800_000, "백팔십만"],
    [100_000_000, "일억"],
    [120_000_000, "일억 이천만"],
    [2025, "이천이십오"],
  ])("%d → %s", (value, spoken) => {
    expect(sinoNumber(value)).toBe(spoken);
  });
});

describe("toSpoken", () => {
  it.each([
    // 상품 이름과 모델 번호
    ["RTX 5070 Ti 를 추천해요.", "알티엑스 오공칠공 티아이 를 추천해요."],
    ["RTX4090 이면 충분해요.", "알티엑스 사공구공 이면 충분해요."],
    ["RTX 4060Ti 도 있어요.", "알티엑스 사공육공 티아이 도 있어요."],
    ["RX 9070 XT", "알엑스 구공칠공 엑스티"],
    ["GeForce RTX 5080", "지포스 알티엑스 오공팔공"],
    ["Ryzen 7 9800X3D", "라이젠 세븐 구팔공공 엑스쓰리디"],
    ["i5-14600K 가 좋아요.", "아이파이브 일사육공공 케이 가 좋아요."],
    ["Core Ultra 7 265K", "코어 울트라 세븐 이육오 케이"],
    ["B650 보드", "비 육오공 보드"],
    ["PCIe 4.0 x16 슬롯", "피씨아이이 사 점 영 엑스 십육 슬롯"],
    ["DDR5-6000 32GB", "디디알 파이브 육천 삼십이 기가"],
    ["GDDR6X 메모리", "지디디알 식스엑스 메모리"],
    ["M.2 NVMe SSD 1TB", "엠닷투 엔브이엠이 에스에스디 일 테라"],
    ["80 PLUS Gold 850W", "팔십 플러스 골드 팔백오십 와트"],
    ["Titanium 등급", "티타늄 등급"],
    ["4K 와 QHD", "포케이 와 큐에이치디"],
    // 같은 숫자라도 모델 번호가 아니면 한자어
    ["RTX 5070 Ti / 5070원", "알티엑스 오공칠공 티아이 오천칠십 원"],
    ["2025년에 나왔어요.", "이천이십오 년에 나왔어요."],
    ["1500 정도면 돼요.", "천오백 정도면 돼요."],
    // 돈
    ["총 1,800,000원입니다.", "총 백팔십만 원입니다."],
    ["180만 원이에요.", "백팔십만 원이에요."],
    ["1억 2천만 원", "일억 이천만 원"],
    ["1.2만 원 차이", "만 이천 원 차이"],
    ["3천 원", "삼천 원"],
    // 범위는 단위를 양쪽에
    ["5~10만 원 차이", "오만 원에서 십만 원 차이"],
    ["80~90만 원", "팔십만 원에서 구십만 원"],
    ["2~3개 정도", "두 개에서 세 개 정도"],
    ["60~144Hz", "육십 헤르츠에서 백사십사 헤르츠"],
    ["10-20만 원", "십만 원에서 이십만 원"],
    // 다음 말의 첫 글자 '원'은 돈 단위가 아닙니다.
    ["2~3개 원하시면", "두 개에서 세 개 원하시면"],
    ["5~10만 원이에요.", "오만 원에서 십만 원이에요."],
    // 고유어 수사와 그 경계
    ["2개 있어요.", "두 개 있어요."],
    ["1개만", "한 개만"],
    ["3시에 와요.", "세 시에 와요."],
    ["24시간 운영", "스물네 시간 운영"],
    ["2번째 슬롯", "두 번째 슬롯"],
    ["20개", "스무 개"],
    ["2대", "두 대"],
    ["20대 게이머", "이십 대 게이머"],
    ["12개월 보증", "십이 개월 보증"],
    ["2번 슬롯", "이 번 슬롯"],
    ["15시", "십오 시"],
    // 날짜
    ["6월 10일", "유월 십 일"],
    ["10월에", "시월에"],
    // 단위, 소수, 부호
    ["3.05GHz", "삼 점 영오 기가헤르츠"],
    ["144Hz 모니터", "백사십사 헤르츠 모니터"],
    ["성능이 10% 올라요.", "성능이 십 퍼센트 올라요."],
    ["-5% 차이", "마이너스 오 퍼센트 차이"],
    ["온도는 70℃ 안쪽", "온도는 칠십 도 안쪽"],
    ["120mm 팬", "백이십 밀리 팬"],
    // 약어와 기호
    ["PC 와 USB", "피씨 와 유에스비"],
    ["CPU·GPU", "씨피유, 지피유"],
    // 검토에서 나온 경우
    ["PC 10대 견적", "피씨 열 대 견적"],
    ["10대 사용자", "십 대 사용자"],
    ["예산 90-110만 원", "예산 구십만 원에서 백십만 원"],
    ["온도 -5도, 할인 -10%", "온도 마이너스 오 도, 할인 마이너스 십 퍼센트"],
    ["월 7.9만 원 × 12개월, 총 94.8만 원", "월 칠만 구천 원 곱하기 십이 개월, 총 구십사만 팔천 원"],
    ["2.5GbE 랜", "이 점 오 기가비트 이더넷 랜"],
    ["32GB(16GB×2)", "삼십이 기가(십육 기가 곱하기 이)"],
    ["80+ Gold", "팔십 플러스 골드"],
    ["RTX 4060 Ti SUPER", "알티엑스 사공육공 티아이 슈퍼"],
    ["Micro-ATX 보드와 Wi-Fi", "마이크로 에이티엑스 보드와 와이파이"],
    ["HDMI 2.1", "에이치디엠아이 이 점 일"],
    // 조사는 붙여 둡니다
    ["CPU는 좋아요.", "씨피유는 좋아요."],
    ["14600K가 빨라요.", "일사육공공 케이가 빨라요."],
    ["RTX 5070을 추천해요.", "알티엑스 오공칠공을 추천해요."],
  ])("%s", (text, spoken) => {
    expect(say(text)).toBe(spoken);
  });

  it("works without a dictionary using general rules only", () => {
    expect(toSpoken("850W 파워, 1,800,000원")).toBe("팔백오십 와트 파워, 백팔십만 원");
    expect(toSpoken("RTX 5070")).toBe("알티엑스 오천칠십");
  });

  it("is deterministic so prefetch and playback use the same text", () => {
    const text = "RTX 5070 Ti 는 90만 원대예요.";
    expect(say(text)).toBe(say(text));
  });

  it("leaves Korean sentences without numbers or Latin alone", () => {
    expect(say("네, 잠시만요.")).toBe("네, 잠시만요.");
  });
});

describe("toSpoken: 모델 번호와 조사", () => {
  it.each([
    // 앞에 RTX 가 없어도 Ti 앞 네 자리 수는 모델 번호로 읽습니다.
    ["5070 Ti가 나아요.", "오공칠공 티아이가 나아요."],
    // 번호 바로 뒤가 쉼표나 마침표여도 모델 번호입니다.
    ["RTX 5080, RTX 5070 Ti 중에요.", "알티엑스 오공팔공, 알티엑스 오공칠공 티아이 중에요."],
    ["추천은 RTX 5070.", "추천은 알티엑스 오공칠공."],
    // 수 뒤 조사는 붙입니다. 띄우면 "오 점 삼 이"(5.32)로 들립니다.
    ["블루투스 5.3이 들어가요.", "블루투스 오 점 삼이 들어가요."],
    ["2번 슬롯", "이 번 슬롯"],
    ["읽기 7,000MB/s 정도", "읽기 칠천 메가바이트 퍼 세컨드 정도"],
    // 세 자리 와트 수는 모델 번호가 아닙니다.
    ["850 Gold 파워", "팔백오십 골드 파워"],
  ])("%s", (text, spoken) => {
    expect(say(text)).toBe(spoken);
  });
});

describe("toSpoken: 단위와 조사", () => {
  it.each([
    // 단위를 말로 바꾸면 받침이 생겨 뒤 조사가 달라집니다.
    ["144FPS로 맞출게요.", "백사십사 프레임으로 맞출게요."],
    ["60fps를 목표로 해요.", "육십 프레임을 목표로 해요."],
    ["60fps는 나와요.", "육십 프레임은 나와요."],
    ["120fps가 넘어요.", "백이십 프레임이 넘어요."],
    ["60fps와 144fps", "육십 프레임과 백사십사 프레임"],
    ["60~80fps로도 충분해요.", "육십 프레임에서 팔십 프레임으로도 충분해요."],
    // ㄹ 받침 뒤의 "로"와 받침 없는 단위는 그대로 둡니다.
    ["소음은 30dB로 조용해요.", "소음은 삼십 데시벨로 조용해요."],
    ["850W로 충분해요.", "팔백오십 와트로 충분해요."],
    // 조사가 아닌 말은 건드리지 않습니다.
    ["60fps가능해요.", "육십 프레임가능해요."],
  ])("%s", (text, spoken) => {
    expect(say(text)).toBe(spoken);
  });

  it("서버 음성(keepNames)에서도 맞춘다", () => {
    expect(toSpoken("QHD 144FPS로 하려면요.", DICT, { keepNames: true })).toBe(
      "QHD 백사십사 프레임으로 하려면요.",
    );
  });
});

describe("toSpoken: 도메인 단위", () => {
  // 인테리어 시험용 프로필. 실제 상품 데이터가 아니라, 엔진을 고치지 않고 사전만으로 도메인을 더할 수 있는지 보는 값입니다.
  const INTERIOR: ReadingEntry[] = [
    { text: "m", spoken: "미터", unit: true },
    { text: "㎡", spoken: "제곱미터", unit: true },
    { text: "평", spoken: "평", unit: true },
    { text: "kg", spoken: "킬로그램", unit: true },
    { text: "L", spoken: "리터", unit: true },
    { text: "MDF", spoken: "엠디에프" },
  ];
  const interior = (text: string, keepNames = false) => toSpoken(text, INTERIOR, { keepNames });

  it.each([
    ["폭 1.5m 소파", "폭 일 점 오 미터 소파"],
    ["120×60cm 책상", "백이십 곱하기 육십 센티 책상"],
    ["거실 3평, 침실 12㎡", "거실 삼 평, 침실 십이 제곱미터"],
    ["2~3평 원룸", "이 평에서 삼 평 원룸"],
    ["25kg까지 버텨요.", "이십오 킬로그램까지 버텨요."],
    ["MDF 상판, 수납 40L", "엠디에프 상판, 수납 사십 리터"],
    // 공통 단위는 도메인과 상관없이 읽습니다.
    ["예산 150만 원, 조명 12W", "예산 백오십만 원, 조명 십이 와트"],
  ])("%s", (text, spoken) => {
    expect(interior(text)).toBe(spoken);
  });

  it("서버 음성(keepNames)에서도 도메인 단위를 읽는다", () => {
    expect(interior("폭 1.5m, 수납 40L", true)).toBe("폭 일 점 오 미터, 수납 사십 리터");
  });

  it("도메인 단위는 그 도메인 사전이 있을 때만 읽는다", () => {
    expect(say("폭 1.5m")).not.toContain("미터");
    expect(toSpoken("읽기 7,000MB/s")).not.toContain("퍼 세컨드");
  });

  it("같은 단위면 도메인 읽기가 공통 읽기보다 먼저다", () => {
    expect(toSpoken("120mm", [{ text: "mm", spoken: "밀리미터", unit: true }])).toBe(
      "백이십 밀리미터",
    );
  });

  it("단위 항목은 이름 읽기에 쓰지 않는다", () => {
    expect(toSpoken("fps 가 뭐예요?", [{ text: "fps", spoken: "프레임", unit: true }])).toBe(
      "fps 가 뭐예요?",
    );
  });
});

describe("toSpoken keepNames (서버 음성)", () => {
  const keep = (text: string) => toSpoken(text, DICT, { keepNames: true });

  it.each([
    // 영문 이름은 원문대로, 숫자만 말로 바꿉니다.
    ["RTX 5070 Ti는 1,089,000원이에요.", "RTX 오공칠공 Ti는 백팔만 구천 원이에요."],
    ["RTX4090 이면 충분해요.", "RTX 사공구공 이면 충분해요."],
    ["RX 9070 XT와 5070 Ti", "RX 구공칠공 XT와 오공칠공 Ti"],
    ["RTX 5080, RTX 5070 Ti 중에요.", "RTX 오공팔공, RTX 오공칠공 Ti 중에요."],
    ["라이젠 7 9800X3D", "라이젠 칠 구팔공공 X3D"],
    ["i5-14600K와 B760 보드", "i5 일사육공공 K와 B 칠육공 보드"],
    ["DDR5-6000 32GB", "DDR5 육천 삼십이 기가"],
    ["NVMe M.2 SSD 1TB", "NVMe M.2 SSD 일 테라"],
    ["80 PLUS Gold 850W", "팔십 PLUS Gold 팔백오십 와트"],
    ["Wi-Fi 6E와 블루투스 5.3이 있어요.", "Wi-Fi 6E와 블루투스 오 점 삼이 있어요."],
    ["Micro-ATX 케이스, 4K 모니터", "Micro-ATX 케이스, 4K 모니터"],
    ["예산은 150~200만 원이에요.", "예산은 백오십만 원에서 이백만 원이에요."],
    ["합계 1,742,300원, 12월 5일 도착", "합계 백칠십사만 이천삼백 원, 십이월 오 일 도착"],
    ["가격이 3.5% 내렸어요.", "가격이 삼 점 오 퍼센트 내렸어요."],
  ])("%s", (text, spoken) => {
    expect(keep(text)).toBe(spoken);
  });

  it("영문 약어를 글자 이름으로 바꾸지 않는다", () => {
    expect(keep("CPU와 GPU, QHD")).toBe("CPU와 GPU, QHD");
  });

  it("같은 입력에는 같은 글을 돌려준다", () => {
    const text = "RTX 5070 Ti 는 90만 원대예요.";
    expect(keep(text)).toBe(keep(text));
  });
});

// 2026-12 팀 QA 시트의 상담 답에서 나온 꼴입니다.
describe("toSpoken: QA 시트 답에서 나온 읽기", () => {
  const keep = (text: string) => toSpoken(text, DICT, { keepNames: true });

  it("M.2 규격 번호는 너비와 길이라 한 자리씩 읽는다", () => {
    expect(say("M.2 2280 슬롯당 최대 4TB")).toBe("엠닷투 이이팔공 슬롯당 최대 사 테라");
    expect(keep("M.2 22110 규격")).toBe("M.2 이이일일공 규격");
  });

  it("I/O, A/S 같은 줄임말은 한 낱말로 읽고, 서버 음성에는 원문을 넘긴다", () => {
    expect(say("후면 I/O와 A/S 기간")).toBe("후면 아이오와 에이에스 기간");
    expect(keep("후면 I/O와 A/S 기간")).toBe("후면 I/O와 A/S 기간");
  });

  it("두 글자가 넘는 말 사이 빗금은 지금처럼 띄어 읽는다", () => {
    expect(keep("해상도/주사율")).toBe("해상도 주사율");
  });
});

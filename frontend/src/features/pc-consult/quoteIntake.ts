import { plainText } from "./koreanRequest";
import { readConditions } from "./surveySpeech";
import type { Survey } from "./types";

export type QuoteIntake = Pick<Survey, "budget" | "purposes"> &
  Partial<Pick<Survey, "resolution" | "frameRate" | "workScale">>;

// 새 데스크톱 견적을 부탁하는 말만 받습니다. 부품 하나, 노트북, 쓰던 PC, 질문과 가정은 상담으로 남깁니다.
const PART =
  /그래픽\s*카드|메인보드|메모리|모니터|케이스|쿨러|파워|부품|(?<![a-z])(?:cpu|gpu|ram|ssd)(?![a-z])/;
const NEW_DESKTOP =
  /(?:새|신규|조립)\s*(?:피[씨시]|pc|컴퓨터|데스크[톱탑]|본체)(?:\s*한\s*대)?[를을]?\s*(?:견적|조립|구성|설계|맞|짜|추천)/;
const DESKTOP = /컴퓨터|데스크[톱탑]|조립|본체|피[시씨]|(?<![a-z])pc(?![a-z])/;
const BUILD = /견적|맞추|맞춰|맞출|조립해|구성해|짜\s*주|짜\s*줘|추천|사고\s*싶/;
const BARE_QUOTE =
  /^(?:새\s*)?견적(?:을|\s*상담)?\s*(?:맞추|맞춰|짜|시작|받|부탁|내\s*주|내\s*줘).{0,13}$/;
const NOT_REQUEST = new RegExp(
  [
    "노트북|완제품|완본체|업그레이드|기존\\s*(?:pc|컴퓨터)",
    "만약|라면|다면|어떨|비교|차이|보장|(?:지|고)\\s*(?:않|싶지\\s*않)",
    "(?:하|내|짜|맞추|맞춰|받|바꾸)지\\s*(?:마|말)|말아\\s*줘|안\\s*(?:맞추|맞춰|살|사요|하려)",
    "말고|아니|아냐|싫|필요\\s*(?:는|가|도)?\\s*없|(?:호환|연결|지원)\\s*(?:되|돼|해|하나)",
    // 쓰던 PC 는 교체 상담이라 고객이 화면에서 고릅니다.
    "교체|업글|쓰던|중고|(?:내|제)\\s*(?:pc|피[시씨]|컴퓨터)|견적서\\s*(?:조회|확인)",
  ].join("|"),
);

// 묻는 말. "괜찮은 PC", "어느 정도", "가능하면", "되도록이면"처럼 부탁에도 쓰는 말은 넣지 않습니다.
const ASKS =
  /얼마|뭐|뭘|무엇|무슨|어느(?!\s*정도)|어때|어떨|어떻게|언제|왜|가능(?:해|할까|하나|한가|할지)|될까|되나|되죠|까요?$|나요?$|는지|인지|인가요?$|은가요?$|려면|(?<!화|측|전|평|단|가능하|도록이|웬만하|있으)면(?=\s|$)(?!\s*(?:좋겠|될|돼|되))/;
/** 물음표로 끝나도 "맞춰 줄래?"처럼 해 달라는 말이면 부탁입니다. */
const GIVE = /줘|주세요|줄래|줄\s*수|주실|주시|달라/;

function draft(text: string): QuoteIntake {
  const { budget, purposes, resolution, frameRate, workScale } = readConditions(text).found;
  return {
    budget: budget && "amount" in budget ? budget.amount : 0,
    purposes: purposes?.add ?? [],
    ...(resolution && { resolution }),
    ...(frameRate && { frameRate }),
    ...(workScale && { workScale }),
  };
}

/** Prefill supported fields only when the customer asks to build a new desktop. */
export function quoteIntake(message: string): QuoteIntake | null {
  const text = plainText(message);
  if (ASKS.test(text) || (/[?？]\s*$/.test(message) && !GIVE.test(text))) return null;
  if (NOT_REQUEST.test(text) || (PART.test(text) && !NEW_DESKTOP.test(text))) return null;
  const found = draft(text);
  const about =
    DESKTOP.test(text) ||
    (text.includes("견적") && (found.budget > 0 || found.purposes.length > 0));
  return (BUILD.test(text) && about) || BARE_QUOTE.test(text) ? found : null;
}

/**
 * 짧은 말 판정. 말 전체가 정해진 꼴일 때만 고르고, 앞뒤에 다른 말이 붙으면 null(상담 서버로 보냄)입니다.
 * 앞에 붙은 군말("어", "음"), 되풀이("취소 취소", "네네네", "다시 말해 줘 다시 말해 줘")는 떼고 봅니다.
 * "아니 취소", "네 취소"처럼 아니라는 말이나 맞장구 바로 뒤의 취소·그만·다시 말해 달라는 말과,
 * "잠깐만 취소"처럼 그만과 취소를 이어 말한 꼴도 고릅니다.
 * 쓰는 곳에 따라 다르게 처리합니다.
 * - 답을 기다리는 동안: 맞장구는 넘기고, 그만·취소는 기다리던 답을 화면에만 둡니다. 그 밖의 말은 새 질문입니다.
 * - 평소 듣는 중: 다시 말해 달라는 말과 인사는 서버로 보내지 않고 바로 처리합니다. '그만'은 읽기만 멈춘 것으로 봅니다.
 *   '취소', '됐어'는 견적 취소처럼 상담 내용일 수 있어서 평소에는 서버로 보냅니다.
 */
export type TurnIntent = "backchannel" | "cancel" | "stop" | "repeat" | "thanks";

/** 띄어쓰기와 문장 부호를 지운 꼴. 받아쓰기는 띄어쓰기와 부호가 들쭉날쭉합니다. */
export function compactSpeech(text: string): string {
  return text
    .normalize("NFC")
    .toLowerCase()
    .replace(/[\s.,!?~…·'"“”‘’()[\]-]+/g, "");
}

const BACKCHANNEL = new Set([
  "음",
  "음음",
  "으음",
  "흠",
  "어",
  "아",
  "아아",
  "네",
  "넵",
  "넹",
  "네네",
  "네네네",
  "예",
  "예예",
  "응",
  "응응",
  "으응",
  "아네",
  "아예",
  "아하",
  "그래",
  "그래요",
  "그렇군요",
  "그렇구나",
  "알겠어",
  "알겠어요",
  "알겠습니다",
  "오케이",
  "좋아",
  "좋아요",
]);

const CANCEL = new Set([
  "취소",
  "취소요",
  "취소해",
  "취소해줘",
  "취소해줘요",
  "취소해주세요",
  "취소할게",
  "취소할게요",
  "됐어",
  "됐어요",
  "됐습니다",
  "아니됐어",
  "아니됐어요",
  "아냐됐어",
  "아니에요됐어요",
]);

const STOP = new Set([
  "그만",
  "그만요",
  "그만해",
  "그만해요",
  "그만해줘",
  "그만해주세요",
  "그만읽어",
  "그만읽어줘",
  "그만읽어주세요",
  "멈춰",
  "멈춰줘",
  "멈춰주세요",
  "잠깐만",
  "잠깐만요",
  "잠시만",
  "잠시만요",
  "조용히해줘",
]);

const REPEAT = new Set([
  "다시말해줘",
  "다시말해줘요",
  "다시말해주세요",
  "다시말해줄래",
  "다시말해줄래요",
  "다시말씀해줘",
  "다시말씀해주세요",
  "다시한번말해줘",
  "다시한번말해주세요",
  "다시한번말씀해주세요",
  "한번더말해줘",
  "한번더말해주세요",
  "한번더말씀해주세요",
  "다시읽어줘",
  "다시읽어주세요",
  "다시한번읽어줘",
  "다시한번읽어주세요",
  "한번더읽어줘",
  "한번더읽어주세요",
  "뭐라고",
  "뭐라고요",
  "뭐라구요",
  "잘못들었어요",
  "못들었어요",
]);

const THANKS = new Set([
  "고마워",
  "고마워요",
  "고맙습니다",
  "감사해요",
  "감사합니다",
  "땡큐",
  "수고하세요",
  "수고하셨어요",
  "수고하셨습니다",
]);

/** 말 앞에 붙는 군말. 뒤에 다른 말이 있을 때만 떼고 봅니다("음" 하나는 그대로 맞장구입니다). */
const FILLERS = new Set([
  "어",
  "어어",
  "음",
  "음음",
  "으음",
  "흠",
  "엄",
  "아",
  "아아",
  "저",
  "저기",
  "그",
]);
/** 아니라는 말. 뒤에 취소나 그만이 오면 떼고 봅니다("아니 취소", "아뇨 그만"). */
const NEGATIONS = new Set(["아니", "아냐", "아니야", "아니요", "아뇨", "아니에요"]);
/** 아니라는 말이나 맞장구 바로 뒤에 왔을 때 고르는 요청. */
const AFTER_LEAD: readonly TurnIntent[] = ["cancel", "stop", "repeat"];

/** 같은 말을 붙여 되풀이한 낱말을 한 번으로 줄입니다("네네네" → "네", "취소취소" → "취소"). */
function once(word: string): string {
  for (let size = 1; size <= word.length / 2; size += 1) {
    const unit = word.slice(0, size);
    if (word.length % size === 0 && unit.repeat(word.length / size) === word) return unit;
  }
  return word;
}

/** 낱말로 나눠 되풀이와 앞의 군말을 뗍니다. */
function words(text: string): string[] {
  const out: string[] = [];
  for (const word of text
    .normalize("NFC")
    .toLowerCase()
    .split(/[\s.,!?~…·'"“”‘’()[\]-]+/)
    .filter(Boolean)
    .map(once)) {
    if (out[out.length - 1] !== word) out.push(word);
  }
  while (out.length > 1 && FILLERS.has(out[0])) out.shift();
  return out;
}

function phrase(compact: string): TurnIntent | null {
  if (BACKCHANNEL.has(compact)) return "backchannel";
  if (CANCEL.has(compact)) return "cancel";
  if (STOP.has(compact)) return "stop";
  if (REPEAT.has(compact)) return "repeat";
  if (THANKS.has(compact)) return "thanks";
  return null;
}

/** 말 전체를 한 꼴로 봅니다. 같은 말을 거듭했으면 한 번으로 줄입니다("다시 말해 줘 다시 말해 줘"). */
function whole(said: readonly string[]): TurnIntent | null {
  return phrase(once(said.join("")));
}

/** 그만과 취소를 이어 말한 꼴("잠깐만 취소", "그만 취소해 줘"). 하나라도 취소면 취소입니다. */
function stopAndCancel(said: readonly string[]): TurnIntent | null {
  for (let cut = 1; cut < said.length; cut += 1) {
    const parts = [whole(said.slice(0, cut)), whole(said.slice(cut))];
    if (parts.every((part) => part === "cancel" || part === "stop"))
      return parts.includes("cancel") ? "cancel" : "stop";
  }
  return null;
}

export function turnIntent(text: string): TurnIntent | null {
  const said = words(text);
  if (!said.length) return null;
  const exact = whole(said) ?? stopAndCancel(said);
  if (exact) return exact;
  // "아니 취소", "네 취소", "네 다시 말해 줘"처럼 아니라는 말이나 맞장구 바로 뒤에 한 요청
  let rest = said;
  while (rest.length > 1 && (NEGATIONS.has(rest[0]) || BACKCHANNEL.has(rest[0])))
    rest = rest.slice(1);
  if (rest.length < said.length) {
    const after = whole(rest) ?? stopAndCancel(rest);
    if (after && AFTER_LEAD.includes(after)) return after;
  }
  // "네 알겠습니다", "음 네"처럼 맞장구만 이어진 말
  if (said.every((word) => BACKCHANNEL.has(word))) return "backchannel";
  return null;
}

/**
 * 맞장구, 인사, 아니라는 말만으로 된 말인지("네 감사합니다", "아니요"). 평소에는 앞 질문의 답일 수 있어
 * 서버로 보내지만, 답을 기다리는 동안에는 새 질문이 아니므로 넘깁니다.
 */
export function onlyReaction(text: string): boolean {
  const said = words(text);
  return (
    said.length > 0 &&
    said.every((word) => BACKCHANNEL.has(word) || THANKS.has(word) || NEGATIONS.has(word))
  );
}

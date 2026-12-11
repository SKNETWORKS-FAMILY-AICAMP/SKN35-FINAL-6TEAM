/**
 * 실험 B 대리 측정: 말 끝 판정 규칙을 평가 문장의 앞부분에 돌려 봅니다. 사람 목소리 없이 도는 대리 지표입니다.
 *
 * - 끝나지 않은 앞부분(어절마다 자른 것)에서 가장 짧게(550ms) 기다리면 말하는 도중에 보낼 위험이 큽니다.
 * - 끝난 문장에서 길게(1400ms) 기다리면 답이 그만큼 늦습니다.
 * 실제 말 끝 오판은 사람 목소리로만 잴 수 있습니다(EVAL.md 실측 절차 2).
 *
 * 실행(저장소 루트, Node 24 이상): node scripts/voice/eval_endpoint.ts [합성음 받아쓰기 JSONL ...]
 */
import { readFileSync } from "node:fs";
import {
  CONTINUATION_DELAY_MS,
  endpointDelay,
  type EndpointDecision,
  type EndpointPolicy,
} from "../../frontend/src/features/chat/endpointPolicy.ts";

interface Item {
  id: string;
  stt: string[];
}

/** 모델 이름 앞부분(접두어)으로 끝나면 번호가 뒤따를 가능성이 큽니다. */
const MODEL_PREFIX =
  /^(RTX|GTX|RX|Arc|Ryzen|i[3579]|알티엑스|지티엑스|알엑스|라이젠|지포스|라데온|아크|코어|울트라|아이(쓰리|파이브|세븐|나인)|인텔|에이엠디|디디알)$/i;
/** 숫자나 한 자리씩 읽은 번호로 끝나면 접미사(Ti, 슈퍼)나 조사가 뒤따를 수 있습니다. */
const NUMBER_END = /(\d|[공영일이삼사오육칠팔구]{3,})$/;

function lastWord(text: string): string {
  const words = text.replace(/[\s.,!?~…]+$/u, "").split(/\s+/u);
  return words.at(-1) ?? "";
}

const prefixRule: EndpointPolicy = (text) => {
  const base = endpointDelay(text);
  if (MODEL_PREFIX.test(lastWord(text)))
    return { delayMs: CONTINUATION_DELAY_MS, rule: "continuation" };
  return base;
};

const prefixAndNumberRule: EndpointPolicy = (text) => {
  const base = prefixRule(text);
  if (base.rule === "default" && NUMBER_END.test(lastWord(text)))
    return { delayMs: CONTINUATION_DELAY_MS, rule: "continuation" };
  return base;
};

const POLICIES: [string, EndpointPolicy][] = [
  ["B1 지금 규칙", endpointDelay],
  ["B2a 모델 접두어로 끝나면 길게", prefixRule],
  ["B2b B2a + 번호로 끝나면 길게", prefixAndNumberRule],
];

function load(path: string): Item[] {
  return readFileSync(path, "utf-8")
    .split("\n")
    .filter(Boolean)
    .map((line) => JSON.parse(line) as Item);
}

function texts(extra: string[]): string[] {
  const items = [
    ...load("data/voice_eval/hardware_test.jsonl"),
    ...load("data/voice_eval/hardware_dev.jsonl"),
  ];
  const out = items.flatMap((item) => item.stt);
  for (const path of extra) {
    for (const line of readFileSync(path, "utf-8")
      .split("\n")
      .filter(Boolean)) {
      const record = JSON.parse(line) as { id: string; text?: string };
      if (record.id.startsWith("hw-") && record.text) out.push(record.text);
    }
  }
  return out;
}

function prefixes(text: string): string[] {
  const words = text.trim().split(/\s+/u);
  return words.slice(1).map((_, index) => words.slice(0, index + 1).join(" "));
}

function share(decisions: EndpointDecision[], ms: number): number {
  return (
    decisions.filter((decision) => decision.delayMs === ms).length /
    Math.max(1, decisions.length)
  );
}

const all = texts(process.argv.slice(2));
const incomplete = all.flatMap(prefixes);
console.log(
  `끝난 문장 ${all.length}개, 끝나지 않은 앞부분 ${incomplete.length}개`,
);
console.log(
  "| 방식 | 앞부분을 550ms 로 끊음 | 앞부분 평균 대기 | 끝난 문장 550ms | 끝난 문장 1400ms | 끝난 문장 평균 대기 |",
);
console.log("|---|---|---|---|---|---|");
for (const [name, policy] of POLICIES) {
  const early = incomplete.map(policy);
  const done = all.map(policy);
  const mean = (list: EndpointDecision[]) =>
    Math.round(
      list.reduce((sum, decision) => sum + decision.delayMs, 0) /
        Math.max(1, list.length),
    );
  console.log(
    `| ${name} | ${(share(early, 550) * 100).toFixed(1)}% | ${mean(early)}ms | ${(share(done, 550) * 100).toFixed(1)}% | ${(share(done, CONTINUATION_DELAY_MS) * 100).toFixed(1)}% | ${mean(done)}ms |`,
  );
}

if (process.env.EXAMPLES) {
  const cut = incomplete.filter((text) => endpointDelay(text).delayMs === 550);
  console.log(
    `지금 규칙이 550ms 로 끊는 앞부분 예(${cut.length}개 중 앞 12개):`,
  );
  for (const text of cut.slice(0, 12)) console.log(`- ${text}`);
}

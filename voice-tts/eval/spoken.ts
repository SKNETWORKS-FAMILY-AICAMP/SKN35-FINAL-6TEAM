/**
 * 상담 글을 실서비스와 같은 길로 읽기용 문장으로 바꿉니다(useVoiceConsultation 의 답 읽기와 같은 순서).
 *
 * - mode "answer": 다듬기(shapeForSpeech) → 문장 나누기(splitSentences) → speakable → toSpoken. 한 답이 여러 문장이 됩니다.
 * - mode "line": 나누지 않고 speakable → toSpoken. 직접 쓴 평가 문장과 받아쓰기 결과(채점용)에 씁니다.
 *
 * server 는 서버 음성에 가는 글(keepNames: 영문 이름은 원문, 숫자와 단위만 말로), korean 은 전부 한글로 바꾼 글입니다.
 *
 * 실행(저장소 루트, Node 24 이상): node voice-tts/eval/spoken.ts <입력 JSONL> <사전 JSON> <출력 JSONL>
 * 입력 줄: {"id": "dev01", "text": "...", "domain": "hardware", "mode": "line"}
 * 출력 줄: {"id": "dev01", "source": "dev01", "index": 1, "domain": "...", "written": "...", "server": "...", "korean": "..."}
 */
import { readFileSync, writeFileSync } from "node:fs";
import { register } from "node:module";

register("./ts-resolve.mjs", import.meta.url);

const { shapeForSpeech } = await import("../../frontend/src/features/chat/speechShaping.ts");
const { speakable, splitSentences } = await import(
  "../../frontend/src/features/chat/sentenceSplitter.ts"
);
const { toSpoken } = await import("../../frontend/src/features/chat/speechText.ts");

interface Input {
  id: string;
  text: string;
  domain?: string;
  mode?: "answer" | "line";
}

const [inputPath, dictionaryPath, outputPath] = process.argv.slice(2);
if (!inputPath || !dictionaryPath || !outputPath) {
  console.error("사용: node voice-tts/eval/spoken.ts <입력 JSONL> <사전 JSON> <출력 JSONL>");
  process.exit(2);
}

const dictionaries = JSON.parse(readFileSync(dictionaryPath, "utf-8"));
const inputs = readFileSync(inputPath, "utf-8")
  .split("\n")
  .filter((line) => line.trim())
  .map((line) => JSON.parse(line) as Input);

const lines: string[] = [];
for (const item of inputs) {
  const domain = item.domain ?? "hardware";
  const dictionary = dictionaries[domain];
  if (!dictionary) throw new Error(`사전에 없는 도메인: ${domain}`);
  const sentences =
    item.mode === "answer"
      ? splitSentences(shapeForSpeech(item.text).text).map(speakable).filter(Boolean)
      : [speakable(item.text)].filter(Boolean);
  sentences.forEach((written: string, index: number) => {
    lines.push(
      JSON.stringify({
        id: sentences.length === 1 && item.mode !== "answer" ? item.id : `${item.id}-${index + 1}`,
        source: item.id,
        index: index + 1,
        domain,
        written,
        server: toSpoken(written, dictionary, { keepNames: true }),
        korean: toSpoken(written, dictionary),
      }),
    );
  });
}
writeFileSync(outputPath, lines.join("\n") + "\n", "utf-8");
console.log(JSON.stringify({ inputs: inputs.length, sentences: lines.length, out: outputPath }));

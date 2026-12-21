// PC_판매점_DB_추천과_견적.md의 자유 대화 6건. 설문과 상품은 실행할 때 결정한다.
const fs = require("node:fs");
const ts = require("../../../frontend/node_modules/typescript");
require.extensions[".ts"] = (module, path) => {
  const code = ts.transpileModule(fs.readFileSync(path, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  });
  module._compile(code.outputText, path);
};
const {
  quoteIntake,
  replacementIntake,
  surveyAnswer,
} = require("../../../frontend/src/features/pc-consult/quoteIntake.ts");
const { blankSurvey, surveyErrors } = require("../../../frontend/src/features/pc-consult/state.ts");

const dialogues = [
  [
    "office",
    "사무·일반 작업",
    "사무용으로 조립 PC를 새로 맞추려는데요. 문서 작업 하면서 인터넷 창을 많이 띄워요. FHD 화면을 씁니다.",
    "본체는 최대 120만 원까지 쓸게요.",
    "부품은 잘 몰라요. 남은 부품 전부 알아서 골라 주세요.",
  ],
  [
    "fhd",
    "FHD 게임 60fps",
    "게임용으로 새 컴퓨터 좀 맞춰줘. FHD에서 60프레임이 목표야.",
    "본체 예산은 150만원이야.",
    "나머지 전부 추천대로 골라 줘.",
  ],
  [
    "photo",
    "QHD 사진 편집",
    "집에서 사진 보정하고 레이어 편집할 새 PC가 필요해요. 화면은 QHD예요.",
    "본체에 180만 원까지 생각하고 있어요.",
    "추천 구성대로 부품을 모두 선택해 주세요.",
  ],
  [
    "qhd",
    "QHD 게임 144fps",
    "게임할 조립 컴퓨터를 사고 싶어. QHD에서 144프레임이 목표야.",
    "본체는 250만 원 안에서 부탁해.",
    "전체 부품 선택은 네가 알아서 해 줘.",
  ],
  [
    "video",
    "4K 영상 편집",
    "영상 편집용으로 새 PC를 맞추려고 해요. 4K 원본을 자르고 인코딩하는 큰 작업이 많아요.",
    "본체만 280만 원까지 쓸 수 있어요.",
    "제 조건에 맞는 부품으로 전부 골라 주세요.",
  ],
  [
    "mixed",
    "QHD 게임 144fps와 영상 편집",
    "게임하고 영상 편집을 같이 할 새 본체를 맞춰 줘. QHD에서 144프레임을 원하고 편집은 대규모 작업이야.",
    "예산은 총 350만원이야.",
    "추천하는 조합대로 전부 선택해 줘.",
  ],
];

const cases = dialogues.map(([id, label, opening, answer, delegation]) => {
  const intake = quoteIntake(opening);
  if (!intake || replacementIntake(opening)) throw Error(id + " 신규 조립 인식 실패");
  const initial = { ...blankSurvey("new"), ...intake };
  const draft = surveyAnswer(opening, initial) ?? initial;
  if (!surveyErrors(draft).budget) throw Error(id + " 예산 질문 누락");
  const survey = surveyAnswer(answer, draft);
  if (!survey || Object.keys(surveyErrors(survey)).length) throw Error(id + " 설문 오류");
  return { id, label, opening, answer, delegation, survey };
});
process.stdout.write(JSON.stringify(cases));

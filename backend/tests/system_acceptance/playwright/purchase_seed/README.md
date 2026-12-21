# 구매 이력 적재용 QA 실행기

승인된 600개 테스트 계정에 별도 구매 설문과 모의결제 이력을 적재하는 수동 실행 도구입니다. 일반 테스트나 CI에서 자동 실행하지 않습니다. 실제 금액 청구는 없으나 연동 DB의 판매점 재고가 실제 차감되므로 승인된 테스트 환경과 계정에서만 사용합니다. 서비스 코드, API 계약, DB 스키마는 변경하지 않습니다.

## 실행 전 준비

- 프로젝트의 Python 3.14, uv, 잠금 파일 기반 백엔드/프론트 의존성, Node.js 및 설치된 Google Chrome을 준비합니다.
- 프로젝트 루트 밖의 로컬 작업 폴더에 인수인계에서 제공한 기존 bw-purchase-1221.jsonl을 복사합니다. 저널을 지우거나 빈 저널로 변경해 재실행하지 않습니다. Git에 저널, 계정 자격증명, API 키, 실제 시트 링크를 추가하지 않습니다.
- 기존 PC의 실행과 자동 일정을 중지하고 새 PC에서만 실행합니다. 기존 구매 내역이 있거나 결제 POST 기록이 있는 계정은 재전송하지 않습니다.
- 승인된 테스트용 RDS 및 OpenAI 환경변수는 개인별로 설정합니다. 실제 비밀값은 저장하지 않습니다.
- Google Sheets 접근이 허용된 Codex 환경에서 계정관리 시트의 ID와 시나리오 탭 ID를 인수인계 문서를 통해 확인합니다.

## 실행 방법

Codex의 functions.exec 환경에서 다음과 같이 구성합니다. 예시 경로와 ID를 실제 환경에 맞춰 지정합니다.

```js
const cfg = {
  projectRoot: "C:\\path\\to\\jjb",
  scriptDir: "C:\\path\\to\\jjb\\backend\\tests\\system_acceptance\\playwright\\purchase_seed",
  workDir: "C:\\path\\to\\handoff-buildwise-2026-12-21",
  spreadsheetId: "APPROVED_SPREADSHEET_ID",
  scenarioSheetId: 0 // 승인된 실제 set_scenario 탭 ID로 변경
};
const q = s => "'" + s.replace(/'/g,"''") + "'";
const src = await tools.exec_command({
  cmd: "Get-Content -Raw -Encoding UTF8 -LiteralPath " + q(cfg.scriptDir + "\\codex_purchase_helpers.js"),
  max_output_tokens: 12000
});
if (src.exit_code !== 0) throw Error("helper read failed");
const api = eval(src.output)(cfg);
await api.syncPurchase(); // DB 및 시트 실제 저장 상태 대조
```

검증 후 마지막 줄을 `await api.runPurchase([실제_미처리_계정_행]);`로 바꿉니다. 입력하는 행 번호는 테스트 계정 시트의 원본 행 번호이고, 시나리오 시트 행 번호는 원본 행에서 2를 뺀 값입니다.

- 표시 Chrome만 사용. 배치당 도메인별 최대 20건, 전체 최대 40건. 각 케이스 종료 후 30초, 배치 시작 사이 최소 305초 및 배치 종료 후 최소 30초.
- 기존 상담 W~Z는 변경하지 않고, 별도 구매 상태 AB~AG에만 실제 결과를 기록합니다. 정상 결제 API만 사용하고 구매 기록은 DB에서 확인된 경우만 TRUE 처리합니다.
- 429 또는 결제 POST 결과 미확인 시 중단합니다. 검증을 우회하거나 재고를 임의로 변경하지 않습니다.
- 실행 결과를 폴링하고 배치가 끝나면 syncPurchase로 결과를 재확인합니다. 실제 저널과 인수인계 파일을 저장소 밖에서 최신화합니다.

실행 파일: bw-purchase-1221.cjs, bw-purchase-readback-1221.py, codex_purchase_helpers.js. 테스트 계정 식별 규칙과 회사 범위를 확인하고 안전하게 제한된 기존 실행 환경에서만 사용합니다.

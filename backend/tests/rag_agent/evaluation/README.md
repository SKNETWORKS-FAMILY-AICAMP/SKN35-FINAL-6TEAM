# BUILDWISE RAG 평가

12월 21일 검색 기록에서 질문과 기대 근거를 분리해 datasets/pc.jsonl 155건과 interior.jsonl 25건으로 고정했다. 이전 12월 16일 자료는 datasets/1216에 보관한다. 스프레드시트 수정은 자동 반영되지 않는다.

## 실행

PowerShell에서 backend/tests로 이동한 뒤 필요한 명령만 실행한다.

```powershell
$python = '..\.venv\Scripts\python.exe'
& $python -B run_rag.py --validate-only
& $python -B run_rag.py --replay-1221
& $python -B run_rag.py
& $python -B run_rag.py --vector
& $python -B run_rag.py --deployed
```

- 첫 명령은 질문 형식과 개수를 검사한다. 재채점은 reports/1221/RAG_Agent의 pc_final.json과 interior_bge.json 원본이 필요하다. 저장한 순위와 시간을 사용한다.
- 기본 실행은 로컬에서 새로 검색한다. PC는 공식 문서·품번·DPR 검색을 조합하고 인테리어는 BGE로 검색한다. PC 모델은 backend/.venv/rag-model-cache를 사용한다. 인테리어 모델은 reports/1217/.model-cache 또는 --model-cache로 지정한다. 오프라인 실행 전 로컬 모델과 원문을 준비한다.
- --vector는 정상 질문만 MiniLM으로 비교한다. --interior-cards는 키워드 검색용이다. --domain pc 또는 --domain interior로 범위를 좁힐 수 있다.
- --deployed만 배포 상담 API에 질문을 보낸다. QA 계정을 콘솔에서 입력한다. 서비스에 대화가 저장될 수 있고 모델 비용이 발생할 수 있다. 도메인별 로그인 후 질문마다 새 상담을 사용한다. PC 상담방 점유를 줄이기 위해 응답 후 PC는 90초, 인테리어는 5초 기다린다. PC 대량 평가는 가능하면 별도 검증 서버에서 실행한다. 상담방이 가득 찼다는 안내가 오거나 오류가 5회 연속 발생하거나 HTTP 401·403·429가 나오면 해당 도메인을 멈춘다. 같은 날 다시 실행하면 답변을 받은 동일 질문은 건너뛴다.
- 답변을 다시 요청하지 않고 보고서만 만들려면 아래처럼 실행일 폴더를 지정한다.

```powershell
& $python -B run_rag.py --report-deployed reports/261228/RAG_Agent/deployed
```

## 판정과 기록

- 정상 질문 171건은 상위 5개 문단을 확인한다. 대체 근거는 하나만 맞아도 되고 복합 근거는 모두 필요하다. 순위는 조건을 처음 충족한 위치다. Hit@K는 채점 가능한 질문 중 K위 이내에 조건을 충족한 비율이다. MRR@5는 순위 역수의 평균이며 실패는 0이다. 검색할 수 없는 근거와 실행 오류는 Blocked로 분리한다.
- PC 예외 9건은 없는 품번 4건에서 유사 문단을 반환하지 않는지, 판매점 4건과 미등록 정책 1건에서 부품 검색을 호출하지 않고 관련 근거가 비어 있는지 확인한다. 로컬에서는 모델 요청 직전까지 검사한다.
- 배포 평가는 질문 전송부터 응답 수신까지의 시간, 답변 원문, 인용 출처를 남긴다. Pass는 답변 수신을 뜻한다. 답변의 정확도와 검색 순위는 수신 여부로 채점하지 않는다.
- reports/YYMMDD/RAG_Agent 아래 실행별 JSON·Excel·JUnit XML을 저장한다. deployed/report-*/index.html에서 같은 질문의 검색과 답변을 함께 확인한다. answers.csv는 배포 상세 내역이다. 실패·차단 또는 배포 미실행이 있으면 종료 코드 1을 반환한다.

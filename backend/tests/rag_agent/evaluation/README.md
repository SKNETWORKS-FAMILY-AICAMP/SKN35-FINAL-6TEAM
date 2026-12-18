# RAG 검색 평가

[1215 평가표](https://docs.google.com/spreadsheets/d/1d666wD3W1ucsoXwoeq3a3eCl8fOje6OSQ1og3E1GNSs/edit)의 PC·인테리어 검색 평가 탭을 2026-12-16에 옮겼다. 번호는 시트 기준이며 PC 61번은 비어 있다. 시트와 자동 동기화하지 않는다.

프로젝트 루트에서 실행한다.

```powershell
python -B backend/tests/rag_agent/evaluation/run.py --validate-only
python -B backend/tests/rag_agent/evaluation/run.py --domain pc --type normal
python -B backend/tests/rag_agent/evaluation/run.py --domain interior
python -B backend/tests/rag_agent/evaluation/run.py --interior-cards
```

마지막 명령은 두 도메인을 실행하며 인테리어는 색인 대신 로컬 상담 카드의 키워드 검색을 사용한다. 기본 인테리어 실행은 기존 로컬 색인과 인코더가 필요하다. PC는 공식 자료, 식별자 일치, 상담 검색을 사용한다. 모델이 없으면 서비스 코드에 따라 키워드 검색이 가능하다. 결과의 mode를 확인하고 다른 검색 방식의 점수를 같은 조건으로 비교하지 않는다.

- 정상 167건은 기대 문단 ID 중 하나가 처음 등장한 순위로 평가한다. 5위 이내 Pass, 빈 검색 결과 또는 5위 밖은 Fail이다. 기대 ID가 모두 검색 대상 밖이거나 검색 오류가 발생하면 Blocked로 분리한다.
- Hit@1·3·5는 채점한 정상 질문 중 해당 순위 안에 든 비율이다. MRR@5는 첫 순위의 역수 평균이며 미발견은 0이다. 채점 대상이 없으면 지표는 비워 둔다.
- 예외 26건은 검색 목록만 남긴다. 상담 답변을 받아 expected_answer와 비교할 때까지 N/T다. 검색 자체가 실패하면 Blocked다.
- 데이터는 datasets의 도메인별 JSONL에서 관리한다. gold는 허용 문단 ID 목록이며 예외는 빈 배열이다. 수정 시 test_evaluation.py의 건수도 확인한다.
- backend/tests/reports/rag 아래 실행별 폴더에 JSON 집계와 상세, JUnit XML, Excel을 저장한다. 공통 JUnit 양식에서 Blocked와 N/T는 건너뜀으로 표시하며 실제값에서 구분한다. ms는 초기 준비를 제외한 검색 시간이다. Fail 또는 Blocked가 있으면 종료 코드 1이다.
- 로컬 검색 단계만 평가한다. 실제 상담 화면의 노출 개수, 답변 품질, 배포 환경의 응답 속도는 별도로 확인한다.

## 테스트 폴더에서 독립 실행

backend/tests에서 아래 명령을 실행한다. 데이터 검사와 재채점에는 Python 3.14 표준 라이브러리만 필요하다. 다른 PC에서는 tests 폴더와 재채점할 results.json을 함께 준비한다.

```powershell
python -B run_rag.py --validate-only
python -B run_rag.py --replay reports/rag/20261216-102654-204012/results.json
```

재채점은 과거 상위 5개 ID로 순위를 다시 계산한다. 검색 시간은 원래 측정값이며 검색 대상에 문단이 있는지는 다시 확인하지 않는다. 기존 Blocked는 유지한다. 기록이 없거나 질문·도메인·분류·기대 ID가 바뀌면 재검색 대상으로 분리한다. 일부 도메인만 실행한 기록에는 같은 --domain 또는 --type을 지정한다. 새 보고서 폴더는 replay-로 시작한다.

새 검색은 python -B run_rag.py --interior-cards 로 실행한다. 이때는 기존 프로젝트의 Python 환경과 app 검색 코드, 원문 자료가 필요하다. --output은 tests 내부 경로만 허용한다.

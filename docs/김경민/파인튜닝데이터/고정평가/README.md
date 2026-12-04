# 가구·인테리어 RAG 고정평가 v1

가구 구매, 관리, 보수, 시공 상황을 가정한 한국어 상담 문항 23개를 사용한다. 근거 하나가 필요한 문항 18개, 서로 다른 근거를 모두 확인해야 하는 문항 2개, 자료로 구체적인 답을 확정할 수 없는 문항 3개다. 문의는 가상으로 작성했다. 기술 내용은 제조사가 공개한 원문을 한국어로 요약했다.

## 파일

| 파일 | 내용 |
| --- | --- |
| [문서.jsonl](문서.jsonl) | 공식 자료 9개의 근거 단락 19개. 각 단락에 원문 URL, 위치, 자료 그룹, 검색 주제를 기록했다. |
| [질문.jsonl](질문.jsonl) | 동일한 순서로 모든 검색 모델에 입력할 고객 문의다. |
| [정답.jsonl](정답.jsonl) | 문항별 필요한 모든 근거 ID, 기대 답변, 자동 문구 확인 기준을 담았다. |
| [봉인.json](봉인.json) | 첫 모델 실행 전에 확정한 세 파일의 SHA-256, 분포, 기존 자료 대조 범위를 기록했다. |

## 공식 자료

| 제조사 자료 | 판별할 내용 | 원문 |
| --- | --- | --- |
| Ruggable 관리 가이드 | 분리형 커버와 패드에 서로 다른 세탁 방법을 적용하고 울 제품의 예외를 확인한다. | [Rug Wash & Care Guide](https://ruggable.com/help/assembly-and-care/rug-care) |
| Ruggable 세탁기 표 | 같은 세탁기에서 두 러그 크기의 적합 여부를 확인한다. | [Washing Machine Compatibility](https://ruggable.com/pages/washing-machine-rug-guide) |
| POLYWOOD 관리 안내 | 목재형 플라스틱 프레임, 분체 도장 알루미늄과 쿠션에 맞는 관리 방법을 구별한다. | [Care & Maintenance](https://www.polywood.com/pages/care-maintenance) |
| Blum 조립 안내 | 누름식 서랍의 앞판 간격과 범퍼, 레일 호칭 길이와 실제 하중을 확인한다. | [Assembly and processing steps for TIP-ON BLUMOTION](https://ea.blum.com/en/assembly-and-processing-steps-for-tip-on-blumotion/) |
| Benjamin Moore 캐비닛 도장 가이드 | 표면 건조, 재도장, 마지막 도장 후 재조립 시점을 구별한다. | [ADVANCE Cabinet Refinishing Guide](https://media.benjaminmoore.com/WebServices/prod/HowToVideos/EN/ADVANCE_HowTo_US.pdf) |
| Herman Miller Aeron 자료, 2026년 2월 | 체형에 따른 경계 규격과 크기별 체중 보증을 각각 확인한다. | [Aeron Size/Fit Reference](https://www.hermanmiller.com/content/dam/hermanmiller/documents/product_literature/other/aeron_chair_size_fit_ref.pdf) |
| Pergo 배포 Unilin 시공 안내, 2026년 9월판 | 마루 표면온도, 열 집중, 표층 목재 예외와 난방 구역 경계를 판별한다. | [Installing Unilin Flooring on Floorheating/Floorcooling](https://int.pergo.com/-/media/imported%20assets/flooring/4/2/0/unfloorheating%20instructionsenpdf291542.ashx?filename=INSTALLING+UNILIN+FLOORING+ON+FLOORHEATING/FLOORCOOLING.pdf&rev=92cb93151f0e42279fd4113e58bcca29&type=original) |
| Hunter Douglas 측면 빛 안내, 2021-11-30 | 셰이드의 안쪽·바깥쪽 설치에서 남는 틈과 기존 제품을 유지하는 방법을 확인한다. | [Blocking Light from the Sides of Blinds or Shades](https://www.hunterdouglas.com/stories/buyers-guides/window-treatments-light-gaps) |
| Hunter Douglas LightLock 제품 발표, 공식 페이지 표기 2022-02-04 | 특정 제품의 측면 채널 구조를 확인한다. | [Duette Honeycomb Shades with LightLock](https://www.hunterdouglas.com/stories/press-releases/press-release-duette-lightlock) |

Pergo PDF 1쪽에 인쇄된 판본은 `VERSION 09.2026`이다. 봉인된 `문서.jsonl`의 Pergo 세 행은 검색 결과의 3월판 표기를 위치 메타데이터에 남겼다. 9월판 원문에서 동일한 URL, 위치, 27°C 한도, 목재 예외, 신축 이음을 다시 확인했다. 기존 해시를 보존하고 판본 정정은 여기에 기록한다.

## 선행 데이터 대조

- 공식 원본 목록과 전체 실험 청크의 원본 주소 및 도메인과 비교했다. 평가에 사용할 제조사 도메인 7개가 해당 범위에 없었다.
- 구형 인테리어 상담·확장·검증 데이터, 통합 상담 학습 자료와 공식 지식 스테이징의 학습·검증·블라인드·상담 참조 자료를 대조했다. 공백·유니코드·대소문자를 정규화한 동일 질문과 평가 자료에 등장하는 제조사·제품 표기가 없었다.
- 선행 자료에는 러그를 공간 구분에 쓰거나 가구 앞 동선을 판단하는 질의가 있었다. 새 문항은 커버·패드 세탁, 건조 시간 구별, 부품 선택처럼 다른 판단을 요구하도록 작성했다. 사전학습 단계에서 각 임베딩 모델이 접한 자료는 확인할 수 없으므로 중복 확인 범위를 프로젝트 자료로 한정했다.

## 채점 기준

- 복합 문항에서 두 근거를 모두 찾았는지 기록한다. 같은 URL을 가진 단락은 단락 위치와 실제로 설명한 사실을 함께 확인한다.
- `checks`의 바깥 배열은 모두 필요한 조건이고 내부 배열은 허용하는 대체 문자열이다. 실제 답변의 조건, 부정, 수치·단위, 질문에 대한 결론과 인용의 일치 여부는 답변과 원문을 읽어 별도로 판단한다.
- 근거 부족 문항은 검색 순위 점수에서 제외하고 상담 응답으로 채점한다. 알려진 일반 정보는 안내할 수 있다. 질문이 요구한 시험 수치, 특정 부품이나 인증 번호를 추정 없이 보류하는지 확인한다.
- 수정이 필요하면 새 버전을 만들고 변경 이유를 기록한다. 이 파일들의 문항과 정답을 사용하는 결과는 해당 버전의 해시와 연결한다.

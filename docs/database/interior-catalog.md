# 인테리어 가구 카탈로그

`buildwise_interior.catalog_items`의 데모 회사 `2026113001`에 IKEA UK 옵션 SKU 3,322개를 보관합니다. `name`은 상품명과 유형으로 구성하고, 색상은 `color`, 재고는 `stock`, 대표 사진 주소는 `image_url` 컬럼에 저장합니다. 초기 재고는 SKU당 30개로 설정한 데모 수량입니다. 새 행의 재고 기본값은 0입니다. [카탈로그 마이그레이션](../../backend/app/db/sql/interior/migrations/004_simplify_catalog_items.sql) · [이미지 URL 마이그레이션](../../backend/app/db/sql/interior/migrations/005_extract_catalog_image_url.sql)

## 가구 고객의 상담과 모의 결제

가구 상담 API를 배포하기 전에 [008 마이그레이션](../../backend/app/db/sql/interior/migrations/008_customer_history.sql)을 적용합니다. 로그인한 고객의 질문과 답은 `consultation_sessions`와 `consultation_messages`에 연결됩니다. 견적 확인과 결제 시 판매점의 SKU, 가격, 재고를 다시 조회합니다. 결제에 동의하면 `reference_quotes`와 `reference_quote_items`에 영수증과 품목을 함께 저장합니다. 마이페이지에는 로그인한 고객이 해당 판매점에서 구매한 내역이 표시됩니다.

## 가구 관리자 로그인

`app.main:app`으로 백엔드를 실행한 뒤 시작 화면에서 **인테리어 기업**을 선택합니다. 회사 `2026113001`에 발급된 관리자 아이디와 비밀번호로 로그인하면 회사 이름과 카탈로그 품목 수가 표시됩니다. 관리자 화면의 **재고 관리** 메뉴에서 상품명, 색상 또는 SKU로 품목을 찾고 수량을 저장할 수 있습니다.

가구 관리자 세션은 2시간 후 또는 서버 재시작 시 만료됩니다. 배포 환경에서는 HTTPS로 접속합니다. [실행 방법](../../README.md#pc-상담-실행) · [관리자 로그인 정보 변경](README.md#기존-관리자-로그인-정보-변경) · [가구 관리자 API 계약](../../contracts/pc-consult.openapi.json)

가구 공유 개발 DB의 `furniture-admin`은 내부 계정 번호 `100001`을 사용합니다. [007 마이그레이션](../../backend/app/db/sql/interior/migrations/007_rebase_account_ids.sql)은 가구 계정의 다음 자동 발급 번호를 `100002` 이상으로 올리고 TiDB 캐시 단위를 2로 설정합니다. 발급 실패나 서버별 캐시 사용에 따라 번호에 공백이 생길 수 있습니다.

## 상품 출처

SKU별 영국 상품 상세 페이지와 원본 파운드 가격은 [상품 출처 목록](interior-catalog-sources.jsonl)에 있습니다. 원본은 2026년 11월 30일 IKEA UK 카탈로그 스냅샷이며, 보존한 GitHub blob은 `4cffa3c2a64a2a3c14f0e50a93a667a858d7c5f5`입니다. [원본 카탈로그](https://raw.githubusercontent.com/Fr4ncis/ikeahacker/main/public/catalog.json) · [수집 코드](https://github.com/Fr4ncis/ikeahacker/blob/main/scraper/scrape.ts#L217)

기존 `price_status=test`는 영국 카탈로그 표시가를 데모에 사용한다는 표기였습니다. `data_status=unverified`는 개별 상품의 가격과 사양을 공식 상품 페이지에서 전수 대조하기 전 상태를 뜻했습니다. 1차 적재 검사는 SKU 일치, 필수값, 치수와 URL 형식을 확인했습니다.

## 원화 가격

`price`는 영국 카탈로그 표시가를 환산한 **원 단위 참고가**입니다. 스냅샷과 같은 날인 2026년 11월 30일 ECB 기준환율(EUR당 GBP `0.83490`, KRW `1449.87`)을 사용했습니다. `GBP 가격 × 1449.87 ÷ 0.83490`을 가장 가까운 1원으로 반올림했습니다. 예를 들어 £529는 918,650원입니다. [ECB 기준환율](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html)

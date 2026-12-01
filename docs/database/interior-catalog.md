# 인테리어 가구 카탈로그

`buildwise_interior.catalog_items`의 데모 회사 `2026113001`에 IKEA UK 옵션 SKU 3,322개를 보관합니다. `name`은 상품명과 유형으로 구성하고, 색상은 `color`, 재고는 `stock`, 대표 사진 주소는 `image_url` 컬럼에 저장합니다. 초기 재고는 SKU당 30개로 설정한 데모 수량입니다. 새 행의 재고 기본값은 0입니다. [카탈로그 마이그레이션](../../backend/app/db/sql/interior/migrations/004_simplify_catalog_items.sql) · [이미지 URL 마이그레이션](../../backend/app/db/sql/interior/migrations/005_extract_catalog_image_url.sql)

## 상품 출처

SKU별 영국 상품 상세 페이지와 원본 파운드 가격은 [상품 출처 목록](interior-catalog-sources.jsonl)에 있습니다. 원본은 2026년 11월 30일 IKEA UK 카탈로그 스냅샷이며, 보존한 GitHub blob은 `4cffa3c2a64a2a3c14f0e50a93a667a858d7c5f5`입니다. [원본 카탈로그](https://raw.githubusercontent.com/Fr4ncis/ikeahacker/main/public/catalog.json) · [수집 코드](https://github.com/Fr4ncis/ikeahacker/blob/main/scraper/scrape.ts#L217)

기존 `price_status=test`는 영국 카탈로그 표시가를 데모에 사용한다는 표기였습니다. `data_status=unverified`는 개별 상품의 가격과 사양을 공식 상품 페이지에서 전수 대조하기 전 상태를 뜻했습니다. 1차 적재 검사는 SKU 일치, 필수값, 치수와 URL 형식을 확인했습니다.

## 원화 가격

`price`는 영국 카탈로그 표시가를 환산한 **원 단위 참고가**입니다. 스냅샷과 같은 날인 2026년 11월 30일 ECB 기준환율(EUR당 GBP `0.83490`, KRW `1449.87`)을 사용했습니다. `GBP 가격 × 1449.87 ÷ 0.83490`을 가장 가까운 1원으로 반올림했습니다. 예를 들어 £529는 918,650원입니다. [ECB 기준환율](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html)

/** 카탈로그의 영어 상품명·색상을 고객이 읽을 말로 바꾼다. 모르는 말은 원문 그대로 둔다. */
import type { Product } from "./types";

const TYPES: [RegExp, string][] = [
  [/^day-?bed w (\d+) drawers\/(\d+) mattresses/i, "데이베드, 서랍 $1개, 매트리스 $2개 포함"],
  [/^day-?bed frame with (\d+) drawers/i, "데이베드 프레임, 서랍 $1개"],
  [/^day-?bed frame/i, "데이베드 프레임"],
  [/^bed frame w storage and headboard/i, "수납 침대 프레임, 머리판"],
  [/^bed frame with storage/i, "수납 침대 프레임"],
  [/^bed frame/i, "침대 프레임"],
  [/^desk combination/i, "책상 조합"],
  [/^desk with (\d+) drawers/i, "책상, 서랍 $1개"],
  [/^desk with (?:mesh )?storage boxes/i, "책상, 수납함"],
  [/^desk with shelves/i, "책상, 선반"],
  [/^desk/i, "책상"],
  [/^folding chair/i, "접이식 의자"],
  [/^chair/i, "의자"],
  [/^wardrobe with sliding doors/i, "미닫이 옷장"],
  [/^walk-in wardrobe with sliding doors/i, "드레스룸 옷장, 미닫이"],
  [/^reach-in wardrobe with sliding door/i, "붙박이형 옷장, 미닫이"],
  [/^wardrobe with (\d+) doors\+(\d+) drawers/i, "옷장, 문 $1개, 서랍 $2개"],
  [/^wardrobe w(?:ith)? (\d+) doors/i, "옷장, 문 $1개"],
  [/^wardrobe combination/i, "옷장 조합"],
  [/^open wardrobe/i, "열린 옷장"],
  [/^wardrobe/i, "옷장"],
  [/^u-shaped sofa, (\d+)-seat/i, "ㄷ자 소파, $1인용"],
  [/^(\d+)-seat sofa/i, "$1인용 소파"],
  [/^extendable table/i, "늘이는 테이블"],
  [/^gateleg table/i, "접이식 테이블"],
  [/^folding table/i, "접이식 테이블"],
  [/^table/i, "테이블"],
];

const COLORS: [RegExp, string][] = [
  [/^anthracite oak/i, "짙은 먹색 참나무"],
  [/^anthracite/i, "짙은 먹색"],
  [/^double sided dark grey grey beige/i, "양면 진회색, 회베이지"],
  [/^aluminium .*grey beige mirror glass/i, "알루미늄, 회베이지, 거울"],
  [/^aluminium .*mirror glass/i, "알루미늄, 거울"],
  [/^dark brown/i, "진갈색"],
  [/^birch/i, "자작나무"],
  [/^white stained oak effect/i, "흰색 참나무 무늬"],
  [/^white stain light brown/i, "흰색, 연갈색"],
  [/^light white stained pine/i, "흰 소나무"],
  [/^brown stained oak/i, "갈색 참나무"],
  [/^tallmyra medium grey/i, "중간 회색"],
  [/^tallmyra blue/i, "파란색"],
  [/^black brown/i, "흑갈색"],
  [/^off white/i, "미색"],
  [/^grey beige/i, "회베이지"],
  [/^grey green/i, "회녹색"],
  [/^dark grey/i, "진회색"],
  [/^high gloss white/i, "유광 흰색"],
  [/^light beige/i, "연베이지"],
  [/^oak/i, "참나무"],
  [/^ash effect/i, "물푸레 무늬"],
  [/^ash/i, "물푸레나무"],
  [/^pine/i, "소나무"],
  [/^white/i, "흰색"],
  [/^black/i, "검은색"],
  [/^grey/i, "회색"],
  [/^green/i, "초록색"],
  [/^blue/i, "파란색"],
  [/^brown/i, "갈색"],
  [/^beige/i, "베이지"],
  [/^red/i, "빨간색"],
];

function translate(value: string, table: [RegExp, string][]) {
  for (const [pattern, text] of table) {
    const match = pattern.exec(value);
    if (match) return text.replace(/\$(\d)/g, (_, index: string) => match[Number(index)] ?? "");
  }
  return value;
}

/** 상품명 앞의 시리즈 이름. 카탈로그는 "VIHALS Day-bed frame" 처럼 시리즈를 대문자로 적는다 */
export function seriesName(product: Product) {
  const type = product.product_type;
  const at = type ? product.name.toLowerCase().indexOf(type.toLowerCase()) : -1;
  return at > 0 ? product.name.slice(0, at).trim() : product.name;
}

export const typeText = (product: Product) =>
  product.product_type ? translate(product.product_type, TYPES) : product.name;

export const colorText = (color: string) => translate(color.trim(), COLORS);

/** 펼치면 커지는 상품은 카탈로그 크기만 믿으면 안 된다 */
export const unfolds = (product: Product) =>
  /extendable|gateleg|folding table/i.test(product.product_type ?? "");

/** 상품 색 이름("white stained oak effect", "high gloss white mirror glass")을 그릴 색으로 읽는다. */

export type Rgb = [number, number, number];

/** 겉면 마감. 광택은 빛줄기를, 거울은 비친 하늘빛을 얹는다 */
export type Finish = "gloss" | "mirror";

export interface Shade {
  rgb: Rgb;
  finish?: Finish;
}

/** 색 이름 사전. 같은 자리에서 긴 이름을 먼저 맞추도록 순서를 둔다 */
const SHADES: [RegExp, Rgb, Finish?][] = [
  [/light white stained pine/y, [236, 224, 204]],
  [/white stain(?:ed)?(?: (?:oak|ash|pine)(?: effect| veneer)?)?/y, [230, 214, 190]],
  [/dark brown stained oak(?: effect| veneer)?/y, [96, 68, 48]],
  [/brown stained (?:oak|ash)(?: effect| veneer)?/y, [122, 88, 60]],
  [/black brown/y, [62, 54, 50]],
  [/oak(?: effect| veneer)?/y, [210, 172, 124]],
  [/ash(?: effect| veneer)?/y, [224, 202, 168]],
  [/(?:pine|birch)(?: veneer)?/y, [220, 188, 140]],
  [/high gloss white/y, [250, 250, 248], "gloss"],
  [/mirror glass/y, [206, 216, 222], "mirror"],
  [/off white/y, [238, 233, 222]],
  [/light beige/y, [228, 216, 196]],
  [/grey beige/y, [188, 178, 162]],
  [/grey green/y, [128, 144, 130]],
  [/dark grey/y, [84, 88, 92]],
  [/(?:medium|light) grey/y, [140, 144, 147]],
  [/(?:light|bright) green/y, [150, 186, 140]],
  [/light brown/y, [196, 160, 120]],
  [/dark brown/y, [96, 70, 52]],
  [/black/y, [58, 62, 64]],
  [/brown/y, [112, 82, 62]],
  [/blue/y, [96, 124, 158]],
  [/green/y, [122, 148, 122]],
  [/beige/y, [219, 203, 180]],
  [/red|pink/y, [196, 128, 118]],
  [/yellow/y, [222, 186, 98]],
  [/gr[ae]y/y, [158, 163, 163]],
  [/white/y, [243, 241, 235]],
];

const PLAIN: Shade = { rgb: [228, 222, 210] };

/** 색 이름에 나오는 색을 앞에서부터 모은다. 상품 이름("tallmyra")·마감 아닌 말은 건너뛴다 */
export function shadesOf(name: string): Shade[] {
  const text = name.toLowerCase();
  const found: Shade[] = [];
  let at = 0;
  while (at < text.length) {
    let hit: RegExpExecArray | null = null;
    let shade: Shade | null = null;
    for (const [pattern, rgb, finish] of SHADES) {
      pattern.lastIndex = at;
      hit = pattern.exec(text);
      if (hit) {
        shade = finish ? { rgb, finish } : { rgb };
        break;
      }
    }
    if (hit && shade) {
      found.push(shade);
      at += hit[0].length;
    } else {
      const next = text.indexOf(" ", at);
      at = next < 0 ? text.length : next + 1;
    }
  }
  return found;
}

/** 첫 색은 틀(몸통), 처음으로 다른 색이 둘째 색(상판·문·천·자리) */
export function tonesOf(name: string): [Shade, Shade] {
  const [main = PLAIN, ...rest] = shadesOf(name);
  const same = (a: Shade, b: Shade) => a.rgb.join() === b.rgb.join() && a.finish === b.finish;
  return [main, rest.find((shade) => !same(shade, main)) ?? main];
}

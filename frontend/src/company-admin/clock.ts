/**
 * 어드민 화면의 시각 기준 (이슈 #199)
 *
 * 문제: 화면이 `Date.now()`와 PC 시간대를 그대로 쓰면, 관리자 PC의 시계나
 * 시간대를 바꿀 때 고객 정보·상담·기록의 표시 시각이 함께 움직인다.
 *
 * 해결: 두 가지를 분리한다.
 *  - "지금"은 서버 시계를 기준으로 삼는다. API 응답의 Date 헤더로 서버와 이 PC의
 *    차이를 재어 두고 `now()`에서 보정한다. 헤더가 없으면 PC 시계를 그대로 쓴다.
 *  - 눈에 보이는 시각은 항상 한국 시간으로 적는다. `KST` 포맷터를 쓴다.
 */

/**
 * 마지막으로 받은 서버 시각과, 그것을 받은 순간의 `performance.now()`.
 * 경과 시간은 `performance.now()`로 잰다. 이 값은 PC 시계를 바꿔도 뒤로 가지 않으므로,
 * 사용자가 시계를 돌려도 화면의 "N분 전"이 흔들리지 않는다.
 */
let serverMark: { atMs: number; mark: number } | null = null;

const mono = (): number => (typeof performance === "undefined" ? Date.now() : performance.now());

/** API 응답의 Date 헤더로 서버 시각을 갱신한다 */
export function noteServerTime(headers: Headers): void {
  const header = headers.get("date");
  if (!header) return;
  const serverMs = Date.parse(header);
  if (Number.isNaN(serverMs)) return;
  // Date 헤더는 초 단위라 최대 1초가 잘린다. 그만큼을 더해 가운데 값으로 본다.
  serverMark = { atMs: serverMs + 500, mark: mono() };
}

/** 서버 기준 현재 시각(밀리초). 서버 시각을 아직 모르면 이 PC 시계를 쓴다 */
export const nowMs = (): number =>
  serverMark === null ? Date.now() : serverMark.atMs + (mono() - serverMark.mark);

/** 서버 기준 현재 시각 */
export const now = (): Date => new Date(nowMs());

/** 서버 시각을 실제로 받았는지 (시험·점검용) */
export const serverTimeKnown = (): boolean => serverMark !== null;

/** 시험에서 상태를 비우기 위한 것 */
export function resetServerTime(): void {
  serverMark = null;
}

const kstOptions: Intl.DateTimeFormatOptions = { timeZone: "Asia/Seoul", hourCycle: "h23" };

/** 한국 시간으로 고정한 날짜·시각 포맷터 (PC 시간대를 따르지 않는다) */
export const kst = (options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat =>
  new Intl.DateTimeFormat("ko-KR", { ...kstOptions, ...options });

/** 이용 정지가 풀리는 시각처럼 "언제까지"를 적을 때 쓴다 */
export const untilText = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul",
  dateStyle: "medium",
  timeStyle: "short",
});

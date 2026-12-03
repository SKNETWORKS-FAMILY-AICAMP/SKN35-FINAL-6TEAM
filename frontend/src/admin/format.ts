export function formatClock(time: number | string | Date) {
  return new Date(time).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" });
}

export function formatDateTime(time: number | string | Date) {
  return new Date(time).toLocaleString("ko-KR", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function formatCount(value: number) {
  return value.toLocaleString("ko-KR");
}

export function formatWon(value: number | null | undefined) {
  return value === null || value === undefined ? "–" : `${value.toLocaleString("ko-KR")}원`;
}

export function percent(part: number, total: number) {
  if (!total) return "–";
  const value = (part / total) * 100;
  return `${value === 100 ? 100 : value.toFixed(1)}%`;
}

export function shortId(id: string) {
  return id.slice(0, 8);
}

/** 앞말 받침에 맞춰 조사를 붙인다. 한글로 끝나지 않으면 받침이 없는 것으로 본다 */
export function josa(word: string, withFinal: "을" | "으로", without: "를" | "로") {
  const code = word.charCodeAt(word.length - 1) - 0xac00;
  const final = code >= 0 && code < 11172 ? code % 28 : 0;
  // '로' 는 ㄹ 받침 뒤에서도 '로' 다
  return word + (final === 0 || (withFinal === "으로" && final === 8) ? without : withFinal);
}

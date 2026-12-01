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

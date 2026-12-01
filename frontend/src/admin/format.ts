export function formatClock(time: number | string | Date) {
  return new Date(time).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit" });
}

export function formatCount(value: number) {
  return value.toLocaleString("ko-KR");
}

export function percent(part: number, total: number) {
  if (!total) return "–";
  const value = (part / total) * 100;
  return `${value === 100 ? 100 : value.toFixed(1)}%`;
}

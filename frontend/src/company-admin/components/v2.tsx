// 시안 v17의 업무 화면에서 같이 쓰는 작은 조각들
import type { ReactNode } from "react";

export type ChipTone = "blue" | "amber" | "red" | "green" | "gray";

export function Chip({ tone, children }: { tone: ChipTone; children: ReactNode }) {
  return <span className={`chip ${tone}`}>{children}</span>;
}

export function Seg<K extends string>({
  label,
  options,
  value,
  onPick,
}: {
  label: string;
  options: [K, ReactNode][];
  value: K;
  onPick: (key: K) => void;
}) {
  return (
    <span className="seg" role="group" aria-label={label}>
      {options.map(([key, text]) => (
        <button key={key} type="button" aria-pressed={value === key} onClick={() => onPick(key)}>
          {text}
        </button>
      ))}
    </span>
  );
}

// 표 안의 '막대 + 값' 칸
export function BarCell({ value, max, text }: { value: number; max: number; text: string }) {
  return (
    <td>
      <span className="slq">
        <span className="slbar" aria-hidden="true">
          <i style={{ width: `${max ? Math.round((value / max) * 100) : 0}%` }} />
        </span>
        <b>{text}</b>
      </span>
    </td>
  );
}

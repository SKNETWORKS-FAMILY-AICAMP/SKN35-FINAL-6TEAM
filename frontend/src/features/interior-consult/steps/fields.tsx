import { useId, useState, type ReactNode } from "react";
import { cm } from "../types";

/** cm 로 적고 mm 로 넘긴다. 적는 동안에는 글자를 건드리지 않고, 범위를 벗어나면 이유를 보인다. */
export function CmField({
  label,
  value,
  min,
  max,
  placeholder,
  hint,
  onChange,
  testId,
}: {
  label: string;
  value: number | null;
  min: number;
  max: number;
  placeholder?: string;
  hint?: string;
  onChange: (mm: number) => void;
  testId?: string;
}) {
  const id = useId();
  const [typed, setTyped] = useState<string | null>(null);
  const shown = typed ?? (value === null ? "" : cm(value));
  const mm = Math.round(Number(shown.replace(",", ".")) * 10);
  const problem = !shown.trim()
    ? null
    : !Number.isFinite(mm)
      ? "숫자로 적어 주세요."
      : mm < min || mm > max
        ? `${cm(min)}~${cm(max)}cm로 적어 주세요.`
        : null;
  return (
    <div className="pc-field ic-field">
      <label htmlFor={id}>{label}</label>
      <span className="ic-unit">
        <input
          id={id}
          type="text"
          inputMode="decimal"
          autoComplete="off"
          data-testid={testId}
          placeholder={placeholder}
          value={shown}
          aria-invalid={problem !== null}
          aria-describedby={problem || hint ? `${id}-note` : undefined}
          onChange={(event) => {
            const next = event.target.value;
            setTyped(next);
            const size = Math.round(Number(next.replace(",", ".")) * 10);
            if (next.trim() && Number.isFinite(size) && size >= min && size <= max) onChange(size);
          }}
          onBlur={() => {
            if (!problem) setTyped(null);
          }}
        />
        <i aria-hidden="true">cm</i>
      </span>
      {(problem || hint) && (
        <small id={`${id}-note`} className={problem ? "pc-error" : "ic-hint"}>
          {problem ?? hint}
        </small>
      )}
    </div>
  );
}

/** 여러 값 가운데 하나 */
export function Segments<T extends string | number>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  const name = useId();
  return (
    <fieldset className="ic-segments">
      <legend>{label}</legend>
      <div>
        {options.map((option) => (
          <label key={option.value}>
            <input
              type="radio"
              name={name}
              checked={option.value === value}
              onChange={() => onChange(option.value)}
            />
            <span>{option.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function StepHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <header className="pc-page-heading ic-heading">
      <h1 tabIndex={-1}>{title}</h1>
      {children && <p className="pc-muted">{children}</p>}
    </header>
  );
}

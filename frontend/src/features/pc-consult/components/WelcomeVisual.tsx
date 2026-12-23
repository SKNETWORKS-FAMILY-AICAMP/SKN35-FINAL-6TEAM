import { useId } from "react";
import "./welcomeVisual.css";

function Fan({
  x,
  y,
  radius = 26,
  tint = "#8198f2",
}: {
  x: number;
  y: number;
  radius?: number;
  tint?: string;
}) {
  return (
    <g transform={`translate(${x} ${y}) scale(${radius / 26})`}>
      <rect
        x="-29"
        y="-29"
        width="58"
        height="58"
        rx="8"
        fill="#0a171b"
        stroke="#747884"
        strokeWidth="1"
      />
      {[-23, 23].flatMap((cx) =>
        [-23, 23].map((cy) => (
          <circle key={`${cx}:${cy}`} cx={cx} cy={cy} r="1.6" fill="#c4c6cd" />
        )),
      )}
      <circle r="25" fill="#101e24" stroke="#a6aab4" strokeWidth="1.4" />
      <circle
        className="bw-product-ring-glow"
        r="23"
        fill="none"
        stroke={tint}
        strokeWidth="6"
        opacity=".24"
      />
      <circle r="22.9" fill="none" stroke={tint} strokeWidth="2.7" />
      <circle r="20.3" fill="none" stroke="#dbe0f5" strokeWidth=".6" opacity=".6" />
      <g className="bw-product-fan-rotor">
        <circle r="20" fill="none" />
        {Array.from({ length: 7 }, (_, i) => (
          <path
            key={i}
            d="M-3-5C-13-11-14-18-5-20C5-21 9-16 8-11L4-4Z"
            transform={`rotate(${(i * 360) / 7})`}
            fill="#707480"
            stroke="#bfc2cb"
            strokeWidth=".45"
          />
        ))}
      </g>
      <circle r="6.5" fill="#1b3435" stroke="#c5cbe2" strokeWidth="1" />
      <circle r="3" fill="#acb0ba" />
      <path
        d="M-15-17A23 23 0 0 1 14-18"
        fill="none"
        stroke="#e0e6ff"
        strokeWidth="1.2"
        strokeLinecap="round"
        opacity=".8"
      />
    </g>
  );
}

/** 외부 이미지나 상품 사양을 사용하지 않는 장식용 PC 구성 예시입니다. */
export function WelcomeVisual({
  frameless = false,
  showCaption = true,
}: {
  frameless?: boolean;
  showCaption?: boolean;
}) {
  const id = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const paint = (name: string) => `url(#${id}-${name})`;
  return (
    <figure className={`bw-welcome-visual${frameless ? " bw-welcome-visual-frameless" : ""}`}>
      <svg viewBox="0 0 560 390" role="img" aria-label="PC 구성 예시 일러스트" focusable="false">
        <defs>
          <radialGradient id={`${id}-atmosphere`} cx=".52" cy=".45" r=".7">
            <stop stopColor="#1c254a" />
            <stop offset=".57" stopColor="#102b2c" />
            <stop offset="1" stopColor="#0c2023" />
          </radialGradient>
          <radialGradient id={`${id}-halo`}>
            <stop stopColor="#90a4f6" stopOpacity=".36" />
            <stop offset="1" stopColor="#4c65cb" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={`${id}-top`} x1="0" y1="0" x2=".7" y2="1">
            <stop stopColor="#e1e2e6" />
            <stop offset=".38" stopColor="#9a9da6" />
            <stop offset=".65" stopColor="#646873" />
            <stop offset="1" stopColor="#2a4145" />
          </linearGradient>
          <linearGradient id={`${id}-frame`} x1="0" y1="0" x2="1" y2=".8">
            <stop stopColor="#d6d8dd" />
            <stop offset=".09" stopColor="#9296a2" />
            <stop offset=".24" stopColor="#323852" />
            <stop offset=".85" stopColor="#2a4543" />
            <stop offset="1" stopColor="#939ab4" />
          </linearGradient>
          <linearGradient id={`${id}-front`} x1="0" y1="0" x2="1" y2=".3">
            <stop stopColor="#d9dce7" />
            <stop offset=".12" stopColor="#878b99" />
            <stop offset=".35" stopColor="#282e45" />
            <stop offset="1" stopColor="#4e5260" />
          </linearGradient>
          <linearGradient id={`${id}-interior`} x1="0" y1="0" x2="1" y2="1">
            <stop stopColor="#10292a" />
            <stop offset=".6" stopColor="#09181e" />
            <stop offset="1" stopColor="#181d30" />
          </linearGradient>
          <linearGradient id={`${id}-glass`} x1="0" y1="0" x2="1" y2=".7">
            <stop stopColor="#eef0fa" stopOpacity=".25" />
            <stop offset=".42" stopColor="#c7cde5" stopOpacity=".03" />
            <stop offset=".43" stopColor="#ffffff" stopOpacity=".18" />
            <stop offset=".55" stopColor="#c4cae0" stopOpacity=".03" />
            <stop offset="1" stopColor="#a7afce" stopOpacity=".025" />
          </linearGradient>
          <linearGradient id={`${id}-steel`} x1="0" y1="0" x2="0" y2="1">
            <stop stopColor="#edeef4" />
            <stop offset=".12" stopColor="#bbbec6" />
            <stop offset=".2" stopColor="#687c7b" />
            <stop offset=".8" stopColor="#233b3e" />
            <stop offset="1" stopColor="#b7bbc5" />
          </linearGradient>
          <linearGradient id={`${id}-light`}>
            <stop stopColor="#728bf0" stopOpacity=".1" />
            <stop offset=".5" stopColor="#b5c4ff" />
            <stop offset="1" stopColor="#728bf0" stopOpacity=".1" />
          </linearGradient>
          <linearGradient id={`${id}-pedestal`} x1="0" y1="0" x2="0" y2="1">
            <stop stopColor={frameless ? "#e6e8f1" : "#313958"} />
            <stop offset=".2" stopColor={frameless ? "#d6d9e6" : "#1a2037"} />
            <stop offset="1" stopColor={frameless ? "#bec0c7" : "#0d2227"} />
          </linearGradient>
          <pattern id={`${id}-mesh`} width="4" height="4" patternUnits="userSpaceOnUse">
            <circle cx="1" cy="1" r=".7" fill="#484e68" opacity=".45" />
          </pattern>
          <pattern id={`${id}-floor`} width="38" height="38" patternUnits="userSpaceOnUse">
            <path d="M38 0H0V38" fill="none" stroke="#a0aee7" strokeWidth=".5" opacity=".11" />
          </pattern>
          <filter id={`${id}-glow`} x="-100%" y="-100%" width="300%" height="300%">
            <feGaussianBlur stdDeviation="8" />
          </filter>
          <filter id={`${id}-shadow`} x="-40%" y="-30%" width="180%" height="190%">
            <feDropShadow
              dx="-5"
              dy="17"
              stdDeviation="12"
              floodColor="#000f13"
              floodOpacity={frameless ? ".25" : ".7"}
            />
          </filter>
        </defs>

        {!frameless && <rect width="560" height="390" rx="28" fill={paint("atmosphere")} />}
        <ellipse
          className="bw-product-ambient"
          cx="306"
          cy="194"
          rx="202"
          ry="163"
          fill={paint("halo")}
        />
        <path
          className="bw-product-deco"
          d="M0 331 560 190v200H0Z"
          fill={paint("floor")}
          opacity=".55"
        />
        <path
          className="bw-product-deco"
          d="M28 321 292 246 528 313M75 343l219-64 179 45"
          fill="none"
          stroke="#808dbf"
          strokeWidth=".6"
          opacity=".18"
        />
        <ellipse
          cx="290"
          cy="339"
          rx="179"
          ry="33"
          fill="#030f14"
          opacity={frameless ? ".12" : ".55"}
          filter={paint("glow")}
        />
        <ellipse
          className="bw-product-disc-side"
          cx="292"
          cy="339"
          rx="160"
          ry="31"
          fill={paint("pedestal")}
        />
        <ellipse
          className="bw-product-disc-top"
          cx="292"
          cy="332"
          rx="160"
          ry="29"
          fill={frameless ? "#dde0ea" : "#19203c"}
          stroke={frameless ? "#bbbec6" : "#474f6e"}
          strokeWidth=".6"
        />
        <path
          d="M137 337c29 22 255 34 311-3"
          fill="none"
          stroke={paint("light")}
          strokeWidth="1"
          opacity=".6"
        />

        <g className="bw-product-tower" filter={paint("shadow")}>
          <path
            d="m175 286 13 3v25l-13-4Zm163 40 14 3v24l-14-4Zm65-37 12-6v24l-12 6Z"
            fill="#07181b"
            stroke="#3a405a"
            strokeWidth=".6"
          />
          <path
            d="m165 57 71-34 193 46-72 34Z"
            fill={paint("top")}
            stroke="#dbdde7"
            strokeWidth=".9"
          />
          <path d="m181 56 56-25 172 40-54 25Z" fill="#162d30" stroke="#999ead" strokeWidth=".7" />
          {Array.from({ length: 17 }, (_, n) => (
            <path
              key={n}
              d={`m${202 + n * 9.2} ${48 + n * 2.15} 27-12`}
              stroke="#a8acb8"
              strokeWidth="2"
              opacity=".65"
            />
          ))}
          <path
            d="m165 57 192 46v238l-192-46Z"
            fill={paint("frame")}
            stroke="#bfc4d8"
            strokeWidth=".9"
          />
          <path
            d="m357 103 72-34v238l-72 34Z"
            fill={paint("front")}
            stroke="#a4aac2"
            strokeWidth=".8"
          />

          <g transform="matrix(1 .2396 0 1 165 57)">
            <rect
              x="7"
              y="8"
              width="178"
              height="216"
              rx="3"
              fill={paint("interior")}
              stroke="#72788b"
              strokeWidth=".75"
            />
            <rect
              x="19"
              y="24"
              width="148"
              height="153"
              rx="3"
              fill="#112b29"
              stroke="#32374b"
              strokeWidth=".6"
            />
            <g fill="none" stroke="#343c5e" strokeWidth=".7" opacity=".85">
              <path d="M29 45h23v25h24m-44 8h15v37h30m-50 16h28v11h90M80 36v15h13v26m55-32h-12v73h-12m29 34h-22v15H74" />
              <path d="M35 36v18m7 2v11M26 88h8v39m76-87v82h18m25-61h8v47h-12M62 108v16H46" />
              {[29, 46, 75, 96, 147].map((x) => (
                <circle key={x} cx={x} cy={128 + (x % 3) * 7} r="1.6" fill="#7a7f8e" />
              ))}
            </g>
            <rect x="29" y="34" width="44" height="19" rx="2" fill="#5e626e" />
            {Array.from({ length: 9 }, (_, i) => (
              <path key={i} d={`M${32 + i * 4.5} 36v15`} stroke="#20253b" strokeWidth="1.7" />
            ))}
            <rect x="24" y="63" width="12" height="62" rx="1" fill="#646771" />
            {Array.from({ length: 12 }, (_, i) => (
              <path key={i} d={`M25 ${66 + i * 4.7}h10`} stroke="#262b3d" strokeWidth="1.5" />
            ))}

            <path
              d="M79 70C79 48 91 32 106 30s28 1 35 20"
              fill="none"
              stroke="#050f14"
              strokeWidth="7"
            />
            <path
              d="M87 75C84 51 99 40 109 40s18 3 26 13"
              fill="none"
              stroke="#07151a"
              strokeWidth="6"
            />
            <path
              d="M79 69C79 48 91 32 106 30s28 1 35 20M87 75C84 51 99 40 109 40s18 3 26 13"
              fill="none"
              stroke="#6c7285"
              strokeWidth="1"
              opacity=".7"
            />
            <rect
              x="54"
              y="67"
              width="48"
              height="48"
              rx="7"
              fill="#0b1c20"
              stroke="#797d8a"
              strokeWidth="1"
            />
            <rect
              x="59"
              y="72"
              width="38"
              height="38"
              rx="6"
              fill="#282e44"
              stroke="#a7b5eb"
              strokeWidth="1.3"
            />
            <circle cx="78" cy="91" r="12" fill="#0d2928" stroke="#8698e2" strokeWidth="1.4" />
            <path d="M72 88h5v5h-5Zm7-5h5v5h-5Zm0 7h5v5h-5Z" fill="#b2bff4" />
            {[117, 130, 143].map((x) => (
              <g key={x}>
                <rect
                  x={x}
                  y="59"
                  width="8"
                  height="65"
                  rx="1"
                  fill="#1e2337"
                  stroke="#757a88"
                  strokeWidth=".6"
                />
                <rect
                  x={x + 1.5}
                  y="60"
                  width="5"
                  height="58"
                  rx="1"
                  fill="#8a9ad9"
                  opacity={x === 130 ? ".9" : ".55"}
                />
                <path d={`M${x + 2} 65v47`} stroke="#d1daff" strokeWidth=".6" />
              </g>
            ))}

            <g transform="translate(19 145)">
              <path
                d="M0 3 10-5h137l8 7v32H0Z"
                fill={paint("steel")}
                stroke="#858892"
                strokeWidth=".7"
              />
              <path d="M7 9h139v18H7Z" fill="#14282a" />
              {Array.from({ length: 24 }, (_, n) => (
                <path key={n} d={`M${10 + n * 4} 10v16`} stroke="#5d616c" strokeWidth="1.3" />
              ))}
              <path d="M0 1h153" stroke="#cfd5eb" strokeWidth="1.3" />
              <path d="M10 31h131" stroke="#9aabf1" strokeWidth="1.8" />
              <rect
                x="115"
                y="9"
                width="30"
                height="17"
                rx="2"
                fill="#272c3f"
                stroke="#5e6371"
                strokeWidth=".7"
              />
              <path d="M121 14h17m-17 5h12" stroke="#a9acb6" strokeWidth="1.4" />
              <rect
                x="143"
                y="-3"
                width="9"
                height="7"
                fill="#09191b"
                stroke="#5a5e6b"
                strokeWidth=".8"
              />
            </g>
            <path d="M168 150c11-12 9-31 9-44" fill="none" stroke="#171b2c" strokeWidth="6" />
            <path d="M168 150c11-12 9-31 9-44" fill="none" stroke="#838896" strokeWidth="1" />
            <path d="M8 193h176v31H8Z" fill="#142e2c" />
            <path d="M8 193h176" stroke="#777d8e" strokeWidth=".6" />
            {Array.from({ length: 14 }, (_, n) => (
              <rect
                key={n}
                x={21 + n * 5}
                y="203"
                width="2"
                height="11"
                rx="1"
                fill="#545967"
                opacity=".6"
              />
            ))}
            <path d="M129 207h34m-34 4h23" stroke="#787c89" strokeWidth="1" />
            <rect x="8" y="9" width="177" height="215" rx="3" fill={paint("glass")} />
            <path d="M9 11 169 11 10 185Z" fill="#d7dfff" opacity=".035" />
            <path d="M10 12v209" stroke="#d5dcf7" strokeWidth=".7" opacity=".7" />
            {[13, 179].flatMap((x) =>
              [15, 216].map((y) => (
                <g key={`${x}:${y}`}>
                  <circle cx={x} cy={y} r="2" fill="#868a96" />
                  <path d={`M${x - 0.8} ${y}h1.6`} stroke="#21273d" strokeWidth=".6" />
                </g>
              )),
            )}
          </g>

          <g transform="matrix(1 -.4722 0 1 357 103)">
            <path d="M5 8h62v218H5Z" fill="#0b1c21" stroke="#3c435f" strokeWidth=".6" />
            <Fan x={36} y={46} radius={25} tint="#a0aee6" />
            <Fan x={36} y={117} radius={25} tint="#8293d7" />
            <Fan x={36} y={188} radius={25} tint="#b1badc" />
            <rect x="5" y="8" width="62" height="218" fill={paint("mesh")} opacity=".5" />
            <path d="M3 8v218" stroke="#b2bde9" strokeWidth="1" opacity=".8" />
            <path d="M68 9v216" stroke="#8b9ce1" strokeWidth=".8" opacity=".45" />
            <rect x="15" y="231" width="43" height="2" rx="1" fill="#525a79" />
            <circle cx="53" cy="2" r="2.2" fill="#bbc7f7" />
            <rect x="20" y="1" width="8" height="2" rx=".8" fill="#8f93a1" />
            <rect x="32" y="1" width="8" height="2" rx=".8" fill="#8f93a1" />
          </g>
          <path d="m165 57 192 46v238" fill="none" stroke="#b4bbd9" strokeWidth=".7" opacity=".8" />
          <path d="m357 103 72-34" fill="none" stroke="#b7beda" strokeWidth="1" />
        </g>

        <g className="bw-product-reflection" opacity=".6">
          <ellipse
            cx="363"
            cy="344"
            rx="39"
            ry="7"
            fill="#859aec"
            opacity=".15"
            filter={paint("glow")}
          />
          <ellipse
            cx="229"
            cy="322"
            rx="48"
            ry="9"
            fill="#677dd6"
            opacity=".14"
            filter={paint("glow")}
          />
        </g>
        <path
          className="bw-product-deco"
          d="M66 150h35m-17-17v34M469 237h22m-11-11v22"
          stroke="#8a99d4"
          strokeWidth=".6"
          opacity=".35"
        />
        <circle className="bw-product-deco" cx="100" cy="274" r="2" fill="#8e9bd1" opacity=".5" />
        <circle className="bw-product-deco" cx="458" cy="139" r="1.5" fill="#b4bee7" opacity=".7" />
        <path
          className="bw-product-deco"
          d="M49 349h57m348-285h56"
          stroke="#b3bbd9"
          strokeWidth=".6"
          opacity=".2"
        />
      </svg>
      {showCaption && <figcaption>PC 구성 예시 일러스트 · 실제 상품 사진이 아닙니다.</figcaption>}
    </figure>
  );
}

/** 견적에 붙는 배치 그림. 인쇄해도 치수를 읽을 수 있게 선과 글자로만 그린다. */
import { footprint, openingRect, outline, seatedSet } from "./arrange";
import { cm, type Placement, type Room } from "./types";

export function PlanSketch({ room, items }: { room: Room; items: Placement[] }) {
  const sitting = seatedSet(items);
  const pad = 420;
  return (
    <svg
      className="ic-plan"
      viewBox={`${-pad} ${-pad / 2} ${room.width + pad * 1.5} ${room.depth + pad * 1.5}`}
      role="img"
      aria-label={`가로 ${cm(room.width)}cm 세로 ${cm(room.depth)}cm 방의 배치 그림`}
    >
      <rect className="ic-plan-room" width={room.width} height={room.depth} />
      {room.openings.map((opening) => {
        const rect = openingRect({ ...opening, clear: opening.clear || 90 }, room);
        return (
          rect && (
            <g key={opening.id} className={`ic-plan-${opening.kind}`}>
              <rect x={rect.x} y={rect.y} width={rect.width} height={rect.depth} />
              <text x={rect.x + rect.width / 2} y={rect.y + rect.depth / 2}>
                {opening.kind === "door" ? "문" : "창"}
              </text>
            </g>
          )
        );
      })}
      {items
        .filter((item) => !sitting.has(item))
        .map((item) => {
          const rect = footprint(item);
          const shape = outline(item);
          const x = rect.x + rect.width / 2;
          const y = rect.y + rect.depth / 2;
          return (
            <g key={item.id} className="ic-plan-item">
              {shape ? (
                <polygon points={shape.map((at) => `${at.x},${at.y}`).join(" ")} />
              ) : (
                <rect x={rect.x} y={rect.y} width={rect.width} height={rect.depth} />
              )}
              <text x={x} y={y - 70}>
                {item.label}
              </text>
              <text x={x} y={y + 90} className="ic-plan-size">
                {shape
                  ? `${cm(item.width)}×${cm(item.depth)} · ${item.angle}도`
                  : `${cm(rect.width)}×${cm(rect.depth)}`}
              </text>
            </g>
          );
        })}
      <text className="ic-plan-size" x={room.width / 2} y={room.depth + 230}>
        {cm(room.width)}cm
      </text>
      <text className="ic-plan-size" transform={`translate(-170 ${room.depth / 2}) rotate(-90)`}>
        {cm(room.depth)}cm
      </text>
    </svg>
  );
}

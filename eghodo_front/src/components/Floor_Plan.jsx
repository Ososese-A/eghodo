import { useMemo } from "react";

const toPath = (shape) =>
  shape
    .flat()
    .map((ring) => `M${ring.map(([x, y]) => `${x.toFixed(3)} ${(-y).toFixed(3)}`).join("L")}Z`)
    .join("");

/** The middle of a room and how wide it is on the page, for its name. */
function middle(room) {
  const points = room.polygon[0][0];
  const xs = points.map(([x]) => x);
  const ys = points.map(([, y]) => y);
  return [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2, Math.max(...xs) - Math.min(...xs)];
}

/**
 * One floor, drawn from the measured plan. `marks` are numbered snags: [{id, number, place, severity}].
 */
export default function Floor_Plan({ storey, chosen, marks = [], markId, names = true, onRoom, onMark, onSpot, children }) {
  const { box, size } = useMemo(() => {
    const points = storey.outline.flat(2);
    const xs = points.map(([x]) => x);
    const ys = points.map(([, y]) => y);
    const [left, top] = [Math.min(...xs) - 0.3, -Math.max(...ys) - 0.3];
    const [width, height] = [Math.max(...xs) - Math.min(...xs) + 0.6, Math.max(...ys) - Math.min(...ys) + 0.6];
    return { box: `${left} ${top} ${width} ${height}`, size: Math.max(width, height) };
  }, [storey]);

  const pickSpot = (event) => {
    if (!onSpot) return;
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(event.currentTarget.getScreenCTM().inverse());
    onSpot([point.x, -point.y]);
  };

  return (
    <svg className="floor_plan" viewBox={box} role="group" aria-label={`Plan of ${storey.name}`} onClick={pickSpot}>
      {storey.rooms.map((room) => (
        <path
          key={room.id}
          d={toPath(room.polygon)}
          className={`room ${room.id === chosen ? "chosen" : ""} ${onRoom ? "can_press" : ""}`}
          onClick={onRoom && (() => onRoom(room.id))}
        >
          <title>{room.name}</title>
        </path>
      ))}
      <path d={toPath(storey.walls)} className="walls" fillRule="evenodd" />
      {names &&
        storey.rooms.map((room) => {
          const [x, y, wide] = middle(room);
          const small = Math.min(size / 32, (wide / Math.max(room.name.length, 4)) * 1.6);
          return (
            <text key={room.id} x={x} y={-y} fontSize={small} className="room_name">
              {room.name}
            </text>
          );
        })}
      {children}
      {marks.map((mark) => (
        <g
          key={mark.id}
          className={`mark ${mark.severity} ${mark.id === markId ? "chosen" : ""}`}
          transform={`translate(${mark.place[0]} ${-mark.place[1]})`}
          onClick={(event) => {
            event.stopPropagation();
            onMark?.(mark.id);
          }}
        >
          <circle r={size / 42} />
          <text fontSize={size / 36} dy="0.35em">
            {mark.number}
          </text>
        </g>
      ))}
    </svg>
  );
}

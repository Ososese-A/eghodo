import { useEffect, useRef, useState } from "react";

import House_Viewer from "../viewer/House_Viewer";
import Floor_Choice from "./Floor_Choice";
import Floor_Plan from "./Floor_Plan";
import { Working } from "./Notice";

/**
 * The house in 3D with its small plan. `files` are the three addresses from the server, and
 * `fallback` is shown on a phone that cannot show 3D.
 */
export default function Walkthrough({ files, onReady, fallback }) {
  const box = useRef(null);
  const viewer = useRef(null);
  const [state, setState] = useState({ mode: "walk", storey: 0, room: null });
  const [about, setAbout] = useState(null);
  const [part, setPart] = useState(0);
  const [failed, setFailed] = useState(false);
  const [showPlan, setShowPlan] = useState(true);
  const [used, setUsed] = useState(false);
  // A new signature on the same files is no reason to load the house again.
  const latest = useRef({ files, onReady });
  latest.current = { files, onReady };

  useEffect(() => {
    let current = true;
    let house;
    setAbout(null);
    setFailed(false);
    try {
      house = new House_Viewer(box.current, (next) => current && setState(next));
    } catch {
      setFailed(true);
      return undefined;
    }
    viewer.current = house;
    house
      .load(latest.current.files, (next) => current && setPart(next))
      .then(() => {
        if (!current) return;
        setAbout(house.about);
        latest.current.onReady?.(house);
      })
      .catch(() => current && setFailed(true));
    return () => {
      current = false;
      house.dispose();
    };
  }, [files.version]);

  if (failed) {
    return (
      <div className="walkthrough failed">
        {fallback || <p>This browser cannot show the house in 3D. Try a newer phone or another browser.</p>}
      </div>
    );
  }

  const storey = about?.storeys[state.storey];
  const room = storey?.rooms.find((item) => item.id === state.room);
  const inside = state.mode === "walk";

  return (
    <div className="walkthrough" onPointerDown={() => setUsed(true)} onKeyDown={() => setUsed(true)}>
      <div className="view" ref={box} />
      {!about && <Working part={part || undefined}>Opening the house</Working>}
      {about && (
        <>
          <div className="view_top">
            <Floor_Choice storeys={about.storeys} value={state.storey} onChange={(number) => viewer.current.goToStorey(number)} />
            <div className="choice" role="group" aria-label="View">
              <button type="button" aria-pressed={inside} onClick={() => viewer.current.walkInside()}>
                Walk
              </button>
              <button type="button" aria-pressed={!inside} onClick={() => viewer.current.setMode("dollhouse")}>
                From above
              </button>
            </div>
          </div>
          {!used && inside && <p className="view_help">Drag to look around. Tap the floor to walk there.</p>}
          {inside && room && (
            <p className="view_room">
              <strong>{room.name}</strong> {room.area.toFixed(1)} m²
            </p>
          )}
          <div className={`mini_plan ${showPlan ? "" : "closed"}`}>
            <button type="button" className="link" aria-expanded={showPlan} onClick={() => setShowPlan(!showPlan)}>
              {showPlan ? "Hide plan" : "Show plan"}
            </button>
            {showPlan && (
              <Floor_Plan
                storey={{ ...storey, outline: storey.walls }}
                chosen={inside ? state.room : null}
                names={false}
                onRoom={(id) => viewer.current.goToRoom(id)}
              />
            )}
          </div>
          <p className="impression">Artist's impression</p>
        </>
      )}
    </div>
  );
}

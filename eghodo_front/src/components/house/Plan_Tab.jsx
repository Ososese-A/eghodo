import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { api, upload } from "../../utils/api_action";
import { asSize, plural } from "../../utils/format_action";
import { useTask } from "../../utils/use_load";
import Floor_Choice from "../Floor_Choice";
import Floor_Plan from "../Floor_Plan";
import { Problem, Working } from "../Notice";

export default function Plan_Tab({ house, setHouse }) {
  const [replacing, setReplacing] = useState(false);
  const busy = house.status === "reading" || house.status === "building";
  const showUpload = !busy && (!house.plan || replacing || (house.status === "failed" && !house.walkthrough));

  return (
    <>
      {showUpload && (
        <Drawings
          house={house}
          onDone={(next) => {
            setReplacing(false);
            setHouse(next);
          }}
        />
      )}
      {house.plan && house.status !== "reading" && (
        <Check_Plan key={house.drawings.join() + house.plan.storeys.length} house={house} setHouse={setHouse} busy={busy} />
      )}
      {house.plan && !showUpload && !busy && (
        <p>
          Made from {house.drawings.join(", ")}.{" "}
          <button type="button" className="link" onClick={() => setReplacing(true)}>
            Use other drawings
          </button>
        </p>
      )}
    </>
  );
}

function Drawings({ house, onDone }) {
  const [files, setFiles] = useState([]);
  const [part, setPart] = useState(0);
  const { busy, error, fields, run } = useTask();
  const input = useRef(null);

  const move = (index, by) => {
    const next = [...files];
    [next[index], next[index + by]] = [next[index + by], next[index]];
    setFiles(next);
  };
  const send = async () => {
    const answer = await run(() => upload(`/houses/${house.id}/drawings`, files.map((file) => ["files", file]), setPart));
    if (answer) onDone(answer.data);
  };

  return (
    <section className="drawings">
      <h2>Add the drawing</h2>
      <p>
        Best is one IFC file of the whole house. In Revit choose File, Export, IFC. It holds every floor with its heights.
      </p>
      <p>
        Without an IFC, send one DXF floor plan for each floor. Leave out sections, elevations, site plans and roof plans. If you have
        a DWG, open it in AutoCAD and choose Save As, then DXF.
      </p>
      <input
        ref={input}
        id="drawings"
        type="file"
        multiple
        accept=".dxf,.ifc,.dwg"
        onChange={(event) => setFiles([...event.target.files].toSorted((a, b) => a.name.localeCompare(b.name, "en", { numeric: true })))}
      />
      <label htmlFor="drawings" className="file_label">
        {files.length ? "Choose other files" : "Choose files"}
      </label>
      {files.length > 1 && <p>The lowest floor must be first.</p>}
      <ol>
        {files.map((file, index) => (
          <li key={file.name}>
            <span>{file.name}</span>
            {files.length > 1 && (
              <span className="actions">
                <button type="button" disabled={!index} aria-label={`Move ${file.name} down one floor`} onClick={() => move(index, -1)}>
                  ↑
                </button>
                <button
                  type="button"
                  disabled={index === files.length - 1}
                  aria-label={`Move ${file.name} up one floor`}
                  onClick={() => move(index, 1)}
                >
                  ↓
                </button>
              </span>
            )}
          </li>
        ))}
      </ol>
      <Problem>{fields.files || error}</Problem>
      {busy ? (
        <Working part={part}>Sending the drawings</Working>
      ) : (
        files.length > 0 && (
          <button type="button" className="main" onClick={send}>
            Read the drawing
          </button>
        )
      )}
    </section>
  );
}

/** The developer looks over what was read, corrects names and heights, and approves it. */
function Check_Plan({ house, setHouse, busy }) {
  const [storeys, setStoreys] = useState(house.plan.storeys);
  const [number, setNumber] = useState(0);
  const [chosen, setChosen] = useState(null);
  const [furnished, setFurnished] = useState(house.furnished);
  const { busy: sending, error, run } = useTask();
  const goTo = useNavigate();
  const wasBuilding = useRef(false);
  const storey = storeys[number];
  const canChangeHeights = house.plan.source === "dxf";

  useEffect(() => {
    // Take the person to the finished walkthrough when they waited here for it.
    if (wasBuilding.current && house.status === "ready") goTo(`/houses/${house.id}/walkthrough`);
    wasBuilding.current = house.status === "building";
  }, [house.status, house.id, goTo]);

  const changeStorey = (change) => setStoreys(storeys.map((item, index) => (index === number ? { ...item, ...change } : item)));
  const changeIn = (list, id, change) =>
    changeStorey({ [list]: storey[list].map((item) => (item.id === id ? { ...item, ...change } : item)) });

  const approve = async () => {
    const answer = await run(() => api(`/houses/${house.id}/plan`, { method: "PUT", body: { storeys, furnished } }));
    if (answer) setHouse(answer.data);
  };

  return (
    <section className="check_plan">
      <div>
        <Floor_Choice storeys={storeys} value={number} onChange={setNumber} />
        <Floor_Plan storey={storey} chosen={chosen} onRoom={setChosen}>
          {storey.openings.map((opening) => (
            <path
              key={opening.id}
              className={`opening ${opening.kind === "opening" ? "gap" : opening.kind} ${opening.id === chosen ? "chosen" : ""}`}
              d={`M${opening.shape.map(([x, y]) => `${x} ${-y}`).join("L")}Z`}
              onClick={() => setChosen(opening.id)}
            />
          ))}
        </Floor_Plan>
      </div>
      <div className="plan_lists">
        <h2>{house.status === "check" ? "Is this right?" : "The plan"}</h2>
        {house.plan.problems.map((problem) => (
          <p key={problem} className="problem">
            {problem}
          </p>
        ))}
        <p>Check the names and sizes against your drawing. The shape comes from the drawing itself.</p>
        {canChangeHeights && (
          <div className="heights">
            <Number_Box label="Ceiling height, m" value={storey.ceiling} onChange={(ceiling) => changeStorey({ ceiling })} />
            <Number_Box
              label="Floor to floor, m"
              value={storey.floor_to_floor}
              onChange={(floor_to_floor) => changeStorey({ floor_to_floor })}
            />
          </div>
        )}
        <h3>{plural(storey.rooms.length, "room")}</h3>
        <ul className="room_list">
          {storey.rooms.map((room) => (
            <li key={room.id} className={room.id === chosen ? "chosen" : ""}>
              <input
                aria-label={`Name of ${room.name}`}
                value={room.name}
                maxLength={60}
                onFocus={() => setChosen(room.id)}
                onChange={(event) => changeIn("rooms", room.id, { name: event.target.value })}
              />
              <span>{asSize(room)}</span>
            </li>
          ))}
        </ul>
        {canChangeHeights && (
          <details>
            <summary>Doors and windows</summary>
            <p>A floor plan does not show heights, so these are the usual ones. Correct them before you check a site scan.</p>
            <table>
              <thead>
                <tr>
                  <th>Type</th>
                  <th className="number">Width, m</th>
                  <th>Bottom, m</th>
                  <th>Top, m</th>
                </tr>
              </thead>
              <tbody>
                {storey.openings.map((opening) => (
                  <tr key={opening.id} className={opening.id === chosen ? "chosen" : ""} onFocus={() => setChosen(opening.id)}>
                    <td>
                      <select
                        aria-label="Type"
                        value={opening.kind}
                        onChange={(event) => changeIn("openings", opening.id, { kind: event.target.value })}
                      >
                        <option value="door">Door</option>
                        <option value="window">Window</option>
                        <option value="opening">Open gap</option>
                      </select>
                    </td>
                    <td className="number">{opening.width.toFixed(2)}</td>
                    <td>
                      <Number_Box hidden label="Bottom, m" value={opening.sill} onChange={(sill) => changeIn("openings", opening.id, { sill })} />
                    </td>
                    <td>
                      <Number_Box hidden label="Top, m" value={opening.head} onChange={(head) => changeIn("openings", opening.id, { head })} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        )}
        <label className="tick">
          <input type="checkbox" checked={furnished} onChange={(event) => setFurnished(event.target.checked)} />
          Show simple furniture
        </label>
        <Problem>{error}</Problem>
        <button type="button" className="main" disabled={busy || sending} onClick={approve}>
          {house.walkthrough ? "Approve and build again" : "Approve and build the walkthrough"}
        </button>
      </div>
    </section>
  );
}

function Number_Box({ label, value, onChange, hidden }) {
  return (
    <label className="number_box">
      <span className={hidden ? "hidden" : ""}>{label}</span>
      <input
        type="number"
        step="0.05"
        min="0"
        max="9"
        value={Number.isNaN(value) ? "" : value}
        onChange={(event) => onChange(event.target.valueAsNumber)}
      />
    </label>
  );
}

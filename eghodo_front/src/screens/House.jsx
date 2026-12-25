import { NavLink, Navigate, useNavigate, useParams } from "react-router-dom";

import { Problem, Working } from "../components/Notice";
import Plan_Tab from "../components/house/Plan_Tab";
import Scans_Tab from "../components/house/Scans_Tab";
import Snags_Tab from "../components/house/Snags_Tab";
import Walk_Tab from "../components/house/Walk_Tab";
import { api } from "../utils/api_action";
import { useLoad, useRepeat, useTask } from "../utils/use_load";

const TABS = [
  ["plan", "Plan", Plan_Tab],
  ["walkthrough", "Walkthrough", Walk_Tab],
  ["scans", "Site scans", Scans_Tab],
  ["snags", "Snags", Snags_Tab],
];
const BUSY = new Set(["reading", "building"]);

export default function House() {
  const { houseId, tab } = useParams();
  return <House_Page key={houseId} houseId={houseId} tab={tab} />;
}

function House_Page({ houseId, tab }) {
  const { data: house, error, load, setData } = useLoad(`/houses/${houseId}`);
  const goTo = useNavigate();
  const { error: failed, run } = useTask();
  const busy = BUSY.has(house?.status);
  useRepeat(load, busy || Boolean(house?.writing), 1500);

  if (!house) return error ? <Problem onRetry={load}>{error}</Problem> : <p className="loading">Loading…</p>;
  const usual = house.walkthrough ? "walkthrough" : "plan";
  const Tab = TABS.find(([key]) => key === tab)?.[2];
  if (!Tab) return <Navigate to={`/houses/${houseId}/${usual}`} replace />;

  const rename = () => {
    const name = window.prompt("Name of this house type", house.name);
    if (name) run(async () => setData((await api(`/houses/${houseId}`, { method: "PATCH", body: { name } })).data));
  };
  const remove = () =>
    window.confirm(`Delete ${house.name} with its drawings, scans and snags? This cannot be undone.`) &&
    run(async () => {
      await api(`/houses/${houseId}`, { method: "DELETE" });
      goTo("/estates");
    });

  return (
    <>
      <div className="page_head">
        <h1>{house.name}</h1>
        <div className="actions">
          <button type="button" className="link" onClick={rename}>
            Rename
          </button>
          <button type="button" className="link" onClick={remove}>
            Delete
          </button>
        </div>
      </div>
      <Problem>{failed}</Problem>
      <nav className="tabs" aria-label="House">
        {TABS.map(([key, label]) => (
          <NavLink key={key} to={`/houses/${houseId}/${key}`}>
            {label}
          </NavLink>
        ))}
      </nav>
      {busy && <Working>{house.step || "Starting"}</Working>}
      {house.status === "failed" && <Problem>{house.error}</Problem>}
      <Tab house={house} setHouse={setData} load={load} />
    </>
  );
}

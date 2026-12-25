import { lazy, Suspense, useEffect, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";

import Layout from "./components/Layout";
import Estates from "./screens/Estates";
import Login from "./screens/Login";
import New_Password from "./screens/New_Password";
import Payments from "./screens/Payments";
import People from "./screens/People";
import Settings from "./screens/Settings";
import { getToken, onLogOut } from "./utils/api_action";

// The 3D parts are large, so they load only on the pages that show them.
const House = lazy(() => import("./screens/House"));
const Public_Walk = lazy(() => import("./screens/Public_Walk"));
const Public_Fix = lazy(() => import("./screens/Public_Fix"));

export default function App() {
  const [loggedIn, setLoggedIn] = useState(Boolean(getToken()));

  useEffect(() => onLogOut(() => setLoggedIn(false)), []);

  return (
    <Suspense fallback={<p className="loading">Loading…</p>}>
      <Routes>
        <Route path="/w/:token" element={<Public_Walk />} />
        <Route path="/fix/:token" element={<Public_Fix />} />
        <Route path="/new-password" element={<New_Password onDone={() => setLoggedIn(true)} />} />
        {loggedIn ? (
          <Route element={<Layout />}>
            <Route path="/estates" element={<Estates />} />
            <Route path="/houses/:houseId/:tab?" element={<House />} />
            <Route path="/people" element={<People />} />
            <Route path="/payments" element={<Payments />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Navigate to="/estates" replace />} />
          </Route>
        ) : (
          <Route path="*" element={<Login onDone={() => setLoggedIn(true)} />} />
        )}
      </Routes>
    </Suspense>
  );
}

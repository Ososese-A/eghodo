import { Link, NavLink, Outlet } from "react-router-dom";

import { logOut } from "../utils/api_action";

const LINKS = [
  ["/estates", "Estates"],
  ["/people", "Interested people"],
  ["/payments", "Payments"],
  ["/settings", "Settings"],
];

export default function Layout() {
  return (
    <div className="layout">
      <header className="top">
        <Link to="/estates" className="brand">
          Eghodo
        </Link>
        <nav aria-label="Main">
          {LINKS.map(([to, label]) => (
            <NavLink key={to} to={to}>
              {label}
            </NavLink>
          ))}
        </nav>
        <button type="button" className="log_out" onClick={logOut}>
          Log out
        </button>
      </header>
      <main>
        <Outlet />
      </main>
    </div>
  );
}

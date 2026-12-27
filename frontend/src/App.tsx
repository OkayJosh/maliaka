import React from "react";
import { Link, NavLink, Routes, Route, Navigate } from "react-router-dom";
import { SearchPage } from "./components/SearchPage";
import { RecrawlConsolePage } from "./components/RecrawlConsolePage";

const App: React.FC = () => {
  return (
    <div className="app-shell">
      <header className="top-header">
        <div className="top-header__inner">
          <Link to="/" className="brand-link" aria-label="Malaika home">
            <span className="brand-mark" aria-hidden="true">
              M
            </span>
            <span className="brand-name">Malaika</span>
            <span className="brand-beta">beta</span>
          </Link>

          <nav className="top-nav" aria-label="Primary navigation">
            <NavLink
              to="/"
              className={({ isActive }) =>
                isActive ? "nav-link active" : "nav-link"
              }
              end
            >
              Search
            </NavLink>
            <NavLink
              to="/ops/recrawl"
              className={({ isActive }) =>
                isActive ? "nav-link active" : "nav-link"
              }
            >
              <span className="nav-label-full">Recrawl Ops</span>
              <span className="nav-label-short">Ops</span>
            </NavLink>
          </nav>
        </div>
      </header>

      <main className="page-shell">
        <div className="blueprint-frame">
          <Routes>
            <Route path="/" element={<SearchPage />} />
            <Route path="/ops/recrawl" element={<RecrawlConsolePage />} />
            <Route
              path="/recrawl"
              element={<Navigate to="/ops/recrawl" replace />}
            />
          </Routes>
        </div>
      </main>
    </div>
  );
};

export default App;

import React from "react";
import { NavLink, Routes, Route, Navigate } from "react-router-dom";
import { SearchPage } from "./components/SearchPage";
import { RecrawlConsolePage } from "./components/RecrawlConsolePage";

const App: React.FC = () => {
  return (
    <div className="app-shell">
      <nav className="top-nav">
        <div className="nav-brand">Malaika</div>
        <div className="nav-links">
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
            Recrawl Ops
          </NavLink>
        </div>
      </nav>
      <main className="page-shell">
        <Routes>
          <Route path="/" element={<SearchPage />} />
          <Route path="/ops/recrawl" element={<RecrawlConsolePage />} />
          <Route
            path="/recrawl"
            element={<Navigate to="/ops/recrawl" replace />}
          />
        </Routes>
      </main>
    </div>
  );
};

export default App;

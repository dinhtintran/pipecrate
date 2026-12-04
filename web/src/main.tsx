import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles.css";
import "./listing.css";
import "./dashboards.css";
import "./editor/editor.css";
import "./pages/sql/sql.css";
import "./pages/notebooks/notebook.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./styles.css";
import "./listing.css";
import "./dashboards.css";
import "./pager.css";
import "./select.css";
import "./editor/editor.css";
import "./pages/sql/sql.css";
import "./pages/notebooks/notebook.css";
import { startRouter } from "./router";

startRouter();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

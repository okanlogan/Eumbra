import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";
import { installTheme } from "./lib/theme";
import { installPlotTheme } from "./lib/plotTheme";

// Theme before first paint (no dark->light flash), and theme-aware Plotly chrome for every chart.
installTheme();
installPlotTheme();

// Prevent WebView2 / browser from navigating away if a file is dropped outside dropzones
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => e.preventDefault());

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>
);

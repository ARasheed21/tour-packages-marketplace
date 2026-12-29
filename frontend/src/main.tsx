import "./styles/index.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { watchForCrashes } from "@/lib/crash-reports";

import { App } from "./app/App";

const root = document.getElementById("root");
if (!root) throw new Error("The page has no #root element.");

watchForCrashes();

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { courseId } from "./lib/api";
import App from "./App";
import "./index.css";

if (!location.pathname.startsWith("/c/"))
  history.replaceState(
    null,
    "",
    `/c/${courseId}${location.pathname}${location.search}${location.hash}`,
  );
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter basename={`/c/${courseId}`}>
      <App />
    </BrowserRouter>
  </React.StrictMode>,
);

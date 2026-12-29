import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Root } from "./App";
import { i18n } from "./i18n";
import "./styles.css";

document.documentElement.lang = i18n.language;
document.documentElement.dir = i18n.dir();

const root = document.getElementById("root");
if (root) {
  createRoot(root).render(
    <StrictMode>
      <Root />
    </StrictMode>,
  );
}

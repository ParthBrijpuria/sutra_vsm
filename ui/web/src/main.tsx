import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { installPreloadRecovery } from "./lib/lazyRetry";
// Order matters: tokens → base → legacy v1 classes (mapped onto tokens) → v2 components/shell.
import "@fontsource-variable/inter/wght.css";
import "./ui/tokens.css";
import "./ui/motion.css";
import "./ui/base.css";
import "./styles.css";
import "./ui/components.css";
import "./ui/shell/shell.css";

installPreloadRecovery();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

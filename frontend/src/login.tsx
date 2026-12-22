import { createRoot } from "react-dom/client";
import { trackPage } from "./lib/analytics";
import { LoginForm } from "./components/login-form";
// Keep the shared stylesheet listed on both manifest entries for older templates.
import "./index.css?login";

const config = document.getElementById("login-config")?.textContent;
if (config) {
  trackPage(location.pathname);
  createRoot(document.getElementById("root")!).render(<LoginForm {...JSON.parse(config)} />);
}

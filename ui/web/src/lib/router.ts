// Tiny hash router: #/runs, #/runs/<id>/<tab>, #/tasks. No dependency needed.
import { useEffect, useState } from "react";

export function currentHash(): string {
  return typeof window === "undefined" ? "#/runs" : window.location.hash || "#/runs";
}

export function useHash(): string[] {
  const [hash, setHash] = useState(currentHash());
  useEffect(() => {
    const on = () => setHash(currentHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash.replace(/^#\/?/, "").split("/").filter(Boolean);
}

export function go(path: string) {
  window.location.hash = path;
}

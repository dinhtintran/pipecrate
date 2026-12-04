/** Page addresses are plain paths (/connections/5). The server answers every path that is
 * not an API call or a file with the app, which then shows the page for the path. */
import { useSyncExternalStore } from "react";

const CHANGE = "pipecrate:navigate";
/** The page shown. Kept here rather than read from the address on each render, so a page can
 * correct its address (setAddress) without being shown again from scratch. */
let current = "";

/** The path of the current page without its leading slash, e.g. "sql/3". */
export function currentPath(): string {
  return window.location.pathname.replace(/^\/+/, "").replace(/\/+$/, "");
}

/** A path for a link; accepts the old "#/x" form too. */
export function toPath(target: string): string {
  const path = target.replace(/^#?\/*/, "/");
  return path === "/" ? "/" : path.replace(/\/+$/, "");
}

/** Open a page of the app without reloading it. */
export function go(target: string, { replace = false } = {}) {
  const path = toPath(target);
  if (path === `${window.location.pathname}${window.location.search}`) return;
  window.history[replace ? "replaceState" : "pushState"](null, "", path);
  current = currentPath();
  window.dispatchEvent(new Event(CHANGE));
  if (!replace) window.scrollTo(0, 0);
}

/** Change the address of the page shown, e.g. /sql to /sql/7 after saving, keeping the
 * page as it is. */
export function setAddress(target: string) {
  window.history.replaceState(null, "", toPath(target));
}

function subscribe(onChange: () => void) {
  window.addEventListener(CHANGE, onChange);
  return () => window.removeEventListener(CHANGE, onChange);
}

/** The path of the page shown; the component renders again when it changes. */
export function useRoute(): string {
  return useSyncExternalStore(subscribe, () => current);
}

/** Addresses from before paths were used (/#/runs/5) keep working. */
function upgradeHashAddress() {
  const { hash, search } = window.location;
  if (hash.startsWith("#/")) window.history.replaceState(null, "", `${toPath(hash)}${search}`);
}

/** Clicks on links inside the app open the page without reloading. Links that open a new
 * tab, download, leave the site or reach the API are left to the browser. */
function interceptLinks() {
  document.addEventListener("click", (event) => {
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey
        || event.shiftKey || event.altKey) return;
    const link = (event.target as Element | null)?.closest?.("a");
    if (!link || !link.href || link.target || link.hasAttribute("download")) return;
    const url = new URL(link.href, window.location.href);
    if (url.origin !== window.location.origin || url.pathname.startsWith("/api/")
        || /\.[a-z0-9]+$/i.test(url.pathname)) return;
    if (url.pathname === window.location.pathname && url.hash && !url.hash.startsWith("#/")) {
      return; // a jump within the page
    }
    event.preventDefault();
    go(url.hash.startsWith("#/") ? url.hash : `${url.pathname}${url.search}`);
  });
}

export function startRouter() {
  upgradeHashAddress();
  current = currentPath();
  window.addEventListener("popstate", () => {
    current = currentPath();
    window.dispatchEvent(new Event(CHANGE));
  });
  interceptLinks();
}

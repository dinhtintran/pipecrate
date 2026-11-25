// Navigation lives in the URL hash so reloads keep your place: #/p/<id>/<step> or #/new
export function readHash(): { project: string | null; step: string } {
  const [, kind, id, step] = window.location.hash.split("/");
  if (kind === "p" && id) return { project: decodeURIComponent(id), step: step || "modules" };
  return { project: null, step: kind === "new" || kind === "open" ? kind : "" };
}

export function navigate(project: string | null, step = "modules") {
  window.location.hash = project ? `#/p/${encodeURIComponent(project)}/${step}` : "#/new";
}

export function navigateOpen() {
  window.location.hash = "#/open";
}

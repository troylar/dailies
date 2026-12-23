"use strict";
// This runs before the first paint, so a page never flashes the wrong theme or an empty layout.
{
  const root = document.documentElement;
  try {
    const theme = localStorage.getItem("dailies.appearance");
    if (theme === "light" || theme === "dark") root.dataset.theme = theme;
    // The arcs rise once for each tab. After that they are simply there.
    if (sessionStorage.getItem("dailies.opened")) root.classList.add("opened");
    else sessionStorage.setItem("dailies.opened", "1");
  } catch (_) {
    // Without storage the page follows the system.
  }
  let held = null;
  const show = () => {
    root.classList.remove("starting");
    held?.skipTransition();
    held = null;
  };
  root.classList.add("starting");
  // Browsers with view transitions keep a picture of the page before on screen until this one is drawn.
  window.addEventListener("pagereveal", ({viewTransition}) => {
    if (!viewTransition) return;
    // Skipping it before it starts is fine.
    for (const step of [viewTransition.ready, viewTransition.finished]) step.catch(() => {});
    if (root.classList.contains("starting")) held = viewTransition;
    else viewTransition.skipTransition();
  });
  // A slow server, or a script that failed, still gets the page as it is.
  setTimeout(show, 400);
  // Show the drawn page once its fonts are ready, so no text changes shape.
  window.showPage = () => {
    if (!root.classList.contains("starting")) return;
    document.body.getBoundingClientRect(); // Layout asks for the fonts that this page uses.
    document.fonts.ready.then(show);
  };
}

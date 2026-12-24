import { haptic } from "./tg.js";

const observers = [];

export function clearSwipe() {
  for (const o of observers.splice(0)) o.disconnect();
}

// Call after every Tasks render. Rows are rebuilt by innerHTML, so old observers are dropped first.
export function enhanceSwipe(root, onCommit) {
  clearSwipe();
  for (const row of root.querySelectorAll(".row-swipe")) setup(row, onCommit);
}

function setup(row, onCommit) {
  const track = row.querySelector(".swipe-track");
  const content = row.querySelector(".swipe-content");
  if (!track || !content) return;
  row.classList.add("is-ready"); // turns the track into a snap container

  // Only a real pointer/touch on this track may commit. Layout, view transitions,
  // hiding the view, and Playwright full-page screenshots all drive intersection
  // to 0 without a gesture; those must not mark the task Done.
  let gestured = false;
  const markGesture = () => {
    gestured = true;
  };
  track.addEventListener("pointerdown", markGesture, { passive: true });

  const rest = () => {
    if (!track.isConnected) return;
    const width = track.clientWidth;
    if (!width) {
      requestAnimationFrame(rest);
      return;
    }
    // Disable snap while parking on the content column; mandatory snap otherwise
    // prefers the first snap point (the Done spacer) and leaves scrollLeft at 0.
    track.style.setProperty("scroll-snap-type", "none");
    track.scrollLeft = width;
    requestAnimationFrame(() => {
      if (!track.isConnected) return;
      track.scrollLeft = width;
      track.style.removeProperty("scroll-snap-type");
      let armed = false;
      const io = new IntersectionObserver(
        (entries) => {
          const entry = entries[entries.length - 1];
          if (!track.isConnected || track.closest("[hidden]")) return;
          if (!armed) {
            if (entry.intersectionRatio >= 0.35) armed = true;
            return;
          }
          if (gestured && entry.intersectionRatio < 0.35) {
            io.disconnect();
            track.removeEventListener("pointerdown", markGesture);
            haptic("light");
            onCommit(row.dataset.id, row.dataset.title || "Task");
          }
        },
        { root: track, threshold: [0.35] },
      );
      io.observe(content);
      observers.push(io);
    });
  };
  requestAnimationFrame(rest);
}

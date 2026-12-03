const viewList = document.querySelector(".view-list");
const tabs = Array.from(viewList.querySelectorAll("[data-view]"));
const panels = tabs.map(tab => document.getElementById(tab.dataset.view));
const menu = document.querySelector(".mobile-menu");

function selectView(index, focus = false) {
  tabs.forEach((tab, position) => {
    const selected = position === index;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    panels[position].hidden = !selected;
  });
  if (focus) tabs[index].focus();
}

function fragmentElement() {
  try {
    return document.getElementById(decodeURIComponent(window.location.hash.slice(1)));
  } catch {
    return null;
  }
}

function restoreFragment() {
  const target = fragmentElement();
  const index = panels.indexOf(target);
  if (index !== -1) selectView(index);
  if (target instanceof HTMLDetailsElement) target.open = true;
}

viewList.setAttribute("role", "tablist");
tabs.forEach((tab, index) => {
  const panel = panels[index];
  tab.setAttribute("role", "tab");
  tab.setAttribute("aria-controls", panel.id);
  panel.setAttribute("role", "tabpanel");
  panel.tabIndex = 0;
  tab.addEventListener("click", event => {
    if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    selectView(index);
    history.replaceState(null, "", tab.hash);
  });
  tab.addEventListener("keydown", event => {
    const positions = {
      ArrowLeft: (index - 1 + tabs.length) % tabs.length,
      ArrowRight: (index + 1) % tabs.length,
      Home: 0,
      End: tabs.length - 1
    };
    if (!Object.hasOwn(positions, event.key)) return;
    event.preventDefault();
    const next = positions[event.key];
    selectView(next, true);
    history.replaceState(null, "", tabs[next].hash);
  });
});
selectView(0);
restoreFragment();
window.addEventListener("hashchange", restoreFragment);

menu.addEventListener("click", event => {
  if (event.target.closest("nav a")) menu.open = false;
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && menu.open) {
    menu.open = false;
    menu.querySelector("summary").focus();
  }
});
document.addEventListener("click", event => {
  if (menu.open && !menu.contains(event.target)) menu.open = false;
});

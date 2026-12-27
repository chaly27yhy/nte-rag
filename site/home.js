const COVERS = {
  nitsa: { src: "./app/web/nitsa.png", label: "同人封面 · 妮夏", cls: "" },
  yiluoyi: { src: "./app/web/yiluoyi.png", label: "同人封面 · 伊洛伊", cls: "is-yiluoyi" },
  blackbird: { src: "./app/web/blackbird.png", label: "同人封面 · 黑羽", cls: "is-blackbird" },
  nanally: { src: "./app/web/nanally.png", label: "同人封面 · 娜娜莉", cls: "is-nanally" },
  akane: { src: "./app/web/akane.png", label: "同人封面 · 明音凛", cls: "is-akane" },
  mintcat: { src: "./app/web/mintcat.png", label: "同人封面 · 薄荷猫", cls: "is-mascot" }
};

let manualCover = false;
let currentCover = "";
let coverSeq = 0;
let activeLayer = 1;
const preloaded = new Map();

const root = document.documentElement;
const layers = [
  document.getElementById("hero-art-a"),
  document.getElementById("hero-art-b")
];
const heroCredit = document.getElementById("hero-credit");
const coverButtons = Array.from(document.querySelectorAll("#hero-covers [data-cover]"));
const themeToggle = document.getElementById("theme-toggle");

function loadCover(src) {
  if (preloaded.has(src)) return preloaded.get(src);
  const promise = new Promise((resolve, reject) => {
    const img = new Image();
    if (typeof img.decode === "function") {
      img.src = src;
      img.decode().then(() => resolve(true), reject);
    } else {
      img.onload = () => resolve(true);
      img.onerror = reject;
      img.src = src;
    }
  }).catch(() => {
    preloaded.delete(src);
    return false;
  });
  preloaded.set(src, promise);
  return promise;
}

function setCoverPressed(key) {
  coverButtons.forEach(btn => {
    btn.setAttribute("aria-pressed", String(btn.dataset.cover === key));
  });
}

async function applyCover(key, fromUser = false, instant = false) {
  if (!Object.hasOwn(COVERS, key)) return;
  const info = COVERS[key];
  // 重选当前封面也要取消正在解码或等待下一帧的切换。
  const seq = ++coverSeq;
  if (key === currentCover && layers[activeLayer].getAttribute("src") === info.src) {
    setCoverPressed(currentCover);
    return;
  }
  const loaded = await loadCover(info.src);
  if (seq !== coverSeq) return;
  if (!loaded) {
    setCoverPressed(currentCover);
    // 首屏尚无可见图片时，先恢复被打断的主题图。浅色图确实失败才加载备用图。
    if (!currentCover) {
      const preferred = root.dataset.theme === "light" ? "yiluoyi" : "nitsa";
      if (fromUser && key !== preferred) return applyCover(preferred, false, true);
      if (key !== "nitsa") return applyCover("nitsa", false, true);
    }
    return;
  }
  const outgoing = layers[activeLayer];
  const nextIndex = activeLayer === 0 ? 1 : 0;
  const incoming = layers[nextIndex];
  incoming.className = info.cls ? "hero-layer " + info.cls : "hero-layer";
  incoming.src = info.src;
  incoming.alt = info.label;
  const swap = () => {
    if (seq !== coverSeq) return;
    outgoing.classList.remove("is-active");
    outgoing.setAttribute("aria-hidden", "true");
    incoming.removeAttribute("aria-hidden");
    incoming.classList.add("is-active");
    activeLayer = nextIndex;
    currentCover = key;
    if (fromUser) manualCover = true;
    root.dataset.scene = key;
    heroCredit.textContent = info.label;
    setCoverPressed(key);
  };
  if (instant) {
    swap();
  } else {
    requestAnimationFrame(() => requestAnimationFrame(swap));
  }
}

function applyTheme(theme, persist = true) {
  const next = theme === "light" ? "light" : "dark";
  root.dataset.theme = next;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", next === "light" ? "#eef2f8" : "#0e1422");
  if (themeToggle) {
    themeToggle.setAttribute("aria-label", next === "light" ? "切换到深色主题" : "切换到浅色主题");
  }
  if (!manualCover) {
    applyCover(next === "light" ? "yiluoyi" : "nitsa", false, !persist);
  }
  if (persist) {
    try { localStorage.setItem("nte-home-theme", next); } catch {}
  }
}

coverButtons.forEach(btn => {
  btn.addEventListener("click", () => applyCover(btn.dataset.cover, true));
});

if (themeToggle) {
  themeToggle.addEventListener("click", () => {
    applyTheme(root.dataset.theme === "light" ? "dark" : "light", true);
  });
}

applyTheme(root.dataset.theme === "light" ? "light" : "dark", false);
if (themeToggle) themeToggle.hidden = false;
document.getElementById("hero-covers").hidden = false;

/* 界面预览 6 页签切换（保持无障碍与 hash 同步） */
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

/* 截图点击放大灯箱 */
const LIGHTBOX_SHOTS = new Set([
  "home", "compare", "timeline", "library", "health", "appearance",
  "day", "multisource", "arcs", "delay", "update", "mintcat"
].map(name => "./docs/screenshots/v2/" + name + ".png"));
const lightbox = document.getElementById("lightbox");
const lbImg = document.getElementById("lightbox-img");
const lbCaption = document.getElementById("lightbox-caption");
const lbRaw = document.getElementById("lightbox-raw");
const lbClose = document.getElementById("lightbox-close");

if (lightbox && typeof lightbox.showModal === "function") {
  document.querySelectorAll("[data-lightbox], .panel-links a").forEach(link => {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      const src = link.getAttribute("data-lightbox") || link.getAttribute("href");
      if (!LIGHTBOX_SHOTS.has(src)) return;
      event.preventDefault();
      const thumb = link.querySelector(".screen-stage img");
      const label = link.getAttribute("data-caption") || link.textContent.trim() || "界面实拍";
      lbImg.hidden = true;
      lbImg.removeAttribute("src");
      lbImg.alt = thumb?.alt || label;
      lbCaption.textContent = label;
      lbRaw.href = src;
      lbImg.onload = () => { lbImg.hidden = false; };
      lbImg.onerror = () => { lbCaption.textContent = label + " · 预览加载失败，请尝试打开原图"; };
      lbImg.src = src;
      lightbox.showModal();
    });
  });
  if (lbClose) lbClose.addEventListener("click", () => lightbox.close());
  lightbox.addEventListener("click", event => {
    if (event.target === lightbox) lightbox.close();
  });
}

/* 手机导航菜单 */
if (menu) {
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
}

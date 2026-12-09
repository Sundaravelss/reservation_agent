const chapters = Array.from(document.querySelectorAll(".chapter"));
const sidebar = Array.from(document.querySelectorAll(".rail nav a"));
const sectionTabs = document.querySelectorAll(".edition a[href^='#']");
const languages = document.querySelectorAll("[data-lang]");
const mobileNav = document.querySelector(".mobile-nav");
const outline = document.getElementById("toc");
let outlineChapter;
let outlineTargets = [];

function updateOutline(chapter, offset) {
  if (outlineChapter !== chapter) {
    outlineChapter = chapter;
    outlineTargets = Array.from(chapter.querySelectorAll("[data-outline]"));
    const links = outlineTargets.map(target => {
      const link = document.createElement("a");
      link.href = "#" + target.id;
      link.textContent = target.textContent;
      link.classList.toggle("outline-step", target.tagName === "H4");
      return link;
    });
    outline.replaceChildren(...links);
  }
  const active = outlineTargets.filter(target => target.getBoundingClientRect().top <= offset).at(-1);
  for (const link of outline.children) {
    if (active && link.hash === "#" + active.id) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
}

function updateNavigation() {
  const offset = document.querySelector(".site-header").offsetHeight + 48;
  const section = chapters.filter(item => item.getBoundingClientRect().top <= offset).at(-1) || chapters[0];
  const id = section.id;
  updateOutline(section, offset);
  for (const link of [...sidebar, ...sectionTabs]) {
    if (link.hash === "#" + id) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
  const activeTopic = id === "runtime" && outline.querySelector('[aria-current="location"]');
  for (const link of languages) link.hash = activeTopic ? activeTopic.hash : "#" + id;
}

let scheduled = false;
function scheduleUpdate() {
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(() => { updateNavigation(); scheduled = false; });
}
window.addEventListener("scroll", scheduleUpdate, { passive: true });
window.addEventListener("resize", scheduleUpdate);
window.addEventListener("load", updateNavigation);
mobileNav.addEventListener("click", event => {
  if (event.target.closest("a")) mobileNav.open = false;
});
updateNavigation();

for (const figure of document.querySelectorAll(".technical-figure")) {
  const reader = figure.querySelector(".diagram-reader");
  const toolbar = reader.querySelector(".component-toolbar");
  const select = toolbar.querySelector("select");
  const nodes = Array.from(figure.querySelectorAll("g[data-node]"));
  const wires = figure.querySelectorAll("[data-from][data-to]");
  const entries = reader.querySelectorAll("[data-component]");
  const [previous, next] = toolbar.querySelectorAll("[data-step]");
  const list = reader.querySelector(".component-list");
  list.id = figure.id + "-components";
  list.setAttribute("aria-live", "polite");
  figure.querySelector(".diagram-scroll > svg").setAttribute("role", "group");
  toolbar.hidden = false;

  function choose(id) {
    select.value = id;
    const index = nodes.findIndex(node => node.dataset.node === id);
    for (const [i, node] of nodes.entries()) {
      node.setAttribute("aria-pressed", String(i === index));
      node.setAttribute("tabindex", i === Math.max(index, 0) ? "0" : "-1");
    }
    for (const wire of wires) {
      wire.classList.toggle("selected-wire", id === wire.dataset.from || id === wire.dataset.to);
    }
    for (const entry of entries) entry.hidden = Boolean(id) && entry.dataset.component !== id;
    previous.disabled = index < 1;
    next.disabled = index === nodes.length - 1;
  }

  function openNode(index, focus = false) {
    const node = nodes[index];
    if (!node) return;
    reader.open = true;
    choose(node.dataset.node);
    if (focus) node.focus();
  }
  nodes.forEach((node, index) => {
    node.setAttribute("role", "button");
    node.setAttribute("aria-controls", list.id);
    node.addEventListener("click", () => openNode(index));
    node.addEventListener("keydown", event => {
      if (!["Enter", " ", "ArrowRight", "ArrowLeft"].includes(event.key)) return;
      event.preventDefault();
      const step = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
      openNode(Math.max(0, Math.min(nodes.length - 1, index + step)), true);
    });
  });
  select.addEventListener("change", () => choose(select.value));
  for (const button of [previous, next]) {
    button.addEventListener("click", () => openNode(select.selectedIndex - 1 + Number(button.dataset.step)));
  }
  reader.addEventListener("toggle", () => { if (!reader.open) choose(""); });
  choose("");
}

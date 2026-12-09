const chapters = Array.from(document.querySelectorAll(".chapter"));
const sidebar = Array.from(document.querySelectorAll(".rail nav a"));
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
  for (const link of sidebar) {
    if (link.hash === "#" + id) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
  for (const link of languages) {
    link.hash = "#" + id;
  }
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

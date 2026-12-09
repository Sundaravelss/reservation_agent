const chapters = Array.from(document.querySelectorAll(".chapter"));
const sidebar = Array.from(document.querySelectorAll(".rail nav a"));
const languages = document.querySelectorAll("[data-lang]");
const mobileNav = document.querySelector(".mobile-nav");

function updateNavigation() {
  const offset = document.querySelector("header").offsetHeight + 48;
  const section = chapters.filter(item => item.getBoundingClientRect().top <= offset).at(-1);
  const id = section?.id || "overview";
  for (const link of sidebar) {
    if (link.hash === "#" + id) link.setAttribute("aria-current", "location");
    else link.removeAttribute("aria-current");
  }
  for (const link of languages) {
    link.hash = section ? "#" + id : "";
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

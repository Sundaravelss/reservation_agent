"use strict";

const byId = id => document.getElementById(id);
const input = byId("message");
const language = byId("language");
const storageKey = "meetings-concierge-v1";

let session = JSON.parse(sessionStorage.getItem(storageKey) || "null") || newSession();
let state = {};
let busy = false;
let loaded = false;
let loadingSuggestionsFor = null;
function newSession() { return {thread: crypto.randomUUID(), language: "auto", outgoing: null}; }
function save() { sessionStorage.setItem(storageKey, JSON.stringify(session)); }
function element(tag, value, className) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}
function notify(text) { byId("feedback").textContent = text; }
function message(speaker, body, guest = false) {
  const turn = element("div", "", guest ? "turn guest" : "turn");
  turn.append(element("p", speaker, "speaker"), element("p", body, "bubble"));
  return turn;
}
const calendarDate = new Intl.DateTimeFormat("en-GB", {day:"numeric", month:"short", year:"numeric", timeZone:"UTC"});
const euros = new Intl.NumberFormat("en-IE", {style:"currency", currency:"EUR", maximumFractionDigits:0});
function dateLabel(value, nights = 0) {
  if (!value) return null;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  const day = new Date(value + "T00:00:00Z");
  if (Number.isNaN(day.getTime())) return value;
  day.setUTCDate(day.getUTCDate() + nights);
  return calendarDate.format(day);
}
function renderBrief() {
  const facts = state.facts || {};
  const context = state.concierge_context || {};
  const requirements = context.requirements || {};
  const offer = state.selected_offer || state.offers?.[0] || {};
  const arrival = context.arrival || context.date || offer.arrival || facts.date;
  const nights = context.nights ?? offer.nights;
  const isStay = context.service === "stay" || !!offer.arrival || !!nights;
  const departure = context.departure || offer.departure;
  const layout = {theatre:"Theatre", classe:"Classroom", u:"U-shape"}[facts.disposition] || requirements.layout;
  const sharing = {single:"Single", double:"Shared (up to two)", flexible:"Flexible"}[requirements.occupancy || context.occupancy];
  function serviceRequest(value) {
    if (value === true) return "Requested";
    if (value === false) return "Not requested";
    return value ? value + " guests" : null;
  }
  const serviceLabel = {stay:"Hotel stay", group_stay:"Group stay", restaurant:"Dining", spa:"Spa", cancel:"Cancellation", modify:"Booking change"}[context.service];
  const rows = [
    ["Service", serviceLabel || (isStay ? "Hotel stay" : facts.ville || facts.disposition ? "Meeting" : null)],
    ["Reference", context.reference], ["Destination", context.city || offer.city || facts.ville],
    ["Selected hotel", state.selected_offer?.hotel],
    [isStay ? "Arrival" : "Date", dateLabel(arrival)],
    ["Departure", isStay && (dateLabel(departure) || (nights && dateLabel(arrival, nights)))],
    ["Nights", nights], ["Guests", context.guests ?? offer.guests ?? facts.effectif], ["Layout", layout],
    ["Rooms requested", requirements.room_count], ["Room sharing", sharing],
    ["Meeting space", serviceRequest(requirements.meeting)], ["Group dining", serviceRequest(requirements.dining)],
    ["Budget", context.budget_eur != null ? euros.format(context.budget_eur) : null],
    ["Time", context.time || (facts.debut && facts.fin && facts.debut + "–" + facts.fin)]
  ].filter(([, value]) => value != null && value !== "" && value !== false);
  const list = byId("facts");
  list.replaceChildren();
  byId("brief-empty").hidden = rows.length > 0;
  for (const [label, value] of rows) {
    const row = element("div", "", "fact");
    row.append(element("dt", label), element("dd", value));
    list.append(row);
  }
}
function renderOffers() {
  const offers = Array.isArray(state.offers) ? state.offers : [];
  byId("offers").hidden = !offers.length;
  const list = byId("offer-list");
  list.replaceChildren();
  offers.forEach((offer, index) => {
    const selected = state.selected_offer && ["hotel", "occupancy", "arrival", "total_eur"].every(
      field => state.selected_offer[field] === offer[field]
    );
    const card = element("article", "", selected ? "offer selected-offer" : "offer");
    const heading = element("header", "", "offer-heading");
    const property = element("div", "");
    const caption = ["Option " + (index + 1), offer.city, selected && "Selected"].filter(Boolean).join(" · ");
    property.append(element("p", caption, "offer-city"), element("h3", offer.hotel));
    const price = element("div", "", "offer-price");
    price.append(element("strong", euros.format(offer.total_eur)), element("span", "Indicative stay total"));
    heading.append(property, price);
    card.append(heading);
    const duration = offer.nights + (offer.nights === 1 ? " night" : " nights");
    const count = offer.guests + (offer.guests === 1 ? " guest" : " guests");
    const sharing = {single:"single occupancy", double:"double occupancy", flexible:"flexible occupancy"}[offer.occupancy];
    const rooms = [offer.rooms + (offer.rooms === 1 ? " room" : " rooms"), sharing].filter(Boolean).join(", ");
    card.append(element("p", [dateLabel(offer.arrival) + " – " + dateLabel(offer.departure), duration, count, rooms].join(" · "), "offer-summary"));
    const allocation = element("ul", "", "allocation");
    for (const room of offer.allocation || []) {
      allocation.append(element("li", room.rooms + " × " + room.room_type + " · " + euros.format(room.nightly_eur) + " per room/night"));
    }
    card.append(allocation);
    for (const [service, detail] of Object.entries(offer.services || {})) {
      if (!detail) continue;
      const name = service === "meeting" ? "Meeting space" : service === "dining" ? "Dining" : service;
      const venue = typeof detail === "object" ? detail.name : null;
      const capacity = detail.capacity ? "up to " + detail.capacity + " guests" : "";
      card.append(element("p", [name, venue, capacity, "Schedule to confirm"].filter(Boolean).join(" · "), "offer-service"));
    }
    list.append(card);
  });
}
function suggestionLanguage() {
  if (language.value !== "auto") return language.value;
  return state.language || (navigator.language.startsWith("fr") ? "fr" : "en");
}
async function refreshSuggestions() {
  const preferred = suggestionLanguage();
  if (!loaded || state.pending || session.outgoing || state.suggestions_language === preferred) return;
  const snapshot = state;
  loadingSuggestionsFor = snapshot;
  controls();
  try {
    const result = await request("/suggestions", {language:preferred});
    if (state !== snapshot || busy || suggestionLanguage() !== preferred) return;
    state.suggestions = result.suggestions;
    state.suggestions_language = result.suggestions_language;
    for (const field of ["offers", "selected_offer", "concierge_context"]) {
      if (field in result) state[field] = result[field];
    }
    renderBrief();
    renderOffers();
    renderSuggestions();
  } catch {
    if (state === snapshot && !busy && suggestionLanguage() === preferred && !input.value.trim()) {
      notify("Suggestions are unavailable. You can still send a message.");
    }
  } finally {
    if (loadingSuggestionsFor === snapshot) loadingSuggestionsFor = null;
    controls();
  }
}
function renderSuggestions() {
  const container = byId("suggestions");
  container.replaceChildren();
  if (!loaded || busy || session.outgoing || state.pending || input.value.trim() || state.suggestions_language !== suggestionLanguage()) return;
  const snapshot = state;
  const suggestions = Array.isArray(state.suggestions) ? state.suggestions : [];
  for (const raw of suggestions) {
    if (typeof raw !== "string") continue;
    const text = raw.replace(/&(?:amp;)*(?:#x0*20|#0*32|nbsp);/gi, " ").trim();
    if (!text) continue;
    const item = element("div", "", "suggest-option");
    const send = element("button", text, "suggest");
    send.type = "button";
    send.title = "Send suggested message";
    const edit = element("button", "Edit", "edit-suggestion");
    edit.type = "button";
    edit.setAttribute("aria-label", "Edit suggestion: " + text);
    function choose(submit) {
      if (state !== snapshot || busy || state.pending || session.outgoing || input.value.trim() || !state.suggestions.includes(raw)) return;
      input.value = text;
      session.draft = text;
      session.selected = {revision:state.revision, text:raw};
      save();
      input.focus();
      input.setSelectionRange(text.length, text.length);
      controls();
      if (submit) byId("form").requestSubmit();
    }
    send.addEventListener("click", () => choose(true));
    edit.addEventListener("click", () => choose(false));
    item.append(send, edit);
    container.append(item);
  }
}
function render() {
  let mode = "";
  if (state.mode === "model") {
    mode = ["Messages processed by Claude", state.model].filter(Boolean).join(" · ");
  } else if (state.engine === "concierge") {
    mode = state.mode === "offline" && state.revision ? "Offline fallback" : "Model configured";
  } else if (state.mode === "offline" || state.engine === "simulation") {
    mode = "Offline concierge";
  } else if (state.engine) {
    mode = {anthropic:"Claude qualification", bedrock:"Bedrock qualification"}[state.engine] || state.engine;
  }
  byId("mode").textContent = [mode, "Demo inventory", "No real bookings"].filter(Boolean).join(" · ");
  const history = byId("history");
  const turns = [
    ...(state.messages || []).map(m => ({...m, guest:true})),
    ...(state.mailbox || []).map(m => ({...m, guest:false}))
  ];
  turns.sort((a,b) => a.revision - b.revision || Number(b.guest) - Number(a.guest));
  const entries = turns.map(item => [item.guest ? "You" : "Hotel Concierge", item.text, item.guest]);
  if (session.outgoing && !state.messages?.some(m => m.event_id === session.outgoing.event_id)) {
    entries.push(["You · awaiting reply", session.outgoing.text, true]);
  }
  if (state.status === "refused") entries.push(["Sales review", "Draft declined. No reply was sent.", false]);
  // Preserve previous turns so the live region only announces new or changed messages.
  entries.forEach(([speaker, text, guest], index) => {
    const current = history.children[index];
    if (!current) history.append(message(speaker, text, guest));
    else if (current.firstChild.textContent !== speaker || current.lastChild.textContent !== text) {
      current.replaceWith(message(speaker, text, guest));
    }
  });
  while (history.children.length > entries.length) history.lastChild.remove();
  byId("welcome").hidden = !!(state.revision || session.outgoing);
  document.querySelector(".chat").classList.toggle("first-turn", !byId("welcome").hidden);
  byId("review-title").textContent = state.review_team === "central" ? "Central sales review" : "Hotel sales review";
  byId("review").hidden = !state.pending;
  byId("draft").value = state.pending ? state.draft : "";
  renderBrief();
  renderOffers();
  renderSuggestions();
  const scroller = byId("scroll");
  scroller.scrollTop = scroller.scrollHeight;
  if (!state.revision && !session.outgoing) scroller.scrollTop = 0;
  if (state.offers?.length && !state.pending && !session.outgoing && history.lastElementChild) {
    scroller.scrollTop += history.lastElementChild.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 12;
  }
}
function controls() {
  input.readOnly = !!session.outgoing;
  byId("send").disabled = busy || !loaded || (!session.outgoing && !input.value.trim());
  byId("restart").disabled = busy;
  language.disabled = busy || !!session.outgoing || loadingSuggestionsFor === state;
  byId("approve").disabled = busy || !byId("draft").value.trim();
  byId("refuse").disabled = busy;
  byId("send").setAttribute("aria-label", session.outgoing && !busy ? "Retry message" : "Send message");
  byId("send").title = byId("send").getAttribute("aria-label");
  renderSuggestions();
}
async function request(path = "", body) {
  const options = body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {};
  const response = await fetch("/cases/" + encodeURIComponent(session.thread) + path, options);
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const failure = new Error(typeof error.detail === "string" ? error.detail : "The local agent returned an error (" + response.status + ").");
    failure.status = response.status;
    throw failure;
  }
  return response.json();
}
async function load() {
  busy = true;
  loaded = false;
  language.value = session.language;
  controls();
  try {
    state = await request();
    loaded = true;
    if (session.outgoing && state.messages.some(m => m.event_id === session.outgoing.event_id)) {
      session.outgoing = null;
      session.selected = null;
      session.draft = "";
    }
    input.value = session.outgoing?.text || session.draft || "";
    save();
    notify(session.outgoing ? "Your message is ready to retry. Use the send button." : "");
  } catch {
    notify("Could not reach the local agent. Check the server and reload this page.");
  } finally { busy = false; render(); controls(); }
  await refreshSuggestions();
}
byId("form").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy || !loaded || !input.value.trim()) return;
  input.focus({preventScroll:true});
  if (!session.outgoing) {
    session.outgoing = {event_id:crypto.randomUUID(), text:input.value.trim(), language:language.value === "auto" ? null : language.value};
    if (session.selected) session.outgoing.suggestion = session.selected;
  }
  save();
  busy = true;
  notify("The concierge is reviewing your message…");
  render();
  controls();
  try {
    state = await request("/messages", session.outgoing);
    session.outgoing = null;
    session.selected = null;
    session.draft = "";
    input.value = "";
    save();
    notify("");
  } catch (error) {
    if (error.status === 409 && session.outgoing?.suggestion) {
      session.outgoing = null;
      session.selected = null;
      session.draft = input.value;
      save();
      try {
        state = await request();
        notify("The options have changed. Your message is saved as a draft. Edit or send it to continue.");
      } catch {
        notify("The options have changed. Reload to see the latest options. Your draft is saved.");
      }
    } else {
      notify(error.message + " Use the send button to retry your message.");
    }
  } finally {
    busy = false;
    render();
    controls();
  }
});
async function review(action) {
  if (busy || !state.pending) return;
  const body = {revision:state.revision};
  if (action === "approve") body.text = byId("draft").value.trim();
  busy = true;
  controls();
  try {
    state = await request("/" + action, body);
    notify(action === "approve" ? "Approved reply delivered to the simulated mailbox." : "Draft declined.");
    render();
  } catch (error) { notify(error.message + " Reload to see the latest case status."); }
  finally { busy = false; controls(); }
}
byId("approve").addEventListener("click", () => review("approve"));
byId("refuse").addEventListener("click", () => review("refuse"));
byId("draft").addEventListener("input", controls);
byId("restart").addEventListener("click", () => {
  session = {...newSession(), language:language.value};
  save();
  state = {};
  input.value = "";
  load();
  input.focus({preventScroll:true});
});
input.addEventListener("input", () => {
  session.selected = null;
  session.draft = input.value;
  save();
  controls();
});
input.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    byId("form").requestSubmit();
  }
});
language.addEventListener("change", () => {
  session.language = language.value;
  session.selected = null;
  save();
  renderSuggestions();
  refreshSuggestions();
});
if (matchMedia("(max-width:760px)").matches) document.querySelector(".brief").open = false;
save();
load();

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
  const offer = state.selected_offer || {};
  const arrival = context.arrival || context.date || offer.arrival || facts.date;
  const nights = context.nights ?? offer.nights;
  const isStay = ["stay", "group_stay"].includes(context.service);
  const departure = context.departure || offer.departure;
  const layout = {theatre:"Theatre", classe:"Classroom", u:"U-shape"}[facts.disposition] || requirements.layout;
  const sharing = {single:"Single", double:"Shared (up to two)", flexible:"Flexible"}[requirements.occupancy || context.occupancy];
  function serviceRequest(value) {
    if (value === true) return "Requested";
    if (value === false) return "Not requested";
    return value ? value + " guests" : null;
  }
  const serviceLabel = {discovery:"Hotel comparison", meeting:"Meeting", stay:"Hotel stay", group_stay:"Group stay", restaurant:"Dining", spa:"Spa", cancel:"Cancellation", modify:"Booking change"}[context.service];
  const rows = [
    ["Service", serviceLabel || (state.mode === "offline" && facts.disposition ? "Meeting" : null)],
    ["Reference", context.reference], ["Destination", context.cities?.join(", ") || context.city || offer.city || facts.ville],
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
    const selected = state.selected_offer && (offer.id ? state.selected_offer.id === offer.id : ["hotel", "occupancy", "arrival", "total_eur"].every(
      field => state.selected_offer[field] === offer[field]
    ));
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
  if (!loaded || busy || state.pending || session.outgoing || input.value.trim() || state.suggestions_language === preferred) return;
  const snapshot = state;
  if (loadingSuggestionsFor === snapshot) return;
  loadingSuggestionsFor = snapshot;
  controls();
  try {
    const result = await request("/suggestions", {language:preferred});
    if (state !== snapshot || busy || result.revision !== snapshot.revision || suggestionLanguage() !== preferred) return;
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
  if (!loaded || busy || session.outgoing || state.pending || input.value.trim()) return;
  if (state.suggestions_language !== suggestionLanguage()) {
    const loading = loadingSuggestionsFor === state;
    const button = element("button", loading ? "Loading suggestions…" : "Show suggested messages", "suggest");
    button.type = "button";
    button.disabled = loading;
    button.addEventListener("click", refreshSuggestions);
    container.append(button);
    return;
  }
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
let reviewKey = "";
function renderReview() {
  const dialog = byId("review");
  const openButton = byId("open-review");
  if (state.reviewer_enabled === false) {
    dialog.close();
    openButton.hidden = true;
    return;
  }
  const delivery = state.email_delivery;
  const approved = state.status === "approved";
  const canEmail = state.email_enabled && (state.pending || approved) &&
    (!delivery || delivery.status === "rejected");
  const eligible = Array.isArray(state.email_recipients) ? state.email_recipients : [];
  const recipients = delivery?.recipient ? eligible.filter(address => address === delivery.recipient) : eligible;
  openButton.hidden = !state.pending && !(approved && canEmail) && !delivery;
  if (openButton.hidden) dialog.close();
  byId("approval-actions").hidden = !state.pending;
  byId("review-title").textContent = state.pending ?
    ({central:"Commercial approval · Central sales", hotel:"Commercial approval · Hotel sales"}[state.review_team] || "Commercial approval") : "Approved reply";
  const draft = byId("draft");
  const recipient = byId("recipient");
  const key = JSON.stringify([session.thread, state.revision, state.status, delivery?.status, state.draft, recipients]);
  if (key !== reviewKey) {
    draft.value = state.draft || "";
    const list = byId("allowed-recipients");
    list.replaceChildren(...recipients.map(address => new Option(address, address)));
    recipient.value = delivery?.recipient || "";
    reviewKey = key;
    if (state.pending && !dialog.open) dialog.showModal();
  }
  draft.readOnly = !state.pending;
  byId("email-actions").hidden = !canEmail || !recipients.length;
  byId("send-email").textContent = state.pending ? "Approve and send email" :
    (delivery?.status === "rejected" ? "Retry approved email" : "Send approved email");
  const status = byId("delivery-status");
  status.hidden = !delivery;
  const label = {accepted_by_graph:"Microsoft Graph accepted the email for", rejected:"Email rejected for",
    unknown:"Email status unknown. Check the sending mailbox before following up with",
    in_progress:"Email submission in progress for"};
  status.textContent = delivery ? (label[delivery.status] || "Email status unavailable for") + " " + delivery.recipient + "." : "";
}
function render() {
  if (state.engine) byId("mode").textContent = (state.engine === "concierge" ? "Live concierge" : "Scripted chat") + " · Demo inventory" + (state.browser_session ? " · Session " + state.browser_session : "");
  const history = byId("history");
  const turns = [
    ...(state.messages || []).map(m => ({...m, guest:true})),
    ...(state.mailbox || []).map(m => ({...m, guest:false}))
  ];
  turns.sort((a,b) => a.revision - b.revision || Number(b.guest) - Number(a.guest));
  const entries = turns.map(item => [item.guest ? "You" : item.kind === "approved" ? "Commercial team · Approved email" : "Hotel Concierge", item.text, item.guest]);
  if (session.unsent) entries.push(["You · not sent", session.unsent, true]);
  if (session.outgoing && !state.messages?.some(m => m.event_id === session.outgoing.event_id)) {
    entries.push(["You · awaiting reply", session.outgoing.text, true]);
  }
  if (state.pending) entries.push(["Commercial review",
    state.language === "fr" ? "Votre demande est en attente de validation commerciale." :
      "Your request is awaiting commercial review.", false]);
  if (state.email_delivery) entries.push(["Email delivery", state.email_delivery.status + " · " + state.email_delivery.recipient, false]);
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
  renderReview();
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
  byId("send").disabled = busy || !loaded || !!session.outgoing || !input.value.trim();
  byId("retry-message").hidden = !loaded || busy || !session.outgoing;
  byId("restart").disabled = busy;
  language.disabled = busy || !!session.outgoing;
  byId("approve").disabled = busy || !byId("draft").value.trim();
  byId("refuse").disabled = busy;
  const address = byId("recipient").value.trim();
  const allowed = state.email_recipients?.includes(address) && (!state.email_delivery?.recipient || state.email_delivery.recipient === address);
  const canConfirm = !!allowed && !!byId("draft").value.trim() && !busy;
  byId("approve").hidden = !!address;
  byId("send-email").hidden = !address && state.pending;
  byId("confirm-label").textContent = allowed ? "Send the reply shown above to " + address + "." : address ? "Choose an allowed demo address." : "Leave blank to show the approved email in chat.";
  byId("send-email").disabled = busy || !canConfirm;
  byId("recipient").disabled = busy;
  byId("draft").disabled = busy;
  renderSuggestions();
}
async function request(path = "", body) {
  const options = body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {};
  const response = await fetch("/cases/" + encodeURIComponent(session.thread) + path, options);
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const failure = new Error(typeof error.detail === "string" ? error.detail : "The local agent returned an error (" + response.status + ").");
    failure.status = response.status;
    failure.unverified = response.headers.get("X-Concierge-Error") === "unverified_reply";
    throw failure;
  }
  return response.json();
}
async function load() {
  busy = true;
  loaded = false;
  language.value = session.language;
  // Older sessions kept a duplicate of the in-flight message in the composer.
  if (!session.separateDraft && session.outgoing && session.draft?.trim() === session.outgoing.text) session.draft = "";
  session.separateDraft = true;
  input.value = session.draft || "";
  controls();
  try {
    state = await request();
    loaded = true;
    if (session.outgoing && state.messages.some(m => m.event_id === session.outgoing.event_id)) {
      session.outgoing = null;
    }
    save();
    notify(session.outgoing ? "Your previous message is ready to retry." : "");
  } catch (error) {
    notify(error.status === 403 ? "This conversation belongs to another sign-in session. Start a new chat." : "Could not reach the agent. Check the server and reload this page.");
  } finally { busy = false; render(); controls(); }
}
byId("form").addEventListener("submit", event => {
  event.preventDefault();
  if (busy || !loaded || session.outgoing || !input.value.trim()) return;
  session.unsent = null;
  session.outgoing = {event_id:crypto.randomUUID(), text:input.value.trim(), language:language.value === "auto" ? null : language.value};
  if (session.selected) session.outgoing.suggestion = session.selected;
  session.selected = null;
  session.draft = "";
  input.value = "";
  save();
  input.focus({preventScroll:true});
  sendOutgoing();
});
byId("retry-message").addEventListener("click", sendOutgoing);
async function sendOutgoing() {
  if (busy || !loaded || !session.outgoing) return;
  busy = true;
  notify("The concierge is reviewing your message…");
  render();
  controls();
  try {
    try {
      state = await request("/messages", session.outgoing);
    } catch (error) {
      if (error.status !== 503) throw error;
      notify("The concierge is retrying your message…");
      await new Promise(resolve => setTimeout(resolve, 1000));
      state = await request("/messages", session.outgoing);
    }
    session.outgoing = null;
    save();
    notify("");
  } catch (error) {
    if (error.unverified || [403, 413, 422].includes(error.status)) {
      // The server rejected the input before accepting the event. An edited
      // message gets a new identity; an uncertain delivery keeps its original ID.
      if (input.value.trim()) session.unsent = session.outgoing.text;
      else input.value = session.outgoing.text;
      session.outgoing = null;
      session.selected = null;
      session.draft = input.value;
      save();
      notify(error.message);
    } else if (error.status === 409 && session.outgoing?.suggestion) {
      if (!input.value.trim()) {
        input.value = session.outgoing.text;
        session.outgoing = null;
      } else {
        // Keep both the rejected suggestion and the next draft for an explicit retry.
        delete session.outgoing.suggestion;
        session.outgoing.event_id = crypto.randomUUID();
      }
      session.selected = null;
      session.draft = input.value;
      save();
      try {
        state = await request();
        notify(session.outgoing ? "The options have changed. Retry the previous message or start a new chat." : "The options have changed. Review your draft before sending.");
      } catch {
        notify("The options have changed. Reload to see the latest options. Your draft is saved.");
      }
    } else {
      notify(error.status === 401 ? "Your sign-in expired. Sign in again to continue." : error.message + " Retry the previous message when you are ready.");
    }
  } finally {
    busy = false;
    render();
    controls();
  }
}
async function review(action, sendEmail = false) {
  if (state.reviewer_enabled === false || busy || (!state.pending && !(sendEmail && state.status === "approved"))) return;
  const body = {revision:state.revision};
  if (action === "approve") body.text = byId("draft").value.trim();
  if (sendEmail) {
    const recipient = byId("recipient").value.trim();
    if (byId("email-actions").hidden || !state.email_recipients?.includes(recipient)) return;
    body.recipient = recipient;
    body.confirm_send = true;
  }
  busy = true;
  controls();
  try {
    state = await request("/" + action, body);
    byId("review").close();
    notify(sendEmail ? "" : action === "approve" ? "Reply approved. No email was sent." : "Draft declined.");
    render();
  } catch (error) { notify(error.message + " Reload to see the latest case status."); }
  finally { busy = false; controls(); }
}
byId("approve").addEventListener("click", () => review("approve"));
byId("refuse").addEventListener("click", () => review("refuse"));
byId("open-review").addEventListener("click", () => byId("review").showModal());
byId("close-review").addEventListener("click", () => byId("review").close());
byId("draft").addEventListener("input", controls);
byId("recipient").addEventListener("input", controls);
byId("send-email").addEventListener("click", () => review("approve", true));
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
});
if (matchMedia("(max-width:760px)").matches) document.querySelector(".brief").open = false;
save();
load();

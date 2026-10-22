import { $, api, el } from "./lib.js";
import { marked } from "./vendor/marked.esm.js";
import DOMPurify from "./vendor/purify.es.js";
import inputs from "./inputs/index.js";

const state = { conversation: null, config: {} };
// Per-conversation live activity shown in the Chats nav: { phase, icon, detail, tools, unread }.
const activity = new Map();
const PHASE_ICON = { thinking: "\u{1F4AD}", writing: "\u270D\uFE0F", done: "\u2713", error: "\u26A0\uFE0F", unread: "\u25CF" };

function badgeFor(id) {
  const a = activity.get(id);
  const badge = el("span", { className: "live" });
  if (!a) return badge;
  const phase = a.unread && !["thinking", "writing", "tool"].includes(a.phase) ? (a.phase === "error" ? "error" : "unread") : a.phase;
  badge.dataset.phase = phase;
  badge.textContent = (phase === "tool" ? a.icon : PHASE_ICON[phase]) || "";
  if (a.tools) badge.append(el("sup", { textContent: String(a.tools) }));
  badge.title = [phase, a.detail].filter(Boolean).join(": ");
  return badge;
}

function paintActivity(id) {
  const li = document.querySelector(`#conversations li[data-id="${id}"]`);
  if (li) li.querySelector(".live").replaceWith(badgeFor(id));
}

function trackActivity(id, ev) {
  const a = activity.get(id) || { phase: "thinking", tools: 0 };
  if (ev.kind === "reasoning") a.phase = "thinking";
  else if (ev.kind === "delta") a.phase = "writing";
  else if (ev.kind === "status") a.detail = ev.message || a.detail;
  else if (ev.kind === "tool" && (ev.status === "running" || !ev.status)) {
    Object.assign(a, { phase: "tool", icon: ev.emoji || "\u{1F527}", detail: ev.label || ev.tool, tools: a.tools + 1 });
  } else if (ev.kind === "done" || ev.kind === "error") {
    a.phase = ev.kind;
    a.detail = ev.kind === "error" ? ev.message : a.tools ? `${a.tools} tool calls` : "";
    a.unread = id !== state.conversation;
    if (!a.unread) setTimeout(() => activity.get(id) === a && a.phase === "done" && (activity.delete(id), paintActivity(id)), 4000);
  } else return;
  activity.set(id, a);
  paintActivity(id);
}

// Memories nav: dots fly in along a track when memories are stored, and out when recalled.
const memoryTrack = el("span", { className: "mem-track", ariaHidden: "true" });
document.querySelector('nav a[data-tab="memories"]').append(memoryTrack);
let newestMemory = null;

function memoryDots(count, direction) {
  for (let i = 0; i < Math.min(count, 12); i++) {
    const dot = el("i", { className: `mem-dot ${direction}` });
    dot.style.animationDelay = `${i * 90}ms`;
    dot.addEventListener("animationend", () => dot.remove());
    memoryTrack.append(dot);
  }
}

// Stored memories come from chats, scrapes and the form alike, so watch the newest id.
async function pollMemories() {
  const ids = (await api("/api/memories").catch(() => [])).map((m) => m.id);
  if (newestMemory !== null) memoryDots(ids.filter((id) => id > newestMemory).length, "in");
  newestMemory = Math.max(newestMemory ?? 0, ...ids);
}

// Tabs and URLs
const loaders = {
  memories: () => loadMemories(),
  apps: () => {
    loadApps();
    loadGitHub();
  },
  data: () => loadData(),
  live: () => loadLive(),
  inbox: () => loadInbox(),
};

function showTab(tab) {
  setConversationsOpen(false);
  document.querySelectorAll("nav a, .tab").forEach((n) => n.classList.remove("active"));
  document.querySelector(`nav a[data-tab="${tab}"]`).classList.add("active");
  $(`#tab-${tab}`).classList.add("active");
  loaders[tab]?.();
}

function go(path, { replace = false } = {}) {
  if (path !== location.pathname) history[replace ? "replaceState" : "pushState"]({}, "", path);
  route();
}

function route() {
  const [, first, id] = location.pathname.split("/");
  if (first === "c" && id) {
    if (id !== state.conversation || !$("#messages").childElementCount) openConversation(id);
    else showTab("chat");
  } else {
    showTab(first in loaders ? first : "chat");
  }
}

document.querySelectorAll("nav a").forEach((link) =>
  link.addEventListener("click", (e) => {
    e.preventDefault();
    go(link.dataset.tab === "chat" && state.conversation ? `/c/${state.conversation}` : link.getAttribute("href"));
  }),
);

window.addEventListener("popstate", route);

// Conversations
function setConversationsOpen(open) {
  $("aside").classList.toggle("open", open);
  $("#toggle-conversations").setAttribute("aria-expanded", String(open));
}

$("#toggle-conversations").addEventListener("click", () =>
  setConversationsOpen(!$("aside").classList.contains("open")),
);

function setSidebarCollapsed(collapsed) {
  document.body.classList.toggle("sidebar-collapsed", collapsed);
  const btn = $("#toggle-sidebar");
  btn.setAttribute("aria-expanded", String(!collapsed));
  btn.textContent = collapsed ? "»" : "«";
  btn.title = collapsed ? "Expand sidebar" : "Collapse sidebar";
  localStorage.setItem("sidebarCollapsed", collapsed ? "1" : "");
}

$("#toggle-sidebar").addEventListener("click", () =>
  setSidebarCollapsed(!document.body.classList.contains("sidebar-collapsed")),
);
setSidebarCollapsed(Boolean(localStorage.getItem("sidebarCollapsed")));

async function loadConversations() {
  const list = await api("/api/conversations");
  $("#conversations").replaceChildren(
    ...list.map((c) => {
      const del = el("button", { className: "delete", textContent: "×", title: "Delete conversation" });
      del.setAttribute("aria-label", `Delete ${c.title}`);
      del.addEventListener("click", async (event) => {
        event.stopPropagation();
        if (!confirm(`Delete "${c.title}"?`)) return;
        await api(`/api/conversations/${c.id}`, { method: "DELETE" });
        if (c.id === state.conversation) {
          state.conversation = null;
          localStorage.removeItem("conversation");
          $("#messages").replaceChildren();
          setLoopy("idle");
          go("/", { replace: true });
        }
        loadConversations();
      });
      const li = el("li", { title: c.title }, el("span", { textContent: c.title }), badgeFor(c.id), del);
      li.dataset.id = c.id;
      if (c.id === state.conversation) li.classList.add("active");
      li.addEventListener("click", () => go(`/c/${c.id}`));
      return li;
    }),
  );
  return list;
}

// Assistant replies are markdown; sanitize since the model's output is untrusted.
marked.use({ gfm: true, breaks: true });
function setText(node, text) {
  if (!node.classList.contains("assistant")) {
    node.textContent = text;
    return;
  }
  node.innerHTML = DOMPurify.sanitize(marked.parse(text));
  node.querySelectorAll("a[href]").forEach((a) => Object.assign(a, { target: "_blank", rel: "noopener noreferrer" }));
}

// True when the chat is scrolled to (near) the bottom. On narrow screens
// #messages doesn't scroll itself, so fall back to the page scroller.
function atBottom() {
  const m = $("#messages");
  const s = m.scrollHeight > m.clientHeight ? m : document.scrollingElement;
  return s.scrollHeight - s.scrollTop - s.clientHeight < 80;
}

function bubble(role, text) {
  const node = el("div", { className: `msg ${role}` });
  setText(node, text);
  $("#messages").append(node);
  node.scrollIntoView({ block: "end" });
  return node;
}

async function openConversation(id) {
  state.conversation = id;
  const seen = activity.get(id);
  if (seen && !["thinking", "writing", "tool"].includes(seen.phase)) activity.delete(id);
  paintActivity(id);
  localStorage.setItem("conversation", id);
  setLoopy("idle");
  showTab("chat");
  let messages;
  try {
    messages = await api(`/api/conversations/${id}/messages`);
  } catch {
    state.conversation = null;
    localStorage.removeItem("conversation");
    go("/", { replace: true });
    return;
  }
  if (state.conversation !== id) return;
  $("#messages").replaceChildren();
  messages.forEach((m) => {
    const node = bubble(m.role, m.content);
    if (m.events?.length) {
      const render = renderer(node);
      m.events.forEach(render);
      render({ kind: "done" });
      setText(node, m.content);
    }
  });
  const last = messages.at(-1);
  if (last?.role === "assistant" && last.events?.length) setLoopy("done");
  const pending = pendingJob(id);
  if (pending && last?.role === "user") {
    follow(pending, bubble("assistant", "…"), id);
  } else if (pending) {
    clearPendingJob(id);
  }
  loadConversations();
}

function pendingJobs() {
  try {
    return JSON.parse(localStorage.getItem("jobs") || "{}");
  } catch {
    return {};
  }
}

function pendingJob(conversation) {
  return pendingJobs()[conversation];
}

function setPendingJob(conversation, jobId) {
  localStorage.setItem("jobs", JSON.stringify({ ...pendingJobs(), [conversation]: jobId }));
}

function clearPendingJob(conversation) {
  const { [conversation]: _, ...rest } = pendingJobs();
  localStorage.setItem("jobs", JSON.stringify(rest));
}

$("#new-chat").addEventListener("click", async () => {
  const c = await api("/api/conversations", { method: "POST" });
  go(`/c/${c.id}`);
  $("#input").focus();
});

// Sending and streaming
function pulse() {
  $("#pulse").animate(
    [
      { transform: "scale(1.6)", background: "var(--accent)", boxShadow: "0 0 0 6px color-mix(in srgb, var(--accent) 30%, transparent)" },
      { transform: "scale(1)", background: "var(--line)", boxShadow: "0 0 0 0 transparent" },
    ],
    { duration: 400, easing: "ease-out" },
  );
}

function setLoopy(loopyState, detail = "") {
  const node = $("#loopy");
  node.setAttribute("state", loopyState);
  node.setAttribute("detail", detail);
}

function toolState(tool = "") {
  if (/search/i.test(tool)) return "searching";
  if (/read|extract|view|fetch/i.test(tool)) return "reading";
  return "tool";
}

function loopyFor(ev) {
  if (ev.kind === "reasoning") return ["thinking"];
  if (ev.kind === "tool") return ev.status === "running" || !ev.status ? [toolState(ev.tool), ev.label || ev.tool] : null;
  if (ev.kind === "delta") return ["writing"];
  if (ev.kind === "status") return [$("#loopy").getAttribute("state") || "thinking", ev.message || ""];
  if (ev.kind === "done") return ["done"];
  if (ev.kind === "error") return ["error", ev.message || ""];
  return null;
}

// Draws a reply's trace (thinking, tools, status) and text from its events, live or replayed.
function renderer(node) {
  const trace = el("div", { className: "trace" });
  node.before(trace);
  const tools = new Map();
  let text = "";
  let thinking = null;
  const thought = () => {
    if (!thinking) {
      const body = el("div", { className: "thinking-body" });
      thinking = el("details", { className: "thinking", open: true }, el("summary", { textContent: "Thinking" }), body);
      thinking.body = body;
      trace.append(thinking);
    }
    return thinking;
  };
  const settle = () => {
    if (thinking) thinking.open = false;
    thinking = null;
  };
  return (ev) => {
    if (ev.kind === "delta") {
      settle();
      text += ev.text;
      setText(node, text);
    } else if (ev.kind === "reasoning") {
      thought().body.textContent += ev.text;
    } else if (ev.kind === "tool") {
      settle();
      const id = ev.toolCallId || `${ev.tool}-${tools.size}`;
      let row = tools.get(id);
      if (!row) {
        row = el("div", { className: "tool" });
        tools.set(id, row);
        trace.append(row);
      }
      if (ev.label || !row.label) row.label = ev.label || ev.tool;
      row.dataset.status = ev.status || "running";
      row.textContent = `${ev.emoji || "\u{1F527}"} ${ev.tool}${row.label && row.label !== ev.tool ? `: ${row.label}` : ""}`;
    } else if (ev.kind === "approval") {
      settle();
      const row = tools.get(ev.toolCallId);
      if (row) row.dataset.status = "waiting";
      trace.append(approvalCard(ev));
    } else if (ev.kind === "status") {
      trace.append(el("div", { className: "status", textContent: ev.message || JSON.stringify(ev) }));
    } else if (ev.kind === "memories") {
      trace.prepend(el("div", { className: "recalled", textContent: `Recalled ${ev.items.length} memories` }));
    } else if (ev.kind === "done" || ev.kind === "error") {
      settle();
      tools.forEach((row) => row.dataset.status === "running" && (row.dataset.status = "completed"));
      if (ev.kind === "error") {
        node.classList.add("error");
        setText(node, text + `\n\n${ev.message}`);
      }
    }
  };
}

// An approval the turn stopped at. Answering the last one of a turn resumes it in a new reply.
function approvalCard(ev) {
  const conversation = ev.conversation_id || state.conversation;
  const card = el("div", { className: "approval" }, el("div", { textContent: `Run ${ev.tool}: ${ev.label}?` }));
  card.dataset.item = ev.item_id;
  const buttons = el("div", { className: "actions" });
  const decide = async (decision) => {
    buttons.replaceChildren(el("span", { textContent: "…" }));
    try {
      const result = await answer(ev.item_id, decision);
      if (result.job_id && !result.resolution) await resume(conversation, result.job_id);
    } catch (err) {
      buttons.replaceChildren(el("span", { textContent: err.message }));
    }
  };
  for (const [label, decision] of [["Allow", "allow"], ["Always allow this", "allow_always"], ["Deny", "deny"]]) {
    buttons.append(el("button", { type: "button", textContent: label, onclick: () => decide(decision) }));
  }
  card.append(buttons);
  api(`/api/inbox/${ev.item_id}`)
    .then((item) => item.status !== "open" && showAnswer(ev.item_id, item.resolution, item.status))
    .catch(() => {});
  return card;
}

function showAnswer(itemId, resolution, status = "resolved") {
  const label = status !== "resolved" ? "Expired" : resolution?.decision === "deny" ? "Denied" : "Allowed";
  document
    .querySelectorAll(`.approval[data-item="${itemId}"] .actions`)
    .forEach((buttons) => buttons.replaceChildren(el("span", { textContent: label })));
}

async function resume(conversation, jobId) {
  if (conversation !== state.conversation) return;
  setPendingJob(conversation, jobId);
  await follow(jobId, bubble("assistant", "…"), conversation);
}

async function answer(itemId, decision) {
  const result = await api(`/api/inbox/${itemId}/resolve`, { method: "POST", body: { decision } });
  showAnswer(itemId, result.resolution || { decision });
  pollInbox();
  return result;
}

function follow(jobId, node, conversation) {
  return new Promise((resolve) => {
    const source = new EventSource(`/api/jobs/${jobId}/events`);
    const render = renderer(node);
    const stop = $("#stop");
    if (conversation === state.conversation) {
      stop.hidden = false;
      stop.onclick = () => api(`/api/jobs/${jobId}/stop`, { method: "POST" });
    }
    source.onmessage = (e) => {
      const ev = JSON.parse(e.data);
      if (ev.kind === "delta") pulse();
      if (ev.kind === "memories") memoryDots(ev.items.length, "out");
      const next = conversation === state.conversation && loopyFor(ev);
      if (next) setLoopy(...next);
      const stick = atBottom();
      render(ev);
      trackActivity(conversation, ev);
      if (ev.kind === "done" || ev.kind === "error") {
        source.close();
        stop.hidden = true;
        stop.onclick = null;
        pollInbox();
        clearPendingJob(conversation);
        resolve();
      }
      if (stick) node.scrollIntoView({ block: "end" });
    };
  });
}

$("#composer").addEventListener("submit", async (e) => {
  e.preventDefault();
  const content = $("#input").value.trim();
  if (!content) return;
  if (!state.conversation) {
    const c = await api("/api/conversations", { method: "POST" });
    state.conversation = c.id;
    localStorage.setItem("conversation", c.id);
    history.replaceState({}, "", `/c/${c.id}`);
  }
  $("#input").value = "";
  bubble("user", content);
  const node = bubble("assistant", "…");
  const conversation = state.conversation;
  setLoopy("thinking");
  try {
    const { job_id } = await api(`/api/conversations/${conversation}/messages`, {
      method: "POST",
      body: { content },
    });
    setPendingJob(conversation, job_id);
    loadConversations();
    await follow(job_id, node, conversation);
  } catch (err) {
    if (conversation === state.conversation) setLoopy("error", String(err));
    node.classList.add("error");
    node.textContent = String(err);
  }
});

$("#input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
});

// Memories
async function loadMemories(q = "") {
  const items = await api(`/api/memories?q=${encodeURIComponent(q)}`);
  $("#memory-list").replaceChildren(
    ...items.map((m) => {
      const del = el("button", { textContent: "Delete" });
      del.addEventListener("click", async () => {
        await api(`/api/memories/${m.id}`, { method: "DELETE" });
        loadMemories($("#memory-q").value);
      });
      const meta = [m.source, m.created_at?.slice(0, 10), m.distance != null && `distance ${m.distance}`]
        .filter(Boolean)
        .join(" · ");
      return el("li", {}, el("div", {}, m.content, el("div", { className: "meta", textContent: meta })), del);
    }),
  );
}

$("#memory-search").addEventListener("submit", (e) => {
  e.preventDefault();
  loadMemories($("#memory-q").value);
});

$("#memory-add").addEventListener("submit", async (e) => {
  e.preventDefault();
  const content = $("#memory-new").value.trim();
  if (!content) return;
  await api("/api/memories", { method: "POST", body: { content } });
  $("#memory-new").value = "";
  loadMemories();
});

// Apps (Nango)
async function loadApps() {
  if (!state.config.nango) {
    $("#app-list").replaceChildren(el("li", { textContent: "Nango is not configured." }));
    return;
  }
  let connections;
  try {
    ({ connections } = await api("/api/connections"));
  } catch (err) {
    $("#app-list").replaceChildren(el("li", { className: "error", textContent: err.message }));
    return;
  }
  $("#app-list").replaceChildren(
    ...connections.map((c) => {
      const del = el("button", { textContent: "Disconnect" });
      del.addEventListener("click", async () => {
        await api(`/api/connections/${c.provider_config_key}/${c.connection_id}`, { method: "DELETE" });
        loadApps();
      });
      const meta = `${c.provider} · ${c.connection_id} · since ${c.created?.slice(0, 10) ?? "?"}`;
      return el("li", {}, el("div", {}, c.provider_config_key, el("div", { className: "meta", textContent: meta })), del);
    }),
  );
  if (!connections.length) $("#app-list").append(el("li", { textContent: "No apps connected yet." }));
}

$("#connect").addEventListener("click", async () => {
  const { default: Nango } = await import("https://esm.sh/@nangohq/frontend@0.69");
  let token;
  try {
    ({ token } = await api("/api/connections/session", { method: "POST" }));
  } catch (err) {
    $("#app-list").replaceChildren(el("li", { className: "error", textContent: err.message }));
    return;
  }
  const nango = new Nango({ host: state.config.nango_host, connectSessionToken: token });
  nango.openConnectUI({
    baseURL: state.config.nango_connect_url || undefined,
    apiURL: state.config.nango_host,
    onEvent: (ev) => {
      if (ev.type === "connect" || ev.type === "close") loadApps();
    },
  });
});

// GitHub Apps
function renderGitHub({ apps }) {
  $("#github-list").replaceChildren(
    ...apps.map((a) => {
      const install = el("a", { href: `${a.html_url}/installations/new`, textContent: "Install" });
      const forget = el("button", { textContent: "Forget" });
      forget.addEventListener("click", async () => {
        await api(`/api/github/apps/${a.id}`, { method: "DELETE" });
        loadGitHub();
      });
      const accounts = a.installations.map((i) => i.account).join(", ") || "not installed";
      const meta = `${a.owner} · app ${a.app_id} · ${accounts}`;
      const name = el("a", { href: a.html_url, textContent: a.name, target: "_blank" });
      return el("li", {}, el("div", {}, name, el("div", { className: "meta", textContent: meta })), el("div", {}, install, " ", forget));
    }),
  );
  if (!apps.length) $("#github-list").append(el("li", { textContent: "No GitHub Apps yet." }));
}

async function loadGitHub() {
  renderGitHub(await api("/api/github"));
}

$("#github-sync").addEventListener("click", async () => {
  renderGitHub(await api("/api/github/sync", { method: "POST" }));
});

$("#github-create").addEventListener("submit", async (e) => {
  e.preventDefault();
  const org = $("#github-org").value.trim() || null;
  const { action, manifest } = await api("/api/github/manifest", { method: "POST", body: { org } });
  const form = el("form", { method: "post", action }, el("input", { type: "hidden", name: "manifest", value: manifest }));
  document.body.append(form);
  form.submit();
});

// Data sources
async function loadData() {
  let sources;
  try {
    sources = await api("/api/sources");
  } catch (err) {
    $("#inputs").replaceChildren(el("p", { className: "error", textContent: err.message }));
    return;
  }
  $("#inputs").replaceChildren(
    ...inputs.map((input) => {
      const section = el("section", { className: "input" }, el("h2", { textContent: input.title }), el("p", { className: "hint", textContent: input.hint }));
      input.mount(section, sources.filter((s) => (input.kinds || [input.kind]).includes(s.kind)), loadData);
      return section;
    }),
  );
}

// Live timeline (read-only): every job the worker received, newest first.
function liveText(e) {
  if (e.kind === "chat") return [`Chat message (${e.data.conversation_id.slice(0, 8)})`, `/c/${e.data.conversation_id}`, null];
  if (e.kind === "update") return [`Update: ${e.data.title || e.data.url}`, e.data.url, e.data.source];
  if (e.kind === "resume") return [`Resumed after approval (${e.data.conversation_id.slice(0, 8)})`, `/c/${e.data.conversation_id}`, null];
  return [`${e.kind}: ${JSON.stringify(e.data)}`, null, null];
}

async function loadLive() {
  let entries;
  try {
    entries = await api("/api/live");
  } catch (err) {
    $("#live-list").replaceChildren(el("li", { className: "error", textContent: err.message }));
    return;
  }
  $("#live-list").replaceChildren(
    ...entries.map((e) => {
      const [text, href, source] = liveText(e);
      const body = href ? el("a", { href, textContent: text, target: href.startsWith("/") ? "" : "_blank" }) : text;
      const meta = [new Date(e.created_at).toLocaleString(), source].filter(Boolean).join(" · ");
      const li = el("li", {}, el("div", {}, body, el("div", { className: "meta", textContent: meta })));
      li.dataset.kind = e.kind;
      return li;
    }),
  );
  if (!entries.length) $("#live-list").append(el("li", { textContent: "Nothing yet." }));
}

// Inbox: approvals the agent waits on, and messages it left.
function inboxRow(item) {
  const head = el("div", {}, el("strong", { textContent: item.title }));
  if (item.body) head.append(el("div", { className: item.kind === "approval" ? "tool" : "", textContent: item.body }));
  for (const url of item.data.sources || []) head.append(el("div", {}, el("a", { href: url, target: "_blank", rel: "noopener noreferrer", textContent: url })));
  const meta = [new Date(item.created_at).toLocaleString()];
  const links = el("div", { className: "meta", textContent: meta.join(" · ") });
  if (item.conversation_id) links.append(" · ", el("a", { href: `/c/${item.conversation_id}`, textContent: "conversation" }));
  head.append(links);
  const actions = el("div", { className: "actions" });
  const act = (label, run) => el("button", { type: "button", textContent: label, onclick: async () => { await run(); loadInbox(); } });
  if (item.kind === "approval") {
    actions.append(
      act("Allow", () => answerFromInbox(item, "allow")),
      act("Always", () => answerFromInbox(item, "allow_always")),
      act("Deny", () => answerFromInbox(item, "deny")),
    );
  } else {
    actions.append(act("Dismiss", () => api(`/api/inbox/${item.id}/dismiss`, { method: "POST" }).then(pollInbox)));
  }
  const li = el("li", {}, head, actions);
  li.dataset.kind = item.kind;
  return li;
}

async function answerFromInbox(item, decision) {
  const result = await answer(item.id, decision);
  if (result.job_id && !result.resolution && item.conversation_id) resume(item.conversation_id, result.job_id);
}

async function loadInbox() {
  let items;
  try {
    items = await api("/api/inbox");
  } catch (err) {
    $("#inbox-list").replaceChildren(el("li", { className: "error", textContent: err.message }));
    return;
  }
  $("#inbox-list").replaceChildren(...items.map(inboxRow));
  if (!items.length) $("#inbox-list").append(el("li", { textContent: "Nothing waiting." }));
}

async function pollInbox() {
  try {
    const { open } = await api("/api/inbox/count");
    $("#inbox-badge").textContent = String(open);
    $("#inbox-badge").hidden = !open;
  } catch {
    $("#inbox-badge").hidden = true;
  }
}

// Queue badge
async function pollQueue() {
  try {
    const q = await api("/api/queue");
    const busy = q.in_flight || q.waiting;
    $("#queue").textContent = busy ? `${q.in_flight} running · ${q.waiting} waiting` : `idle · ${q.workers} workers`;
    $("#queue").classList.toggle("busy", Boolean(busy));
  } catch {
    $("#queue").textContent = "queue offline";
  }
}

// Boot
state.config = await api("/api/config");
const list = await loadConversations();
const last = localStorage.getItem("conversation");
if (location.pathname === "/" && last && list.some((c) => c.id === last)) history.replaceState({}, "", `/c/${last}`);
route();
pollQueue();
pollMemories();
pollInbox();
setInterval(() => {
  pollQueue();
  pollMemories();
  if ($("#tab-live").classList.contains("active")) loadLive();
}, 5000);
setInterval(() => {
  pollInbox();
  if ($("#tab-inbox").classList.contains("active")) loadInbox();
}, 15000);

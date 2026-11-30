const cursorEl = document.getElementById("cursor-accounts");
const chatgptEl = document.getElementById("chatgpt-accounts");
const cursorEmpty = document.getElementById("cursor-empty");
const chatgptEmpty = document.getElementById("chatgpt-empty");
const metaEl = document.getElementById("meta");
const toastEl = document.getElementById("toast");
const refreshBtn = document.getElementById("btn-refresh");
const openChatGPTBtn = document.getElementById("btn-open-chatgpt");

let switchingId = null;
let toastTimer = null;

function showToast(message, isError = false) {
  toastEl.hidden = false;
  toastEl.textContent = message;
  toastEl.classList.toggle("is-error", isError);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastEl.hidden = true;
  }, 4200);
}

function toneClass(pct) {
  if (pct == null) return "";
  if (pct >= 90) return "is-down";
  if (pct >= 60) return "is-warn";
  return "is-up";
}

function fmtReset(secs) {
  if (secs == null) return "";
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  if (h > 48) return `${Math.round(h / 24)}d left`;
  if (h > 0) return `${h}h ${m}m left`;
  return `${m}m left`;
}

function barRow(label, pct, { toneExtra = "", trail = "" } = {}) {
  const w = pct == null ? 0 : pct;
  const shown = pct == null ? "—" : `${pct}%`;
  const trailHtml = trail
    ? `<div class="aq-trail">${escapeHtml(trail)}</div>`
    : "";
  return `<div class="aq-meter ${toneExtra}">
    <div class="aq-barrow">
      <span>${label}</span>
      <div class="aq-bar" aria-hidden="true"><i style="--w:${w}%"></i></div>
      <b>${shown}</b>
    </div>
    ${trailHtml}
  </div>`;
}

function cardHtml(account) {
  const weekExhausted = account.provider === "chatgpt" && account.secondary_percent_used === 100;
  const pct = weekExhausted ? 100 : account.percent_used;
  const tone = toneClass(pct);
  const activeTitle = account.provider === "cursor" ? "Đang dùng" : "Phiên Codex mặc định";
  const active = account.active ? `<span class="aq-active-mark" title="${activeTitle}">●</span>` : "";
  const busy = switchingId === account.id ? "is-busy" : "";
  const provider = account.provider === "cursor" ? "Cursor" : "Codex";
  let bars = "";
  if (account.provider === "cursor") {
    const reset = account.cycle_end_display || "";
    bars += barRow("Auto", account.auto_percent_used, { trail: reset });
    bars += barRow("API", account.api_percent_used, { trail: reset });
  } else {
    bars += barRow("5h", account.primary_percent_used, {
      trail: fmtReset(account.primary_reset_after_seconds),
    });
    bars += barRow("week", account.secondary_percent_used, {
      toneExtra: !weekExhausted && account.secondary_percent_used >= 60 ? "is-warn" : "",
      trail: fmtReset(account.secondary_reset_after_seconds),
    });
  }
  const manualResets = account.provider === "chatgpt"
    ? `<div class="aq-note">Lượt reset thủ công còn lại: ${escapeHtml(account.manual_resets_remaining ?? "Chưa có dữ liệu")}</div>`
    : "";
  const note =
    account.error
      ? `<div class="${account.cached || account.status === "stale" ? "aq-note" : "aq-error"}">${escapeHtml(account.error)}</div>`
      : "";
  const pctLabel = pct == null ? "—" : `${pct}%`;
  const cachedClass = account.cached || account.status === "stale" ? "is-cached" : "";
  const workspace =
    account.provider === "chatgpt"
      ? account.workspace_title || account.plan_type || account.workspace_id || ""
      : "";
  const identity = workspace
    ? `${account.email} · ${workspace}`
    : account.email;
  const canSwitch = account.provider === "chatgpt" || account.can_switch !== false;
  const label = account.provider === "chatgpt"
    ? `Quota Codex của ${identity} ${account.plan_type || ""}`.trim()
    : account.active
    ? `Đang dùng ${provider} ${identity}`
    : `Chuyển sang ${provider} ${identity}`;
  const workspaceLine = workspace
    ? `<div class="aq-workspace" title="${escapeAttr(account.workspace_id || workspace)}">${escapeHtml(workspace)}${account.plan_type && account.workspace_title ? ` · ${escapeHtml(account.plan_type)}` : ""}</div>`
    : "";
  const tag = canSwitch ? "button" : "div";
  const buttonAttrs = canSwitch
    ? `type="button" aria-pressed="${account.active}" ${switchingId ? "data-switch-lock disabled" : ""}`
    : "";
  return `<${tag} ${buttonAttrs} class="aq-card ${tone} ${account.active ? "is-active" : ""} ${busy} ${cachedClass}"
    role="listitem"
    data-id="${escapeAttr(account.id)}"
    aria-label="${escapeAttr(label)}">
    <div class="aq-card-top">
      <span class="aq-provider">${provider}</span>
      ${active}
    </div>
    <div class="aq-email" title="${escapeAttr(account.email)}">${escapeHtml(account.email)}</div>
    ${workspaceLine}
    <div class="aq-pct">${pctLabel}</div>
    ${bars}
    ${weekExhausted ? '<div class="aq-error">Đã hết hạn mức tuần</div>' : ""}
    ${manualResets}
    ${note}
  </${tag}>`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function escapeAttr(value) {
  return escapeHtml(value).replaceAll("'", "&#39;");
}

function renderGroup(el, emptyEl, accounts, busy) {
  el.setAttribute("aria-busy", busy ? "true" : "false");
  emptyEl.hidden = accounts.length > 0;
  el.innerHTML = accounts.map(cardHtml).join("");
}

function render(data) {
  const accounts = data.accounts || [];
  const cursor = accounts.filter((a) => a.provider === "cursor");
  const chatgpt = accounts.filter((a) => a.provider === "chatgpt");
  const busy = Boolean(data.switching);
  renderGroup(cursorEl, cursorEmpty, cursor, busy);
  renderGroup(chatgptEl, chatgptEmpty, chatgpt, busy);

  const fetched = data.fetched_at
    ? new Date(data.fetched_at).toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })
    : "—";
  metaEl.innerHTML = `
    <span>Cập nhật <b>${escapeHtml(fetched)}</b></span>
    ${data.switching ? "<span><b>Đang chuyển…</b></span>" : ""}
    ${data.last_error ? `<span class="aq-error">${escapeHtml(data.last_error)}</span>` : ""}
  `;
}

async function loadQuota() {
  const res = await fetch("/api/quota", { cache: "no-store" });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();
  render(data);
  return data;
}

async function refresh() {
  refreshBtn.disabled = true;
  try {
    const res = await fetch("/api/refresh", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Refresh failed");
    render(data);
    showToast("Đã refresh quota");
  } catch (err) {
    showToast(String(err.message || err), true);
  } finally {
    refreshBtn.disabled = false;
  }
}

async function switchAccount(id, identity) {
  if (switchingId) return;
  switchingId = id;
  document.querySelectorAll("button.aq-card").forEach((el) => {
    if (!el.disabled) {
      el.disabled = true;
      el.dataset.switchLock = "";
    }
    if (el.dataset.id === id) el.classList.add("is-busy");
  });
  showToast("Đang chuyển account…");
  try {
    const res = await fetch("/api/switch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    let data = await res.json();
    if (data.detail?.code === "reauth_required") {
      if (!window.confirm(`${data.detail.message} Đăng nhập lại cho ${identity}?`)) return;
      showToast("Chọn đúng email và workspace trong trình duyệt.");
      const login = await fetch("/api/chatgpt/login", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id }),
      });
      data = await login.json();
      if (!login.ok) throw new Error(data.detail || "Đăng nhập chưa hoàn tất.");
    } else if (!res.ok) throw new Error(data.detail || "Chuyển tài khoản thất bại.");
    const label = data.workspace_title
      ? `${data.email} · ${data.workspace_title}`
      : data.email;
    showToast(data.provider === "chatgpt" ? (data.reopened ? `Đã đổi sang ${label} và gửi lệnh mở lại ChatGPT.` : `${label} đang được dùng.`) : `Đã chuyển → ${label}`);
  } catch (err) {
    showToast(String(err.message || err), true);
  } finally {
    switchingId = null;
    document.querySelectorAll("[data-switch-lock]").forEach((el) => {
      delete el.dataset.switchLock;
      el.disabled = false;
      el.classList.remove("is-busy");
    });
    await loadQuota().catch(() => {});
  }
}

function onCardClick(event) {
  const btn = event.target.closest("button.aq-card");
  if (!btn || btn.disabled) return;
  const id = btn.dataset.id;
  if (!id) return;
  if (btn.classList.contains("is-active") && !id.startsWith("chatgpt:")) {
    showToast("Account này đang active");
    return;
  }
  switchAccount(id, [btn.querySelector(".aq-email")?.textContent, btn.querySelector(".aq-workspace")?.textContent].filter(Boolean).join(" · "));
}

cursorEl.addEventListener("click", onCardClick);
chatgptEl.addEventListener("click", onCardClick);

openChatGPTBtn?.addEventListener("click", async () => {
  openChatGPTBtn.disabled = true;
  try {
    const res = await fetch("/api/chatgpt/open", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Không mở được app ChatGPT.");
    showToast("Đã gửi lệnh mở app ChatGPT. Chọn tài khoản trong menu của app.");
  } catch (err) {
    showToast(String(err.message || err), true);
  } finally {
    openChatGPTBtn.disabled = false;
  }
});

refreshBtn.addEventListener("click", () => {
  refresh();
});

async function tick() {
  try {
    await loadQuota();
  } catch (err) {
    metaEl.innerHTML = `<span class="aq-error">${escapeHtml(String(err.message || err))}</span>`;
  }
}

tick();
setInterval(tick, 5000);

const loginBtn = document.getElementById("btn-login");
loginBtn.addEventListener("click", async () => {
  loginBtn.disabled = true;
  loginBtn.textContent = "Đang chờ đăng nhập…";
  showToast("Chọn tài khoản mới trong trình duyệt.");
  try {
    const res = await fetch("/api/chatgpt/login", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Chưa chuyển được phiên.");
    showToast(data.reopened
      ? `Đã chuyển sang ${data.email} và gửi lệnh mở lại ChatGPT.`
      : `${data.email} đang được dùng.`);
    await tick();
  } catch (err) {
    showToast(String(err.message || err), true);
  } finally {
    loginBtn.disabled = false;
    loginBtn.textContent = "Đăng nhập tài khoản mới";
  }
});

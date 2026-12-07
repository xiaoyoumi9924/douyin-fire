import { $, api, formatWhen, hooks, imageUrl, live, store } from "./store.js";

export const reviewDialog = $("reviewDialog");

export async function checkLogin() {
  if (!store.state || $("checkLoginBtn").disabled || store.healthCheckingAccount === store.activeAccountId) return;
  const accountId = store.activeAccountId;
  const request = ++store.healthRequest;
  store.healthCheckingAccount = accountId;
  store.credentialError = "";
  clearTimeout(store.healthTimer);
  hooks.renderCredential();
  try {
    await api("/api/action", { accountId, action: "health-check" });
    if (accountId !== store.activeAccountId || request !== store.healthRequest) return;
    const deadline = Date.now() + 110000;
    const poll = async () => {
      if (accountId !== store.activeAccountId || request !== store.healthRequest) return;
      try {
        const health = await api(`/api/health?accountId=${encodeURIComponent(accountId)}`);
        if (accountId !== store.activeAccountId || request !== store.healthRequest) return;
        if (health.running?.action === "health-check" && Date.now() < deadline) {
          store.healthTimer = setTimeout(poll, 2000);
          return;
        }
        store.healthCheckingAccount = null;
        if (store.state) {
          store.state.running = health.running || null;
          if (!store.state.running) live.action = null;
          store.state.credential = health.running?.action === "health-check"
            ? { ...store.state.credential, health: "check_failed", detail: "本次检查尚未完成，请稍后再试。" }
            : health.credential;
          hooks.render();
        }
      } catch {
        if (accountId === store.activeAccountId && request === store.healthRequest) {
          store.healthCheckingAccount = null;
          store.credentialError = "登录检查未完成，请重试。";
          hooks.renderCredential();
        }
      }
    };
    poll();
  } catch {
    if (accountId === store.activeAccountId && request === store.healthRequest) {
      store.healthCheckingAccount = null;
      store.credentialError = "无法开始登录检查，请稍后重试。";
      hooks.renderCredential();
    }
  }
}

export function reviewPreview(message) {
  if (message?.type === "random") return `${message.text}\n${(message.choices || []).map((row) => `• ${reviewPreview(row)}`).join("\n")}`;
  return message?.text || "原消息内容不可用，请以抖音记录为准";
}

export function renderReview() {
  const list = $("reviewList");
  list.replaceChildren();
  const items = store.reviewData?.items || [];
  const status = $("reviewStatus");
  status.dataset.tone = store.reviewNoticeTone;
  status.textContent = store.reviewNotice || (!store.reviewData ? "正在读取…" : items.length
    ? `${items.length} 条待处理 · 未确认的消息不会自动重发`
    : "没有待处理的消息。");
  if (store.reviewData?.unmapped) status.textContent += ` 另有 ${store.reviewData.unmapped} 条旧配置记录无法对应当前消息，请在抖音中核实；不会提供自动补发。`;
  const disabled = store.reviewBusy || Boolean(store.state?.running);
  items.forEach((item) => {
    const li = document.createElement("li");
    li.className = "review-item";
    li.dataset.reviewTarget = item.target;
    li.dataset.messageNumber = item.messageNumber;
    const title = document.createElement("h3");
    title.textContent = item.target;
    const meta = document.createElement("p");
    meta.className = "review-meta";
    meta.textContent = `${item.recordedAt ? formatWhen(item.recordedAt) : "原发送时间不详"} · 第 ${item.messageNumber} 条`;
    const preview = document.createElement("p");
    preview.className = "review-message";
    preview.textContent = reviewPreview(item.message);
    const content = document.createElement("div");
    content.className = "review-content";
    const copy = document.createElement("div");
    copy.className = "review-copy";
    if (item.message?.image) {
      const link = document.createElement("a");
      link.className = "review-image-link";
      link.href = imageUrl(item.message.image);
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.setAttribute("aria-label", `查看发给${item.target}的图片`);
      const image = document.createElement("img");
      image.className = "review-thumbnail";
      image.src = link.href;
      image.alt = "待核对图片";
      image.addEventListener("error", () => { link.hidden = true; preview.textContent = "图片预览不可用，请对照聊天记录"; });
      link.append(image);
      content.append(link);
    }
    copy.append(title, meta, preview);
    const itemState = document.createElement("p");
    itemState.className = "review-state";
    itemState.textContent = item.paused ? "好友已暂停，请先恢复后再补发" : item.decision === "not_sent" ? "已确认未发送 · 可单独补发" : "尚未确认是否送达";
    copy.append(itemState);
    content.append(copy);
    li.append(content);
    const actions = document.createElement("div");
    actions.className = "review-actions";
    const button = (text, handler, primary = false) => {
      const node = document.createElement("button");
      node.type = "button";
      node.className = `btn ${primary ? "btn--primary" : "btn--ghost"}`;
      node.textContent = text;
      node.disabled = disabled;
      node.addEventListener("click", handler);
      actions.append(node);
    };
    if (item.decision === "not_sent") {
      if (!item.paused) button("立即补发", () => submitReview(item, "retry"), true);
      button("改为已发送", () => submitReview(item, "sent"));
    } else {
      button("已发送", () => submitReview(item, "sent"));
      button(item.paused ? "未发送" : "未发送，补发", () => submitReview(item, "not_sent"), !item.paused);
    }
    li.append(actions);
    list.append(li);
  });
  $("refreshReview").disabled = store.reviewBusy;
  reviewDialog.setAttribute("aria-busy", String(store.reviewBusy));
}

export async function loadReview() {
  const epoch = ++store.reviewEpoch;
  const accountId = store.reviewAccount;
  store.reviewBusy = true;
  store.reviewNotice = "";
  store.reviewNoticeTone = "";
  renderReview();
  try {
    const data = await api(`/api/review?accountId=${encodeURIComponent(accountId)}`);
    if (epoch !== store.reviewEpoch || accountId !== store.activeAccountId) return;
    store.reviewData = data;
    store.reviewBusy = false;
    renderReview();
  } catch (error) {
    if (epoch !== store.reviewEpoch) return;
    store.reviewBusy = false;
    renderReview();
    $("reviewStatus").textContent = error.message;
    $("reviewStatus").dataset.tone = "error";
  }
}

export function openReview() {
  if (!store.state) return;
  store.reviewAccount = store.activeAccountId;
  store.reviewData = null;
  reviewDialog.showModal();
  loadReview();
}

export async function submitReview(item, action) {
  if (store.reviewBusy || store.reviewAccount !== store.activeAccountId) return;
  const epoch = store.reviewEpoch;
  const accountId = store.reviewAccount;
  store.reviewNotice = "";
  store.reviewNoticeTone = "";
  store.reviewBusy = true;
  renderReview();
  try {
    let response = await api(action === "retry" ? "/api/review/retry" : "/api/review/resolve", { accountId, id: item.id, ...(action === "retry" ? {} : { decision: action }) });
    if (epoch !== store.reviewEpoch || accountId !== store.activeAccountId) return;
    if (action === "not_sent" && !item.paused) {
      store.state = response.state;
      store.reviewData = response.review;
      const updated = store.reviewData.items.find((row) => row.target === item.target && row.messageNumber === item.messageNumber);
      if (!updated || updated.decision !== "not_sent") throw new Error("记录已变化，请刷新后重试");
      response = await api("/api/review/retry", { accountId, id: updated.id });
      if (epoch !== store.reviewEpoch || accountId !== store.activeAccountId) return;
    }
    if (action === "retry" || (action === "not_sent" && !item.paused)) {
      store.reviewNotice = `正在向「${item.target}」补发，请稍候…`;
      renderReview();
      pollReviewRetry(item, epoch, accountId);
    } else {
      store.state = response.state;
      store.reviewData = response.review;
      store.reviewBusy = false;
      hooks.render();
      renderReview();
      const nextItem = [...$("reviewList").children].find((row) => row.dataset.reviewTarget === item.target && Number(row.dataset.messageNumber) === item.messageNumber);
      (nextItem?.querySelector("button") || $("finishReview")).focus();
    }
  } catch (error) {
    if (epoch !== store.reviewEpoch) return;
    store.reviewBusy = false;
    renderReview();
    $("reviewStatus").textContent = `${error.message}。请刷新记录后重试。`;
    $("reviewStatus").dataset.tone = "error";
  }
}

export async function pollReviewRetry(item, epoch, accountId) {
  store.reviewRetryTimer = setTimeout(async () => {
    if (epoch !== store.reviewEpoch || accountId !== store.activeAccountId || !reviewDialog.open) return;
    try {
      const freshState = await api(`/api/state?accountId=${encodeURIComponent(accountId)}`);
      if (epoch !== store.reviewEpoch || accountId !== store.activeAccountId) return;
      if (freshState.running) return pollReviewRetry(item, epoch, accountId);
      const data = await api(`/api/review?accountId=${encodeURIComponent(accountId)}`);
      if (epoch !== store.reviewEpoch || accountId !== store.activeAccountId) return;
      store.state = freshState;
      store.reviewData = data;
      const outcome = data.audit?.find((event) => event.action === "retry" && event.target === item.target && event.messageNumber === item.messageNumber);
      const success = (outcome?.outcome || outcome?.currentStatus) === "success";
      store.reviewNotice = success ? `已成功补发给「${item.target}」` : `「${item.target}」尚未确认送达，请查看抖音记录后再处理。`;
      store.reviewNoticeTone = success ? "success" : "error";
      store.reviewBusy = false;
      hooks.render();
      renderReview();
    } catch (error) {
      if (epoch !== store.reviewEpoch || accountId !== store.activeAccountId) return;
      store.reviewBusy = false;
      store.reviewNotice = `结果读取失败：${error.message}。请刷新记录查看，勿重复补发。`;
      store.reviewNoticeTone = "error";
      renderReview();
    }
  }, 1500);
}

export function bindReviewEvents() {
  $("checkLoginBtn").addEventListener("click", checkLogin);
  $("refreshReview").addEventListener("click", loadReview);
  $("closeReview").addEventListener("click", () => reviewDialog.close());
  $("finishReview").addEventListener("click", () => reviewDialog.close());
  reviewDialog.addEventListener("close", () => {
    ++store.reviewEpoch;
    clearTimeout(store.reviewRetryTimer);
    store.reviewBusy = false;
  });
}

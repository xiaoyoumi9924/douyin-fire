import {
  $,
  api,
  el,
  flash,
  hooks,
  iconMarkup,
  imageUrl,
  readImageBase64,
  store,
  uploadDrop,
} from "./store.js";
import { friendStatus } from "./home.js";

export function messageEditable() { return store.state?.message?.editable !== false; }

export function messageStrategy() {
  if (store.messagePreferenceDraft !== null) return "random";
  return ["sequence", "rotation"].includes(store.state?.message?.editorStrategy) ? store.state.message.editorStrategy : "random";
}

export function imageName(item) {
  return item.name || item.file?.name || String(item.path || "图片").split("/").pop();
}

export function imageSource(item) {
  return item.kind === "pending" ? item.url : imageUrl(item.path);
}

export function resetMessageDraft() {
  store.messageEpoch++;
  store.imageItems.forEach((item) => { if (item.url) URL.revokeObjectURL(item.url); });
  store.imageItems = [];
  store.imageTouched = false;
  store.messageDirty = false;
  store.messagePreferenceDraft = null;
  store.messageOwner = null;
  store.messageReady = false;
  store.messageSaveError = store.messageUploadError = "";
  el.messageBox.value = "";
  $("messageCharCount").textContent = "0 / 500 字";
  $("messageCharCount").dataset.invalid = "false";
  $("messageLegacyRule").hidden = true;
  el.imageInput.value = "";
  el.messageImageGallery.replaceChildren();
  $("messageFeedback").hidden = $("messageUploadError").hidden = $("retryMessagesLoad").hidden = true;
  if ($("messageImagePreview").open) $("messageImagePreview").close();
}

export function hasMessageChanges() {
  const state = store.state;
  if (!state || !store.messageReady || store.messageOwner !== store.activeAccountId || !messageEditable()) return false;
  const texts = state.message?.texts || [];
  const images = state.message?.images || [];
  return (store.messagePreferenceDraft !== null && (store.messagePreferenceDraft !== (state.message?.preference || "random") || ["sequence", "rotation"].includes(state.message?.editorStrategy)))
    || JSON.stringify(currentMessageTexts()) !== JSON.stringify(texts)
    || store.imageItems.length !== images.length
    || store.imageItems.some((item, index) => item.kind === "pending" || item.path !== images[index]);
}

export function confirmMessageDiscard() {
  if (store.messageDiscardResolve) return Promise.resolve(false);
  return new Promise((resolve) => {
    store.messageDiscardResolve = resolve;
    $("messageDiscardDialog").showModal();
    $("keepMessageEditing").focus();
  });
}

export function finishMessageDiscard(discard) {
  $("messageDiscardDialog").close();
  const resolve = store.messageDiscardResolve;
  store.messageDiscardResolve = null;
  if (!discard && !el.messageBox.disabled) el.messageBox.focus();
  resolve?.(discard);
}

export function renderImageGallery() {
  el.messageImageGallery.replaceChildren();
  el.messageImageGallery.hidden = false;
  el.messageImageCount.textContent = `${store.imageItems.length} / 10 张`;
  const locked = !store.messageReady || store.messageSaving || Boolean(store.state?.running) || !messageEditable();
  store.imageItems.forEach((item, index) => {
    const figure = document.createElement("figure"); figure.className = "message-image-item";
    const tile = document.createElement("div"); tile.className = "image-tile";
    const preview = document.createElement("button"); preview.className = "message-image-open"; preview.type = "button";
    preview.dataset.previewIndex = String(index); preview.setAttribute("aria-label", `预览 ${imageName(item)}`);
    const image = document.createElement("img"); image.src = imageSource(item); image.alt = imageName(item);
    image.addEventListener("error", () => { tile.dataset.error = "true"; preview.setAttribute("aria-label", `图片预览失败：${imageName(item)}`); });
    preview.append(image);
    const remove = document.createElement("button"); remove.className = "image-remove"; remove.type = "button"; remove.dataset.imageIndex = String(index);
    remove.innerHTML = iconMarkup("i-x"); remove.disabled = locked; remove.setAttribute("aria-label", `移除第 ${index + 1} 张图片`);
    const caption = document.createElement("figcaption"); caption.textContent = imageName(item); caption.title = imageName(item);
    tile.append(preview, remove); figure.append(tile, caption); el.messageImageGallery.append(figure);
  });
  if (store.imageItems.length < 10) {
    const add = document.createElement("button"); add.className = "image-add"; add.type = "button"; add.disabled = locked; add.dataset.addImages = "true";
    add.setAttribute("aria-label", "添加图片"); add.innerHTML = `${iconMarkup("i-plus")}<span>添加图片</span>`;
    el.messageImageGallery.append(add);
  }
  for (let i = store.imageItems.length + 1; i < 5; i++) {
    const blank = document.createElement("span"); blank.className = "message-image-placeholder";
    blank.setAttribute("aria-hidden", "true"); el.messageImageGallery.append(blank);
  }
}

export function currentMessageTexts() {
  return el.messageBox.value.split("\n").map((line) => line.trim()).filter(Boolean);
}

export function updateSavedBadge(unsaved, unconfigured = false) {
  el.messageSavedBadge.className = "badge message-save-badge";
  el.messageSavedBadge.textContent = !store.messageReady ? "正在读取…" : store.messageSaving ? "正在保存…" : !messageEditable() ? "高级消息已保留" : store.messageSaveError ? "保存失败" : unsaved ? "未保存修改" : unconfigured ? "未配置消息" : "当前消息已保存";
  if (store.messageReady && !store.messageSaving && messageEditable() && !store.messageSaveError && !unsaved && !unconfigured) el.messageSavedBadge.insertAdjacentHTML("afterbegin", iconMarkup("i-check"));
  el.messageSavedBadge.dataset.unsaved = String(unsaved);
  el.messageSavedBadge.dataset.tone = store.messageSaveError ? "error" : unsaved ? "unsaved" : "saved";
}

export function updateMessageControls() {
  const locked = !store.messageReady || store.messageSaving || Boolean(store.state?.running) || !messageEditable();
  el.messageBox.disabled = el.imageInput.disabled = el.saveMessageInline.disabled = locked;
  document.querySelectorAll("[data-message-preference]").forEach((button) => {
    button.disabled = locked;
    button.setAttribute("aria-checked", String(button.dataset.messagePreference === (store.messagePreferenceDraft ?? store.state?.message?.preference ?? "random") && !(store.messagePreferenceDraft === null && ["sequence", "rotation"].includes(store.state?.message?.editorStrategy))));
  });
  el.saveMessageInline.querySelector("span").textContent = store.messageSaving ? "正在保存…" : "保存消息";
  uploadDrop.setAttribute("aria-disabled", String(locked)); uploadDrop.tabIndex = locked ? -1 : 0;
  uploadDrop.dataset.dragging = "false";
  $("messageUploadError").hidden = !store.messageUploadError; $("messageUploadError").textContent = store.messageUploadError;
  const notice = store.messageSaveError || (store.state?.running ? "任务运行中，暂时不能修改消息；未保存的内容会保留。" : !messageEditable() && store.messageReady ? "当前配置含无法无损编辑的高级消息或顺序，仅展示可预览部分。原设置已保留，请通过原配置方式调整。" : "");
  $("messageFeedback").textContent = notice; $("messageFeedback").hidden = !notice;
  $("messageFeedback").dataset.tone = store.messageSaveError ? "error" : "warning";
  el.messageImageGallery.querySelectorAll(".image-remove, .image-add").forEach((button) => { button.disabled = locked; });
}

export function updateMessageCharCount() {
  const length = Math.max(0, ...currentMessageTexts().map((text) => Array.from(text).length));
  $("messageCharCount").textContent = `${length} / 500 字`;
  $("messageCharCount").dataset.invalid = String(length > 500);
}

export function renderMessage() {
  const state = store.state;
  const message = state.message || {};
  if (store.messageOwner !== store.activeAccountId) resetMessageDraft();
  store.messageOwner = store.activeAccountId; store.messageReady = true;
  const savedTexts = message.texts || [], savedImages = message.images || [];
  if (!store.messageDirty) el.messageBox.value = savedTexts.join("\n");
  if (!store.imageTouched) {
    const oldItems = store.imageItems;
    store.imageItems = savedImages.map((path) => ({ kind: "saved", path, name: oldItems.find((item) => item.path === path || item.uploadedPath === path)?.name }));
  }
  const strategy = messageStrategy();
  $("messageRuleSummary").textContent = !messageEditable() ? "当前沿用高级消息规则，保留原配置。" : strategy === "sequence" ? "沿用原有规则，依次发送全部候选。" : strategy === "rotation" ? "沿用原有规则，每天轮换发送一项。" : "每次从文字与图片候选中随机发送一项。";
  const preference = store.messagePreferenceDraft ?? message.preference ?? "random";
  if (preference === "text_first") $("messageRuleSummary").textContent = "优先从文字候选发送，没有文字时使用图片。";
  if (preference === "image_first") $("messageRuleSummary").textContent = "优先从图片候选发送，没有图片时使用文字。";
  $("messageLegacyRule").hidden = !["sequence", "rotation"].includes(strategy);
  $("messageLegacyRule").textContent = $("messageRuleSummary").textContent;
  el.messageState.textContent = $("messageRuleSummary").textContent;
  $("messageTextCount").textContent = `${currentMessageTexts().length} 条`;
  updateMessageCharCount();
  $("messageAccountFooter").textContent = `当前账户：${state.accountName || store.activeAccountId}`;
  $("retryMessagesLoad").hidden = true;
  updateSavedBadge(hasMessageChanges(), !savedTexts.length && !savedImages.length);
  renderImageGallery(); updateMessageControls();
  renderStickers();
}

export function renderStickers() {
  const list = $("stickerList");
  const count = $("stickerCount");
  if (!list || !count) return;
  const stickers = store.state?.stickers && typeof store.state.stickers === "object" ? store.state.stickers : {};
  const entries = Object.entries(stickers);
  count.textContent = `${entries.length} 个`;
  list.replaceChildren();
  const locked = !store.state || Boolean(store.state?.running);
  if (!entries.length) {
    const empty = document.createElement("li");
    empty.className = "stickers-empty";
    empty.textContent = "尚未配置原生表情。可在下方添加表情名称与定位参数。";
    list.append(empty);
  } else {
    entries.forEach(([name, meta]) => {
      const row = document.createElement("li");
      const info = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = name;
      info.append(title);
      const parts = [];
      if (meta?.category) parts.push(`分类：${meta.category}`);
      if (meta?.accessible_name) parts.push(`标签：${meta.accessible_name}`);
      if (Number.isInteger(meta?.fallback_index)) parts.push(`序号：${meta.fallback_index}`);
      if (parts.length) {
        const sub = document.createElement("span");
        sub.className = "sticker-meta";
        sub.textContent = parts.join(" · ");
        info.append(sub);
      }
      const del = document.createElement("button");
      del.type = "button";
      del.className = "btn btn--danger-ghost";
      del.dataset.deleteSticker = name;
      del.disabled = locked;
      del.textContent = "删除";
      row.append(info, del);
      list.append(row);
    });
  }
  const addBtn = $("addStickerBtn");
  if (addBtn) addBtn.disabled = locked;
}

export function addImageFiles(files) {
  if (!files.length || !store.messageReady || store.messageSaving || store.state?.running || !messageEditable()) return;
  const rejected = [];
  for (const file of files) {
    const suffix = file.name.split(".").pop().toLowerCase();
    if (!["png", "jpg", "jpeg", "gif", "webp"].includes(suffix)) { rejected.push(`${file.name}：格式不支持`); continue; }
    if (!file.size || file.size > 8 * 1024 * 1024) { rejected.push(`${file.name}：图片不能为空且不能超过 8 MB`); continue; }
    if (store.imageItems.length >= 10) { rejected.push("最多添加 10 张图片"); break; }
    store.imageItems.push({ kind: "pending", file, name: file.name, url: URL.createObjectURL(file) });
    store.imageTouched = true;
  }
  store.messageUploadError = rejected.join("；");
  store.messageSaveError = "";
  updateSavedBadge(hasMessageChanges()); renderImageGallery(); updateMessageControls();
}

export async function saveMessage() {
  if (!store.messageReady || store.messageSaving || el.saveMessageInline.disabled) return;
  const texts = currentMessageTexts();
  if ((!texts.length && !store.imageItems.length) || texts.length > 50 || texts.some((text) => text.length > 500)) {
    store.messageSaveError = !texts.length && !store.imageItems.length ? "至少添加一句文字或一张图片" : "文字最多 50 条，每条不能超过 500 字";
    updateSavedBadge(hasMessageChanges()); updateMessageControls(); return;
  }
  const accountId = store.activeAccountId, epoch = store.messageEpoch, strategy = messageStrategy();
  store.messageSaving = true; store.messageSaveError = ""; updateSavedBadge(hasMessageChanges()); updateMessageControls();
  try {
    for (const item of store.imageItems) {
      if (item.kind !== "pending" || item.uploadedPath) continue;
      const uploaded = await api("/api/image", { accountId, name: item.file.name, data: await readImageBase64(item.file) });
      if (epoch !== store.messageEpoch || accountId !== store.activeAccountId) return;
      item.uploadedPath = uploaded.path;
    }
    const images = store.imageItems.map((item) => item.kind === "pending" ? item.uploadedPath : item.path);
    const next = await api("/api/message", { accountId, texts, images, strategy, preference: store.messagePreferenceDraft ?? store.state.message?.preference ?? "random" });
    if (epoch !== store.messageEpoch || accountId !== store.activeAccountId) return;
    store.imageItems.forEach((item) => { if (item.url) URL.revokeObjectURL(item.url); if (item.kind === "pending") { item.path = item.uploadedPath; item.kind = "saved"; delete item.file; delete item.url; } });
    store.imageTouched = store.messageDirty = false; store.messagePreferenceDraft = null; store.state = next; store.messageSaving = false;
    hooks.render(); flash("消息已保存；今日尝试过的好友从明天使用新内容", "quiet", 4000);
  } catch (error) {
    if (epoch === store.messageEpoch && accountId === store.activeAccountId) store.messageSaveError = error.message;
  } finally {
    store.messageSaving = false;
    if (epoch === store.messageEpoch && accountId === store.activeAccountId) { updateSavedBadge(hasMessageChanges()); updateMessageControls(); }
  }
}

export async function openSendPreview() {
  if (!store.state) { flash("配置还在读取，请稍后再试"); return; }
  if (store.state.running) { flash("当前任务还在运行，请结束后再试"); return; }
  const accountId = store.activeAccountId;
  try {
    const latest = await api(`/api/state?accountId=${encodeURIComponent(accountId)}`);
    if (accountId !== store.activeAccountId) return;
    store.state = latest;
    hooks.render();
  } catch (error) {
    flash(`刷新发送清单失败：${error.message}`);
    return;
  }
  if (store.state.running) { flash("当前任务还在运行，请结束后再试"); return; }
  renderSendPreview();
  el.sendPreviewDialog.showModal();
}

export function renderSendPreview() {
  const state = store.state;
  const allFriends = Array.isArray(state.friends) ? state.friends : [];
  const statuses = Array.isArray(state.friendStatuses) ? state.friendStatuses : [];
  const friends = Array.isArray(state.pendingTargets)
    ? state.pendingTargets
    : allFriends.filter((_, index) => ["pending", "failed"].includes(statuses[index] || friendStatus(index, new Set(state.stamped || []))));
  const unknownTargets = Array.isArray(state.unknownTargets)
    ? state.unknownTargets
    : allFriends.filter((_, index) => (statuses[index] || friendStatus(index, new Set(state.stamped || []))) === "unknown");
  const message = state.message || {};
  const texts = Array.isArray(message.texts) ? message.texts.filter((text) => String(text).trim()) : [];
  const images = Array.isArray(message.images) ? message.images.filter(Boolean) : [];
  const unsavedTexts = currentMessageTexts();
  const savedTexts = texts.map((text) => String(text).trim());
  const hasUnsaved = store.imageTouched || unsavedTexts.length !== savedTexts.length || unsavedTexts.some((text, index) => text !== savedTexts[index]);

  el.sendPreviewCount.textContent = `${friends.length} 位好友`;
  el.sendPreviewRecipients.textContent = "";
  if (friends.length) {
    friends.forEach((name) => {
      const item = document.createElement("li");
      item.textContent = String(name);
      el.sendPreviewRecipients.append(item);
    });
  } else {
    const item = document.createElement("li");
    item.textContent = "没有待发送的好友";
    el.sendPreviewRecipients.append(item);
  }

  el.sendPreviewQueueNote.hidden = friends.length > 0 && unknownTargets.length === 0 && state.sendQueueReady !== false;
  if (state.sendQueueReady === false) {
    el.sendPreviewQueueNote.textContent = allFriends.length ? "请先配置每日消息后再开始发送。" : "请先添加好友并配置每日消息。";
  } else if (!friends.length && !allFriends.length) {
    el.sendPreviewQueueNote.textContent = "还没有好友，请先添加好友并配置每日消息。";
  } else if (!friends.length) {
    el.sendPreviewQueueNote.textContent = unknownTargets.length
      ? `没有可自动续发的好友；${unknownTargets.length} 位好友的发送结果待核对，请先人工核对抖音聊天记录。`
      : statuses.includes("paused") && !statuses.includes("sent") ? "好友已暂停，请先在消息规则中恢复自动发送。" : "今天所有可发送好友均已确认送达，无需重复发送。";
  } else if (unknownTargets.length) {
    el.sendPreviewQueueNote.textContent = `另有 ${unknownTargets.length} 位好友的发送结果待核对，本次不会自动重发。`;
  } else {
    el.sendPreviewQueueNote.hidden = true;
  }

  el.sendPreviewMessages.textContent = "";
  el.sendPreviewImages.textContent = "";
  el.sendPreviewImages.hidden = images.length === 0;
  el.sendPreviewUnsupported.hidden = true;
  el.sendPreviewUnsupported.textContent = "";
  if (!texts.length && !images.length) {
    el.sendPreviewMode.textContent = "无法预览";
    el.sendPreviewUnsupported.textContent = "当前消息包含面板无法预览的类型（例如抖音原生表情），请核对配置后再继续。";
    el.sendPreviewUnsupported.hidden = false;
  } else {
    el.sendPreviewMode.textContent = message.mode === "random"
      ? texts.length && images.length ? "文字或图片随机选择" : "随机抽取一条"
      : message.mode === "sequence" ? "按配置顺序" : images.length && !texts.length ? "图片消息" : "固定消息";
    texts.forEach((text) => {
      const item = document.createElement("li");
      item.textContent = String(text);
      el.sendPreviewMessages.append(item);
    });
    images.forEach((path) => {
      const image = document.createElement("img");
      image.src = imageUrl(path);
      image.alt = `待发送图片：${path.split("/").pop()}`;
      image.loading = "lazy";
      el.sendPreviewImages.append(image);
    });
  }
  const dispatch = (state.dispatchPreview || []).filter((row) => friends.includes(row.name));
  if (dispatch.length) {
    el.sendPreviewMessages.replaceChildren();
    el.sendPreviewImages.replaceChildren();
    el.sendPreviewImages.hidden = true;
    el.sendPreviewUnsupported.hidden = true;
    el.sendPreviewMode.textContent = "按好友各自的消息规则";
    dispatch.forEach((row) => {
      const item = document.createElement("li");
      const value = row.message || {};
      const kind = value.mode === "random" ? "随机选一条" : value.mode === "rotation" ? "每天轮换一条" : value.mode === "sequence" ? "依次发送全部" : "固定发送";
      item.textContent = `${row.name} · ${kind}\n${(value.texts || []).join("\n")}${value.images?.length ? `\n图片 ${value.images.length} 张` : ""}${!value.texts?.length && !value.images?.length ? "高级消息，请核对配置" : ""}`;
      el.sendPreviewMessages.append(item);
      (value.images || []).forEach((path) => {
        const image = document.createElement("img");
        image.src = imageUrl(path);
        image.alt = `${row.name} 的待发送图片`;
        el.sendPreviewImages.append(image);
        el.sendPreviewImages.hidden = false;
      });
    });
  }
  el.sendPreviewUnsaved.hidden = !hasUnsaved;
  el.confirmSend.disabled = friends.length === 0 || Boolean(state.running) || state.accountEnabled === false || state.sendQueueReady === false;
}

export function bindMessagesEvents() {
  document.querySelectorAll("[data-message-preference]").forEach((button) => {
    button.addEventListener("click", () => {
      if (button.disabled) return;
      store.messagePreferenceDraft = button.dataset.messagePreference;
      store.messageSaveError = "";
      renderMessage();
    });
    button.addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
      event.preventDefault();
      const buttons = [...document.querySelectorAll("[data-message-preference]")];
      const next = buttons[(buttons.indexOf(button) + (event.key === "ArrowLeft" || event.key === "ArrowUp" ? 2 : 1)) % 3];
      if (!next.disabled) { next.focus(); next.click(); }
    });
  });
  el.messageBox.addEventListener("input", () => {
    if (!store.messageReady || store.messageSaving) return;
    store.messageDirty = true; store.messageSaveError = "";
    $("messageTextCount").textContent = `${currentMessageTexts().length} 条`;
    updateMessageCharCount();
    updateSavedBadge(hasMessageChanges()); updateMessageControls();
  });
  el.imageInput.addEventListener("change", () => { addImageFiles(Array.from(el.imageInput.files || [])); el.imageInput.value = ""; });
  uploadDrop.addEventListener("dragover", (event) => { event.preventDefault(); if (!el.imageInput.disabled) uploadDrop.dataset.dragging = "true"; });
  uploadDrop.addEventListener("dragleave", (event) => { if (!uploadDrop.contains(event.relatedTarget)) uploadDrop.dataset.dragging = "false"; });
  uploadDrop.addEventListener("drop", (event) => { event.preventDefault(); uploadDrop.dataset.dragging = "false"; addImageFiles(Array.from(event.dataTransfer?.files || [])); });
  el.messageImageGallery.addEventListener("click", (event) => {
    const preview = event.target.closest("button[data-preview-index]");
    if (preview) {
      const item = store.imageItems[Number(preview.dataset.previewIndex)]; if (!item) return;
      $("messagePreviewTitle").textContent = imageName(item);
      $("messagePreviewError").hidden = true;
      $("messagePreviewImage").src = imageSource(item); $("messagePreviewImage").alt = imageName(item);
      $("messageImagePreview").showModal(); return;
    }
    if (!store.messageReady || store.messageSaving || store.state?.running || !messageEditable()) return;
    if (event.target.closest("button[data-add-images]")) { el.imageInput.click(); return; }
    const remove = event.target.closest("button[data-image-index]"); if (!remove) return;
    const index = Number(remove.dataset.imageIndex); if (!Number.isInteger(index) || index < 0 || index >= store.imageItems.length) return;
    const [removed] = store.imageItems.splice(index, 1); if (removed.url) URL.revokeObjectURL(removed.url);
    store.imageTouched = true; store.messageUploadError = store.messageSaveError = "";
    updateSavedBadge(hasMessageChanges()); renderImageGallery(); updateMessageControls();
  });
  $("closeMessagePreview").addEventListener("click", () => $("messageImagePreview").close());
  $("messageImagePreview").addEventListener("click", (event) => { if (event.target === $("messageImagePreview")) $("messageImagePreview").close(); });
  $("messagePreviewImage").addEventListener("error", () => { $("messagePreviewError").hidden = false; });
  $("messageImagePreview").addEventListener("close", () => { $("messagePreviewImage").removeAttribute("src"); });
  $("keepMessageEditing").addEventListener("click", () => finishMessageDiscard(false));
  $("discardMessageChanges").addEventListener("click", () => finishMessageDiscard(true));
  $("messageDiscardDialog").addEventListener("cancel", (event) => { event.preventDefault(); finishMessageDiscard(false); });
  $("retryMessagesLoad").addEventListener("click", () => hooks.showRoute());
  window.addEventListener("beforeunload", (event) => { if (hasMessageChanges() || store.messageSaving) { event.preventDefault(); event.returnValue = ""; } });
  el.saveMessageInline.addEventListener("click", saveMessage);

  [["uploadDrop", uploadDrop, el.imageInput]].forEach(([, label, input]) => {
    if (!label || !input) return;
    label.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      if (!input.disabled) input.click();
    });
  });

  el.sendBtn.addEventListener("click", openSendPreview);
  el.taskSendBtn.addEventListener("click", openSendPreview);
  el.closeSendPreview.addEventListener("click", () => el.sendPreviewDialog.close());
  el.cancelSendPreview.addEventListener("click", () => el.sendPreviewDialog.close());
  el.sendPreviewDialog.addEventListener("click", (event) => {
    if (event.target === el.sendPreviewDialog) el.sendPreviewDialog.close();
  });
  el.confirmSend.addEventListener("click", async () => {
    el.confirmSend.disabled = true;
    el.sendPreviewDialog.close();
    try { await hooks.run("send"); }
    finally { el.confirmSend.disabled = false; }
  });

  const stickerForm = $("stickerForm");
  const stickerList = $("stickerList");
  const stickerFeedback = $("stickerFeedback");
  const showStickerError = (msg) => {
    if (!stickerFeedback) return;
    stickerFeedback.textContent = msg || "";
    stickerFeedback.hidden = !msg;
    stickerFeedback.dataset.tone = "error";
  };
  const saveStickersMap = async (nextMap, okMessage) => {
    const accountId = store.activeAccountId;
    if (!accountId) return;
    showStickerError("");
    try {
      const next = await api("/api/stickers", { accountId, stickers: nextMap });
      if (accountId !== store.activeAccountId) return;
      store.state = next;
      hooks.render();
      flash(okMessage, "quiet", 3000);
    } catch (error) {
      if (accountId === store.activeAccountId) showStickerError(error.message || "表情配置保存失败");
    }
  };
  stickerForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (store.state?.running) return;
    const name = $("stickerName").value.trim();
    if (!name) { showStickerError("请先填写表情名称"); $("stickerName").focus(); return; }
    const category = $("stickerCategory").value.trim();
    const accessible = $("stickerAccessible").value.trim();
    const rawIdx = $("stickerIndex").value.trim();
    const entry = {};
    if (category) entry.category = category;
    if (accessible) entry.accessible_name = accessible;
    if (rawIdx !== "") {
      const idx = Number(rawIdx);
      if (!Number.isInteger(idx) || idx < 0) { showStickerError("回退序号必须是非负整数"); $("stickerIndex").focus(); return; }
      entry.fallback_index = idx;
    }
    const nextMap = { ...(store.state?.stickers || {}), [name]: entry };
    await saveStickersMap(nextMap, `已保存原生表情「${name}」`);
    if (stickerFeedback.hidden) {
      $("stickerName").value = $("stickerCategory").value = $("stickerAccessible").value = $("stickerIndex").value = "";
    }
  });
  stickerList?.addEventListener("click", async (event) => {
    const btn = event.target.closest("button[data-delete-sticker]");
    if (!btn || btn.disabled) return;
    const name = btn.dataset.deleteSticker;
    const nextMap = { ...(store.state?.stickers || {}) };
    delete nextMap[name];
    await saveStickersMap(nextMap, `已删除原生表情「${name}」`);
  });
}

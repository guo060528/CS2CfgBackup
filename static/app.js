(() => {
  "use strict";

  const CSRF = document.querySelector('meta[name="csrf-token"]')?.content || "";
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

  const S = {
    data: null,
    selected: new Set(),
    initialized: false,
    filter: "all",
    query: "",
    tab: "files",
    restoreName: null,
    deleteName: null,
  };

  const FILTERS = new Set([
    "all",
    "portable",
    "machine",
    "system",
    "CS2",
    "Steam账号",
    "5E",
    "完美平台",
  ]);

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (char) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[char]));
  }

  function icon(name) {
    return `<svg class="icon"><use href="#i-${name}"></use></svg>`;
  }

  function fmtBytes(bytes) {
    const value = Number(bytes || 0);
    if (!value) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    let size = value;
    let index = 0;
    while (size >= 1024 && index < units.length - 1) {
      size /= 1024;
      index += 1;
    }
    return `${size.toFixed(index === 0 ? 0 : size >= 10 ? 1 : 2)} ${units[index]}`;
  }

  function fmtNum(value) {
    return Number(value || 0).toLocaleString("zh-CN");
  }

  function fmtDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "—";
    const pad = (part) => String(part).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function fmtTime(epoch) {
    if (!epoch) return "—";
    return fmtDate(new Date(Number(epoch) * 1000));
  }

  // ------------------------------------------------------------------ theme
  const THEME_KEY = "cs2cfg-theme";

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "light" ? "light" : "dark";
  }

  function syncThemeButton() {
    const btn = $("#btn-theme");
    if (!btn) return;
    const label = currentTheme() === "light" ? "切换到深色主题" : "切换到浅色主题";
    btn.setAttribute("aria-label", label);
    btn.title = label;
  }

  function applyTheme(theme, persist = true) {
    const next = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", next === "light" ? "#f4f5f7" : "#0a0c10");
    if (persist) {
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch {
        /* storage may be unavailable; the theme still applies for this session */
      }
    }
    syncThemeButton();
  }

  function toggleTheme() {
    const root = document.documentElement;
    root.classList.add("theme-transition");
    applyTheme(currentTheme() === "light" ? "dark" : "light");
    window.setTimeout(() => root.classList.remove("theme-transition"), 260);
  }

  function initTheme() {
    applyTheme(currentTheme(), false);
    $("#btn-theme")?.addEventListener("click", toggleTheme);
    window.matchMedia?.("(prefers-color-scheme: light)")?.addEventListener?.("change", (event) => {
      let saved = null;
      try {
        saved = localStorage.getItem(THEME_KEY);
      } catch {
        saved = null;
      }
      if (!saved) applyTheme(event.matches ? "light" : "dark", false);
    });
  }

  async function api(path, options = {}) {
    const method = options.method || "GET";
    const headers = {};
    if (method !== "GET") headers["X-CSRF-Token"] = CSRF;
    const init = { method, headers };
    if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(options.body);
    }
    const response = await fetch(path, init);
    let payload = null;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
    if (!response.ok) {
      throw new Error(payload?.error || `请求失败 (${response.status})`);
    }
    return payload;
  }

  function toast(type, title, message) {
    const host = $("#toasts");
    const node = document.createElement("div");
    node.className = `toast ${type}`;
    const iconName = type === "success" ? "check" : type === "error" ? "alert" : "info";
    node.innerHTML = `${icon(iconName)}<div><strong>${esc(title)}</strong><p>${esc(message)}</p></div>`;
    host.appendChild(node);
    setTimeout(() => {
      node.style.opacity = "0";
      node.style.transform = "translateY(5px)";
      node.style.transition = "0.2s ease";
      setTimeout(() => node.remove(), 220);
    }, 6500);
  }

  function showLoading(title, text) {
    $("#loading-title").textContent = title || "处理中…";
    $("#loading-text").textContent = text || "正在处理 cfg 文件";
    $("#loading").hidden = false;
  }

  function hideLoading() {
    $("#loading").hidden = true;
  }

  function openModal(name) {
    $(`#modal-${name}`).hidden = false;
    document.body.classList.add("modal-open");
  }

  function closeModal(name) {
    $(`#modal-${name}`).hidden = true;
    if (!$$(".modal").some((modal) => !modal.hidden)) {
      document.body.classList.remove("modal-open");
    }
  }

  function setTab(tab) {
    S.tab = tab;
    $$(".tab").forEach((button) => button.classList.toggle("is-active", button.dataset.tab === tab));
    $("#view-files").hidden = tab !== "files";
    $("#view-history").hidden = tab !== "history";
    window.scrollTo({ top: 0, left: 0, behavior: "instant" });
  }

  function accountLabel(source) {
    if (!source.account_id) return "";
    const account = (S.data?.env?.accounts || []).find(
      (item) => Number(item.account_id) === Number(source.account_id),
    );
    if (!account) return `账号 ${source.account_id}`;
    const name = account.persona || account.account_name;
    return name ? `${name} · ${account.account_id}` : `账号 ${account.account_id}`;
  }

  function matchesFilter(source, filter) {
    if (filter === "all") return true;
    if (filter === "system") return source.scope === "system" || source.scope === "cache";
    return source.scope === filter || source.platform === filter;
  }

  function filteredSources() {
    const sources = S.data?.sources || [];
    const query = S.query.trim().toLowerCase();
    return sources.filter((source) => {
      if (!matchesFilter(source, S.filter)) return false;
      if (!query) return true;
      const haystack = `${source.name} ${source.platform} ${source.kind_label} ${source.path} ${source.relative} ${accountLabel(source)}`.toLowerCase();
      return haystack.includes(query);
    });
  }

  function scopeBadge(source) {
    const iconName = source.scope === "system" ? "lock" : source.scope === "machine" ? "alert" : source.scope === "cache" ? "clock" : "check";
    return `<span class="badge badge-${esc(source.scope)}" title="${esc(source.note || "")}">${icon(iconName)}${esc(source.scope_label)}</span>`;
  }

  function rowHtml(source) {
    const selected = S.selected.has(source.id);
    const account = accountLabel(source);
    return `<tr data-id="${esc(source.id)}" class="${selected ? "is-selected" : ""}">
      <td class="col-check"><label class="row-check"><input type="checkbox" data-check ${selected ? "checked" : ""} aria-label="选择 ${esc(source.name)}"></label></td>
      <td>
        <div class="file-cell">
          <span class="file-icon">${icon(source.scope === "system" ? "lock" : "file")}</span>
          <div>
            <strong title="${esc(source.path)}">${esc(source.name)}</strong>
            <small title="${esc(source.relative)}">${esc(source.relative)}</small>
          </div>
        </div>
      </td>
      <td>
        <div class="platform-cell">
          <b>${esc(source.platform)}</b>
          <small>${esc(source.kind_label)}${account ? ` · ${esc(account)}` : ""}</small>
        </div>
      </td>
      <td>${scopeBadge(source)}</td>
      <td class="mono">${fmtBytes(source.size)}</td>
      <td class="muted">${fmtTime(source.mtime)}</td>
      <td class="col-actions"><button class="btn btn-ghost btn-sm" data-reveal="${esc(source.id)}" type="button">${icon("folder")} 定位</button></td>
    </tr>`;
  }

  function renderTable() {
    const rows = filteredSources();
    const body = $("#cfg-body");
    const empty = $("#cfg-empty");
    body.innerHTML = rows.map(rowHtml).join("");
    empty.hidden = rows.length > 0;
    if (!rows.length) {
      const hasAny = (S.data?.sources || []).length > 0;
      empty.querySelector("h2").textContent = hasAny ? "当前筛选没有文件" : "没有找到 cfg 文件";
      empty.querySelector("p").textContent = hasAny
        ? "换个筛选条件，或清除搜索内容。"
        : "请确认 Steam / CS2 已安装，或在设置中手动指定 cfg 目录。";
    }
    syncSelection();
  }

  function renderFilters() {
    const stats = S.data?.stats || {};
    const platforms = stats.platforms || {};
    const counts = {
      all: stats.count || 0,
      portable: stats.portable_count || 0,
      machine: stats.machine_count || 0,
      system: (stats.system_count || 0) + (stats.cache_count || 0),
      CS2: platforms.CS2 || 0,
      Steam账号: platforms["Steam账号"] || 0,
      "5E": platforms["5E"] || 0,
      完美平台: platforms["完美平台"] || 0,
    };
    $$("#file-filters [data-count]").forEach((node) => {
      node.textContent = fmtNum(counts[node.dataset.count] || 0);
    });
    $$("#file-filters .chip").forEach((chip) => {
      chip.classList.toggle("is-active", chip.dataset.filter === S.filter);
    });
  }

  function selectedSize() {
    const sources = S.data?.sources || [];
    return sources.reduce((sum, source) => (S.selected.has(source.id) ? sum + Number(source.size || 0) : sum), 0);
  }

  function renderStats() {
    const stats = S.data?.stats || {};
    const env = S.data?.env || {};
    const platforms = env.platforms || {};
    const available = [platforms.cs2 && "CS2", platforms.fivee && "5E", platforms.pwa && "完美平台"].filter(Boolean);
    $("#stat-total").textContent = fmtNum(stats.count);
    $("#stat-total-sub").textContent = `推荐 ${fmtNum(stats.recommended_count)} · 机器相关 ${fmtNum(stats.machine_count)}`;
    $("#stat-selected").textContent = fmtNum(S.selected.size);
    $("#stat-selected-sub").textContent = S.selected.size ? fmtBytes(selectedSize()) : "选择要备份的文件";
    $("#stat-size").textContent = fmtBytes(stats.recommended_size);
    $("#stat-size-sub").textContent = `压缩前 · 共 ${fmtNum(stats.recommended_count)} 个推荐文件`;
    $("#stat-platforms").textContent = `${available.length}/3`;
    $("#stat-platforms-sub").textContent = available.length ? available.join(" · ") : "未检测到平台";
  }

  function renderEnv() {
    const env = S.data?.env || {};
    const platforms = env.platforms || {};
    const badge = $("#env-badge");
    const parts = [];
    if (platforms.cs2) parts.push("CS2");
    if (platforms.steam_accounts) parts.push(`${platforms.steam_accounts} 个账号`);
    if (platforms.fivee) parts.push("5E");
    if (platforms.pwa) parts.push("完美平台");
    badge.classList.toggle("is-ok", Boolean(platforms.cs2));
    badge.classList.toggle("is-warn", !platforms.cs2);
    $("#env-text").textContent = parts.length ? parts.join(" · ") : "未检测到 CS2";
  }

  function renderHistory() {
    const backups = S.data?.backups || [];
    $("#history-tab-count").textContent = fmtNum(backups.length);
    $("#backup-list").innerHTML = backups.map((backup) => {
      const tags = Object.entries(backup.platforms || {})
        .filter(([, count]) => count > 0)
        .map(([platform, count]) => `<span class="badge">${esc(platform)} ${fmtNum(count)}</span>`)
        .join("");
      const label = backup.is_safety ? "恢复前自动备份" : "手动备份";
      return `<article class="backup-card">
        <span class="backup-icon">${icon("zip")}</span>
        <div class="backup-main">
          <h3 title="${esc(backup.name)}">${esc(backup.name)}</h3>
          <p>${fmtDate(backup.created_at)} · ${fmtNum(backup.count)} 个文件 · ${fmtBytes(backup.size)} · ${esc(label)}</p>
          <div class="backup-tags">${tags || '<span class="badge">无文件</span>'}</div>
        </div>
        <div class="backup-actions">
          <button class="btn btn-ghost btn-sm" data-action="restore" data-name="${esc(backup.name)}" type="button" ${backup.count ? "" : "disabled"}>${icon("restore")} 恢复</button>
          <a class="btn btn-ghost btn-sm" href="/api/download/${encodeURIComponent(backup.name)}">${icon("download")} 下载</a>
          <button class="btn btn-danger-ghost btn-sm" data-action="delete" data-name="${esc(backup.name)}" type="button">${icon("trash")} 删除</button>
        </div>
      </article>`;
    }).join("");
    $("#history-empty").hidden = backups.length > 0;
  }

  function syncSelection() {
    const rows = $$("#cfg-body tr");
    rows.forEach((row) => {
      const selected = S.selected.has(row.dataset.id);
      row.classList.toggle("is-selected", selected);
      const check = $("input[data-check]", row);
      if (check) check.checked = selected;
    });
    const visibleIds = rows.map((row) => row.dataset.id);
    const checkedVisible = visibleIds.filter((id) => S.selected.has(id));
    const all = $("#check-all");
    all.disabled = visibleIds.length === 0;
    all.checked = visibleIds.length > 0 && checkedVisible.length === visibleIds.length;
    all.indeterminate = checkedVisible.length > 0 && checkedVisible.length < visibleIds.length;
    $("#btn-backup").disabled = S.selected.size === 0;
    $("#backup-count").textContent = S.selected.size ? `(${S.selected.size})` : "";
  }

  function renderAll() {
    renderEnv();
    renderStats();
    renderFilters();
    renderTable();
    renderHistory();
  }

  function applyState(data, resetSelection = false) {
    const validIds = new Set((data.sources || []).map((source) => source.id));
    S.data = data;
    if (resetSelection || !S.initialized) {
      S.selected = new Set((data.sources || []).filter((source) => source.default_selected).map((source) => source.id));
      S.initialized = true;
    } else {
      S.selected = new Set([...S.selected].filter((id) => validIds.has(id)));
    }
    if (!FILTERS.has(S.filter)) S.filter = "all";
    renderAll();
  }

  async function loadState(options = {}) {
    if (options.loading) showLoading("正在扫描配置…", "读取 Steam、5E 和完美平台 cfg");
    try {
      const data = await api("/api/state");
      applyState(data);
    } catch (error) {
      toast("error", "扫描失败", error.message);
    } finally {
      if (options.loading) hideLoading();
    }
  }

  function renderSettings() {
    const config = S.data?.config || {};
    $("#set-steam").value = config.steam_root || "";
    $("#set-game").value = config.game_cfg_dir || "";
    $("#set-fivee").value = config.fivee_cfg_dir || "";
    $("#set-pwa").value = config.pwa_cfg_dir || "";
    $("#set-backup").value = config.backup_dir || "";
    const env = S.data?.env || {};
    const accounts = (env.accounts || []).map((account) => {
      const name = account.persona || account.account_name || `账号 ${account.account_id}`;
      return `${name} (${account.account_id})`;
    });
    $("#detected-paths").innerHTML = `
      <div><b>Steam：</b><code>${esc(env.steam_root || "未检测到")}</code></div>
      <div><b>CS2 cfg：</b><code>${esc(env.game_cfg_dir || "未检测到")}</code></div>
      <div><b>5E cfg：</b><code>${esc(env.fivee_cfg_dir || "未检测到")}</code></div>
      <div><b>完美平台：</b><code>${esc(env.pwa_cfg_dir || "使用 CS2 cfg 中的 pwa_* 文件")}</code></div>
      <div><b>Steam 账号：</b>${accounts.length ? accounts.map(esc).join("、") : "未检测到"}</div>
    `;
  }

  async function saveSettings() {
    const payload = {
      steam_root: $("#set-steam").value,
      game_cfg_dir: $("#set-game").value,
      fivee_cfg_dir: $("#set-fivee").value,
      pwa_cfg_dir: $("#set-pwa").value,
      backup_dir: $("#set-backup").value,
    };
    $("#btn-save-settings").disabled = true;
    showLoading("正在保存设置…", "重新扫描配置目录");
    try {
      const result = await api("/api/settings", { method: "POST", body: payload });
      applyState(result.state, true);
      closeModal("settings");
      toast("success", "设置已保存", "已按新路径重新扫描。");
    } catch (error) {
      toast("error", "保存失败", error.message);
    } finally {
      hideLoading();
      $("#btn-save-settings").disabled = false;
    }
  }

  async function startBackup() {
    if (!S.selected.size) return;
    const ids = [...S.selected];
    showLoading("正在创建备份…", `正在打包 ${ids.length} 个 cfg 文件`);
    try {
      const result = await api("/api/backup", { method: "POST", body: { ids } });
      hideLoading();
      toast("success", "备份完成", `${result.backup.name} · ${result.backup.count} 个文件 · ${fmtBytes(result.backup.size)}`);
      await loadState();
      setTab("history");
    } catch (error) {
      hideLoading();
      toast("error", "备份失败", error.message);
    }
  }

  function openRestore(name) {
    const backup = (S.data?.backups || []).find((item) => item.name === name);
    if (!backup) return;
    S.restoreName = name;
    $("#restore-name").textContent = name;
    const portable = backup.scopes?.portable || 0;
    const machine = backup.scopes?.machine || 0;
    $("#restore-summary").innerHTML = `
      <div class="summary-cell"><span>备份文件</span><b>${fmtNum(backup.count)} 个</b></div>
      <div class="summary-cell"><span>推荐配置</span><b>${fmtNum(portable)} 个</b></div>
      <div class="summary-cell"><span>机器相关</span><b>${fmtNum(machine)} 个</b></div>
    `;
    $('input[name="restore-mode"][value="portable"]').checked = true;
    openModal("restore");
  }

  async function confirmRestore() {
    if (!S.restoreName) return;
    const mode = $('input[name="restore-mode"]:checked')?.value || "portable";
    $("#btn-confirm-restore").disabled = true;
    showLoading("正在恢复配置…", mode === "portable" ? "只写入推荐配置" : "写入推荐配置和机器相关配置");
    try {
      const result = await api("/api/restore", { method: "POST", body: { name: S.restoreName, mode } });
      hideLoading();
      closeModal("restore");
      if (result.ok) {
        toast("success", "恢复完成", `已写入 ${result.restored.length} 个文件${result.safety_backup ? "，并生成了恢复前备份" : ""}。`);
      } else {
        const firstError = result.errors?.[0] || "部分文件恢复失败";
        toast("warn", "恢复部分完成", `已写入 ${result.restored?.length || 0} 个，${result.errors?.length || 0} 个失败：${firstError}`);
      }
      await loadState();
    } catch (error) {
      hideLoading();
      toast("error", "恢复失败", error.message);
    } finally {
      $("#btn-confirm-restore").disabled = false;
    }
  }

  function openDelete(name) {
    S.deleteName = name;
    $("#delete-name").textContent = name;
    openModal("delete");
  }

  async function confirmDelete() {
    if (!S.deleteName) return;
    $("#btn-confirm-delete").disabled = true;
    try {
      await api("/api/backups/delete", { method: "POST", body: { name: S.deleteName } });
      closeModal("delete");
      toast("success", "备份已删除", S.deleteName);
      await loadState();
    } catch (error) {
      toast("error", "删除失败", error.message);
    } finally {
      $("#btn-confirm-delete").disabled = false;
    }
  }

  async function reveal(id) {
    try {
      await api("/api/reveal", { method: "POST", body: { id } });
    } catch (error) {
      toast("error", "无法定位文件", error.message);
    }
  }

  function bindEvents() {
    $$(".tab").forEach((button) => {
      button.addEventListener("click", () => setTab(button.dataset.tab));
    });
    $("#btn-refresh").addEventListener("click", () => loadState({ loading: true }));
    $("#btn-refresh-history").addEventListener("click", () => loadState({ loading: true }));
    $("#btn-settings").addEventListener("click", () => {
      renderSettings();
      openModal("settings");
    });
    $("#btn-save-settings").addEventListener("click", saveSettings);
    $("#btn-backup").addEventListener("click", startBackup);
    $("#btn-select-recommended").addEventListener("click", () => {
      (S.data?.sources || []).filter((source) => source.default_selected).forEach((source) => S.selected.add(source.id));
      renderAll();
    });
    $("#btn-clear").addEventListener("click", () => {
      S.selected.clear();
      renderAll();
    });
    $("#btn-open-backups").addEventListener("click", async () => {
      try {
        await api("/api/open", { method: "POST", body: { target: "backups" } });
      } catch (error) {
        toast("error", "无法打开文件夹", error.message);
      }
    });
    $("#btn-confirm-restore").addEventListener("click", confirmRestore);
    $("#btn-confirm-delete").addEventListener("click", confirmDelete);

    $("#cfg-search").addEventListener("input", (event) => {
      S.query = event.target.value || "";
      renderTable();
    });
    $("#file-filters").addEventListener("click", (event) => {
      const chip = event.target.closest("[data-filter]");
      if (!chip) return;
      S.filter = FILTERS.has(chip.dataset.filter) ? chip.dataset.filter : "all";
      renderFilters();
      renderTable();
    });
    $("#check-all").addEventListener("change", (event) => {
      const rows = $$("#cfg-body tr");
      rows.forEach((row) => {
        if (event.target.checked) S.selected.add(row.dataset.id);
        else S.selected.delete(row.dataset.id);
      });
      syncSelection();
    });
    $("#cfg-body").addEventListener("change", (event) => {
      if (!event.target.matches("input[data-check]")) return;
      const row = event.target.closest("tr");
      if (!row) return;
      if (event.target.checked) S.selected.add(row.dataset.id);
      else S.selected.delete(row.dataset.id);
      syncSelection();
    });
    $("#cfg-body").addEventListener("click", (event) => {
      const button = event.target.closest("[data-reveal]");
      if (!button) return;
      reveal(button.dataset.reveal);
    });
    $("#backup-list").addEventListener("click", (event) => {
      const action = event.target.closest("[data-action]");
      if (!action) return;
      const name = action.dataset.name;
      if (action.dataset.action === "restore") openRestore(name);
      if (action.dataset.action === "delete") openDelete(name);
    });
    $$("[data-close]").forEach((node) => {
      node.addEventListener("click", () => closeModal(node.dataset.close));
    });
    document.addEventListener("keydown", (event) => {
      if (event.key !== "Escape") return;
      const open = $$(".modal").find((modal) => !modal.hidden);
      if (open) closeModal(open.id.replace("modal-", ""));
    });
  }

  initTheme();
  bindEvents();
  loadState({ loading: true });
})();

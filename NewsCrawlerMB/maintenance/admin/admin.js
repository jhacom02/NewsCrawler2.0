(() => {
  const state = {
    date: "",
    dedupe: null,
    selection: null,
    dirtyDedupe: false,
    dirtySelection: false,
    filters: {
      dedupe: {
        categories: new Set(),
        sources: new Set(),
        labels: new Set(),
        open: null,
      },
      selection: {
        categories: new Set(),
        sources: new Set(),
        labels: new Set(),
        open: null,
      },
    },
  };

  const $ = (id) => document.getElementById(id);
  const dateSelect = $("dateSelect");
  const dedupeList = $("dedupeList");
  const selectionList = $("selectionList");
  const dedupeFiltersEl = $("dedupeFilters");
  const selectionFiltersEl = $("selectionFilters");
  const kpiBox = $("kpiBox");

  const DEDUPE_LABELS = ["duplicate", "not_duplicate", "unsure", "not_labeled"];
  const SELECTION_LABELS = [
    "important",
    "not_important",
    "unsure",
    "not_labeled",
  ];

  function setStatus(el, text) {
    $(el).textContent = text || "";
  }

  async function api(path, options) {
    const res = await fetch(path, options);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || res.statusText);
    }
    return data;
  }

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function dash(v) {
    return v == null || v === "" ? "-" : String(v);
  }

  function linkHtml(url) {
    if (!url) return "";
    return `<a href="${esc(url)}" target="_blank" rel="noopener">link</a>`;
  }

  function metaItem(label, value) {
    return `<span class="meta"><em>${esc(label)}</em> <span class="meta-val">${esc(
      dash(value)
    )}</span></span>`;
  }

  function sideHtml(side, heading, { emptyPreview = false } = {}) {
    let preview = "";
    if (side.body_preview) {
      preview = `<div class="preview">${esc(side.body_preview)}</div>`;
    } else if (emptyPreview) {
      preview = `<div class="preview empty-preview">원문 미리보기 없음 (파이프라인 재실행 후 생성)</div>`;
    }
    return `
      <div class="side">
        <h3>${esc(heading)}</h3>
        <div class="title">${esc(side.title || "")}</div>
        <div class="identity">
          ${metaItem("category", side.category)}
          ${metaItem("press", side.press)}
          ${metaItem("index", side.article_id)}
        </div>
        <div>${side.date} · ${linkHtml(side.link)}</div>
        ${preview}
      </div>`;
  }

  function labelButtons(labels, selected, attrs) {
    return labels
      .map((lab) => {
        const attrStr = Object.entries(attrs)
          .map(([k, v]) => `${k}="${esc(v)}"`)
          .join(" ");
        return `<button type="button" data-label="${esc(lab)}" class="${
          selected === lab ? "selected" : ""
        }" ${attrStr}>${esc(lab)}</button>`;
      })
      .join("");
  }

  function normalizeSelectionLabel(label) {
    const legacy = {
      must_read: "important",
      ok: "important",
      missed: "important",
      skip: "not_important",
    };
    if (!label) return "";
    return legacy[label] || label;
  }

  function effectiveLabel(raw, kind) {
    if (kind === "selection") {
      return normalizeSelectionLabel(raw) || "not_labeled";
    }
    return (raw || "").trim() || "not_labeled";
  }

  function uniqueSorted(values) {
    return [...new Set(values.filter((v) => v != null && String(v) !== ""))].sort(
      (a, b) => String(a).localeCompare(String(b), "ko")
    );
  }

  function toggleSetValue(set, value) {
    if (set.has(value)) set.delete(value);
    else set.add(value);
  }

  function dedupeItemMatches(item) {
    const f = state.filters.dedupe;
    const category = (item.candidate && item.candidate.category) || "";
    const source = item.source || "";
    const label = effectiveLabel(item.human_label, "dedupe");

    if (f.categories.size && !f.categories.has(category)) return false;
    if (f.sources.size && !f.sources.has(source)) return false;
    if (f.labels.size && !f.labels.has(label)) return false;
    return true;
  }

  function selectionRowMatches(catName, sourceLabel, row) {
    const f = state.filters.selection;
    const label = effectiveLabel(row.human_label, "selection");
    if (f.categories.size && !f.categories.has(catName)) return false;
    if (f.sources.size && !f.sources.has(sourceLabel)) return false;
    if (f.labels.size && !f.labels.has(label)) return false;
    return true;
  }

  function countSelectionArticles(cats) {
    return cats.reduce(
      (n, c) => n + (c.selected || []).length + (c.near_miss || []).length,
      0
    );
  }

  function dropdownHtml(scope, key, options, selectedSet) {
    if (!options.length) {
      return `<div class="filter-menu" data-scope="${esc(scope)}" data-key="${esc(
        key
      )}"><div class="filter-option" disabled>no options</div></div>`;
    }
    return `<div class="filter-menu ${
      state.filters[scope].open === key ? "open" : ""
    }" data-scope="${esc(scope)}" data-key="${esc(key)}">
      ${options
        .map(
          (opt) =>
            `<button type="button" class="filter-option ${
              selectedSet.has(opt) ? "selected" : ""
            }" data-scope="${esc(scope)}" data-key="${esc(key)}" data-value="${esc(
              opt
            )}">${esc(opt)}</button>`
        )
        .join("")}
    </div>`;
  }

  function pillWrap(scope, key, title, selectedSet, options) {
    const count = selectedSet.size;
    const has = count > 0;
    const open = state.filters[scope].open === key;
    return `<div class="filter-pill-wrap">
      <button type="button" class="filter-pill ${has ? "has-value" : ""} ${
        open ? "active" : ""
      }" data-scope="${esc(scope)}" data-filter-toggle="${esc(key)}">
        ${esc(title)}${has ? `<span class="pill-count">(${count})</span>` : ""}
      </button>
      ${dropdownHtml(scope, key, options, selectedSet)}
    </div>`;
  }

  function renderDedupeFilters() {
    if (!dedupeFiltersEl) return;
    if (!state.dedupe) {
      dedupeFiltersEl.innerHTML = "";
      return;
    }
    const items = state.dedupe.items || [];
    const f = state.filters.dedupe;
    const categories = uniqueSorted(
      items.map((i) => (i.candidate && i.candidate.category) || "")
    );
    const sources = uniqueSorted(items.map((i) => i.source || ""));

    dedupeFiltersEl.innerHTML = [
      pillWrap("dedupe", "categories", "Category", f.categories, categories),
      pillWrap("dedupe", "sources", "Source", f.sources, sources),
      pillWrap("dedupe", "labels", "Label", f.labels, DEDUPE_LABELS),
    ].join("");
  }

  function renderSelectionFilters() {
    if (!selectionFiltersEl) return;
    if (!state.selection) {
      selectionFiltersEl.innerHTML = "";
      return;
    }
    const cats = state.selection.categories || [];
    const f = state.filters.selection;
    const categories = uniqueSorted(cats.map((c) => c.category || ""));
    const sources = ["selected", "near_miss"];

    selectionFiltersEl.innerHTML = [
      pillWrap("selection", "categories", "Category", f.categories, categories),
      pillWrap("selection", "sources", "Source", f.sources, sources),
      pillWrap("selection", "labels", "Label", f.labels, SELECTION_LABELS),
    ].join("");
  }

  function updateDedupeStatus(visibleCount, total) {
    const dirty = state.dirtyDedupe ? " · unsaved" : "";
    const filterNote =
      visibleCount !== total ? ` · ${visibleCount} showing` : "";
    setStatus(
      "dedupeStatus",
      `${total} pairs${filterNote}${dirty}`
    );
  }

  function updateSelectionStatus(visibleArticles, totalArticles, catCount) {
    const dirty = state.dirtySelection ? " · unsaved" : "";
    const filterNote =
      visibleArticles !== totalArticles
        ? ` · ${visibleArticles} showing`
        : "";
    setStatus(
      "selectionStatus",
      `${catCount} categories · ${totalArticles} articles${filterNote}${dirty}`
    );
  }

  function renderDedupe() {
    if (!state.dedupe) {
      dedupeList.innerHTML = `<div class="empty">dedupe_review.json 없음</div>`;
      renderDedupeFilters();
      return;
    }
    const items = state.dedupe.items || [];
    renderDedupeFilters();
    if (!items.length) {
      updateDedupeStatus(0, 0);
      dedupeList.innerHTML = `<div class="empty">항목 없음</div>`;
      return;
    }

    let visible = 0;
    const html = items
      .map((item, idx) => {
        const show = dedupeItemMatches(item);
        if (show) visible += 1;
        const buttons = labelButtons(
          ["duplicate", "not_duplicate", "unsure"],
          item.human_label,
          { "data-kind": "dedupe", "data-idx": String(idx) }
        );
        return `
          <article class="pair" data-idx="${idx}" style="${
            show ? "" : "display:none"
          }">
            <div class="pair-meta">
              ${metaItem("#", idx + 1)}
              ${metaItem("source", item.source)}
              ${metaItem("reason", item.drop_reason)}
              ${metaItem("score", item.body_tfidf_score)}
            </div>
            <div class="cols">
              ${sideHtml(item.candidate || {}, "dropped")}
              ${sideHtml(item.representative || {}, "selected")}
            </div>
            <div class="actions">${buttons}</div>
            <textarea class="memo" data-kind="dedupe" data-idx="${idx}" placeholder="memo">${esc(
              item.memo || ""
            )}</textarea>
          </article>`;
      })
      .join("");

    updateDedupeStatus(visible, items.length);
    dedupeList.innerHTML = html;
  }

  function renderSelection() {
    if (!state.selection) {
      selectionList.innerHTML = `<div class="empty">selection_review.json 없음</div>`;
      renderSelectionFilters();
      return;
    }
    const cats = state.selection.categories || [];
    const totalArticles = countSelectionArticles(cats);
    renderSelectionFilters();
    if (!cats.length) {
      updateSelectionStatus(0, 0, 0);
      selectionList.innerHTML = `<div class="empty">항목 없음</div>`;
      return;
    }

    let visibleArticles = 0;
    selectionList.innerHTML = cats
      .map((cat, cIdx) => {
        const blocks = [
          ["selected", cat.selected || [], "selected"],
          ["near_miss", cat.near_miss || [], "near_miss"],
        ]
          .map(([kind, rows, sourceLabel]) => {
            if (!rows.length) return "";
            return rows
              .map((row, rIdx) => {
                const show = selectionRowMatches(
                  cat.category,
                  sourceLabel,
                  row
                );
                if (show) visibleArticles += 1;
                const rank = rIdx + 1;
                const current = normalizeSelectionLabel(row.human_label);
                const buttons = labelButtons(
                  ["important", "not_important", "unsure"],
                  current,
                  {
                    "data-kind": "selection",
                    "data-cidx": String(cIdx),
                    "data-skind": kind,
                    "data-ridx": String(rIdx),
                  }
                );
                const heading =
                  kind === "selected" ? `Top #${rank}` : `Near-miss #${rank}`;
                return `
                  <article class="pair" style="${show ? "" : "display:none"}">
                    <div class="pair-meta">
                      ${metaItem("source", sourceLabel)}
                      ${metaItem("ai_rank", row.ai_rank)}
                      ${metaItem("final_score", row.final_score)}
                      ${metaItem("bonus_score", row.bonus_score)}
                    </div>
                    <div class="cols single">
                      ${sideHtml(row, heading, { emptyPreview: true })}
                    </div>
                    <div class="actions">${buttons}</div>
                    <textarea class="memo" data-kind="selection" data-cidx="${cIdx}" data-skind="${kind}" data-ridx="${rIdx}" placeholder="memo">${esc(
                      row.memo || ""
                    )}</textarea>
                  </article>`;
              })
              .join("");
          })
          .join("");
        const anyVisible = [cat.selected || [], cat.near_miss || []].some(
          (rows, i) =>
            rows.some((row) =>
              selectionRowMatches(
                cat.category,
                i === 0 ? "selected" : "near_miss",
                row
              )
            )
        );
        return `<div class="cat-block" style="${
          anyVisible ? "" : "display:none"
        }"><h2>${esc(cat.category)}</h2>${blocks}</div>`;
      })
      .join("");

    updateSelectionStatus(visibleArticles, totalArticles, cats.length);
  }

  function fmtPct(v) {
    if (v == null) return "-";
    return `${(v * 100).toFixed(1)}%`;
  }

  function pctTone(v, { goodHigh = true } = {}) {
    if (v == null) return "";
    if (goodHigh) {
      if (v >= 0.9) return "ok";
      if (v < 0.7) return "danger";
      return "warn";
    }
    if (v <= 0.1) return "ok";
    if (v >= 0.3) return "danger";
    return "warn";
  }

  function kpiRow(label, hint, value) {
    return `<li>
      <span class="row-label">${esc(label)}${
        hint ? `<small>${esc(hint)}</small>` : ""
      }</span>
      <span class="row-value">${esc(value)}</span>
    </li>`;
  }

  async function renderKpi() {
    if (!state.date) {
      kpiBox.innerHTML = `<div class="empty">날짜를 선택하세요</div>`;
      return;
    }
    try {
      const data = await api(`/api/kpi?date=${encodeURIComponent(state.date)}`);
      const d = data.kpi.dedupe;
      const s = data.kpi.selection;
      const precisionTone = pctTone(d.precision, { goodHigh: true });
      const okTone = pctTone(s.top3_important_rate, { goodHigh: true });
      const missTone = pctTone(s.miss_rate, { goodHigh: false });

      kpiBox.className = "kpi-page";
      kpiBox.innerHTML = `
        <p class="kpi-intro">날짜 <strong>${esc(
          state.date
        )}</strong> — 저장된 라벨만 집계합니다. 탭에서 저장한 뒤 이 화면을 다시 열면 갱신됩니다.</p>
        <div class="kpi">
          <section class="kpi-card">
            <header>
              <h2>중복 제거</h2>
              <p>live/shadow drop pair에 대한 human_label 기준</p>
            </header>
            <div class="kpi-hero">
              <div class="kpi-metric">
                <span class="kpi-value ${precisionTone}">${fmtPct(
                  d.precision
                )}</span>
                <span class="kpi-label">Precision</span>
              </div>
              <div class="kpi-metric">
                <span class="kpi-value ${
                  d.false_positives > 0 ? "danger" : ""
                }">${esc(dash(d.false_positives))}</span>
                <span class="kpi-label">False positives</span>
              </div>
            </div>
            <ul class="kpi-rows">
              ${kpiRow("Labeled", "라벨이 있는 pair 수", d.labeled)}
              ${kpiRow("duplicate", "drop이 맞음 (TP)", d.duplicate)}
              ${kpiRow(
                "not_duplicate",
                "잘못 버림 (FP)",
                d.not_duplicate
              )}
              ${kpiRow("unsure", "Precision 분모에서 제외", d.unsure)}
            </ul>
          </section>
          <section class="kpi-card">
            <header>
              <h2>중요 선별</h2>
              <p>Top3 · near-miss — important / not_important / unsure</p>
            </header>
            <div class="kpi-hero">
              <div class="kpi-metric">
                <span class="kpi-value ${okTone}">${fmtPct(
                  s.top3_important_rate
                )}</span>
                <span class="kpi-label">Top3 important rate</span>
              </div>
              <div class="kpi-metric">
                <span class="kpi-value ${missTone}">${fmtPct(
                  s.miss_rate
                )}</span>
                <span class="kpi-label">Miss rate</span>
              </div>
            </div>
            <ul class="kpi-rows">
              ${kpiRow("Top3 labeled", "selected에 라벨이 있는 건수", s.selected_labeled)}
              ${kpiRow("Top3 important", "유지·중요", s.top3_important)}
              ${kpiRow("Top3 not_important", "노이즈", s.top3_not_important)}
              ${kpiRow("Top3 unsure", "분모 제외", s.top3_unsure)}
              ${kpiRow(
                "Near-miss labeled",
                "near-miss에 라벨이 있는 건수",
                s.near_miss_labeled
              )}
              ${kpiRow(
                "Near-miss important",
                "Top3 누락으로 본 건",
                s.near_miss_important
              )}
              ${kpiRow(
                "Near-miss not_important",
                "제외가 맞음",
                s.near_miss_not_important
              )}
            </ul>
          </section>
        </div>`;
    } catch (err) {
      kpiBox.className = "kpi-page";
      kpiBox.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }

  function resetFilters() {
    state.filters.dedupe = {
      categories: new Set(),
      sources: new Set(),
      labels: new Set(),
      open: null,
    };
    state.filters.selection = {
      categories: new Set(),
      sources: new Set(),
      labels: new Set(),
      open: null,
    };
  }

  async function loadDate(date) {
    state.date = date;
    state.dirtyDedupe = false;
    state.dirtySelection = false;
    state.dedupe = null;
    state.selection = null;
    resetFilters();
    try {
      state.dedupe = await api(
        `/api/review/dedupe?date=${encodeURIComponent(date)}`
      );
    } catch {
      state.dedupe = null;
    }
    try {
      state.selection = await api(
        `/api/review/selection?date=${encodeURIComponent(date)}`
      );
    } catch {
      state.selection = null;
    }
    renderDedupe();
    renderSelection();
    if (document.querySelector('.tab[data-tab="summary"].active')) {
      renderKpi();
    }
  }

  async function initDates() {
    const data = await api("/api/dates");
    const dates = data.dates || [];
    dateSelect.innerHTML = dates
      .map((d) => `<option value="${esc(d)}">${esc(d)}</option>`)
      .join("");
    if (!dates.length) {
      setStatus("dedupeStatus", "results/ 날짜 폴더 없음");
      return;
    }
    await loadDate(dates[0]);
  }

  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`panel-${btn.dataset.tab}`).classList.add("active");
      if (btn.dataset.tab === "summary") renderKpi();
    });
  });

  dateSelect.addEventListener("change", () => loadDate(dateSelect.value));

  function onFilterBarClick(e) {
    const option = e.target.closest(".filter-option[data-value]");
    if (option) {
      e.stopPropagation();
      const scope = option.dataset.scope;
      const key = option.dataset.key;
      const value = option.dataset.value;
      toggleSetValue(state.filters[scope][key], value);
      if (scope === "dedupe") renderDedupe();
      else renderSelection();
      return;
    }

    const toggle = e.target.closest("[data-filter-toggle]");
    if (toggle) {
      e.stopPropagation();
      const scope = toggle.dataset.scope;
      const key = toggle.dataset.filterToggle;
      const f = state.filters[scope];
      f.open = f.open === key ? null : key;
      if (scope === "dedupe") renderDedupeFilters();
      else renderSelectionFilters();
    }
  }

  dedupeFiltersEl.addEventListener("click", onFilterBarClick);
  selectionFiltersEl.addEventListener("click", onFilterBarClick);

  document.addEventListener("click", (e) => {
    if (e.target.closest(".filter-bar")) return;
    let changed = false;
    if (state.filters.dedupe.open) {
      state.filters.dedupe.open = null;
      changed = true;
      renderDedupeFilters();
    }
    if (state.filters.selection.open) {
      state.filters.selection.open = null;
      changed = true;
      renderSelectionFilters();
    }
    void changed;
  });

  dedupeList.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-kind='dedupe']");
    if (!btn || !state.dedupe) return;
    const idx = Number(btn.dataset.idx);
    const next = btn.dataset.label;
    const cur = state.dedupe.items[idx].human_label || "";
    state.dedupe.items[idx].human_label = cur === next ? "" : next;
    state.dirtyDedupe = true;
    renderDedupe();
  });

  dedupeList.addEventListener("input", (e) => {
    const ta = e.target.closest("textarea.memo[data-kind='dedupe']");
    if (!ta || !state.dedupe) return;
    const idx = Number(ta.dataset.idx);
    state.dedupe.items[idx].memo = ta.value;
    state.dirtyDedupe = true;
    const items = state.dedupe.items || [];
    const visible = items.filter(dedupeItemMatches).length;
    updateDedupeStatus(visible, items.length);
  });

  selectionList.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-kind='selection']");
    if (!btn || !state.selection) return;
    const cIdx = Number(btn.dataset.cidx);
    const rIdx = Number(btn.dataset.ridx);
    const kind = btn.dataset.skind;
    const next = btn.dataset.label;
    const row = state.selection.categories[cIdx][kind][rIdx];
    const cur = normalizeSelectionLabel(row.human_label);
    row.human_label = cur === next ? "" : next;
    state.dirtySelection = true;
    renderSelection();
  });

  selectionList.addEventListener("input", (e) => {
    const ta = e.target.closest("textarea.memo[data-kind='selection']");
    if (!ta || !state.selection) return;
    const cIdx = Number(ta.dataset.cidx);
    const rIdx = Number(ta.dataset.ridx);
    const kind = ta.dataset.skind;
    state.selection.categories[cIdx][kind][rIdx].memo = ta.value;
    state.dirtySelection = true;
    const cats = state.selection.categories || [];
    let visible = 0;
    for (const cat of cats) {
      for (const row of cat.selected || []) {
        if (selectionRowMatches(cat.category, "selected", row)) visible += 1;
      }
      for (const row of cat.near_miss || []) {
        if (selectionRowMatches(cat.category, "near_miss", row)) visible += 1;
      }
    }
    updateSelectionStatus(visible, countSelectionArticles(cats), cats.length);
  });

  $("saveDedupe").addEventListener("click", async () => {
    if (!state.date || !state.dedupe) return;
    try {
      await api(`/api/review/dedupe?date=${encodeURIComponent(state.date)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: state.dedupe.items }),
      });
      state.dirtyDedupe = false;
      const items = state.dedupe.items || [];
      updateDedupeStatus(items.filter(dedupeItemMatches).length, items.length);
    } catch (err) {
      setStatus("dedupeStatus", `저장 실패: ${err.message}`);
    }
  });

  $("saveSelection").addEventListener("click", async () => {
    if (!state.date || !state.selection) return;
    try {
      await api(
        `/api/review/selection?date=${encodeURIComponent(state.date)}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ categories: state.selection.categories }),
        }
      );
      state.dirtySelection = false;
      const cats = state.selection.categories || [];
      const total = countSelectionArticles(cats);
      updateSelectionStatus(total, total, cats.length);
    } catch (err) {
      setStatus("selectionStatus", `저장 실패: ${err.message}`);
    }
  });

  initDates().catch((err) => {
    setStatus("dedupeStatus", `초기화 실패: ${err.message}`);
  });
})();

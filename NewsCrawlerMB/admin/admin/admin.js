(() => {
  const state = {
    date: "",
    dedupe: null,
    selection: null,
    dirtyDedupe: false,
    dirtySelection: false,
    dirtyDedupeIds: new Set(),
    dirtySelectionIds: new Set(),
    saving: false,
    focusDedupeIdx: null,
    focusSelection: null,
    collapsedCategories: new Set(),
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
  const saveBtn = $("saveBtn");

  const JUDGE_DEDUPE = [
    { value: "duplicate", label: "Duplicate", key: "T", role: "positive" },
    { value: "not_duplicate", label: "Not duplicate", key: "F", role: "negative" },
    { value: "unsure", label: "Unsure", key: "U", role: "neutral" },
  ];
  const JUDGE_SELECTION = [
    { value: "important", label: "Important", key: "T", role: "positive" },
    { value: "not_important", label: "Not important", key: "F", role: "negative" },
    { value: "unsure", label: "Unsure", key: "U", role: "neutral" },
  ];
  const JUDGE_SUITABILITY = [
    { value: "high", label: "High", key: "H", role: "suit-high" },
    { value: "medium", label: "Medium", key: "M", role: "suit-medium" },
    { value: "low", label: "Low", key: "L", role: "suit-low" },
  ];

  const DEDUPE_LABELS = ["duplicate", "not_duplicate", "unsure", "not_labeled"];
  const SELECTION_LABELS = [
    "important",
    "not_important",
    "unsure",
    "high",
    "medium",
    "low",
    "not_labeled",
  ];

  const OPTION_DISPLAY = {
    not_labeled: "Unreviewed",
    duplicate: "Duplicate",
    not_duplicate: "Not duplicate",
    unsure: "Unsure",
    important: "Important",
    not_important: "Not important",
    high: "High",
    medium: "Medium",
    low: "Low",
    live_drop: "live_drop",
    shadow_only: "shadow_only",
    selected: "selected",
    near_miss: "near_miss",
  };

  function activeTabName() {
    return document.querySelector(".tab.active")?.dataset.tab || "dedupe";
  }

  function setSaving(on) {
    state.saving = on;
    document.querySelectorAll(".judge").forEach((b) => {
      b.disabled = on;
    });
    updateSaveButton();
  }

  function updateSaveButton() {
    if (!saveBtn) return;
    const tab = activeTabName();
    const onSummary = tab === "summary";
    saveBtn.hidden = onSummary;
    saveBtn.disabled = onSummary || state.saving;
    const dirty =
      tab === "dedupe"
        ? state.dirtyDedupe
        : tab === "selection"
          ? state.dirtySelection
          : false;
    saveBtn.title = dirty ? "Unsaved changes" : "Save labels for the active tab";
  }

  function setStatus(el, text) {
    const node = $(el);
    if (node) node.textContent = text || "";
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

  function optionDisplay(value) {
    return OPTION_DISPLAY[value] || String(value);
  }

  function sideHtml(side, heading, { emptyPreview = false } = {}) {
    let preview = "";
    if (side.body_preview) {
      preview = `<div class="preview">${esc(side.body_preview)}</div>`;
    } else if (emptyPreview) {
      preview = `<div class="preview empty-preview">원문 미리보기 없음 (파이프라인 재실행 후 생성)</div>`;
    }
    const roleClass = String(heading || "")
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-");
    const dateStr =
      side.date != null && String(side.date) !== "" ? String(side.date) : "";
    const link = linkHtml(side.link);
    const metaBits = [dateStr ? esc(dateStr) : "", link].filter(Boolean);
    return `
      <div class="side">
        <h3 class="side-role side-role-${esc(roleClass)}">${esc(heading)}</h3>
        <div class="title">${esc(side.title || "")}</div>
        <div class="identity">
          ${metaItem("category", side.category)}
          ${metaItem("press", side.press)}
          ${metaItem("index", side.article_id)}
        </div>
        <div class="side-meta">${metaBits.join(" · ")}</div>
        ${preview}
      </div>`;
  }

  function renderJudgeButtons(defs, selected, attrs) {
    const attrStr = Object.entries(attrs)
      .map(([k, v]) => `${k}="${esc(v)}"`)
      .join(" ");
    const disabled = state.saving ? "disabled" : "";
    return defs
      .map((d) => {
        const sel = selected === d.value ? "selected" : "";
        return `<button type="button" class="judge judge--${d.role} ${sel}" data-label="${esc(
          d.value
        )}" ${attrStr} ${disabled}><span class="keycap">${esc(
          d.key
        )}</span>${esc(d.label)}</button>`;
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

  function isSelectionFullyReviewed(row) {
    const importance = normalizeSelectionLabel(row.human_label);
    const suit = (row.human_suitability || "").trim();
    return Boolean(importance) && Boolean(suit);
  }

  function selectionFilterTags(row) {
    const importance = normalizeSelectionLabel(row.human_label);
    const suit = (row.human_suitability || "").trim();
    const tags = [];
    if (importance) tags.push(importance);
    if (suit) tags.push(suit);
    if (!importance || !suit) tags.push("not_labeled");
    return tags;
  }

  function isReviewedLabel(label, kind) {
    const v = effectiveLabel(label, kind);
    if (kind === "dedupe") {
      return v === "duplicate" || v === "not_duplicate" || v === "unsure";
    }
    return v === "important" || v === "not_important" || v === "unsure";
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
    if (f.categories.size && !f.categories.has(catName)) return false;
    if (f.sources.size && !f.sources.has(sourceLabel)) return false;
    if (f.labels.size) {
      const tags = selectionFilterTags(row);
      let hit = false;
      for (const lab of f.labels) {
        if (tags.includes(lab)) {
          hit = true;
          break;
        }
      }
      if (!hit) return false;
    }
    return true;
  }

  function countSelectionArticles(cats) {
    return cats.reduce(
      (n, c) => n + (c.selected || []).length + (c.near_miss || []).length,
      0
    );
  }

  function formatReviewStatus({ reviewed, total, showing, dirtyCount }) {
    let text = `${reviewed} / ${total} reviewed`;
    if (showing != null && showing !== total) {
      text += ` · ${showing} showing`;
    }
    if (dirtyCount > 0) {
      text += ` · ${dirtyCount} unsaved`;
    }
    return text;
  }

  function markDedupeDirty(idx) {
    state.dirtyDedupe = true;
    state.dirtyDedupeIds.add(String(idx));
  }

  function markSelectionDirty(cIdx, skind, rIdx) {
    state.dirtySelection = true;
    state.dirtySelectionIds.add(`${cIdx}:${skind}:${rIdx}`);
  }

  function chipSummary(selectedSet) {
    const n = selectedSet.size;
    if (n === 0) return "All";
    if (n === 1) return optionDisplay([...selectedSet][0]);
    return `${n} selected`;
  }

  function countForFilterAxis(scope, key, optionValue) {
    if (scope === "dedupe") {
      const items = state.dedupe?.items || [];
      const f = state.filters.dedupe;
      return items.filter((item) => {
        const category = (item.candidate && item.candidate.category) || "";
        const source = item.source || "";
        const label = effectiveLabel(item.human_label, "dedupe");
        if (key !== "categories" && f.categories.size && !f.categories.has(category)) {
          return false;
        }
        if (key !== "sources" && f.sources.size && !f.sources.has(source)) {
          return false;
        }
        if (key !== "labels" && f.labels.size && !f.labels.has(label)) {
          return false;
        }
        if (key === "categories") return category === optionValue;
        if (key === "sources") return source === optionValue;
        return label === optionValue;
      }).length;
    }

    const cats = state.selection?.categories || [];
    const f = state.filters.selection;
    let n = 0;
    for (const cat of cats) {
      for (const [kind, sourceLabel] of [
        ["selected", "selected"],
        ["near_miss", "near_miss"],
      ]) {
        for (const row of cat[kind] || []) {
          if (
            key !== "categories" &&
            f.categories.size &&
            !f.categories.has(cat.category)
          ) {
            continue;
          }
          if (key !== "sources" && f.sources.size && !f.sources.has(sourceLabel)) {
            continue;
          }
          if (key !== "labels" && f.labels.size) {
            const tags = selectionFilterTags(row);
            let hit = false;
            for (const lab of f.labels) {
              if (tags.includes(lab)) {
                hit = true;
                break;
              }
            }
            if (!hit) continue;
          }
          if (key === "categories" && cat.category !== optionValue) continue;
          if (key === "sources" && sourceLabel !== optionValue) continue;
          if (key === "labels") {
            const tags = selectionFilterTags(row);
            if (!tags.includes(optionValue)) continue;
          }
          n += 1;
        }
      }
    }
    return n;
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
        .map((opt) => {
          const selected = selectedSet.has(opt);
          const count = countForFilterAxis(scope, key, opt);
          return `<button type="button" class="filter-option ${
            selected ? "selected" : ""
          }" data-scope="${esc(scope)}" data-key="${esc(key)}" data-value="${esc(
            opt
          )}"><span class="opt-check">${selected ? "✓" : ""}</span><span class="opt-label">${esc(
            optionDisplay(opt)
          )}</span><span class="opt-count">${count}</span></button>`;
        })
        .join("")}
    </div>`;
  }

  function chipWrap(scope, key, title, selectedSet, options) {
    const has = selectedSet.size > 0;
    const open = state.filters[scope].open === key;
    const summary = chipSummary(selectedSet);
    const clearBtn = has
      ? `<button type="button" class="filter-chip-clear" data-scope="${esc(
          scope
        )}" data-filter-clear="${esc(key)}" aria-label="Clear ${esc(
          title
        )}">×</button>`
      : "";
    return `<div class="filter-chip-wrap">
      <div class="filter-chip ${has ? "has-value" : ""} ${
        open ? "open" : ""
      }" role="button" tabindex="0" data-scope="${esc(
        scope
      )}" data-filter-toggle="${esc(key)}">
        <span class="chip-label">${esc(title)}:</span>
        <span class="chip-value">${esc(summary)}</span>
        ${clearBtn}
        <span class="chip-caret">▾</span>
      </div>
      ${dropdownHtml(scope, key, options, selectedSet)}
    </div>`;
  }

  function filtersHaveAny(scope) {
    const f = state.filters[scope];
    return f.categories.size + f.sources.size + f.labels.size > 0;
  }

  function renderFilterBar(scope, el, axis) {
    if (!el) return;
    const f = state.filters[scope];
    const chips = axis
      .map(([key, title, options]) => chipWrap(scope, key, title, f[key], options))
      .join("");
    const resetDisabled = filtersHaveAny(scope) ? "" : "disabled";
    el.innerHTML = `${chips}<button type="button" class="filter-reset" data-scope="${esc(
      scope
    )}" data-filter-reset ${resetDisabled}>Reset filters</button>`;
  }

  function renderDedupeFilters() {
    if (!dedupeFiltersEl) return;
    if (!state.dedupe) {
      dedupeFiltersEl.innerHTML = "";
      return;
    }
    const items = state.dedupe.items || [];
    const categories = uniqueSorted(
      items.map((i) => (i.candidate && i.candidate.category) || "")
    );
    const sources = uniqueSorted(items.map((i) => i.source || ""));
    renderFilterBar("dedupe", dedupeFiltersEl, [
      ["categories", "Category", categories],
      ["sources", "Source", sources],
      ["labels", "Review status", DEDUPE_LABELS],
    ]);
  }

  function renderSelectionFilters() {
    if (!selectionFiltersEl) return;
    if (!state.selection) {
      selectionFiltersEl.innerHTML = "";
      return;
    }
    const cats = state.selection.categories || [];
    const categories = uniqueSorted(cats.map((c) => c.category || ""));
    const sources = ["selected", "near_miss"];
    renderFilterBar("selection", selectionFiltersEl, [
      ["categories", "Category", categories],
      ["sources", "Source", sources],
      ["labels", "Review status", SELECTION_LABELS],
    ]);
  }

  function updateDedupeStatus(visibleCount, total) {
    const items = state.dedupe?.items || [];
    const reviewed = items.filter((i) =>
      isReviewedLabel(i.human_label, "dedupe")
    ).length;
    setStatus(
      "dedupeStatus",
      formatReviewStatus({
        reviewed,
        total: total ?? items.length,
        showing: visibleCount,
        dirtyCount: state.dirtyDedupeIds.size,
      })
    );
    updateSaveButton();
  }

  function updateSelectionStatus(visibleArticles, totalArticles) {
    const cats = state.selection?.categories || [];
    let reviewed = 0;
    for (const cat of cats) {
      for (const row of cat.selected || []) {
        if (isSelectionFullyReviewed(row)) reviewed += 1;
      }
      for (const row of cat.near_miss || []) {
        if (isSelectionFullyReviewed(row)) reviewed += 1;
      }
    }
    const total = totalArticles ?? countSelectionArticles(cats);
    setStatus(
      "selectionStatus",
      formatReviewStatus({
        reviewed,
        total,
        showing: visibleArticles,
        dirtyCount: state.dirtySelectionIds.size,
      })
    );
    updateSaveButton();
  }

  function applyDedupeLabel(idx, next) {
    if (!state.dedupe || state.saving) return;
    const item = state.dedupe.items[idx];
    if (!item) return;
    const cur = item.human_label || "";
    item.human_label = cur === next ? "" : next;
    state.focusDedupeIdx = idx;
    markDedupeDirty(idx);
    renderDedupe();
  }

  function applySelectionLabel(cIdx, skind, rIdx, next) {
    if (!state.selection || state.saving) return;
    const row = state.selection.categories[cIdx]?.[skind]?.[rIdx];
    if (!row) return;
    const cur = normalizeSelectionLabel(row.human_label);
    row.human_label = cur === next ? "" : next;
    state.focusSelection = {
      cIdx,
      skind,
      rIdx,
      phase: "suitability",
    };
    markSelectionDirty(cIdx, skind, rIdx);
    renderSelection();
  }

  function applySelectionSuitability(cIdx, skind, rIdx, next) {
    if (!state.selection || state.saving) return;
    const row = state.selection.categories[cIdx]?.[skind]?.[rIdx];
    if (!row) return;
    const cur = (row.human_suitability || "").trim();
    row.human_suitability = cur === next ? "" : next;
    state.focusSelection = {
      cIdx,
      skind,
      rIdx,
      phase: "suitability",
    };
    markSelectionDirty(cIdx, skind, rIdx);
    renderSelection();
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
        const buttons = renderJudgeButtons(JUDGE_DEDUPE, item.human_label, {
          "data-kind": "dedupe",
          "data-idx": String(idx),
        });
        const focused = state.focusDedupeIdx === idx ? "is-focused" : "";
        return `
          <article class="pair ${focused}" data-idx="${idx}" style="${
            show ? "" : "display:none"
          }">
            <div class="pair-meta">
              ${metaItem("#", idx + 1)}
              ${metaItem("source", item.source)}
              ${metaItem("reason", item.drop_reason)}
              ${metaItem("score", item.body_tfidf_score)}
            </div>
            <div class="cols">
              ${sideHtml(item.representative || {}, "selected")}
              ${sideHtml(item.candidate || {}, "dropped")}
            </div>
            <div class="actions judge-row">${buttons}</div>
            <textarea class="memo memo-quiet" rows="1" data-kind="dedupe" data-idx="${idx}" placeholder="memo">${esc(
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
      updateSelectionStatus(0, 0);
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
                const fs = state.focusSelection;
                const current = normalizeSelectionLabel(row.human_label);
                const currentSuit = (row.human_suitability || "").trim();
                const phase =
                  fs &&
                  fs.cIdx === cIdx &&
                  fs.skind === kind &&
                  fs.rIdx === rIdx
                    ? fs.phase || "importance"
                    : "";
                const importanceActive =
                  phase === "importance" ? "judge-row--active" : "";
                const suitActive =
                  phase === "suitability" ? "judge-row--active" : "";
                const importanceButtons = renderJudgeButtons(
                  JUDGE_SELECTION,
                  current,
                  {
                    "data-kind": "selection",
                    "data-field": "importance",
                    "data-cidx": String(cIdx),
                    "data-skind": kind,
                    "data-ridx": String(rIdx),
                  }
                );
                const suitButtons = renderJudgeButtons(
                  JUDGE_SUITABILITY,
                  currentSuit,
                  {
                    "data-kind": "selection",
                    "data-field": "suitability",
                    "data-cidx": String(cIdx),
                    "data-skind": kind,
                    "data-ridx": String(rIdx),
                  }
                );
                const heading =
                  kind === "selected" ? `Top #${rank}` : `Near-miss #${rank}`;
                const focused =
                  fs &&
                  fs.cIdx === cIdx &&
                  fs.skind === kind &&
                  fs.rIdx === rIdx
                    ? "is-focused"
                    : "";
                return `
                  <article class="pair ${focused}" data-cidx="${cIdx}" data-skind="${kind}" data-ridx="${rIdx}" style="${
                    show ? "" : "display:none"
                  }">
                    <div class="pair-meta">
                      ${metaItem("source", sourceLabel)}
                      ${metaItem("ai_rank", row.ai_rank)}
                      ${metaItem("base_score", row.base_score)}
                      ${metaItem("bonus_score", row.bonus_score)}
                      ${metaItem("final_score", row.final_score)}
                      ${metaItem("suitability", row.suitability || "not_evaluated")}
                    </div>
                    <div class="cols single">
                      ${sideHtml(row, heading, { emptyPreview: true })}
                    </div>
                    <div class="actions judge-row ${importanceActive}">${importanceButtons}</div>
                    <div class="actions judge-row judge-row--suit ${suitActive}">${suitButtons}</div>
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
        const collapsed = state.collapsedCategories.has(cat.category);
        return `<div class="cat-block ${collapsed ? "is-collapsed" : ""}" data-category="${esc(
          cat.category
        )}" style="${anyVisible ? "" : "display:none"}">
          <button type="button" class="cat-toggle" data-cat-toggle="${esc(
            cat.category
          )}" aria-expanded="${collapsed ? "false" : "true"}">
            <span class="cat-caret" aria-hidden="true"></span>
            <h2>${esc(cat.category)}</h2>
          </button>
          <div class="cat-body">${blocks}</div>
        </div>`;
      })
      .join("");

    updateSelectionStatus(visibleArticles, totalArticles);
  }

  function fmtPct(v) {
    if (v == null) return "-";
    return `${(v * 100).toFixed(1)}%`;
  }

  function pctTone(v, { goodHigh = true } = {}) {
    if (v == null) return "";
    if (goodHigh) {
      if (v >= 0.9) return "tone-pos";
      if (v < 0.7) return "tone-neg";
      return "tone-neu";
    }
    if (v <= 0.1) return "tone-pos";
    if (v >= 0.3) return "tone-neg";
    return "tone-neu";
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
        <p class="kpi-intro">Date <strong>${esc(
          state.date
        )}</strong> - Saved labels only. Re-open after save.</p>
        <div class="kpi">
          <section class="kpi-card">
            <header>
              <h2>Deduplication</h2>
              <p>Selected & dropped pairs</p>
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
                  d.false_positives > 0 ? "tone-neg" : ""
                }">${esc(dash(d.false_positives))}</span>
                <span class="kpi-label">False positives</span>
              </div>
            </div>
            <ul class="kpi-rows">
              ${kpiRow("Labeled", "pairs with a label", d.labeled)}
              ${kpiRow("Duplicate", "drop correct (TP)", d.duplicate)}
              ${kpiRow("Not duplicate", "wrong drop (FP)", d.not_duplicate)}
              ${kpiRow("Unsure", "excluded from precision", d.unsure)}
            </ul>
          </section>
          <section class="kpi-card">
            <header>
              <h2>Selection</h2>
              <p>Top3 & Near-miss</p>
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
              ${kpiRow("Top3 labeled", "labeled selected", s.selected_labeled)}
              ${kpiRow("Important", "keep / important", s.top3_important)}
              ${kpiRow("Not important", "noise", s.top3_not_important)}
              ${kpiRow("Unsure", "excluded", s.top3_unsure)}
              ${kpiRow("Near-miss labeled", "labeled near-miss", s.near_miss_labeled)}
              ${kpiRow("Near-miss important", "missed Top3", s.near_miss_important)}
              ${kpiRow(
                "Near-miss not important",
                "correctly excluded",
                s.near_miss_not_important
              )}
            </ul>
          </section>
          ${renderThresholdKpiCard(data.kpi.selection_threshold)}
        </div>`;
    } catch (err) {
      kpiBox.className = "kpi-page";
      kpiBox.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }

  function renderThresholdKpiCard(t) {
    if (!t) {
      return `<section class="kpi-card kpi-card--wide">
        <header><h2>Selection Threshold Building</h2>
        <p>No threshold data</p></header>
      </section>`;
    }
    const bands = t.top3_important_by_ai_suitability || {};
    const agree = t.ai_human_suitability_agreement || {};
    const dist = t.suitability_distribution || {};
    const th = t.thresholds || {};
    const highOnly = th.high_only || {};
    const highMed = th.high_or_medium || {};

    function bandRow(name) {
      const b = bands[name] || {};
      return kpiRow(
        `${name} → important`,
        `n_decided=${dash(b.n_decided)} / band=${dash(b.n_band)}`,
        fmtPct(b.important_rate)
      );
    }

    const note = t.available
      ? `Full candidates from 08_bonus_scored (n=${dash(t.active_articles)})`
      : t.note || "08_bonus_scored.json missing";

    return `<section class="kpi-card kpi-card--wide">
      <header>
        <h2>Selection Threshold Building</h2>
        <p>${esc(note)}</p>
      </header>
      <div class="kpi-hero kpi-hero--3">
        <div class="kpi-metric">
          <span class="kpi-value">${fmtPct(agree.rate)}</span>
          <span class="kpi-label">AI↔Human suitability</span>
        </div>
        <div class="kpi-metric">
          <span class="kpi-value">${esc(dash(highOnly.strict_avg_return))}</span>
          <span class="kpi-label">high-only avg return</span>
        </div>
        <div class="kpi-metric">
          <span class="kpi-value">${esc(dash(highMed.strict_avg_return))}</span>
          <span class="kpi-label">high|medium avg return</span>
        </div>
      </div>
      <ul class="kpi-rows">
        ${bandRow("high")}
        ${bandRow("medium")}
        ${bandRow("low")}
        ${kpiRow("Agreement n", "both labeled", `${dash(agree.matches)} / ${dash(agree.n)}`)}
        ${kpiRow("Dist high/med/low/n.e.", "full candidates", `${dash(dist.high)}/${dash(dist.medium)}/${dash(dist.low)}/${dash(dist.not_evaluated)}`)}
        ${kpiRow("high-only empty cat rate", "strict", fmtPct(highOnly.strict_empty_category_rate))}
        ${kpiRow("high-only below-3 rate", "strict", fmtPct(highOnly.strict_below_topn_rate))}
        ${kpiRow("high-only soft avg", "eligible+fallback", dash(highOnly.soft_avg_return))}
        ${kpiRow("high-only new picks vs live", "soft − live Top3", dash(highOnly.new_picks_vs_live_top3))}
        ${kpiRow("high-only strict precision", `n=${dash(highOnly.strict_precision_n)}`, fmtPct(highOnly.strict_precision))}
        ${kpiRow("h|m empty cat rate", "strict", fmtPct(highMed.strict_empty_category_rate))}
        ${kpiRow("h|m below-3 rate", "strict", fmtPct(highMed.strict_below_topn_rate))}
        ${kpiRow("h|m soft avg", "eligible+fallback", dash(highMed.soft_avg_return))}
        ${kpiRow("h|m new picks vs live", "soft − live Top3", dash(highMed.new_picks_vs_live_top3))}
        ${kpiRow("h|m strict precision", `n=${dash(highMed.strict_precision_n)}`, fmtPct(highMed.strict_precision))}
      </ul>
    </section>`;
  }

  function resetFilters(scope) {
    if (scope) {
      state.filters[scope] = {
        categories: new Set(),
        sources: new Set(),
        labels: new Set(),
        open: null,
      };
      return;
    }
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

  function closeFilterMenus() {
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
    return changed;
  }

  async function loadDate(date) {
    state.date = date;
    state.dirtyDedupe = false;
    state.dirtySelection = false;
    state.dirtyDedupeIds = new Set();
    state.dirtySelectionIds = new Set();
    state.focusDedupeIdx = null;
    state.focusSelection = null;
    state.collapsedCategories = new Set();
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
    updateSaveButton();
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

  function firstVisibleDedupeIdx() {
    const items = state.dedupe?.items || [];
    for (let i = 0; i < items.length; i++) {
      if (dedupeItemMatches(items[i])) return i;
    }
    return null;
  }

  function listVisibleDedupeIdx() {
    const items = state.dedupe?.items || [];
    const out = [];
    for (let i = 0; i < items.length; i++) {
      if (dedupeItemMatches(items[i])) out.push(i);
    }
    return out;
  }

  function paintDedupeFocus(idx, { scroll = true } = {}) {
    if (idx == null) return;
    state.focusDedupeIdx = idx;
    if (!dedupeList) return;
    dedupeList.querySelectorAll("article.pair.is-focused").forEach((el) => {
      el.classList.remove("is-focused");
    });
    const el = dedupeList.querySelector(`article.pair[data-idx="${idx}"]`);
    if (el) {
      el.classList.add("is-focused");
      if (scroll) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }

  function selectionFocusKey(fs) {
    if (!fs) return "";
    return `${fs.cIdx}:${fs.skind}:${fs.rIdx}`;
  }

  function listVisibleSelectionFocus() {
    const cats = state.selection?.categories || [];
    const out = [];
    for (let cIdx = 0; cIdx < cats.length; cIdx++) {
      const cat = cats[cIdx];
      for (const [skind, sourceLabel] of [
        ["selected", "selected"],
        ["near_miss", "near_miss"],
      ]) {
        const rows = cat[skind] || [];
        for (let rIdx = 0; rIdx < rows.length; rIdx++) {
          if (selectionRowMatches(cat.category, sourceLabel, rows[rIdx])) {
            out.push({ cIdx, skind, rIdx });
          }
        }
      }
    }
    return out;
  }

  function firstVisibleSelectionFocus() {
    const list = listVisibleSelectionFocus();
    return list.length ? list[0] : null;
  }

  function paintSelectionFocus(fs, { scroll = true } = {}) {
    if (!fs) return;
    const next = {
      cIdx: fs.cIdx,
      skind: fs.skind,
      rIdx: fs.rIdx,
      phase: fs.phase || "importance",
    };
    const prev = state.focusSelection;
    const sameCard =
      prev &&
      prev.cIdx === next.cIdx &&
      prev.skind === next.skind &&
      prev.rIdx === next.rIdx;
    const phaseChanged = !sameCard || (prev && prev.phase !== next.phase);
    state.focusSelection = next;
    if (phaseChanged && state.selection) {
      renderSelection();
      if (scroll) {
        const el = selectionList?.querySelector(
          `article.pair[data-cidx="${next.cIdx}"][data-skind="${next.skind}"][data-ridx="${next.rIdx}"]`
        );
        if (el) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
      return;
    }
    if (!selectionList) return;
    selectionList.querySelectorAll("article.pair.is-focused").forEach((el) => {
      el.classList.remove("is-focused");
    });
    const el = selectionList.querySelector(
      `article.pair[data-cidx="${next.cIdx}"][data-skind="${next.skind}"][data-ridx="${next.rIdx}"]`
    );
    if (el) {
      el.classList.add("is-focused");
      if (scroll) el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }

  function focusNextSection() {
    const tab = activeTabName();
    if (tab === "dedupe") {
      const vis = listVisibleDedupeIdx();
      if (!vis.length) return;
      const cur = state.focusDedupeIdx;
      const pos = vis.indexOf(cur);
      let target;
      if (pos < 0) target = vis[0];
      else if (pos < vis.length - 1) target = vis[pos + 1];
      else target = vis[pos];
      paintDedupeFocus(target);
      return;
    }
    if (tab === "selection") {
      const vis = listVisibleSelectionFocus();
      if (!vis.length) return;
      const curKey = selectionFocusKey(state.focusSelection);
      const pos = vis.findIndex((f) => selectionFocusKey(f) === curKey);
      let target;
      if (pos < 0) target = vis[0];
      else if (pos < vis.length - 1) target = vis[pos + 1];
      else target = vis[pos];
      paintSelectionFocus({ ...target, phase: "importance" });
    }
  }

  function isTypingTarget(el) {
    if (!el) return false;
    const tag = el.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    if (el.isContentEditable) return true;
    return false;
  }

  async function saveCurrentTab() {
    if (!state.date || state.saving) return false;
    const tab = activeTabName();
    if (tab !== "dedupe" && tab !== "selection") return false;
    setSaving(true);
    try {
      if (tab === "dedupe") {
        if (!state.dedupe) return false;
        await api(`/api/review/dedupe?date=${encodeURIComponent(state.date)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items: state.dedupe.items }),
        });
        state.dirtyDedupe = false;
        state.dirtyDedupeIds.clear();
        const items = state.dedupe.items || [];
        updateDedupeStatus(items.filter(dedupeItemMatches).length, items.length);
      } else {
        if (!state.selection) return false;
        await api(
          `/api/review/selection?date=${encodeURIComponent(state.date)}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ categories: state.selection.categories }),
          }
        );
        state.dirtySelection = false;
        state.dirtySelectionIds.clear();
        const cats = state.selection.categories || [];
        const total = countSelectionArticles(cats);
        updateSelectionStatus(total, total);
      }
      return true;
    } catch (err) {
      const statusId = tab === "selection" ? "selectionStatus" : "dedupeStatus";
      setStatus(statusId, `저장 실패: ${err.message}`);
      return false;
    } finally {
      setSaving(false);
      if (tab === "dedupe") renderDedupe();
      else renderSelection();
    }
  }

  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      $(`panel-${btn.dataset.tab}`).classList.add("active");
      updateSaveButton();
      if (btn.dataset.tab === "summary") renderKpi();
    });
  });

  dateSelect.addEventListener("change", () => loadDate(dateSelect.value));

  function onFilterBarClick(e) {
    const clearBtn = e.target.closest("[data-filter-clear]");
    if (clearBtn) {
      e.stopPropagation();
      e.preventDefault();
      const scope = clearBtn.dataset.scope;
      const key = clearBtn.dataset.filterClear;
      state.filters[scope][key].clear();
      state.filters[scope].open = null;
      if (scope === "dedupe") renderDedupe();
      else renderSelection();
      return;
    }

    const resetBtn = e.target.closest("[data-filter-reset]");
    if (resetBtn) {
      e.stopPropagation();
      const scope = resetBtn.dataset.scope;
      resetFilters(scope);
      if (scope === "dedupe") renderDedupe();
      else renderSelection();
      return;
    }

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
      return;
    }
  }

  function onFilterBarKeydown(e) {
    if (e.key !== "Enter" && e.key !== " ") return;
    const toggle = e.target.closest("[data-filter-toggle]");
    if (!toggle) return;
    e.preventDefault();
    toggle.click();
  }

  dedupeFiltersEl.addEventListener("click", onFilterBarClick);
  selectionFiltersEl.addEventListener("click", onFilterBarClick);
  dedupeFiltersEl.addEventListener("keydown", onFilterBarKeydown);
  selectionFiltersEl.addEventListener("keydown", onFilterBarKeydown);

  document.addEventListener("click", (e) => {
    if (e.target.closest(".filter-bar")) return;
    closeFilterMenus();
  });

  dedupeList.addEventListener("click", (e) => {
    const pair = e.target.closest("article.pair[data-idx]");
    if (pair) {
      paintDedupeFocus(Number(pair.dataset.idx), { scroll: false });
    }
    const btn = e.target.closest("button.judge[data-kind='dedupe']");
    if (!btn || !state.dedupe || state.saving) return;
    applyDedupeLabel(Number(btn.dataset.idx), btn.dataset.label);
  });

  dedupeList.addEventListener("input", (e) => {
    const ta = e.target.closest("textarea.memo[data-kind='dedupe']");
    if (!ta || !state.dedupe) return;
    const idx = Number(ta.dataset.idx);
    state.dedupe.items[idx].memo = ta.value;
    markDedupeDirty(idx);
    paintDedupeFocus(idx, { scroll: false });
    const items = state.dedupe.items || [];
    updateDedupeStatus(items.filter(dedupeItemMatches).length, items.length);
  });

  selectionList.addEventListener("click", (e) => {
    const toggle = e.target.closest("[data-cat-toggle]");
    if (toggle) {
      e.preventDefault();
      const name = toggle.dataset.catToggle;
      if (state.collapsedCategories.has(name)) {
        state.collapsedCategories.delete(name);
      } else {
        state.collapsedCategories.add(name);
      }
      renderSelection();
      return;
    }
    const pair = e.target.closest("article.pair[data-cidx]");
    if (pair) {
      paintSelectionFocus(
        {
          cIdx: Number(pair.dataset.cidx),
          skind: pair.dataset.skind,
          rIdx: Number(pair.dataset.ridx),
          phase: "importance",
        },
        { scroll: false }
      );
    }
    const btn = e.target.closest("button.judge[data-kind='selection']");
    if (!btn || !state.selection || state.saving) return;
    const field = btn.dataset.field || "importance";
    if (field === "suitability") {
      applySelectionSuitability(
        Number(btn.dataset.cidx),
        btn.dataset.skind,
        Number(btn.dataset.ridx),
        btn.dataset.label
      );
    } else {
      applySelectionLabel(
        Number(btn.dataset.cidx),
        btn.dataset.skind,
        Number(btn.dataset.ridx),
        btn.dataset.label
      );
    }
  });

  document.addEventListener("keydown", async (e) => {
    if (e.key === "Escape") {
      if (closeFilterMenus()) {
        e.preventDefault();
      }
      return;
    }

    const isCtrlEnter =
      e.key === "Enter" && (e.ctrlKey || e.metaKey) && !e.altKey;
    if (isCtrlEnter) {
      if (activeTabName() === "summary") return;
      e.preventDefault();
      const ok = await saveCurrentTab();
      if (ok) focusNextSection();
      return;
    }

    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (isTypingTarget(e.target)) return;
    if (e.target.closest("[data-filter-toggle]")) return;
    if (state.saving) return;

    if (e.key === "Enter") {
      if (activeTabName() === "summary") return;
      e.preventDefault();
      focusNextSection();
      return;
    }

    const key = e.key.toLowerCase();
    if (!["t", "f", "u", "h", "m", "l"].includes(key)) return;

    const tab = activeTabName();
    if (tab === "dedupe") {
      if (key !== "t" && key !== "f" && key !== "u") return;
      const map = { t: "duplicate", f: "not_duplicate", u: "unsure" };
      let idx = state.focusDedupeIdx;
      const item = state.dedupe?.items?.[idx];
      if (idx == null || !item || !dedupeItemMatches(item)) {
        idx = firstVisibleDedupeIdx();
      }
      if (idx == null) return;
      e.preventDefault();
      applyDedupeLabel(idx, map[key]);
      return;
    }

    if (tab === "selection") {
      let focus = state.focusSelection;
      if (!focus) focus = firstVisibleSelectionFocus();
      if (!focus) return;
      e.preventDefault();
      if (key === "h" || key === "m" || key === "l") {
        const map = { h: "high", m: "medium", l: "low" };
        applySelectionSuitability(focus.cIdx, focus.skind, focus.rIdx, map[key]);
        return;
      }
      const map = { t: "important", f: "not_important", u: "unsure" };
      applySelectionLabel(focus.cIdx, focus.skind, focus.rIdx, map[key]);
    }
  });

  if (saveBtn) {
    saveBtn.addEventListener("click", async () => {
      await saveCurrentTab();
    });
  }

  initDates().catch((err) => {
    setStatus("dedupeStatus", `초기화 실패: ${err.message}`);
  });
})();

(() => {
  const state = {
    date: "",
    dedupe: null,
    selection: null,
    dirtyDedupe: false,
    dirtySelection: false,
  };

  const $ = (id) => document.getElementById(id);
  const dateSelect = $("dateSelect");
  const dedupeList = $("dedupeList");
  const selectionList = $("selectionList");
  const kpiBox = $("kpiBox");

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
    return `<a href="${esc(url)}" target="_blank" rel="noopener">원문</a>`;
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
        <div>${linkHtml(side.link)}</div>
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

  function renderDedupe() {
    if (!state.dedupe) {
      dedupeList.innerHTML = `<div class="empty">dedupe_review.json 없음</div>`;
      return;
    }
    const items = state.dedupe.items || [];
    setStatus(
      "dedupeStatus",
      `${items.length} pairs` + (state.dirtyDedupe ? " · 미저장" : "")
    );
    if (!items.length) {
      dedupeList.innerHTML = `<div class="empty">항목 없음</div>`;
      return;
    }
    dedupeList.innerHTML = items
      .map((item, idx) => {
        const buttons = labelButtons(
          ["duplicate", "not_duplicate", "unsure"],
          item.human_label,
          { "data-kind": "dedupe", "data-idx": String(idx) }
        );
        return `
          <article class="pair" data-idx="${idx}">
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
  }

  function normalizeSelectionLabel(label) {
    if (label === "missed") return "must_read";
    return label || "";
  }

  function renderSelection() {
    if (!state.selection) {
      selectionList.innerHTML = `<div class="empty">selection_review.json 없음</div>`;
      return;
    }
    const cats = state.selection.categories || [];
    setStatus(
      "selectionStatus",
      `${cats.length} categories` + (state.dirtySelection ? " · 미저장" : "")
    );
    if (!cats.length) {
      selectionList.innerHTML = `<div class="empty">항목 없음</div>`;
      return;
    }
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
                const rank = rIdx + 1;
                const current = normalizeSelectionLabel(row.human_label);
                const buttons = labelButtons(
                  ["must_read", "ok", "skip"],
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
                  <article class="pair">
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
        return `<div class="cat-block"><h2>${esc(cat.category)}</h2>${blocks}</div>`;
      })
      .join("");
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
      const okTone = pctTone(s.top3_ok_rate, { goodHigh: true });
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
              <p>Top3 · near-miss human_label 기준</p>
            </header>
            <div class="kpi-hero">
              <div class="kpi-metric">
                <span class="kpi-value ${okTone}">${fmtPct(
                  s.top3_ok_rate
                )}</span>
                <span class="kpi-label">Top3 OK rate</span>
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
              ${kpiRow("Top3 OK / must_read", "ok + must_read", s.top3_ok)}
              ${kpiRow("Top3 skip", "노이즈로 표시된 Top3", s.top3_skip)}
              ${kpiRow(
                "Near-miss labeled",
                "near-miss에 라벨이 있는 건수",
                s.near_miss_labeled
              )}
              ${kpiRow(
                "missed (near-miss must_read)",
                "올려야 했는데 빠진 건",
                s.missed
              )}
            </ul>
          </section>
        </div>`;
    } catch (err) {
      kpiBox.className = "kpi-page";
      kpiBox.innerHTML = `<div class="empty">${esc(err.message)}</div>`;
    }
  }

  async function loadDate(date) {
    state.date = date;
    state.dirtyDedupe = false;
    state.dirtySelection = false;
    state.dedupe = null;
    state.selection = null;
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

  dedupeList.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-kind='dedupe']");
    if (!btn || !state.dedupe) return;
    const idx = Number(btn.dataset.idx);
    state.dedupe.items[idx].human_label = btn.dataset.label;
    state.dirtyDedupe = true;
    renderDedupe();
  });

  dedupeList.addEventListener("input", (e) => {
    const ta = e.target.closest("textarea.memo[data-kind='dedupe']");
    if (!ta || !state.dedupe) return;
    const idx = Number(ta.dataset.idx);
    state.dedupe.items[idx].memo = ta.value;
    state.dirtyDedupe = true;
    setStatus("dedupeStatus", `${state.dedupe.items.length} pairs · 미저장`);
  });

  selectionList.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-kind='selection']");
    if (!btn || !state.selection) return;
    const cIdx = Number(btn.dataset.cidx);
    const rIdx = Number(btn.dataset.ridx);
    const kind = btn.dataset.skind;
    state.selection.categories[cIdx][kind][rIdx].human_label = btn.dataset.label;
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
    setStatus(
      "selectionStatus",
      `${state.selection.categories.length} categories · 미저장`
    );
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
      setStatus("dedupeStatus", `${state.dedupe.items.length} pairs · 저장됨`);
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
      setStatus(
        "selectionStatus",
        `${state.selection.categories.length} categories · 저장됨`
      );
    } catch (err) {
      setStatus("selectionStatus", `저장 실패: ${err.message}`);
    }
  });

  initDates().catch((err) => {
    setStatus("dedupeStatus", `초기화 실패: ${err.message}`);
  });
})();

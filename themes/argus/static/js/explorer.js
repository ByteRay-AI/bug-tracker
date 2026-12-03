(function () {
  "use strict";

  var root = document.getElementById("advisory-explorer");
  if (!root) return;

  var indexUrl = root.getAttribute("data-index-url") || "/advisories.json";
  var siteUrl = (root.getAttribute("data-site-url") || "").replace(/\/+$/, "");
  var perPage = parseInt(root.getAttribute("data-per-page"), 10) || 25;

  var vendorPillsWrap = document.getElementById("vendor-pills");
  var severityPillsWrap = document.getElementById("severity-pills");
  var searchInput = document.getElementById("explorer-search");
  var resetBtn = document.getElementById("explorer-reset");
  var statusEl = document.getElementById("explorer-status");

  var splitEl = document.getElementById("advisory-split");
  var dividerEl = document.getElementById("advisory-split-divider");
  var disclosedCol = document.getElementById("disclosed-col");
  var embargoedCol = document.getElementById("embargoed-col");
  var disclosedList = document.getElementById("disclosed-list");
  var embargoedList = document.getElementById("embargoed-list");
  var disclosedStaticCount = disclosedCol ? disclosedCol.querySelector("[data-count='disclosed']") : null;
  var embargoedStaticCount = embargoedCol ? embargoedCol.querySelector("[data-count='embargoed']") : null;
  var disclosedFilteredCount = document.getElementById("disclosed-filtered-count");
  var embargoedFilteredCount = document.getElementById("embargoed-filtered-count");
  var staticPagination = document.getElementById("static-pagination");
  var explorerPagination = document.getElementById("explorer-pagination");

  if (!splitEl || !disclosedList || !embargoedList) return;

  // Snapshot initial static DOM so resetting filters restores the Pelican page verbatim.
  var initialDisclosed = cloneChildren(disclosedList);
  var initialEmbargoed = cloneChildren(embargoedList);

  var vendorLabels = {};
  var vendorCanonical = {};
  var vendorButtons = Array.prototype.slice.call(vendorPillsWrap.querySelectorAll("[data-vendor]"));
  vendorButtons.forEach(function (btn) {
    var val = btn.getAttribute("data-vendor") || "";
    var labelNode = btn.querySelector("span");
    vendorLabels[val] = labelNode ? labelNode.textContent.trim() : val;
    vendorCanonical[val.toLowerCase()] = val;
  });

  var severityButtons = Array.prototype.slice.call(severityPillsWrap.querySelectorAll("[data-severity]"));
  var defaultSevCounts = {};
  severityButtons.forEach(function (btn) {
    var countEl = btn.querySelector("[data-sev-pill-count]");
    if (countEl) {
      defaultSevCounts[countEl.getAttribute("data-sev-pill-count")] = countEl.textContent.trim();
    }
  });

  var state = {
    vendor: "",
    severity: "",
    q: "",
    page: 1,
    showAll: false,
  };

  var indexData = null;
  var indexPromise = null;
  var searchTimer = null;

  function cloneChildren(node) {
    var frag = document.createDocumentFragment();
    Array.prototype.slice.call(node.childNodes).forEach(function (child) {
      frag.appendChild(child.cloneNode(true));
    });
    return frag;
  }

  function resolveUrl(rel) {
    var clean = String(rel || "").replace(/^\/+/, "");
    return (siteUrl ? siteUrl + "/" : "/") + clean;
  }

  function isFiltered() {
    return Boolean(state.vendor || state.severity || state.q);
  }

  function loadIndex() {
    if (indexData) return Promise.resolve(indexData);
    if (indexPromise) return indexPromise;
    indexPromise = fetch(indexUrl, { credentials: "same-origin" })
      .then(function (res) {
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.json();
      })
      .then(function (data) {
        indexData = Array.isArray(data) ? data : [];
        indexData.forEach(function (item) {
          var parts = [
            item.advisory,
            item.title,
            item.vendor,
            item.product,
            item.cve,
            item.state,
            item.summary,
          ];
          if (Array.isArray(item.tags)) {
            item.tags.forEach(function (t) {
              parts.push(Array.isArray(t) ? t[0] : t);
            });
          }
          item._haystack = parts.join(" ").toLowerCase();
        });
        return indexData;
      })
      .catch(function (err) {
        indexPromise = null;
        throw err;
      });
    return indexPromise;
  }

  function updatePillStates() {
    vendorButtons.forEach(function (btn) {
      var active = (btn.getAttribute("data-vendor") || "") === state.vendor;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    severityButtons.forEach(function (btn) {
      var active = (btn.getAttribute("data-severity") || "") === state.severity;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
    resetBtn.hidden = !isFiltered();
  }

  function updateSeverityCounts(items) {
    if (!items) {
      severityButtons.forEach(function (btn) {
        var countEl = btn.querySelector("[data-sev-pill-count]");
        if (!countEl) return;
        var key = countEl.getAttribute("data-sev-pill-count");
        if (defaultSevCounts[key] !== undefined) {
          countEl.textContent = defaultSevCounts[key];
        }
        btn.classList.remove("is-empty");
      });
      return;
    }

    var counts = {
      all: items.length,
      critical: 0,
      high: 0,
      medium: 0,
      low: 0,
      info: 0,
      embargo: 0,
    };
    items.forEach(function (item) {
      if (item.embargo) {
        counts.embargo += 1;
      } else if (counts[item.sevClass] !== undefined) {
        counts[item.sevClass] += 1;
      } else {
        counts.info += 1;
      }
    });

    severityButtons.forEach(function (btn) {
      var countEl = btn.querySelector("[data-sev-pill-count]");
      if (!countEl) return;
      var key = countEl.getAttribute("data-sev-pill-count");
      var n = counts[key] || 0;
      countEl.textContent = String(n);
      btn.classList.toggle("is-empty", key !== "all" && n === 0 && (btn.getAttribute("data-severity") || "") !== state.severity);
    });
  }

  function syncUrl() {
    if (!window.history || !window.history.replaceState) return;
    var params = new URLSearchParams();
    if (state.vendor) params.set("vendor", state.vendor);
    if (state.severity) params.set("severity", state.severity);
    if (state.q) params.set("q", state.q);
    if (isFiltered() && state.showAll) {
      params.set("all", "1");
    } else if (isFiltered() && state.page > 1) {
      params.set("page", String(state.page));
    }
    var basePath = window.location.pathname;
    if (isFiltered()) {
      basePath = basePath.replace(/index\d+\.html$/, "");
    }
    var query = params.toString();
    var target = query ? basePath + "?" + query : basePath;
    if (target !== window.location.pathname + window.location.search) {
      window.history.replaceState(null, "", target);
    }
  }

  function makeEl(tag, className, text) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = text;
    return el;
  }

  function renderCard(item) {
    var li = makeEl("li", "advisory-row");

    var meta = makeEl("div", "advisory-meta");
    if (item.embargo) {
      meta.appendChild(makeEl("span", "badge sev-info", "EMBARGO"));
    } else {
      meta.appendChild(makeEl("span", "badge sev-" + (item.sevClass || "info"), (item.severity || "Info").toUpperCase()));
    }
    if (item.advisory) {
      meta.appendChild(makeEl("span", "state", item.advisory));
    }
    var time = makeEl("time", null, item.date);
    time.setAttribute("datetime", item.dateIso || item.date);
    meta.appendChild(time);
    if (item.state) {
      meta.appendChild(makeEl("span", "state", item.state));
    }
    li.appendChild(meta);

    var body = makeEl("div", "advisory-body");
    var h3 = makeEl("h3", "advisory-title");
    var link = makeEl("a", null, item.title);
    link.href = resolveUrl(item.url);
    h3.appendChild(link);
    body.appendChild(h3);

    if (item.summary) {
      body.appendChild(makeEl("p", "advisory-summary", item.summary));
    }

    var chips = makeEl("div", "chips");
    if (!item.embargo && item.cve) {
      chips.appendChild(makeEl("span", "chip chip-cve", item.cve));
    }
    if (item.vendor) {
      var vLabel = item.product ? item.vendor + " / " + item.product : item.vendor;
      var vBtn = makeEl("button", "chip chip-vendor", vLabel);
      vBtn.type = "button";
      vBtn.setAttribute("data-filter-vendor", item.vendor);
      chips.appendChild(vBtn);
    }
    if (!item.embargo && Array.isArray(item.tags)) {
      item.tags.forEach(function (t) {
        var name = Array.isArray(t) ? t[0] : String(t);
        var url = Array.isArray(t) ? t[1] : "";
        var a = makeEl("a", "chip", "#" + name);
        a.href = resolveUrl(url);
        chips.appendChild(a);
      });
    }
    body.appendChild(chips);
    li.appendChild(body);
    return li;
  }

  function renderEmptyRow(message) {
    var li = document.createElement("li");
    li.appendChild(makeEl("p", "empty", message));
    return li;
  }

  function renderList(listEl, items, emptyMessage) {
    listEl.textContent = "";
    if (!items.length) {
      listEl.appendChild(renderEmptyRow(emptyMessage));
      return;
    }
    var frag = document.createDocumentFragment();
    items.forEach(function (item) {
      frag.appendChild(renderCard(item));
    });
    listEl.appendChild(frag);
  }

  function restoreStatic() {
    disclosedList.textContent = "";
    disclosedList.appendChild(initialDisclosed.cloneNode(true));
    embargoedList.textContent = "";
    embargoedList.appendChild(initialEmbargoed.cloneNode(true));

    disclosedCol.hidden = false;
    embargoedCol.hidden = false;
    if (dividerEl) dividerEl.hidden = false;
    splitEl.classList.remove("is-single-col");

    if (disclosedStaticCount) disclosedStaticCount.hidden = false;
    if (embargoedStaticCount) embargoedStaticCount.hidden = false;
    if (disclosedFilteredCount) disclosedFilteredCount.hidden = true;
    if (embargoedFilteredCount) embargoedFilteredCount.hidden = true;

    if (staticPagination) staticPagination.hidden = false;
    if (explorerPagination) {
      explorerPagination.hidden = true;
      explorerPagination.textContent = "";
    }
    statusEl.hidden = true;
    statusEl.textContent = "";

    updateSeverityCounts(null);
    updatePillStates();
    syncUrl();
  }

  function renderPagination(totalPages, totalMatches) {
    explorerPagination.textContent = "";
    if (totalPages <= 1 && !state.showAll) {
      explorerPagination.hidden = true;
      return;
    }
    explorerPagination.hidden = false;

    if (!state.showAll) {
      if (state.page > 1) {
        var prevBtn = makeEl("button", "pagination-btn", "\u2190 Newer");
        prevBtn.type = "button";
        prevBtn.addEventListener("click", function () {
          state.page -= 1;
          applyFilters(true);
        });
        explorerPagination.appendChild(prevBtn);
      }
      explorerPagination.appendChild(makeEl("span", null, "Page " + state.page + " / " + totalPages));
      if (state.page < totalPages) {
        var nextBtn = makeEl("button", "pagination-btn", "Older \u2192");
        nextBtn.type = "button";
        nextBtn.addEventListener("click", function () {
          state.page += 1;
          applyFilters(true);
        });
        explorerPagination.appendChild(nextBtn);
      }
      var showAllBtn = makeEl("button", "pagination-btn pagination-toggle", "Show all " + totalMatches);
      showAllBtn.type = "button";
      showAllBtn.addEventListener("click", function () {
        state.showAll = true;
        state.page = 1;
        applyFilters(false);
      });
      explorerPagination.appendChild(showAllBtn);
    } else if (totalMatches > perPage) {
      explorerPagination.appendChild(makeEl("span", null, "Showing all " + totalMatches));
      var paginateBtn = makeEl("button", "pagination-btn pagination-toggle", "Paginate (" + perPage + " / page)");
      paginateBtn.type = "button";
      paginateBtn.addEventListener("click", function () {
        state.showAll = false;
        state.page = 1;
        applyFilters(true);
      });
      explorerPagination.appendChild(paginateBtn);
    }
  }

  function buildStatusText(shownCount, totalMatches) {
    var facets = [];
    if (state.vendor) {
      facets.push(vendorLabels[state.vendor] || state.vendor);
    }
    if (state.severity) {
      facets.push(state.severity === "embargo" ? "Under Embargo" : state.severity.toUpperCase());
    }
    var suffix = "";
    if (facets.length) {
      suffix += " for " + facets.join(" \u00b7 ");
    }
    if (state.q) {
      suffix += ' matching "' + state.q + '"';
    }
    if (totalMatches === 0) {
      return "No advisories found" + suffix + ".";
    }
    if (shownCount < totalMatches) {
      return "Showing " + shownCount + " of " + totalMatches + " advisories" + suffix + ".";
    }
    return "Showing " + totalMatches + (totalMatches === 1 ? " advisory" : " advisories") + suffix + ".";
  }

  function applyFilters(scrollToExplorer) {
    updatePillStates();
    if (!isFiltered()) {
      restoreStatic();
      return;
    }

    statusEl.hidden = false;
    if (!indexData) {
      statusEl.textContent = "Loading advisory index\u2026";
    }

    loadIndex()
      .then(function (all) {
        var qLower = state.q.trim().toLowerCase();
        var tokens = qLower ? qLower.split(/\s+/).filter(Boolean) : [];

        // First filter by vendor + search so severity pill counts reflect the selected vendor/query.
        var baseMatches = all.filter(function (item) {
          if (state.vendor && item.vendor !== state.vendor) return false;
          if (tokens.length) {
            for (var i = 0; i < tokens.length; i++) {
              if (item._haystack.indexOf(tokens[i]) === -1) return false;
            }
          }
          return true;
        });

        updateSeverityCounts(baseMatches);

        var matches = baseMatches.filter(function (item) {
          if (!state.severity) return true;
          if (state.severity === "embargo") return Boolean(item.embargo);
          if (item.embargo) return false;
          return item.sevClass === state.severity;
        });

        var disclosed = [];
        var embargoed = [];
        matches.forEach(function (item) {
          if (item.embargo) embargoed.push(item);
          else disclosed.push(item);
        });

        var totalPages = state.showAll
          ? 1
          : Math.max(
              1,
              Math.ceil(disclosed.length / perPage),
              Math.ceil(embargoed.length / perPage)
            );
        if (state.page > totalPages) state.page = totalPages;
        if (state.page < 1) state.page = 1;

        var start = state.showAll ? 0 : (state.page - 1) * perPage;
        var end = state.showAll ? matches.length : start + perPage;
        var disclosedSlice = disclosed.slice(start, end);
        var embargoedSlice = embargoed.slice(start, end);

        var showDisclosed = disclosed.length > 0 || embargoed.length === 0;
        var showEmbargoed = embargoed.length > 0;

        disclosedCol.hidden = !showDisclosed;
        embargoedCol.hidden = !showEmbargoed;
        if (dividerEl) dividerEl.hidden = !(showDisclosed && showEmbargoed);
        splitEl.classList.toggle("is-single-col", !(showDisclosed && showEmbargoed));

        if (disclosedStaticCount) disclosedStaticCount.hidden = true;
        if (embargoedStaticCount) embargoedStaticCount.hidden = true;
        if (disclosedFilteredCount) {
          disclosedFilteredCount.textContent = String(disclosed.length);
          disclosedFilteredCount.hidden = false;
        }
        if (embargoedFilteredCount) {
          embargoedFilteredCount.textContent = String(embargoed.length);
          embargoedFilteredCount.hidden = false;
        }

        renderList(disclosedList, disclosedSlice, "// No matching disclosed advisories.");
        renderList(embargoedList, embargoedSlice, "// No matching embargoed advisories.");

        if (staticPagination) staticPagination.hidden = true;
        renderPagination(totalPages, matches.length);

        var shownCount = disclosedSlice.length + embargoedSlice.length;
        statusEl.textContent = buildStatusText(shownCount, matches.length);
        statusEl.hidden = false;

        syncUrl();
        if (scrollToExplorer) {
          root.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      })
      .catch(function () {
        statusEl.hidden = false;
        statusEl.textContent = "Could not load the advisory index. Try reloading the page.";
      });
  }

  vendorPillsWrap.addEventListener("click", function (ev) {
    var btn = ev.target.closest("[data-vendor]");
    if (!btn) return;
    var nextVendor = btn.getAttribute("data-vendor") || "";
    state.vendor = state.vendor === nextVendor && nextVendor !== "" ? "" : nextVendor;
    state.page = 1;
    state.showAll = false;
    applyFilters(false);
  });

  severityPillsWrap.addEventListener("click", function (ev) {
    var btn = ev.target.closest("[data-severity]");
    if (!btn) return;
    var nextSev = btn.getAttribute("data-severity") || "";
    state.severity = state.severity === nextSev && nextSev !== "" ? "" : nextSev;
    state.page = 1;
    state.showAll = false;
    applyFilters(false);
  });

  searchInput.addEventListener("input", function () {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(function () {
      state.q = searchInput.value.trim();
      state.page = 1;
      state.showAll = false;
      applyFilters(false);
    }, 120);
  });

  resetBtn.addEventListener("click", function () {
    state.vendor = "";
    state.severity = "";
    state.q = "";
    state.page = 1;
    state.showAll = false;
    searchInput.value = "";
    restoreStatic();
  });

  // Clicking a vendor chip on any card filters by that vendor.
  splitEl.addEventListener("click", function (ev) {
    var btn = ev.target.closest("[data-filter-vendor]");
    if (!btn) return;
    var vendor = btn.getAttribute("data-filter-vendor") || "";
    if (!vendor) return;
    state.vendor = vendorCanonical[vendor.toLowerCase()] || vendor;
    state.page = 1;
    state.showAll = false;
    applyFilters(true);
  });

  // Clicking the hero stat blocks jumps to All / Critical / High.
  Array.prototype.slice.call(document.querySelectorAll("[data-hero-filter]")).forEach(function (el) {
    function activate() {
      var target = el.getAttribute("data-hero-filter");
      state.vendor = "";
      state.q = "";
      searchInput.value = "";
      state.page = 1;
      state.showAll = false;
      state.severity = target === "all" ? "" : target;
      applyFilters(true);
    }
    el.addEventListener("click", activate);
    el.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        activate();
      }
    });
  });

  // Restore filter state from URL query string on initial load.
  (function initFromUrl() {
    var params = new URLSearchParams(window.location.search);
    var vParam = params.get("vendor");
    var sParam = params.get("severity");
    var qParam = params.get("q");
    var pParam = parseInt(params.get("page"), 10);
    var allParam = params.get("all");

    if (vParam) {
      var canonical = vendorCanonical[vParam.trim().toLowerCase()];
      if (canonical) state.vendor = canonical;
    }
    if (sParam) {
      var normSev = sParam.trim().toLowerCase();
      var validSev = severityButtons.some(function (b) {
        return (b.getAttribute("data-severity") || "") === normSev;
      });
      if (validSev) state.severity = normSev;
    }
    if (qParam) {
      state.q = qParam.trim();
      searchInput.value = state.q;
    }
    if (allParam === "1") {
      state.showAll = true;
    } else if (pParam && pParam > 1) {
      state.page = pParam;
    }

    if (isFiltered()) {
      applyFilters(false);
    }
  })();
})();

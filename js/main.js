(function () {
  "use strict";

  var toggle = document.querySelector(".nav-toggle");
  var nav = document.getElementById("site-nav");
  var megaToggle = document.querySelector(".nav-mega-toggle");
  var mega = document.getElementById("nav-categories");
  var header = document.querySelector(".site-header");

  function closeMega() {
    if (!megaToggle || !mega) return;
    megaToggle.setAttribute("aria-expanded", "false");
    mega.hidden = true;
    mega.classList.remove("is-open");
  }

  function openMega() {
    if (!megaToggle || !mega) return;
    megaToggle.setAttribute("aria-expanded", "true");
    mega.hidden = false;
    mega.classList.add("is-open");
  }

  function isMegaOpen() {
    return !!(megaToggle && megaToggle.getAttribute("aria-expanded") === "true");
  }

  function closeMobileNav() {
    if (!toggle || !nav) return;
    toggle.setAttribute("aria-expanded", "false");
    nav.classList.remove("is-open");
  }

  function isMobileNavOpen() {
    return !!(toggle && toggle.getAttribute("aria-expanded") === "true");
  }

  if (toggle && nav) {
    toggle.addEventListener("click", function (event) {
      event.stopPropagation();
      var open = toggle.getAttribute("aria-expanded") === "true";
      toggle.setAttribute("aria-expanded", open ? "false" : "true");
      nav.classList.toggle("is-open", !open);
      if (open) closeMega();
    });
  }

  if (megaToggle && mega) {
    megaToggle.addEventListener("click", function (event) {
      event.preventDefault();
      event.stopPropagation();
      if (isMegaOpen()) {
        closeMega();
      } else {
        openMega();
      }
    });

    mega.addEventListener("click", function (event) {
      var link = event.target.closest("a");
      if (link) {
        closeMega();
        closeMobileNav();
      }
    });

    document.addEventListener(
      "pointerdown",
      function (event) {
        if (!isMegaOpen()) return;
        if (header && header.contains(event.target)) {
          /* Clicks on Categories toggle are handled separately; other header
             chrome (logo, Guides, etc.) should close the mega. */
          if (megaToggle.contains(event.target) || mega.contains(event.target)) {
            return;
          }
        }
        closeMega();
      },
      true
    );
  }

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;

    if (isMegaOpen()) {
      closeMega();
      if (megaToggle) megaToggle.focus();
      return;
    }

    if (isMobileNavOpen()) {
      closeMobileNav();
      if (toggle) toggle.focus();
    }
  });

  var path = window.location.pathname.replace(/\/+$/, "") || "/";
  document.querySelectorAll(".site-nav a[href], .nav-mega a[href]").forEach(function (link) {
    var href = link.getAttribute("href");
    if (!href || href === "#") return;
    try {
      var resolved = new URL(href, window.location.href).pathname.replace(/\/+$/, "");
      if (resolved === path) {
        link.setAttribute("aria-current", "page");
      }
    } catch (err) {
      /* ignore malformed hrefs */
    }
  });

  var form = document.getElementById("contact-form");
  if (form) {
    var loaded = Date.now();
    var tsField = document.getElementById("form_ts");
    var elField = document.getElementById("form_elapsed");
    if (tsField) tsField.value = String(loaded);
    form.addEventListener("submit", function () {
      if (elField) elField.value = String(Date.now() - loaded);
    });
    if (/[?&]error=1(&|$)/.test(window.location.search)) {
      var alertBox = document.getElementById("contact-error");
      if (alertBox) {
        alertBox.hidden = false;
        alertBox.setAttribute("tabindex", "-1");
        alertBox.focus();
      }
    }
  }

  document.addEventListener('click', function (e) {
    var btn = e.target.closest && e.target.closest('.yt-facade-btn');
    if (!btn) return;
    var box = btn.parentElement, id = box.getAttribute('data-videoid');
    if (!/^[A-Za-z0-9_-]{11}$/.test(id)) return;
    var f = document.createElement('iframe');
    f.src = 'https://www.youtube-nocookie.com/embed/' + id + '?autoplay=1&rel=0';
    f.title = box.getAttribute('data-title') || 'YouTube video';
    f.allow = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share';
    f.referrerPolicy = 'strict-origin-when-cross-origin';
    f.allowFullscreen = true;
    box.replaceChildren(f);
  });

  /* ---------- Instant Client-Side Search ---------- */
  var scriptEl = document.querySelector('script[src*="js/main.js"]');
  var siteBase = "";
  if (scriptEl) {
    var srcAttr = scriptEl.getAttribute("src") || "";
    var idx = srcAttr.indexOf("js/main.js");
    if (idx !== -1) siteBase = srcAttr.slice(0, idx);
  }

  var searchIndexPromise = null;
  function loadSearchIndex() {
    if (!searchIndexPromise) {
      searchIndexPromise = fetch(siteBase + "data/search-index.json")
        .then(function (r) {
          if (!r.ok) throw new Error("HTTP " + r.status);
          return r.json();
        })
        .then(function (items) {
          return items.map(function (it) {
            return {
              t: it.t || "",
              u: it.u || "",
              c: it.c || "",
              d: it.d || "",
              p: it.p || 1,
              tl: (it.t || "").toLowerCase(),
              cl: (it.c || "").toLowerCase(),
              dl: (it.d || "").toLowerCase(),
              ul: (it.u || "").toLowerCase()
            };
          });
        })
        .catch(function () {
          searchIndexPromise = null;
          return [];
        });
    }
    return searchIndexPromise;
  }

  function runQuery(items, raw) {
    var q = raw.trim().toLowerCase();
    if (!q) return [];
    var terms = q.split(/\s+/).filter(Boolean);
    var scored = [];
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      var score = 0;
      var matchedAll = true;
      for (var j = 0; j < terms.length; j++) {
        var w = terms[j];
        var inTitle = it.tl.indexOf(w) !== -1;
        var inCat = it.cl.indexOf(w) !== -1;
        var inUrl = it.ul.indexOf(w) !== -1;
        var inDesc = it.dl.indexOf(w) !== -1;
        if (!inTitle && !inCat && !inUrl && !inDesc) {
          matchedAll = false;
          break;
        }
        if (inTitle) score += 12;
        if (it.tl.indexOf(w) === 0) score += 8;
        if (inUrl) score += 5;
        if (inCat) score += 4;
        if (inDesc) score += 2;
      }
      if (!matchedAll) continue;
      if (it.tl.indexOf(q) !== -1) score += 20;
      score += (it.p || 1) * 4;
      scored.push({ item: it, score: score });
    }
    scored.sort(function (a, b) {
      return b.score - a.score || a.item.t.length - b.item.t.length;
    });
    return scored.slice(0, 12).map(function (x) {
      return x.item;
    });
  }

  function bindSearchWidget(rootEl) {
    var input = rootEl.querySelector(".site-search-input");
    var clearBtn = rootEl.querySelector(".site-search-clear");
    var resultsBox = rootEl.querySelector(".site-search-results");
    var statusEl = rootEl.querySelector(".site-search-status");
    var listEl = rootEl.querySelector(".site-search-list");
    if (!input || !resultsBox || !listEl) return;

    var activeIndex = -1;

    function setActive(idx) {
      var links = listEl.querySelectorAll("a");
      for (var i = 0; i < links.length; i++) {
        links[i].classList.toggle("is-active", i === idx);
      }
      activeIndex = idx;
      if (idx >= 0 && links[idx]) {
        links[idx].scrollIntoView({ block: "nearest" });
      }
    }

    function render(query) {
      var trimmed = query.trim();
      if (clearBtn) clearBtn.hidden = !trimmed;
      if (!trimmed) {
        resultsBox.hidden = true;
        listEl.replaceChildren();
        activeIndex = -1;
        return;
      }
      resultsBox.hidden = false;
      if (statusEl) statusEl.textContent = "Searching…";
      loadSearchIndex().then(function (items) {
        if (input.value.trim() !== trimmed) return;
        var hits = runQuery(items, trimmed);
        listEl.replaceChildren();
        activeIndex = -1;
        if (!hits.length) {
          if (statusEl) {
            statusEl.textContent = 'No guides matched "' + trimmed + '". Try shorter keywords like TFSA, Costco, Hydro, or Rogers.';
          }
          return;
        }
        if (statusEl) {
          statusEl.textContent = "Showing top " + hits.length + " result" + (hits.length === 1 ? "" : "s") + ' for "' + trimmed + '"';
        }
        var frag = document.createDocumentFragment();
        hits.forEach(function (it) {
          var li = document.createElement("li");
          var a = document.createElement("a");
          a.href = siteBase + it.u;

          var titleSpan = document.createElement("span");
          titleSpan.className = "site-search-title";
          titleSpan.textContent = it.t;

          var metaSpan = document.createElement("span");
          metaSpan.className = "site-search-meta";
          metaSpan.textContent = it.c;

          a.appendChild(titleSpan);
          a.appendChild(metaSpan);
          if (it.d) {
            var descSpan = document.createElement("span");
            descSpan.className = "site-search-desc";
            descSpan.textContent = it.d;
            a.appendChild(descSpan);
          }
          li.appendChild(a);
          frag.appendChild(li);
        });
        listEl.appendChild(frag);
      });
    }

    input.addEventListener("focus", function () {
      loadSearchIndex();
    });

    input.addEventListener("input", function () {
      render(input.value);
    });

    input.addEventListener("keydown", function (e) {
      var links = listEl.querySelectorAll("a");
      if (!links.length) return;
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setActive((activeIndex + 1) % links.length);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActive((activeIndex - 1 + links.length) % links.length);
      } else if (e.key === "Enter" && activeIndex >= 0 && links[activeIndex]) {
        e.preventDefault();
        window.location.href = links[activeIndex].href;
      }
    });

    if (clearBtn) {
      clearBtn.addEventListener("click", function () {
        input.value = "";
        render("");
        input.focus();
      });
    }

    rootEl.querySelectorAll(".site-search-chip").forEach(function (chip) {
      chip.addEventListener("click", function () {
        input.value = chip.getAttribute("data-query") || chip.textContent || "";
        render(input.value);
        input.focus();
      });
    });

    return { input: input, render: render };
  }

  document.querySelectorAll("[data-site-search]").forEach(function (el) {
    bindSearchWidget(el);
  });

  /* Inject global Search trigger in header + modal across all pages */
  var navList = document.querySelector("#site-nav ul");
  if (navList) {
    var searchLi = document.createElement("li");
    var triggerBtn = document.createElement("button");
    triggerBtn.type = "button";
    triggerBtn.className = "nav-search-btn";
    triggerBtn.setAttribute("aria-label", "Search guides and tools");
    triggerBtn.innerHTML =
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>' +
      '<span>Search</span><kbd class="nav-search-kbd">/</kbd>';
    searchLi.appendChild(triggerBtn);
    navList.appendChild(searchLi);

    var modal = document.createElement("div");
    modal.className = "search-modal";
    modal.id = "site-search-modal";
    modal.hidden = true;
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");
    modal.setAttribute("aria-labelledby", "search-modal-title");
    modal.innerHTML =
      '<div class="search-modal-dialog">' +
        '<div class="search-modal-head">' +
          '<p class="search-modal-title" id="search-modal-title">Search 1,100+ Canadian savings guides &amp; tools</p>' +
          '<button type="button" class="search-modal-close" aria-label="Close search">Esc</button>' +
        '</div>' +
        '<div class="site-search-box">' +
          '<div class="site-search-field">' +
            '<svg class="site-search-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>' +
            '<input type="search" class="site-search-input" placeholder="Try TFSA 2027, Costco, Hydro, Rogers, RESP..." autocomplete="off" aria-label="Search guides and tools">' +
            '<button type="button" class="site-search-clear" aria-label="Clear search" hidden>&times;</button>' +
          '</div>' +
          '<div class="site-search-chips"><span>Popular:</span>' +
            '<button type="button" class="site-search-chip" data-query="TFSA 2027">TFSA 2027</button>' +
            '<button type="button" class="site-search-chip" data-query="Grocery Price Tracker">Grocery Tracker</button>' +
            '<button type="button" class="site-search-chip" data-query="Costco">Costco</button>' +
            '<button type="button" class="site-search-chip" data-query="Hydro">Hydro</button>' +
            '<button type="button" class="site-search-chip" data-query="RESP">RESP</button>' +
          '</div>' +
          '<div class="site-search-results" hidden>' +
            '<p class="site-search-status" aria-live="polite"></p>' +
            '<ul class="site-search-list"></ul>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(modal);

    var modalWidget = bindSearchWidget(modal);
    var closeBtn = modal.querySelector(".search-modal-close");

    function openSearchModal() {
      closeMega();
      closeMobileNav();
      modal.hidden = false;
      loadSearchIndex();
      if (modalWidget && modalWidget.input) {
        modalWidget.input.focus();
        modalWidget.input.select();
      }
    }

    function closeSearchModal() {
      if (modal.hidden) return;
      modal.hidden = true;
      triggerBtn.focus();
    }

    triggerBtn.addEventListener("click", openSearchModal);
    if (closeBtn) closeBtn.addEventListener("click", closeSearchModal);
    modal.addEventListener("click", function (e) {
      if (e.target === modal) closeSearchModal();
    });

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !modal.hidden) {
        closeSearchModal();
        return;
      }
      var tag = (e.target && e.target.tagName || "").toLowerCase();
      var typing = tag === "input" || tag === "textarea" || tag === "select" || (e.target && e.target.isContentEditable);
      if ((e.key === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey && !e.altKey)) {
        e.preventDefault();
        openSearchModal();
      }
    });
  }

  /* Embeddable calculator mode (?embed=1) + one-click embed snippet copy */
  try {
    var embedParams = new URLSearchParams(window.location.search);
    if (embedParams.get("embed") === "1") {
      document.body.classList.add("is-embed");
    }
  } catch (e) {}

  document.querySelectorAll(".calc-embed-copy").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var box = btn.closest(".calc-embed-box");
      var ta = box && box.querySelector(".calc-embed-code");
      var msg = box && box.querySelector(".calc-embed-msg");
      if (!ta) return;
      function done(text) {
        if (msg) {
          msg.textContent = text;
          setTimeout(function () { msg.textContent = ""; }, 2600);
        }
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(ta.value).then(function () {
          done("Embed code copied!");
        }).catch(function () {
          ta.focus(); ta.select(); done("Select and copy the snippet.");
        });
      } else {
        ta.focus(); ta.select(); done("Select and copy the snippet.");
      }
    });
  });

})();


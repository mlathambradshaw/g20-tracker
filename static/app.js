(function () {
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = (id) => document.getElementById(id);
  const D = JSON.parse($("g20-data").textContent);
  const PAGE = 8;
  const F = { theme: "", track: "", group: "", sector: "", status: "", person: "" };
  let shown = PAGE;

  const themeName = Object.fromEntries(D.themes.map((t) => [t.id, t.name]));
  const sectorName = Object.fromEntries(D.sectors.map((s) => [s.id, s.name]));
  const trackName = Object.fromEntries(D.tracks.map((t) => [t.id, t.name]));
  const IMPACTS = ["opportunity", "risk", "mixed"];

  // ── Helpers ──────────────────────────────────────────────────────────────
  function esc(s) {
    return s == null
      ? ""
      : String(s)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;")
          .replace(/'/g, "&#39;");
  }
  function fmtDate(s) {
    if (!s) return "";
    const d = new Date(s);
    return isNaN(d) ? "" : d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
  }
  function cap(s) {
    return s ? s[0].toUpperCase() + s.slice(1) : "";
  }
  function plural(n, word) {
    return n + " " + word + (n === 1 ? "" : "s");
  }
  const WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve"];
  function word(n) {
    return n >= 0 && n < WORDS.length ? WORDS[n] : String(n);
  }
  function segments(counts, keys, total) {
    return keys
      .filter((k) => counts[k])
      .map((k) => `<i class="seg-${k}" style="width:${(100 * counts[k]) / total}%"></i>`)
      .join("");
  }
  function tally(items, keyFn, keys) {
    const c = Object.fromEntries(keys.map((k) => [k, 0]));
    items.forEach((i) => {
      const k = keyFn(i);
      if (k in c) c[k]++;
    });
    return c;
  }

  // ── Scroll progress and section nav ──────────────────────────────────────
  const progress = document.querySelector(".progress > span");
  const sections = [...document.querySelectorAll("main section[id]")];
  const links = [...document.querySelectorAll(".chapter-nav a[href^='#']")];
  function onScroll() {
    const height = document.documentElement.scrollHeight - window.innerHeight;
    const ratio = height > 0 ? window.scrollY / height : 0;
    if (progress) progress.style.width = Math.min(100, ratio * 100) + "%";
    let current = sections[0];
    sections.forEach((s) => {
      if (s.getBoundingClientRect().top <= 130) current = s;
    });
    links.forEach((a) => {
      if (current && a.getAttribute("href") === "#" + current.id) a.setAttribute("aria-current", "true");
      else a.removeAttribute("aria-current");
    });
  }
  window.addEventListener("scroll", onScroll, { passive: true });

  // ── Hero ─────────────────────────────────────────────────────────────────
  function countTo(el, target) {
    if (reduced || !target) {
      el.textContent = target.toLocaleString("en-GB");
      return;
    }
    const start = performance.now();
    const duration = 1300;
    function frame(now) {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      el.textContent = Math.round(target * eased).toLocaleString("en-GB");
      if (t < 1) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }
  function hero() {
    const devs = D.developments;
    const days = Math.ceil((new Date(D.summit_date + "T00:00:00Z") - Date.now()) / 86400000);
    if (days > 0) countTo($("stat-days"), days);
    else if (days > -2) {
      $("stat-days").textContent = "Now";
      $("stat-days-label").textContent = "The Manchester summit is under way";
    } else {
      $("stat-days").textContent = "Done";
      $("stat-days-label").textContent = "The Manchester summit has concluded";
    }
    const say = devs.filter((d) => d.engagement).length;
    countTo($("stat-total"), devs.length);
    countTo($("stat-agreed"), devs.filter((d) => d.status === "agreed").length);
    countTo($("stat-say"), say);
    if (say === 1) $("stat-say-label").textContent = "live way for businesses to have their say";
    if (D.meta.last_run) {
      $("byline").textContent = "A policy monitor by Bradshaw Advisory. Updated " + fmtDate(D.meta.last_run) + ".";
    }
  }

  // ── Overview: phases ─────────────────────────────────────────────────────
  function phases() {
    const today = new Date().toISOString().slice(0, 10);
    let cur = 0;
    D.phases.forEach((p, i) => {
      if (p.start <= today) cur = i;
    });
    $("phases").innerHTML = D.phases
      .map(
        (p, i) => `
        <article class="channel ${i < cur ? "done" : ""} ${i === cur ? "now" : ""}">
          <span>${esc(p.when)}</span>
          ${i === cur ? '<span class="tag here">We are here</span>' : ""}
          <h3>${esc(p.label)}</h3>
          <p>${esc(p.detail)}</p>
        </article>`
      )
      .join("");
  }

  // ── Filters ──────────────────────────────────────────────────────────────
  function matches(d) {
    if (F.theme && !(d.themes || []).includes(F.theme)) return false;
    if (F.track && d.track !== F.track) return false;
    if (F.group && d.group !== F.group) return false;
    if (F.sector && !(d.sectors || []).some((s) => s.id === F.sector)) return false;
    if (F.status && d.status !== F.status) return false;
    if (F.person && !(d.stakeholders || []).includes(F.person)) return false;
    return true;
  }
  function setF(patch, scroll) {
    Object.assign(F, patch);
    shown = PAGE;
    $("f-theme").value = F.theme;
    $("f-track").value = F.track;
    $("f-sector").value = F.sector;
    $("f-status").value = F.status;
    themes(false);
    sectors();
    devs();
    if (scroll) $("developments").scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "start" });
  }
  function selects() {
    const opt = (v, l) => `<option value="${esc(v)}">${esc(l)}</option>`;
    $("f-theme").innerHTML = opt("", "All themes") + D.themes.map((t) => opt(t.id, t.name)).join("");
    $("f-track").innerHTML = opt("", "All tracks") + D.tracks.map((t) => opt(t.id, t.name)).join("");
    $("f-sector").innerHTML = opt("", "All sectors") + D.sectors.map((s) => opt(s.id, s.name)).join("");
    $("f-status").innerHTML = opt("", "Any status") + D.status_levels.map((s) => opt(s, cap(s))).join("");
    $("f-theme").onchange = (e) => setF({ theme: e.target.value }, false);
    $("f-track").onchange = (e) => setF({ track: e.target.value, group: "" }, false);
    $("f-sector").onchange = (e) => setF({ sector: e.target.value }, false);
    $("f-status").onchange = (e) => setF({ status: e.target.value }, false);
    $("more-btn").onclick = () => {
      shown += PAGE;
      devs();
    };
    $("clear-filters").onclick = () => setF({ theme: "", track: "", group: "", sector: "", status: "", person: "" }, false);
  }

  // ── Themes ───────────────────────────────────────────────────────────────
  function themes(animate) {
    const priorities = D.themes.filter((t) => t.priority).length;
    $("themes-title").textContent =
      word(D.themes.length) + " themes." + (priorities ? " " + word(priorities) + " UK priorities." : "");
    const rows = D.themes.map((t) => {
      const items = D.developments.filter((d) => (d.themes || []).includes(t.id));
      return { t, total: items.length, counts: tally(items, (d) => d.status, D.status_levels) };
    });
    const max = Math.max(1, ...rows.map((r) => r.total));
    $("theme-bars").innerHTML = rows
      .map(
        ({ t, total, counts }) => `
        <li><button type="button" data-id="${esc(t.id)}" aria-pressed="${F.theme === t.id}" title="${esc(t.description)}">
          <span class="name">${esc(t.name)}${t.priority ? "<em>UK priority</em>" : ""}</span>
          <span class="meter"><span class="fill ${animate ? "" : "in"}" style="--w:${(100 * total) / max}%">${segments(
          counts,
          D.status_levels,
          total || 1
        )}</span></span>
          <b>${total}</b>
        </button></li>`
      )
      .join("");
    $("theme-bars")
      .querySelectorAll("button")
      .forEach((b) => {
        b.onclick = () => setF({ theme: F.theme === b.dataset.id ? "" : b.dataset.id }, true);
      });
    if (animate) revealBars();
  }
  function revealBars() {
    const fills = [...document.querySelectorAll(".bars .fill")];
    if ("IntersectionObserver" in window && !reduced) {
      const io = new IntersectionObserver(
        (entries) => {
          entries.forEach((e) => {
            if (!e.isIntersecting) return;
            e.target.classList.add("in");
            io.unobserve(e.target);
          });
        },
        { threshold: 0.3 }
      );
      fills.forEach((el) => io.observe(el));
    } else {
      fills.forEach((el) => el.classList.add("in"));
    }
  }

  // ── Sectors ──────────────────────────────────────────────────────────────
  function sectors() {
    $("sector-grid").innerHTML = D.sectors
      .map((sec) => {
        const hits = D.developments.map((d) => (d.sectors || []).find((s) => s.id === sec.id)).filter(Boolean);
        const c = tally(hits, (h) => h.impact, IMPACTS);
        const pills = IMPACTS.filter((k) => c[k])
          .map((k) => `<span class="tag ${k}">${c[k]} ${k}</span>`)
          .join("");
        return `
        <button type="button" class="sector${hits.length ? "" : " none"}" data-id="${esc(sec.id)}" aria-pressed="${F.sector === sec.id}"${hits.length ? "" : " disabled"}>
          <h3>${esc(sec.name)}</h3>
          <span class="num">${hits.length}</span>
          <p>${hits.length === 1 ? "development" : hits.length ? "developments" : "developments so far"}</p>
          <span class="split">${segments(c, IMPACTS, hits.length || 1)}</span>
          <span class="substats">${pills}</span>
        </button>`;
      })
      .join("");
    $("sector-grid")
      .querySelectorAll(".sector")
      .forEach((b) => {
        b.onclick = () => setF({ sector: F.sector === b.dataset.id ? "" : b.dataset.id }, true);
      });
  }

  // ── Developments ─────────────────────────────────────────────────────────
  function card(d) {
    const where = [trackName[d.track], d.group].filter(Boolean).join(" › ");
    const sec = F.sector ? (d.sectors || []).find((s) => s.id === F.sector) : null;
    const others = (d.sectors || []).filter((s) => !sec || s.id !== sec.id);
    const srcs = [{ source: d.source, url: d.url }].concat(d.more_sources || []);
    return `
      <article class="dev">
        <span class="mini-kicker">${esc(fmtDate(d.date))}${where ? " · " + esc(where) : ""}</span>
        <h3>${esc(d.headline)}</h3>
        <p class="summary">${esc(d.summary)}</p>
        ${
          sec
            ? `<p class="callout ${sec.impact}"><span class="tag ${sec.impact}">${cap(sec.impact)}</span><strong>${esc(
                sectorName[sec.id]
              )}.</strong> ${esc(sec.note)}</p>`
            : ""
        }
        ${
          d.engagement
            ? `<p class="callout say"><span class="tag say">Have your say</span>${esc(d.engagement_note)}</p>`
            : ""
        }
        <div class="tags">
          <span class="tag ${esc(d.status)}">${cap(d.status)}</span>
          ${(d.themes || []).map((t) => `<span class="tag theme">${esc(themeName[t] || t)}</span>`).join("")}
        </div>
        ${
          others.length
            ? `<div class="tags"><span class="label">Sectors</span>${others
                .map((s) => `<span class="tag ${s.impact}" title="${esc(cap(s.impact) + ": " + s.note)}">${esc(sectorName[s.id] || s.id)}</span>`)
                .join("")}</div>`
            : ""
        }
        <p class="sources">${srcs
          .map((s) => `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.source)} ↗</a>`)
          .join(" · ")}</p>
      </article>`;
  }
  function devs() {
    const list = D.developments.filter(matches);
    const bits = [];
    if (F.theme) bits.push(themeName[F.theme]);
    if (F.track) bits.push(trackName[F.track] + (F.group ? " › " + F.group : ""));
    if (F.sector) bits.push(sectorName[F.sector]);
    if (F.status) bits.push(cap(F.status));
    if (F.person) bits.push(F.person);
    $("developments-title").textContent = bits.length ? "Developments." : "Latest developments.";
    $("dev-count").textContent = list.length;
    $("dev-label").innerHTML =
      (list.length === 1 ? "development" : "developments") +
      (bits.length ? " for <strong>" + esc(bits.join(" · ")) + "</strong>" : " in all");
    $("clear-filters").hidden = !bits.length;
    $("dev-list").innerHTML = list.length
      ? list.slice(0, shown).map(card).join("")
      : `<p class="empty">${
          D.developments.length
            ? "Nothing recorded for this selection yet."
            : "No developments recorded yet. The first scan may still be running. Check back in a few minutes."
        }</p>`;
    $("more-btn").hidden = list.length <= shown;
    if (list.length > shown) $("more-btn").textContent = "Show more (" + (list.length - shown) + " remaining)";
  }

  // ── Structure ────────────────────────────────────────────────────────────
  function tracks() {
    $("tracks-note").textContent = D.tracks_confirmed ? "" : D.tracks_note || "";
    $("tracks-note").hidden = !$("tracks-note").textContent;
    $("track-grid").innerHTML = D.tracks
      .map((t) => {
        const items = D.developments.filter((d) => d.track === t.id);
        const chips = t.groups
          .map((g) => {
            const n = items.filter((d) => d.group === g).length;
            return n
              ? `<button type="button" class="chip" data-track="${esc(t.id)}" data-group="${esc(g)}">${esc(g)} · ${n}</button>`
              : `<span class="chip">${esc(g)}</span>`;
          })
          .join("");
        return `
        <article class="track">
          <span class="mini-kicker">${plural(items.length, "development")}</span>
          <h3>${esc(t.name)}</h3>
          <p>${esc(t.description)}</p>
          ${chips ? `<div class="chips">${chips}</div>` : ""}
          ${items.length ? `<button type="button" class="textlink" data-track="${esc(t.id)}">See all ${items.length} →</button>` : ""}
        </article>`;
      })
      .join("");
    $("track-grid")
      .querySelectorAll("button.textlink")
      .forEach((b) => {
        b.onclick = () => setF({ track: b.dataset.track, group: "" }, true);
      });
    $("track-grid")
      .querySelectorAll("button.chip")
      .forEach((b) => {
        b.onclick = () => setF({ track: b.dataset.track, group: b.dataset.group }, true);
      });
  }

  // ── People and dates ─────────────────────────────────────────────────────
  function people() {
    $("people-grid").innerHTML = D.stakeholders
      .map(
        (p) => `
        <article class="person">
          <h3>${esc(p.name)}</h3>
          <span class="mini-kicker">${esc(p.role)}</span>
          <p>${esc(p.why)}</p>
          <div class="foot">
            ${
              p.mentions
                ? `<button type="button" class="textlink" data-person="${esc(p.name)}">${plural(p.mentions, "development")} →</button>`
                : "<span>No developments yet</span>"
            }
            ${p.source_url ? `<a href="${esc(p.source_url)}" target="_blank" rel="noopener">Source ↗</a>` : ""}
          </div>
        </article>`
      )
      .join("");
    $("people-grid")
      .querySelectorAll("[data-person]")
      .forEach((b) => {
        b.onclick = () => setF({ person: b.dataset.person }, true);
      });
  }
  function dates() {
    $("date-list").innerHTML = D.key_dates
      .map(
        (d) => `
        <div class="date-row">
          <div class="when">${esc(d.label)}${d.status === "expected" ? '<span class="tag">Expected</span>' : ""}</div>
          <div>
            <h3>${
              d.source_url ? `<a href="${esc(d.source_url)}" target="_blank" rel="noopener">${esc(d.title)} ↗</a>` : esc(d.title)
            }</h3>
            <p>${esc(d.detail)}</p>
          </div>
        </div>`
      )
      .join("");
  }

  hero();
  phases();
  selects();
  themes(true);
  sectors();
  devs();
  tracks();
  people();
  dates();
  onScroll();
})();

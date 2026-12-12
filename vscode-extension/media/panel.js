// Webview script: renders passages and the streamed answer (markdown + KaTeX).
(function () {
  const vscode = acquireVsCodeApi();
  const $ = (id) => document.getElementById(id);
  // piece: the code that the passages are for, aim: what it is called, linked: the passages it is linked to already
  let state = vscode.getState() || { results: [], answer: "", status: "", notes: [], query: "", stage: "", piece: null, aim: "", linked: [] };
  let pending = false;

  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  // Marker's LaTeX for boxed pseudo-code sometimes closes environments in the wrong order
  // (\begin{cases} ... \end{aligned}). Close each one in order, as a second try when KaTeX fails.
  function closeEnvs(tex) {
    const open = [];
    let out = tex.replace(/\\(begin|end)\{([A-Za-z*]+)\}/g, (m, kind, env) => {
      if (kind === "begin") {
        open.push(env);
        return m;
      }
      return open.length ? `\\end{${open.pop()}}` : "";
    });
    while (open.length) out += ` \\end{${open.pop()}}`;
    return out;
  }

  // The explainer must copy equations verbatim from the passages, so an equation in the answer that is
  // not in them is marked. Only relations count (a lone symbol like <m^2> is not a claim), and spacing,
  // braces, \left, \rm and similar formatting differences are ignored.
  const RELATION = /=|<|>|\\(?:le|ge|leq|geq|neq|ne|approx|simeq|sim|propto|equiv|leftarrow|gets|to|rightarrow)(?![a-zA-Z])/;
  const normTex = (t) => t
    .replace(/\\(?:left|right|displaystyle|textstyle|rm|mathrm|text|mathit|operatorname)(?![a-zA-Z])/g, "")
    .replace(/\\(?:,|;|:|!|quad|qquad)/g, "")
    .replace(/\\widehat(?![a-zA-Z])/g, "\\hat")
    .replace(/\\[dt]frac(?![a-zA-Z])/g, "\\frac")
    .replace(/[{}\s]/g, "");

  // Take maths out, escape the rest, run markdown, turn [n] into links outside code, put rendered maths back.
  // sources: the passages' text through normTex, to mark unverified equations (answers only).
  function render(src, withCites, sources) {
    const math = [];
    const keep = (tex, display, fenced = false) => {
      math.push([tex, display, fenced]);
      return `@@MATH${math.length - 1}@@`;
    };
    let s = src
      // Marker stores some pseudo-code (algorithm boxes) as LaTeX inside a code fence: typeset it.
      .replace(/```[a-z]*[ \t]*\n\s*(\\begin\{[\s\S]+?)\s*```/g, (_, t) => keep(t, true, true))
      .replace(/\$\$([\s\S]+?)\$\$/g, (_, t) => keep(t, true))
      .replace(/\\\[([\s\S]+?)\\\]/g, (_, t) => keep(t, true))
      .replace(/\\\(([\s\S]+?)\\\)/g, (_, t) => keep(t, false))
      .replace(/(^|[^\\$])\$([^$\n]+?)\$/g, (_, pre, t) => pre + keep(t, false));
    let html = marked.parse(esc(s), { breaks: false, gfm: true });
    // esc() has already escaped < > &, and marked escapes code spans and blocks again, so `a < b`
    // showed as "a &lt; b". Undo the second escape inside code.
    html = html.replace(/<code([^>]*)>([\s\S]*?)<\/code>/g,
      (_, attrs, body) => `<code${attrs}>${body.replace(/&amp;(lt|gt|amp);/g, "&$1;")}</code>`);
    if (withCites) {
      html = html.replace(/(<code[^>]*>[\s\S]*?<\/code>)|\[(\d{1,2})\]/g,
        (m, code, n) => code || `<a class="cite" data-n="${n}">[${n}]</a>`);
    }
    html = html.replace(/@@MATH(\d+)@@/g, (_, i) => {
      const [tex, display, fenced] = math[+i];
      const out = typeset(tex, display, fenced);
      if (sources === undefined || fenced || !RELATION.test(tex) || sources.includes(normTex(tex))) return out;
      return `<span class="unverified${display ? " block" : ""}" data-unverified
        title="Not found in the passages: check it against the cited page">${out}</span>`;
    });
    return html;
  }

  // Raised and lowered text as PyMuPDF's reader marks it: x^2, N_hits, e^(−βE). \_ and \^ are the characters themselves.
  const SCRIPT = /\\([_^#])|([_^])(?:\(((?:[^()\n]|\((?:[^()\n]|\([^()\n]*\))*\))*)\)|([\p{L}\p{N}]+|[∗*†‡+−-]))/gu;
  const scripts = (s) => s.replace(SCRIPT, (_, literal, mark, group, word) =>
    literal || (mark === "^" ? `<sup>${scripts(group ?? word)}</sup>` : `<sub>${scripts(group ?? word)}</sub>`));

  // A passage from that reader (rlib/textlayer.py): plain text with a little Markdown. Not for marked: it would take the
  // * and _ in formulas for emphasis.
  function renderPlain(src) {
    return src.split(/(^```\n[\s\S]*?^```$)/m).map((part, i) => {
      if (i % 2) return `<pre><code>${esc(part.slice(4, -3))}</code></pre>`;
      // a chapter's and its first section's headings come on two lines without a blank line between them
      return part.replace(/^#{1,6} .*$/gm, "\n$&\n").split(/\n{2,}/).filter((p) => p.trim()).map((p) => {
        const heading = /^(#{1,6}) (.*)$/.exec(p.trim());
        return heading ? `<h${heading[1].length}>${scripts(esc(heading[2]))}</h${heading[1].length}>`
          : `<p>${scripts(esc(p.trim())).replace(/ {2}\n/g, "<br>")}</p>`;
      }).join("");
    }).join("");
  }

  function typeset(tex, display, fenced) {
    const opts = { displayMode: display, throwOnError: fenced, strict: "ignore" };
    try {
      return katex.renderToString(tex, opts);
    } catch {
      if (fenced) {
        try {
          return katex.renderToString(closeEnvs(tex), opts);
        } catch {}
      }
      return fenced ? `<pre><code>${esc(tex)}</code></pre>` : `<code>${esc(tex)}</code>`;
    }
  }

  function draw() {
    pending = false;
    $("status").textContent = state.status || "Ctrl+Alt+T theory · Ctrl+Alt+E explain · Ctrl+Alt+Q ask";
    $("notes").innerHTML = state.notes.map((n) => `<div class="note">${esc(n)}</div>`).join("");
    const a = $("answer");
    if (state.answer) {
      a.classList.remove("hidden");
      let html = render(state.answer, true, normTex((state.results || []).map((r) => r.text).join(" ")));
      const n = (html.match(/data-unverified/g) || []).length;
      if (n && state.done) {
        html += `<div class="unverified-note">⚠ ${n === 1 ? "1 equation is" : n + " equations are"} not in the passages
          (dashed red line): check ${n === 1 ? "it" : "them"} against the cited pages.</div>`;
      }
      a.innerHTML = html;
    } else {
      a.classList.add("hidden");
      a.innerHTML = "";
    }
    const query = state.query.length > 220 ? state.query.slice(0, 220).replace(/\s+\S*$/, "") + " …" : state.query;
    const q = query ? `<div class="query">${state.stage === "quick" ? "Quick match" : "Query"}: ${esc(query)}</div>` : "";
    const plain = state.results.some((r) => r.engine === "pymupdf")
      ? `<div class="query">Formulas are plain text here: click a citation to see the page.</div>` : "";
    $("results").innerHTML = q + plain + state.results.map((r, i) => `
      <div class="card" id="card${i + 1}">
        <div class="head"><span class="num">[${i + 1}]</span>
          <a class="open" tabindex="0" data-id="${r.id}" title="Show this page beside the code">${esc(r.citation)}</a></div>
        <div class="heading">${esc(r.heading || r.title || "")}</div>
        ${r.labels ? `<div class="labels">${esc(r.labels)}</div>` : ""}
        <div class="body collapsed">${r.engine === "pymupdf" ? renderPlain(r.text) : render(r.text, false)}</div>
        <a class="more" tabindex="0">Show more</a>${linkOf(r)}
      </div>`).join("");
    vscode.setState(state);
  }

  function linkOf(r) {
    if (!state.piece) return "";
    return (state.linked || []).includes(r.id) ? `<span class="linked">✓ linked to ${esc(state.aim)}</span>`
      : `<a class="link" tabindex="0" data-id="${r.id}" title="Keep this page as the one that the code comes from">Link to ${esc(state.aim)}</a>`;
  }

  function later() {
    if (!pending) {
      pending = true;
      requestAnimationFrame(draw);
    }
  }

  function fmtTimings(t) {
    if (!t) return "";
    const parts = [];
    if (t.results_ms ?? t.quick_ms) parts.push(`passages ${t.results_ms ?? t.quick_ms} ms`);
    if (t.first_token_ms) parts.push(`first words ${t.first_token_ms} ms`);
    if (t.total_ms) parts.push(`done ${t.total_ms} ms`);
    return parts.join(", ");
  }

  window.addEventListener("message", (e) => {
    const m = e.data;
    switch (m.type) {
      case "start": {
        const what = m.mode === "ask" ? `Asking: ${m.question}` : `${m.mode === "explain" ? "Explaining" : m.mode === "auto" ? "Matching" : "Finding theory for"} ${m.filename || ""}${m.where ? " (" + m.where + ")" : ""}`;
        state = { results: m.mode === "auto" ? state.results : [], answer: "", status: what + "...", notes: [], query: "", stage: "", done: false, piece: m.piece, aim: m.aim, linked: [] };
        break;
      }
      case "status":
        state.status = m.text;
        break;
      case "results":
        state.results = m.results;
        state.query = m.query;
        state.stage = m.stage;
        state.linked = m.linked;
        if (m.stage === "quick") state.status = state.status.replace(/\.\.\.$/, "") + ": refining...";
        break;
      case "linked":
        state.linked = m.linked;
        break;
      case "token":
        state.answer += m.text;
        break;
      case "note":
        state.notes.push(m.text);
        break;
      case "error":
        state.notes.push("Error: " + m.text);
        state.status = "Stopped.";
        break;
      case "done": {
        state.done = true;
        const bits = [fmtTimings(m.timings)];
        if (m.backend) bits.push(m.backend);
        if (m.cost_usd !== undefined) bits.push(`$${m.cost_usd.toFixed(4)} (month $${m.month_usd.toFixed(2)})`);
        state.status = bits.filter(Boolean).join(" · ");
        break;
      }
    }
    later();
  });

  document.addEventListener("click", (e) => {
    const t = e.target.closest("a");
    if (!t) return;
    if (t.classList.contains("open")) vscode.postMessage({ type: "open", id: +t.dataset.id });
    if (t.classList.contains("link")) vscode.postMessage({ type: "link", id: +t.dataset.id, piece: state.piece });
    if (t.classList.contains("more")) {
      const body = t.previousElementSibling;
      body.classList.toggle("collapsed");
      t.textContent = body.classList.contains("collapsed") ? "Show more" : "Show less";
    }
    if (t.classList.contains("cite")) {
      const card = $("card" + t.dataset.n);
      if (card) {
        card.scrollIntoView({ behavior: "smooth", block: "start" });
        card.classList.add("flash");
        setTimeout(() => card.classList.remove("flash"), 1200);
      }
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.target.matches("a[tabindex]")) e.target.click();
  });

  $("askform").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("q").value.trim();
    if (!q) return;
    vscode.postMessage({ type: "ask", question: q, withCode: $("withcode").checked });
    $("q").value = "";
  });
  $("q").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("askform").requestSubmit();
    }
  });

  draw();
  vscode.postMessage({ type: "ready" });
})();

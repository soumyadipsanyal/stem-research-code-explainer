// The page beside the code: the picture that the server drew, the marks on it, and the bar with what can be done.
// Everything is decided in pageview.js; what comes from a book or a links file is only ever put in as text.
(function () {
  const vscode = acquireVsCodeApi();
  const $ = (id) => document.getElementById(id);
  const ZOOM = [0.5, 0.75, 1, 1.25, 1.5, 2, 3]; // 1: as wide as the tab
  let page = null; // the server's answer about the page that is shown
  let wanted = 1; // the page that was asked for last: turning several pages does not wait for their pictures
  let zoom = 1;
  let pixels = 0; // the picture's width that was asked for last
  let timer = null;

  // ---------------------------------------------------------------- the picture

  // As wide as the tab, but not wider than is comfortable to read
  function fit() {
    const width = Math.max(120, Math.round(Math.min($("desk").clientWidth - 24, 960) * zoom));
    $("paper").style.width = `${width}px`;
    const sharp = Math.round(width * window.devicePixelRatio);
    if (Math.abs(sharp - pixels) < 3) return;
    pixels = sharp;
    vscode.postMessage({ type: "size", width: sharp });
  }

  function show(next, again) {
    page = next;
    $("problem").textContent = "";
    $("count").textContent = `of ${page.pages}`;
    $("title").textContent = [page.authors, page.title, page.year].filter(Boolean).join(", ");
    $("title").title = $("title").textContent;
    if (!again) wanted = page.page;
    if (document.activeElement !== $("number")) $("number").value = page.page;
    const picture = new Image();
    picture.alt = `${page.cite}, page ${page.page} of the PDF`;
    picture.src = `data:image/png;base64,${page.png}`;
    const marks = page.marks.map(([x0, y0, x1, y1]) => {
      const mark = document.createElement("div");
      mark.className = "mark";
      Object.assign(mark.style, { left: `${100 * x0}%`, top: `${100 * y0}%`, width: `${100 * (x1 - x0)}%`, height: `${100 * (y1 - y0)}%` });
      return mark;
    });
    picture.decode().catch(() => {}).then(() => {
      if (page !== next) return;
      $("paper").replaceChildren(picture, ...marks);
      if (again) return;
      window.scrollTo(0, 0);
      const below = marks[0] && marks[0].getBoundingClientRect().bottom > window.innerHeight - 20;
      if (below) marks[0].scrollIntoView({ block: "center" });
    });
  }

  function turn(to) {
    const next = page && Math.max(1, Math.min(page.pages, to));
    if (!next || next === wanted) return;
    wanted = next;
    $("number").value = next;
    vscode.postMessage({ type: "turn", page: next });
  }

  // ---------------------------------------------------------------- the bar

  function bar({ text, buttons, state }) {
    if (state !== undefined) vscode.setState(state); // VS Code keeps it, and gives it to PageView.restore
    $("says").textContent = text;
    $("buttons").replaceChildren(...buttons.map(([what, label]) => {
      const button = document.createElement("button");
      button.textContent = label;
      button.className = what === "remove" || what === "back" ? "" : "main";
      button.addEventListener("click", () => vscode.postMessage({ type: what }));
      return button;
    }));
  }

  // ---------------------------------------------------------------- what comes in

  window.addEventListener("message", ({ data: m }) => {
    document.body.classList.toggle("waiting", m.type === "wait" || (m.type === "bar" && document.body.classList.contains("waiting")));
    if (m.type === "page") show(m.page, m.again);
    if (m.type === "bar") bar(m);
    if (m.type === "problem") {
      page = null;
      $("paper").replaceChildren();
      for (const id of ["count", "title"]) $(id).textContent = "";
      $("number").value = "";
      $("problem").textContent = m.text;
    }
    for (const id of ["back", "next", "number", "smaller", "larger", "pdf"]) $(id).disabled = !page;
  });

  $("back").addEventListener("click", () => turn(wanted - 1));
  $("next").addEventListener("click", () => turn(wanted + 1));
  $("number").addEventListener("change", () => {
    turn(parseInt($("number").value, 10) || wanted);
    $("number").value = wanted;
    $("number").blur();
  });
  for (const [id, step] of [["smaller", -1], ["larger", 1]]) {
    $(id).addEventListener("click", () => {
      zoom = ZOOM[Math.max(0, Math.min(ZOOM.length - 1, ZOOM.indexOf(zoom) + step))];
      fit();
    });
  }
  $("pdf").addEventListener("click", () => vscode.postMessage({ type: "pdf" }));
  document.addEventListener("keydown", (e) => {
    if (e.target === $("number") || e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
    if (e.key === "ArrowLeft") turn(wanted - 1);
    if (e.key === "ArrowRight") turn(wanted + 1);
  });
  new ResizeObserver(() => {
    clearTimeout(timer);
    timer = setTimeout(fit, 150);
  }).observe($("desk"));

  fit();
})();

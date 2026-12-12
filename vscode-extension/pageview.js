// The real page of a book or paper beside the code. It can be turned and zoomed, and linked to the code.
const vscode = require("vscode");
const crypto = require("crypto");
const path = require("path");
const code = require("./code");
const links = require("./links");
const saved = require("./savedlinks");

const TYPE = "researchLibrary.page"; // what VS Code knows the tab by; package.json has it too
const upper = (name) => name.replace(/^the /, "The "); // but not the name of a function

class PageView {
  // request: asks the library server, (path, body) => its answer
  constructor(context, request) {
    this.media = vscode.Uri.joinPath(context.extensionUri, "media");
    this.request = request;
    this.panel = null;  // the tab with the page, if it is open
    this.width = 0;     // how wide the picture has to be in pixels: the tab says it
    this.page = null;   // the server's answer about the page that is shown (see rlib/pages.py), null if there is none
    this.linked = null; // the saved link that the page was opened for: {file, link, program}, and {at}: its [source, page]
    this.target = null; // the piece of code at the cursor, to link the page to
    this.asked = 0;     // counts the questions to the server: only the answer to the last one is shown
    this.looked = 0;    // and the looks at the code
    this.mark = vscode.window.createTextEditorDecorationType({
      isWholeLine: true, backgroundColor: new vscode.ThemeColor("diffEditor.insertedLineBackground"),
      overviewRulerColor: new vscode.ThemeColor("editorOverviewRuler.addedForeground"),
    });
    const view = this;
    const later = () => {
      clearTimeout(this.timer);
      if (this.panel) this.timer = setTimeout(() => this.refresh(), 250);
    };
    context.subscriptions.push(
      this.mark,
      saved.changes((change) => {
        if (change && this.linked && saved.same(this.linked.link, change.old)) this.linked = { ...change.now, at: this.linked.at };
        this.refresh();
      }),
      vscode.window.registerWebviewPanelSerializer(TYPE, {
        async deserializeWebviewPanel(panel, state) {
          view.restore(panel, state); // without waiting for it: VS Code shows the tab only after this returns
        },
      }),
      vscode.window.onDidChangeTextEditorSelection(later), vscode.window.onDidChangeActiveTextEditor(later), vscode.workspace.onDidChangeTextDocument(later),
    );
  }

  // Show a page: {id} is the first page of a passage, {source, page, item} any page, {link} the page that a saved link means.
  // `linked` is the saved link that it is shown for. Returns the server's answer, or null if there is no page to show.
  async show(what, linked = null) {
    await this.open();
    const turn = ++this.asked;
    this.post({ type: "wait" });
    let page = null;
    let problem = "";
    try {
      page = await this.request("/page", { ...what, width: this.width }, (text) => this.post({ type: "bar", text, buttons: [] }));
    } catch (e) {
      problem = e.message || String(e);
    }
    if (turn !== this.asked || !this.panel) return null;
    this.page = page;
    this.linked = linked;
    if (page && linked && !linked.at) linked.at = [page.source, page.page];
    this.panel.title = page ? page.cite : "Page";
    this.post(page ? { type: "page", page } : { type: "problem", text: problem });
    await this.refresh();
    return page;
  }

  // The page of a saved link {file, link, program}
  openLink(linked) {
    return this.show({ link: linked.link.source || {} }, { ...linked });
  }

  // Show a passage's page and link a piece of code to it
  async linkPassage(id, piece) {
    const page = await this.show({ id });
    if (page) await this.link(piece);
  }

  // Link a piece of code to the page that is shown, in the place of another link if one is given
  async link(piece, old = null) {
    const { source, choices } = this.page;
    const choice = await saved.choose(choices, piece);
    if (!choice) return;
    const linked = saved.save(piece, choice, old);
    await this.show({ source, page: choice.source.pdf_page, item: choice.source.item || "" }, linked);
  }

  // ---------------------------------------------------------------- the tab

  // Open the tab beside the code, if it is not open yet, and wait until it can show something. (package.json has VS Code lock
  // the part of the window it is in, so that files are not opened over the page.)
  async open() {
    if (this.panel) {
      const ed = code.editor();
      const over = ed && ed.viewColumn === this.panel.viewColumn; // it would cover the code
      this.panel.reveal(over ? vscode.ViewColumn.Beside : undefined, true);
      return this.ready;
    }
    const empty = vscode.window.tabGroups.all.find((group) => !group.tabs.length);
    const viewColumn = empty ? empty.viewColumn : vscode.ViewColumn.Beside;
    return this.use(vscode.window.createWebviewPanel(TYPE, "Page", { viewColumn, preserveFocus: true }, { retainContextWhenHidden: true }));
  }

  // VS Code was closed with the page open, and is open again: show the same page. `state` is what refresh() sent the tab.
  async restore(panel, state) {
    if (!state || this.panel) {
      panel.dispose();
      return;
    }
    await this.use(panel);
    this.linked = state.linked;
    await this.show({ source: state.source, page: state.page, item: this.itemOn(state.source, state.page) }, state.linked);
  }

  // Put the page view into a tab, and wait until it can show something
  use(panel) {
    this.panel = panel;
    panel.webview.options = { enableScripts: true, localResourceRoots: [this.media] };
    this.ready = new Promise((resolve) => {
      panel.webview.onDidReceiveMessage(async (m) => {
        try {
          await this.hear(m);
        } catch (e) {
          vscode.window.showErrorMessage(e.message || String(e));
        }
        if (m.type === "size") resolve();
      });
      panel.onDidDispose(() => {
        this.panel = this.page = this.linked = null;
        this.markLines(null);
        resolve();
      });
    });
    panel.onDidChangeViewState(() => this.refresh());
    const u = (name) => panel.webview.asWebviewUri(vscode.Uri.joinPath(this.media, name));
    const nonce = crypto.randomBytes(16).toString("hex");
    panel.webview.html = `<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src ${panel.webview.cspSource}; script-src 'nonce-${nonce}'">
<link rel="stylesheet" href="${u("page.css")}">
</head><body>
<header>
<div id="tools"><button id="back" title="Previous page (←)" aria-label="Previous page">‹</button>
<input id="number" inputmode="numeric" title="Page of the PDF" aria-label="Page of the PDF"><span id="count"></span>
<button id="next" title="Next page (→)" aria-label="Next page">›</button>
<button id="smaller" title="Smaller" aria-label="Smaller">−</button><button id="larger" title="Larger" aria-label="Larger">+</button>
<span id="title"></span>
<button id="pdf" title="Open the PDF at this page in your PDF viewer">Open the PDF</button></div>
<div id="bar"><span id="says" role="status"></span><span id="buttons"></span></div>
</header>
<main id="desk"><p id="problem" role="alert"></p><div id="paper"></div></main>
<script nonce="${nonce}" src="${u("page.js")}"></script>
</body></html>`;
    return this.ready;
  }

  post(message) {
    if (this.panel) this.panel.webview.postMessage(message);
  }

  // What the tab says (see media/page.js)
  async hear(m) {
    const { page, linked } = this;
    if (m.type === "size") {
      this.width = m.width;
      if (page) await this.redraw();
    }
    if (m.type === "turn" && page) await this.show({ source: page.source, page: m.page, item: this.itemOn(page.source, m.page) }, linked);
    if (m.type === "pdf" && page) await this.request("/open", { pdf: page.pdf, page: page.page });
    if (m.type === "link" && page && this.target) await this.link(this.target);
    if (!linked) return;
    if (m.type === "back") await this.show({ source: linked.at[0], page: linked.at[1], item: this.itemOn(...linked.at) }, linked);
    if (m.type === "thispage") await this.link(saved.pieceOf(linked) || this.target, linked);
    if (m.type === "thiscode") saved.save(this.target, linked.link, linked);
    if (m.type === "confirm") saved.confirm(linked);
    if (m.type === "remove") {
      this.linked = null;
      saved.remove(linked);
    }
    await this.refresh();
  }

  // The same page as a picture of another width
  async redraw() {
    const turn = ++this.asked;
    const { source, page } = this.page;
    try {
      const again = await this.request("/page", { source, page, item: this.itemOn(source, page), width: this.width });
      if (turn === this.asked) this.post({ type: "page", page: again, again: true });
    } catch {} // the old picture stays
  }

  // What the link is about on a page, such as "eq. (2.2)", to mark it there
  itemOn(source, page) {
    const { at, link } = this.linked || {};
    return (at && at[0] === source && at[1] === page && link.source && link.source.item) || "";
  }

  // ---------------------------------------------------------------- the bar over the page

  // Look at the code again, and say what it has to do with the page
  async refresh() {
    clearTimeout(this.timer);
    if (!this.panel) return;
    const turn = ++this.looked;
    const ed = code.editor();
    const target = ed && (await code.piece(ed));
    if (turn !== this.looked || !this.panel) return;
    this.target = target;
    let now = this.linked && saved.stateOf(this.linked);
    if (!now) { // there is no link, or not any more: but the code at the cursor can be linked to this page
      const found = this.page && target && saved.linkTo(target, this.page.choices);
      now = found && saved.stateOf(found);
      const choice = now && this.page.choices.find((c) => c.cite === found.link.cite);
      this.linked = now ? { ...found, at: [this.page.source, choice.source.pdf_page] } : null;
    }
    this.markLines(now);
    const { page, linked } = this;
    this.post({ type: "bar", ...this.bar(now), state: page && { source: page.source, page: page.page, linked } });
  }

  // {text, buttons: [[what to do, label]]}
  bar(now) {
    const { page, linked, target } = this;
    const aim = target && saved.aimOf(target);
    if (!linked) {
      if (!page) return { text: "", buttons: [] };
      return aim ? { text: "", buttons: [["link", `Link this page to ${aim}`]] }
        : { text: "To link this page, put the cursor in a function or select some lines of code.", buttons: [] };
    }
    const { link, program, at } = linked;
    const name = saved.nameOf(link);
    const since = saved.day(link.checked) ? ` since ${saved.day(link.checked)}` : "";
    const other = target && !(links.samePiece(link, target) && links.samePath(vscode.Uri.parse(target.uri).fsPath, program));
    if (page && at && (page.source !== at[0] || page.page !== at[1])) {
      const instead = now.state !== "gone" ? "Link this page instead" : aim && `Link this page to ${aim} instead`;
      return { text: `${upper(name)} is linked to ${link.cite}.`, buttons: [["back", "Show that page"], ...(instead ? [["thispage", instead]] : [])] };
    }
    let text;
    const buttons = [["remove", "Remove link"]];
    if (now.state === "gone") {
      text = `${upper(name)} cannot be found in ${path.basename(program)}.`;
      if (other) buttons.unshift(["thiscode", `Link to ${aim} instead`]);
    } else if (now.state === "moved") {
      text = `${upper(name)} was in ${link.file} when it was linked. Still the right page?`;
      buttons.unshift(["confirm", "Still right"]);
    } else if (now.state === "changed") {
      const lines = now.changed.length ? " (the new lines are marked)" : now.missing ? ` (${now.missing} ${now.missing === 1 ? "line is" : "lines are"} gone)` : "";
      text = link.lines ? `${upper(name)} ${link.part ? "have" : "has"} changed${since}${lines}. Still the right page?` : `The link of ${name} was not checked yet. Is this the right page?`;
      buttons.unshift(["confirm", link.lines ? "Still right" : "It is right"]);
    } else {
      text = `Linked to ${name}${saved.day(link.checked) && `, checked ${saved.day(link.checked)}`}.`;
    }
    if (page && !page.sure && (link.source || {}).pdf_pages) text += " The link was made with another copy of this book or paper: check that this is the page it means.";
    if (page && other && now.state !== "gone" && !saved.linkTo(target, page.choices)) buttons.push(["link", `Link to ${aim} too`]);
    return { text, buttons };
  }

  // Mark the lines that are new or different since the link was checked, as long as its page is shown
  markLines(now) {
    const doc = now && now.state === "changed" && this.panel.visible && now.part.doc;
    for (const ed of vscode.window.visibleTextEditors) {
      const here = doc && ed.document.uri.toString() === doc.uri.toString();
      ed.setDecorations(this.mark, here ? now.changed.map((n) => doc.lineAt(n).range) : []);
    }
  }
}

module.exports = { PageView };

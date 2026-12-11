// Research Library: VS Code side. Talks to the local Python server (rlib.server).
const vscode = require("vscode");
const cp = require("child_process");
const path = require("path");
const fs = require("fs");
const crypto = require("crypto");

let serverProc = null;
let provider = null;
let current = null; // AbortController of the running request
let saveTimer = null;
let output = null;

const SKIP_LANGS = new Set(["markdown", "plaintext", "json", "jsonc", "log", "Log", "output", "scminput"]);

function cfg() {
  return vscode.workspace.getConfiguration("researchLibrary");
}

function url(p) {
  return cfg().get("serverUrl").replace(/\/$/, "") + p;
}

async function healthy(timeoutMs = 800) {
  try {
    const r = await fetch(url("/health"), { signal: AbortSignal.timeout(timeoutMs) });
    return r.ok ? await r.json() : null;
  } catch {
    return null;
  }
}

// The folder the Research Library is installed in (it holds rlib, config.toml and .venv), or "".
function projectFolder() {
  const f = (cfg().get("projectFolder") || "").trim();
  return f && fs.existsSync(path.join(f, "rlib")) ? f : "";
}

async function chooseProjectFolder() {
  const picked = await vscode.window.showOpenDialog({
    canSelectFolders: true,
    canSelectFiles: false,
    canSelectMany: false,
    openLabel: "Use this folder",
    title: "Research Library: select the folder you installed it in (it holds rlib and config.toml)",
  });
  if (!picked || !picked.length) return "";
  const f = picked[0].fsPath;
  if (!fs.existsSync(path.join(f, "rlib"))) {
    vscode.window.showErrorMessage(`${f} is not the Research Library folder: it has no rlib folder.`);
    return "";
  }
  await cfg().update("projectFolder", f, vscode.ConfigurationTarget.Global);
  return f;
}

function startServer(root) {
  const py = process.platform === "win32"
    ? path.join(root, ".venv", "Scripts", "python.exe")
    : path.join(root, ".venv", "bin", "python");
  if (!fs.existsSync(py)) {
    throw new Error(`Python not found at ${py}. Run setup in ${root} first (setup.bat on Windows, ./setup.sh on Linux and macOS).`);
  }
  serverProc = cp.spawn(py, ["-m", "rlib.server"], { cwd: root, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  serverProc.stdout.on("data", (d) => output.append(d.toString()));
  serverProc.stderr.on("data", (d) => output.append(d.toString()));
  serverProc.on("exit", (code) => {
    output.appendLine(`[server exited with code ${code}]`);
    serverProc = null;
  });
}

async function ensureServer() {
  let h = await healthy();
  if (h) return h;
  if (!cfg().get("autoStartServer")) {
    throw new Error("The library server is not running. Start it with start.bat or ./start.sh, or turn on researchLibrary.autoStartServer.");
  }
  if (!serverProc) {
    const root = projectFolder() || (await chooseProjectFolder());
    if (!root) throw new Error("Set researchLibrary.projectFolder to the folder you installed the Research Library in.");
    startServer(root);
  }
  post({ type: "status", text: "Starting the library server and loading models..." });
  for (let i = 0; i < 120; i++) {
    await new Promise((r) => setTimeout(r, 500));
    h = await healthy();
    if (h) return h;
    if (!serverProc) break;
  }
  throw new Error("The library server did not start. Run 'Research Library: Show server log' for details.");
}

async function stopServer() {
  try {
    await fetch(url("/shutdown"), { method: "POST", signal: AbortSignal.timeout(1500) });
  } catch {}
  const p = serverProc;
  if (p) setTimeout(() => { try { p.kill(); } catch {} }, 4000);
}

// ------------------------------------------------------------------ reading the code

const FUNCTION_KINDS = new Set([
  vscode.SymbolKind.Function, vscode.SymbolKind.Method, vscode.SymbolKind.Constructor,
]);
const CONTAINER_KINDS = new Set([vscode.SymbolKind.Class, vscode.SymbolKind.Module, vscode.SymbolKind.Namespace]);

function deepest(symbols, pos, kinds) {
  let best = null;
  for (const s of symbols || []) {
    const r = s.range || (s.location && s.location.range);
    if (!r || !r.contains(pos)) continue;
    if (kinds.has(s.kind)) best = s;
    const inner = deepest(s.children, pos, kinds);
    if (inner) best = inner;
  }
  return best;
}

async function codeContext(editor) {
  const doc = editor.document;
  const sel = editor.selection;
  const n = cfg().get("contextLines");
  let range;
  let how;
  if (!sel.isEmpty) {
    range = new vscode.Range(sel.start, sel.end);
    how = "selection";
  } else {
    let symbols = [];
    try {
      symbols = await vscode.commands.executeCommand("vscode.executeDocumentSymbolProvider", doc.uri);
    } catch {}
    const fn = deepest(symbols, sel.active, FUNCTION_KINDS) || deepest(symbols, sel.active, CONTAINER_KINDS);
    const fr = fn && (fn.range || fn.location.range);
    if (fr && fr.end.line - fr.start.line <= 4 * n) {
      range = fr;
      how = fn.name;
    } else {
      const a = Math.max(0, sel.active.line - Math.floor(n / 2));
      const b = Math.min(doc.lineCount - 1, sel.active.line + Math.floor(n / 2));
      range = new vscode.Range(a, 0, b, doc.lineAt(b).text.length);
      how = `lines ${a + 1}-${b + 1}`;
    }
  }
  return {
    code: doc.getText(range).slice(0, 12000),
    filename: path.basename(doc.fileName),
    language: doc.languageId,
    where: how,
    lines: `${range.start.line + 1}-${range.end.line + 1}`,
  };
}

// ------------------------------------------------------------------ running a request

function post(msg) {
  if (provider && provider.view) provider.view.webview.postMessage(msg);
}

async function reveal() {
  if (provider && provider.view) {
    provider.view.show(true);
    return;
  }
  await vscode.commands.executeCommand("researchLibrary.view.focus");
  await vscode.commands.executeCommand("workbench.action.focusActiveEditorGroup");
  for (let i = 0; i < 20 && !(provider && provider.ready); i++) await new Promise((r) => setTimeout(r, 100));
}

async function run(mode, body, quiet = false) {
  if (current) current.abort();
  const ctl = new AbortController();
  current = ctl;
  if (!quiet) await reveal();
  post({ type: "start", mode, where: body.where, filename: body.filename, question: body.question || "" });
  try {
    await ensureServer();
    const res = await fetch(url("/run"), {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ mode, ...body }),
      signal: ctl.signal,
    });
    if (!res.ok) throw new Error(`server error ${res.status}: ${await res.text()}`);
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let i;
      while ((i = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, i).trim();
        buf = buf.slice(i + 1);
        if (line) post(JSON.parse(line));
      }
    }
  } catch (e) {
    if (e.name !== "AbortError") post({ type: "error", text: e.message || String(e) });
  } finally {
    if (current === ctl) current = null;
  }
}

async function fromEditor(mode) {
  const ed = vscode.window.activeTextEditor;
  if (!ed) {
    vscode.window.showInformationMessage("Research Library: open a code file first.");
    return;
  }
  const ctx = await codeContext(ed);
  return run(mode, ctx);
}

async function ask() {
  const ed = vscode.window.activeTextEditor;
  const hasSel = ed && !ed.selection.isEmpty;
  const q = await vscode.window.showInputBox({
    prompt: hasSel ? "Ask the library (your selected code is included)" : "Ask the library",
    placeHolder: "e.g. which assumptions does this method rely on?",
    ignoreFocusOut: true,
  });
  if (!q) return;
  const ctx = hasSel ? await codeContext(ed) : { code: "", filename: "", language: "", where: "" };
  return run("ask", { ...ctx, question: q });
}

// ------------------------------------------------------------------ the panel

class Provider {
  constructor(ctx) {
    this.ctx = ctx;
    this.view = null;
    this.ready = false;
  }

  resolveWebviewView(view) {
    this.view = view;
    this.ready = false;
    const ext = this.ctx.extensionUri;
    const nm = vscode.Uri.joinPath(ext, "node_modules");
    view.webview.options = { enableScripts: true, localResourceRoots: [vscode.Uri.joinPath(ext, "media"), nm] };
    const u = (...p) => view.webview.asWebviewUri(vscode.Uri.joinPath(ext, ...p));
    const nonce = crypto.randomBytes(16).toString("hex");
    const csp = [
      "default-src 'none'",
      `style-src ${view.webview.cspSource} 'unsafe-inline'`,
      `font-src ${view.webview.cspSource}`,
      `img-src ${view.webview.cspSource} data:`,
      `script-src 'nonce-${nonce}'`,
    ].join("; ");
    view.webview.html = `<!DOCTYPE html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${csp}">
<link rel="stylesheet" href="${u("node_modules", "katex", "dist", "katex.min.css")}">
<link rel="stylesheet" href="${u("media", "panel.css")}">
</head><body>
<div id="status" class="status">Ctrl+Alt+T theory · Ctrl+Alt+E explain · Ctrl+Alt+Q ask</div>
<div id="notes"></div>
<div id="answer" class="answer hidden"></div>
<div id="results"></div>
<form id="askform"><textarea id="q" rows="2" placeholder="Ask the library... (Enter to send, Shift+Enter for a new line)"></textarea>
<label><input type="checkbox" id="withcode"> include selected code</label><button type="submit">Ask</button></form>
<script nonce="${nonce}" src="${u("node_modules", "katex", "dist", "katex.min.js")}"></script>
<script nonce="${nonce}" src="${u("node_modules", "marked", "lib", "marked.umd.js")}"></script>
<script nonce="${nonce}" src="${u("media", "panel.js")}"></script>
</body></html>`;
    view.webview.onDidReceiveMessage(async (m) => {
      if (m.type === "ready") this.ready = true;
      if (m.type === "open") {
        try {
          await fetch(url("/open"), { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ id: m.id }) });
        } catch (e) {
          vscode.window.showErrorMessage("Could not open the PDF: " + e.message);
        }
      }
      if (m.type === "ask") {
        const ed = vscode.window.activeTextEditor;
        const ctx = m.withCode && ed ? await codeContext(ed) : { code: "", filename: "", language: "", where: "" };
        run("ask", { ...ctx, question: m.question }, true);
      }
    });
    view.onDidDispose(() => { this.view = null; this.ready = false; });
  }
}

function activate(context) {
  output = vscode.window.createOutputChannel("Research Library");
  provider = new Provider(context);
  context.subscriptions.push(
    output,
    vscode.window.registerWebviewViewProvider("researchLibrary.view", provider, {
      webviewOptions: { retainContextWhenHidden: true },
    }),
    vscode.commands.registerCommand("researchLibrary.theory", () => fromEditor("theory")),
    vscode.commands.registerCommand("researchLibrary.explain", () => fromEditor("explain")),
    vscode.commands.registerCommand("researchLibrary.ask", ask),
    vscode.commands.registerCommand("researchLibrary.showLog", () => output.show()),
    vscode.commands.registerCommand("researchLibrary.restartServer", async () => {
      await stopServer();
      await new Promise((r) => setTimeout(r, 4500));
      try {
        await ensureServer();
        vscode.window.showInformationMessage("Research Library server restarted.");
      } catch (e) {
        vscode.window.showErrorMessage(e.message);
      }
    }),
    vscode.workspace.onDidSaveTextDocument((doc) => {
      if (!cfg().get("searchOnSave") || !provider.view || !provider.view.visible) return;
      if (SKIP_LANGS.has(doc.languageId) || current) return;
      const ed = vscode.window.activeTextEditor;
      if (!ed || ed.document !== doc) return;
      clearTimeout(saveTimer);
      saveTimer = setTimeout(async () => run("auto", await codeContext(ed), true), 600);
    }),
  );
  if (cfg().get("autoStartServer")) {
    healthy().then((h) => {
      if (h) return;
      const root = projectFolder();
      if (!root) {
        output.appendLine("researchLibrary.projectFolder is not set yet: the first shortcut you use asks for the folder.");
        return;
      }
      try { startServer(root); } catch (e) { output.appendLine(e.message); }
    });
  }
}

async function deactivate() {
  if (serverProc) await stopServer();
}

module.exports = { activate, deactivate };

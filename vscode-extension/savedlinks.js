// Saved links in VS Code: the line above linked code, the list of all links, and making, checking and removing them.
// What a link is and how its code is found again is in links.js.
const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const code = require("./code");
const links = require("./links");

const changes = new vscode.EventEmitter(); // fires when links may have changed, with {old, now} if one took another's place
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const today = () => new Date().toLocaleDateString("sv"); // 2026-12-12, as Sweden writes dates

function day(date) {
  const d = new Date(`${date}T12:00`);
  return isNaN(d) ? "" : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

// What to call the code of a link, and code that is not linked yet
const nameOf = (link) => (link.part ? `the lines in ${link.function}` : link.function || "the linked lines");
const aimOf = (piece) => (piece.part || !piece.function ? "the selected lines" : piece.function);

// ------------------------------------------------------------------ the links of a program, and where their code is

// {file, own, others, problem}: the links of a program, the other links in the same file, and what is wrong with the file.
// If there is no file yet, `file` is where a new one goes.
function linksOf(program) {
  const folder = vscode.workspace.getWorkspaceFolder(vscode.Uri.file(program));
  const file = links.fileFor(program, folder && folder.uri.fsPath);
  const [own, others] = [[], []];
  try {
    for (const l of links.read(file)) (links.samePath(links.programOf(file, l), program) ? own : others).push(l);
  } catch (e) {
    return { file, own, others, problem: e.message };
  }
  return { file, own, others, problem: "" };
}

// A program's code as it is in the editor, saved or not, or else on the disk: [{lines, doc}]. A notebook has one for each
// cell. None if there is no such file.
function partsOf(program) {
  const is = (uri) => links.samePath(uri.fsPath, program);
  const notebook = vscode.workspace.notebookDocuments.find((n) => is(n.uri));
  const docs = notebook
    ? notebook.getCells().filter((c) => c.kind === vscode.NotebookCellKind.Code).map((c) => c.document)
    : vscode.workspace.textDocuments.filter((d) => d.uri.scheme === "file" && is(d.uri) && !/\.ipynb$/i.test(program));
  if (docs.length) return docs.map((doc) => ({ doc, lines: code.linesOf(doc) }));
  try {
    return links.texts(program).map(({ text, file }) => ({ doc: null, lines: links.codeLines(text, file) }));
  } catch {
    return [];
  }
}

// Where the code of a link is now: as links.find says, with the part of the program that it is in.
function locate(parts, link) {
  const order = ({ state, at }) => (state === "same" ? 0 : state === "changed" ? 1 : at !== undefined ? 2 : 3);
  const found = parts.map((part) => ({ ...links.find(part.lines, link), part }));
  found.sort((a, b) => order(a) - order(b) || (a.missing || 0) - (b.missing || 0));
  return found[0] || { state: "gone" };
}

// What has become of a link {file, link, program}: {state: "same" | "changed" | "moved" | "gone", ...}, or null if the link
// is not in its file any more. "moved": the code is as it was, but in another program than the link says.
function stateOf({ file, link, program }) {
  const { own, others } = linksOf(program);
  const is = (l) => same(l, link);
  if (!own.some(is) && !others.some(is)) return null;
  const found = locate(partsOf(program), link);
  return found.state !== "gone" && !links.samePath(links.programOf(file, link), program) ? { ...found, state: "moved" } : found;
}

// The code of a link as it is now, as a piece of code that can be linked (see code.js), or null.
function pieceOf({ link, program }) {
  const found = locate(partsOf(program), link);
  if (found.state === "gone") return null;
  const { lines, doc } = found.part;
  const around = link.part ? links.functionAt(lines, lines[found.at].number) : null;
  const name = link.part ? around && around.name : link.function && ((lines[found.at].name && links.fullName(lines, found.at)) || link.function);
  return {
    uri: (doc ? doc.uri : vscode.Uri.file(program)).toString(),
    ...(name ? { function: name, ...(link.part ? { part: true } : {}) } : {}),
    ...links.describe(lines, found.at, found.end),
  };
}

// The saved link {file, link, program} from a piece of code to one of the places on a page (see rlib/pages.py), or null.
function linkTo(piece, choices) {
  const program = vscode.Uri.parse(piece.uri).fsPath;
  const { file, own } = linksOf(program);
  const link = own.find((l) => links.samePiece(l, piece) && choices.some((c) => c.cite === l.cite));
  return link ? { file, link, program } : null;
}

// The passages in the panel that their code is linked to already: their ids
function linkedIn({ piece, results }) {
  if (!piece) return [];
  const { own } = linksOf(vscode.Uri.parse(piece.uri).fsPath);
  const pages = own.filter((l) => links.samePiece(l, piece)).map((l) => l.source || {});
  return results.filter((r) => pages.some((s) => s.title === r.title && (s.section || "") === (r.section || "") &&
    s.pdf_page >= r.page && s.pdf_page <= r.page_end)).map((r) => r.id);
}

// ------------------------------------------------------------------ making, checking and removing links

// Which of the places on a page a piece of code comes from. Asks if there is more than one.
async function choose(choices, piece) {
  if (choices.length < 2) return choices[0];
  const picked = await vscode.window.showQuickPick(choices.map((choice) => {
    const { item, section, heading = "" } = choice.source;
    const title = section && heading.startsWith(section) ? `§${heading}` : heading;
    return { label: item || title || "This page", description: item && title, choice };
  }), { placeHolder: `Link ${aimOf(piece)} to ...`, ignoreFocusOut: true, matchOnDescription: true });
  return picked && picked.choice;
}

// Save a link from a piece of code to a place in a book or paper, in the place of `old` if that is given.
function save(piece, { cite, source }, old = null) {
  const program = vscode.Uri.parse(piece.uri).fsPath;
  piece = pieceOf({ link: piece, program }) || piece; // as it is now: it may have been edited since it was searched for
  const { file } = linksOf(program);
  const isNew = !fs.existsSync(file);
  const link = { file: links.nameIn(file, program) };
  if (piece.function) link.function = piece.function;
  if (piece.part) link.part = true;
  Object.assign(link, { cite, source, checked: today(), starts: piece.starts, lines: piece.lines });
  const again = (l) => l && l.file === link.file && l.cite === cite && links.samePiece(l, link);
  links.change(file, (all) => [...all.filter((l) => !again(l) && !(old && same(l, old.link))), link]);
  if (old && !links.samePath(old.file, file)) links.change(old.file, (all) => all.filter((l) => !same(l, old.link)));
  changes.fire(old && { old: old.link, now: { file, link, program } });
  if (isNew) {
    vscode.window.showInformationMessage(`Saved links are kept in ${vscode.workspace.asRelativePath(file)}. Commit this file with your code: then everybody who has the code has the links.`);
  }
  return { file, link, program };
}

// The link is right for the code as it is now.
function confirm(linked) {
  const piece = pieceOf(linked);
  if (!piece) throw new Error(`${nameOf(linked.link)} cannot be found in ${path.basename(linked.program)}.`);
  return save(piece, linked.link, linked);
}

function remove({ file, link }) {
  links.change(file, (all) => all.filter((l) => !same(l, link)));
  changes.fire();
  vscode.window.showInformationMessage(`Removed the link from ${nameOf(link)} to ${link.cite}.`, "Undo").then((undo) => {
    if (!undo) return;
    links.change(file, (all) => [...all, link]);
    changes.fire();
  });
}

// Files or folders got other names or places in VS Code: their links follow them.
function renamed({ files }) {
  for (const { oldUri, newUri } of files) {
    const [from, to] = [oldUri.fsPath, newUri.fsPath];
    const { file, own, others } = linksOf(from);
    const below = others.filter((l) => links.samePath(links.programOf(file, l).slice(0, from.length + 1), from + path.sep));
    const moved = [...own, ...below];
    if (!moved.length) continue;
    const target = linksOf(to).file;
    const there = moved.map((l) => ({ ...l, file: links.nameIn(target, to + links.programOf(file, l).slice(from.length)) }));
    links.change(file, (all) => all.filter((l) => !moved.some((m) => same(l, m))));
    links.change(target, (all) => [...all, ...there]);
  }
  changes.fire();
}

// ------------------------------------------------------------------ the line above the code

const GAP = "\u00a0"; // after an icon: VS Code leaves out an ordinary space there

class Lenses {
  constructor() {
    this.onDidChangeCodeLenses = changes.event;
  }

  provideCodeLenses(doc) {
    const program = doc.uri.fsPath;
    if (!code.isFile(doc) || !code.isCode(doc) || (doc.uri.scheme === "file" && /\.ipynb$/i.test(program))) return [];
    const { file, own, others, problem } = linksOf(program);
    if (problem) return [this.lens(0, { title: `$(error)${GAP}${problem}`, tooltip: file, command: "vscode.open", arguments: [vscode.Uri.file(file)] })];
    if (!own.length && !others.length) return [];
    const parts = partsOf(program);
    const here = (part) => Boolean(part && part.doc) && part.doc.uri.toString() === doc.uri.toString();
    const { lines = [] } = parts.find(here) || {};
    const mayBeHere = links.sieve(lines);
    const out = [];
    for (const link of own) {
      const found = locate(parts, link);
      if (here(found.part)) out.push(...this.about({ file, link, program }, found, doc));
    }
    // code that was moved here from another program
    for (const link of others.filter((l) => mayBeHere(l) && links.unchanged(lines, l) >= 0)) {
      if (locate(partsOf(links.programOf(file, link)), link).state !== "gone") continue;
      const found = locate(parts, link);
      if (here(found.part)) out.push(...this.about({ file, link, program }, { ...found, state: "moved" }, doc));
    }
    return out;
  }

  lens(line, command) {
    return new vscode.CodeLens(new vscode.Range(line, 0, line, 0), command);
  }

  about(linked, { state, at, part }, doc) {
    const { link } = linked;
    let line = at === undefined ? 0 : part.lines[at].number; // the top of the file if there is nothing left of the code
    while (line > 0 && links.BEFORE.test(doc.lineAt(line - 1).text.trim())) line--;
    const what = { same: "", changed: link.lines ? "code changed" : "not checked yet", moved: `moved from ${link.file}`, gone: `${at === undefined ? nameOf(link) : "lines"} not found` }[state];
    const title = what ? `$(warning)${GAP}${link.cite} · ${what}` : `$(book)${GAP}${link.cite}`;
    const { heading, title: book } = link.source || {};
    const tooltip = [heading, book, day(link.checked) && `Checked ${day(link.checked)}`, "Click to see the page"].filter(Boolean).join("\n");
    const out = [this.lens(line, { title, tooltip, command: "researchLibrary.openLink", arguments: [linked] })];
    if (state === "changed" || state === "moved") out.push(this.lens(line, { title: link.lines ? "Still right" : "It is right", tooltip: "The page is right for the code as it is now", command: "researchLibrary.confirmLink", arguments: [linked] }));
    if (state !== "same") out.push(this.lens(line, { title: "Remove", tooltip: "Remove this link", command: "researchLibrary.removeLink", arguments: [linked] }));
    return out;
  }
}

// ------------------------------------------------------------------ the list of all links

async function showCode(program, link) {
  if (!fs.existsSync(program)) return;
  const uri = vscode.Uri.file(program);
  const now = code.editor();
  const viewColumn = (now && now.viewColumn) || vscode.ViewColumn.One; // not where the page is
  if (/\.ipynb$/i.test(program)) {
    const notebook = await vscode.workspace.openNotebookDocument(uri);
    const { part } = locate(partsOf(program), link);
    const cell = Math.max(0, notebook.getCells().findIndex((c) => part && c.document === part.doc));
    await vscode.window.showNotebookDocument(notebook, { viewColumn, selections: [new vscode.NotebookRange(cell, cell + 1)] });
    return;
  }
  const ed = await vscode.window.showTextDocument(uri, { viewColumn });
  const found = locate(partsOf(program), link);
  if (found.at === undefined) return;
  const at = new vscode.Position(found.part.lines[found.at].number, 0);
  ed.selection = new vscode.Selection(at, at);
  ed.revealRange(new vscode.Range(at, at), vscode.TextEditorRevealType.InCenterIfOutsideViewport);
}

async function list(openLink) {
  const uris = await vscode.workspace.findFiles(`**/${links.FILE}`, "**/{node_modules,.venv,venv}/**");
  const files = uris.map((uri) => uri.fsPath);
  const now = code.editor();
  if (now && code.isFile(now.document)) {
    const { file } = linksOf(now.document.uri.fsPath);
    if (!files.some((f) => links.samePath(f, file))) files.push(file);
  }
  const [broken, again, fine] = [[], [], []];
  for (const file of files) {
    let all = [];
    try {
      all = links.read(file);
    } catch (e) {
      broken.push({ label: `$(error) ${vscode.workspace.asRelativePath(file)}`, detail: e.message, uri: vscode.Uri.file(file) });
    }
    const programs = new Map();
    for (const link of all) {
      const program = links.programOf(file, link);
      if (!programs.has(program)) programs.set(program, partsOf(program));
      const { state } = locate(programs.get(program), link);
      const what = { same: "", changed: link.lines ? "code changed" : "not checked yet", gone: "code not found" }[state];
      (state === "same" ? fine : again).push({
        label: `$(${state === "same" ? "book" : "warning"}) ${link.function || link.starts}`,
        description: `${link.part ? "some lines, " : ""}${link.file}`,
        detail: `${link.cite}${what && ` · ${what}`}`,
        linked: { file, link, program },
      });
    }
  }
  if (!broken.length && !again.length && !fine.length) {
    vscode.window.showInformationMessage("There are no saved links here yet. Put the cursor in a function, press Ctrl+Alt+T, and link the function to the page that explains it.");
    return;
  }
  const part = (label, items) => (items.length ? [{ label, kind: vscode.QuickPickItemKind.Separator }, ...items] : []);
  const picked = await vscode.window.showQuickPick(
    [...part("cannot be read", broken), ...part("to check again", again), ...part("checked", fine)],
    { placeHolder: `Saved links: ${again.length ? `${again.length} of ${again.length + fine.length} to check again` : fine.length}. Choose one to see the code and the page.`, matchOnDescription: true, matchOnDetail: true },
  );
  if (!picked) return;
  if (picked.uri) {
    await vscode.window.showTextDocument(picked.uri);
    return;
  }
  await showCode(picked.linked.program, picked.linked.link);
  await openLink(picked.linked);
}

// openLink: shows the page of a link {file, link, program}
function register(context, openLink) {
  const command = (id, run) => vscode.commands.registerCommand(id, async (...args) => {
    try {
      await run(...args);
    } catch (e) {
      vscode.window.showErrorMessage(e.message || String(e));
    }
  });
  const watcher = vscode.workspace.createFileSystemWatcher(`**/${links.FILE}`);
  const fire = () => changes.fire();
  context.subscriptions.push(
    changes, watcher, watcher.onDidCreate(fire), watcher.onDidChange(fire), watcher.onDidDelete(fire),
    vscode.languages.registerCodeLensProvider([{ scheme: "file" }, { scheme: "vscode-notebook-cell" }], new Lenses()),
    command("researchLibrary.links", () => list(openLink)),
    command("researchLibrary.openLink", openLink),
    command("researchLibrary.confirmLink", confirm),
    command("researchLibrary.removeLink", remove),
    vscode.workspace.onDidRenameFiles((e) => {
      try {
        renamed(e);
      } catch (error) {
        vscode.window.showErrorMessage(error.message);
      }
    }),
  );
}

module.exports = { aimOf, changes: changes.event, choose, confirm, day, linkTo, linkedIn, nameOf, pieceOf, register, remove, same, save, stateOf };

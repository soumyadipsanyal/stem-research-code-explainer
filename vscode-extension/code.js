// Reading the code in the editor: what to search the library for, and which piece of code a saved link is about.
const vscode = require("vscode");
const path = require("path");
const links = require("./links");

const FUNCTION_KINDS = new Set([
  vscode.SymbolKind.Function, vscode.SymbolKind.Method, vscode.SymbolKind.Constructor,
]);
const CONTAINER_KINDS = new Set([vscode.SymbolKind.Class, vscode.SymbolKind.Module, vscode.SymbolKind.Namespace]);
const NOT_CODE = new Set(["markdown", "plaintext", "json", "jsonc", "log", "Log", "output", "scminput"]);
const CELLS = { python: ".py", julia: ".jl", r: ".r", cpp: ".cpp", matlab: ".m", octave: ".m" }; // languages of notebooks

const isFile = (doc) => doc.uri.scheme === "file" || doc.uri.scheme === "vscode-notebook-cell";
// By its ending too: without an extension for Fortran, a Fortran program is plain text to VS Code.
const isCode = (doc) => !NOT_CODE.has(doc.languageId) || links.isProgram(doc.fileName);

// ------------------------------------------------------------------ which editor

let last = null;

// The editor with the code. While the page beside the code is in front, VS Code has no active text editor: then the last one.
function editor() {
  const now = vscode.window.activeTextEditor;
  if (now && (isFile(now.document) || now.document.isUntitled)) last = now;
  return now || (last && vscode.window.visibleTextEditors.find((e) => e.document === last.document)) || null;
}

// Keep track of the last one
function watch() {
  editor();
  return vscode.window.onDidChangeActiveTextEditor(editor);
}

// ------------------------------------------------------------------ which function

// The lines of a document that say what it does (see links.js). None if it is too long for a program: a table of data, say.
const linesOf = (doc) => (doc.lineCount > 100000 ? [] : links.codeLines(doc.getText(),
  doc.uri.scheme === "vscode-notebook-cell" ? "cell" + (CELLS[doc.languageId] || "") : doc.fileName));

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

// The function or class around a position, as the language's extension knows it, or else as the text shows it:
//   {name, at, end}: its full name, and where it begins and ends in `lines`
//   {first, last}: its lines in the document, with the comments right above it
async function functionAround(doc, pos, lines) {
  let symbols = [];
  try {
    symbols = await vscode.commands.executeCommand("vscode.executeDocumentSymbolProvider", doc.uri);
  } catch {}
  let f = null;
  const s = deepest(symbols, pos, FUNCTION_KINDS) || deepest(symbols, pos, CONTAINER_KINDS);
  if (s) {
    const range = s.range || s.location.range;
    const name = s.name.replace(/\(.*$/s, "").trim(); // some extensions give "simpson(double, int)"
    const word = new RegExp(`(?<![\\w$])${name.split(/\.|::/).pop().replace(/\W/g, "\\$&")}(?![\\w$])`);
    const inside = (l) => l.number >= range.start.line && l.number <= range.end.line;
    const at = [(l) => word.test(l.name), (l) => word.test(l.words), () => true]
      .map((is) => lines.findIndex((l) => inside(l) && is(l))).find((i) => i >= 0);
    if (at !== undefined) {
      let end = Math.max(at, lines.findLastIndex(inside));
      // some give only the line with the name
      if (lines[end + 1] && lines[end + 1].depth > lines[at].depth) end = Math.max(end, links.blockEnd(lines, at));
      f = { name: (lines[at].name && links.fullName(lines, at)) || name, at, end, first: range.start.line, last: range.end.line };
    }
  }
  f = f || links.functionAt(lines, pos.line);
  if (!f) return null;
  const number = (i) => lines[i].number;
  let first = Math.min(f.first ?? number(f.at), number(f.at));
  while (first > 0 && doc.lineAt(first - 1).text.trim() && !lines.some((l) => l.number === first - 1)) first--;
  return { ...f, first, last: Math.max(f.last ?? 0, number(f.end)) };
}

// ------------------------------------------------------------------ for a link, and for a search

// The piece of code that a link made now would be about: {uri, function, part, starts, lines}, or null if there is none.
// It is the selected lines, as part of their function unless they are all of it, or `around`, the function at the cursor.
async function pieceAt(doc, selection, lines, around) {
  if (!isFile(doc) || !isCode(doc)) return null;
  const uri = doc.uri.toString();
  if (selection.isEmpty) return around && { uri, function: around.name, ...links.describe(lines, around.at, around.end) };
  const lastLine = selection.end.character ? selection.end.line : selection.end.line - 1;
  const end = lines.findLastIndex((l) => l.number <= lastLine);
  let at = lines.findIndex((l) => l.number >= selection.start.line);
  if (at < 0 || end < at) return null;
  while (at < end && links.BEFORE.test(lines[at].words)) at++;
  const start = new vscode.Position(lines[at].number, doc.lineAt(lines[at].number).firstNonWhitespaceCharacterIndex);
  const f = await functionAround(doc, start, lines);
  const whole = f && f.at === at && (end === f.end || end === at); // all of it, or only the line with its name
  if (whole) return { uri, function: f.name, ...links.describe(lines, f.at, f.end) };
  return { uri, ...(f && end <= f.end ? { function: f.name, part: true } : {}), ...links.describe(lines, at, end) };
}

async function piece(ed) {
  const lines = linesOf(ed.document);
  const around = ed.selection.isEmpty ? await functionAround(ed.document, ed.selection.active, lines) : null;
  return pieceAt(ed.document, ed.selection, lines, around);
}

// The code to search the library for: the selection, or the function or class at the cursor, or the lines around it.
async function context(ed) {
  const doc = ed.document;
  const sel = ed.selection;
  const n = vscode.workspace.getConfiguration("researchLibrary").get("contextLines");
  const lines = linesOf(doc);
  const f = sel.isEmpty ? await functionAround(doc, sel.active, lines) : null;
  let range;
  let how;
  if (!sel.isEmpty) {
    range = new vscode.Range(sel.start, sel.end);
    how = "selection";
  } else if (f && f.last - f.first <= 4 * n) {
    range = new vscode.Range(f.first, 0, f.last, doc.lineAt(f.last).text.length);
    how = f.name;
  } else {
    const a = Math.max(0, sel.active.line - Math.floor(n / 2));
    const b = Math.min(doc.lineCount - 1, sel.active.line + Math.floor(n / 2));
    range = new vscode.Range(a, 0, b, doc.lineAt(b).text.length);
    how = `lines ${a + 1}-${b + 1}`;
  }
  return {
    code: doc.getText(range).slice(0, 12000),
    filename: path.basename(doc.fileName),
    language: doc.languageId,
    where: how,
    lines: `${range.start.line + 1}-${range.end.line + 1}`,
    piece: await pieceAt(doc, sel, lines, f),
  };
}

module.exports = { context, editor, isCode, isFile, linesOf, piece, watch };

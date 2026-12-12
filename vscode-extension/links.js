// Saved links: which page of a book or paper a piece of code comes from. They are kept with the code, in theory-links.json,
// so that everybody who has the code has them too. This file reads and writes that file, and finds the linked code again
// after it was edited. It needs nothing of VS Code, so that tests/links.test.js can run it alone. A link looks like this:
//
//   "file": "code/simpson.py"                the program, seen from the folder of theory-links.json
//   "function": "simpson"                    with "part": true if the link is only for some lines in it
//   "cite": "Smith, §2.1, p. 3, eq. (2.2)"   what is shown above the code
//   "source": { "title": ..., "page": 3 }    which page it is (written and read by rlib/pages.py)
//   "checked": "2026-12-12"                  when somebody last said that the link is right
//   "starts": "def simpson(f, a, b, n):"     the first line of the code as it was then
//   "lines": "0c6ef1a 1f03b92 ..."           and all its lines: how deep each is indented, and a short hash of it
const crypto = require("crypto");
const fs = require("fs");
const path = require("path");

const FILE = "theory-links.json";
const VERSION = 1; // of the file: raise it if an older version of this extension would misread the new one
const ABOUT = "Which page of a book or paper each piece of code comes from. The VS Code extension of " +
  "https://github.com/soumyadipsanyal/stem-research-code-explainer shows these links above the code and opens the pages.";

// ------------------------------------------------------------------ reading a program

// Where functions, classes and programs get their names. rlib/keywords.py has such patterns for the search.
const PYTHON = [/^(?:async\s+)?(?:def|class)\s+([A-Za-z_]\w*)/, /^cp?def\s+(?:[\w.*&[\]:,]+\s+)*\*?([A-Za-z_]\w*)\s*\(/];
const KEYWORD = new RegExp("^(?:(?:pub(?:\\([^)]*\\))?|public|private|static|const|async|unsafe|export|default|inline|abstract|mutable|local)\\s+)*" +
  "(?:class|struct|function\\*?|func|fn|module|sub|def|proc)\\s+(?:\\([^)]*\\)\\s*)?(?:[\\w, [\\]]+=\\s*)?([A-Za-z_][\\w.]*)");
const FORTRAN = /^(?!end\b)(?:[\w*]+(?:\([^)]*\))?,?\s+)*?(?:function|subroutine|program|module(?!\s+procedure))\s+([a-z]\w*)/i;
const TYPED = new RegExp("^(?!(?:return|if|while|for|else|switch|case|do|throw|new|delete|using|typedef|goto)\\b)" +
  "(?:[\\w:<>,*&[\\]]+\\s+){1,8}[*&]*((?:\\w+(?:<[^()]*>)?::)*~?[A-Za-z_]\\w*)\\s*\\([^;]*$"); // double simpson(double a, ...
const ASSIGNED = /^(?:(?:const|let|var|local)\s+)?([A-Za-z_][\w.]*)\s*(?:<-|=)\s*(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|\w+\s*=>)/;
const SHORT = /^([A-Za-z_]\w*)\([^)]*\)\s*=[^=]/; // Julia: f(x) = ...

// By the ending of a file: a line that is a comment, a comment after code (without quotes, or it could be part of a text),
// what begins and ends a longer comment, and where names are. (!$omp and c$omp are not comments: they say how it runs.)
const LANGUAGES = [
  [/\.(?:pyw?|pyi|pyx|pxd|sage)$/i, /^\s*#/, /\s+#[^'"]*$/, null, PYTHON],
  [/\.jl$/i, /^\s*#/, /\s+#[^'"]*$/, ["#=", "=#"], [KEYWORD, SHORT]],
  [/\.(?:r|rb|sh|pl|nim)$/i, /^\s*#/, /\s+#[^'"]*$/, null, [KEYWORD, ASSIGNED]],
  [/\.(?:c|h|cc|cpp|cxx|hh|hpp|hxx|cu|cl|java|[cm]?js|jsx|tsx?|rs|go|swift|kt|cs|scala|d|zig)$/i, /^\s*\/\//, /\s*\/\/[^'"]*$/,
    ["/*", "*/"], [KEYWORD, ASSIGNED, TYPED]],
  [/\.m$/i, /^\s*%/, /\s*%[^'"]*$/, ["%{", "%}"], [KEYWORD]],
  [/\.f(?:90|95|03|08)$/i, /^\s*!(?!\$)/, /\s*![^'"]*$/, null, [FORTRAN]],
  [/\.f(?:or|77)?$/i, /^(?:[c*]|\s*!)(?!\$)/i, /\s*![^'"]*$/, null, [FORTRAN]],
  [/\.(?:lua|hs)$/i, /^\s*--/, /\s+--[^'"]*$/, null, [KEYWORD, ASSIGNED]],
];

const isProgram = (file) => LANGUAGES.some(([ending]) => ending.test(file));

// The lines of a program that say what it does: {number, words, plain, depth, hash, name}. Blank lines, comments and
// spacing do not count, but how deep a line is indented does: in Python it can change the result. `name` is what the line
// defines. Links are kept with these hashes: if something else counts here one day, all linked code looks changed.
function codeLines(text, file) {
  const [, comment, after, block, names = []] = LANGUAGES.find(([ending]) => ending.test(file)) || [];
  const widths = [0];
  const lines = [];
  let until = ""; // the end of the comment that this line is in
  text.split(/\r\n|\r|\n/).forEach((line, number) => {
    let words = line.trim();
    if (until) {
      if (words.includes(until)) until = "";
      return;
    }
    if (!words) return;
    const before = lines.length ? lines[lines.length - 1].words : ":";
    const quotes = names === PYTHON && before.endsWith(":") && /^[ru]?("""|''')/i.exec(words); // a function's description
    const [open, close] = quotes ? [quotes[0], quotes[1]] : block || [];
    if (open && words.startsWith(open)) {
      const end = words.indexOf(close, open.length);
      if (end < 0) until = close;
      if (end < 0 || end + close.length === words.length) return;
    } else if (comment && comment.test(line)) return;
    if (after) words = words.replace(after, "");
    const width = line.slice(0, line.length - line.trimStart().length).replace(/\t/g, "    ").length;
    while (width < widths[widths.length - 1]) widths.pop();
    if (width > widths[widths.length - 1]) widths.push(width);
    const plain = words.replace(/\s+/g, "");
    const name = (names.map((n) => n.exec(words)).find(Boolean) || ["", ""])[1];
    const hash = crypto.createHash("sha256").update(plain).digest("hex").slice(0, 6);
    lines.push({ number, words, plain, name, depth: widths.length - 1, hash });
  });
  return lines;
}

// The programs in a file: its text, or that of each code cell of a notebook, with a file name for its language.
function texts(program) {
  const text = fs.readFileSync(program, "utf8");
  if (!/\.ipynb$/i.test(program)) return [{ text, file: program }];
  const notebook = JSON.parse(text.trim() || "{}");
  const { file_extension: ending = ".py" } = (notebook.metadata || {}).language_info || {};
  return (notebook.cells || []).filter((c) => c.cell_type === "code").map((c) => ({ text: [c.source].flat().join(""), file: "cell" + ending }));
}

const BEFORE = /^(?:@|template\s*<|#\[|\[\[)/; // lines above a function that belong to it: @njit
const last = (name) => name.split(/\.|::/).pop();

// The last line of the function or class that begins at lines[at]: what is indented more, and the } or end that closes it.
function blockEnd(lines, at) {
  let end = at;
  for (let i = at + 1; i < lines.length; i++) {
    const { words, depth } = lines[i];
    if (depth > lines[at].depth) end = i;
    else if (/^(?:#\s*(?:if|el|endif|define|undef|pragma|include|error)|(?:public|private|protected)\s*:)/.test(words)) continue; // C, C++
    else if (depth < lines[at].depth) break;
    else if (/^(?:\}|end\s*(?:$|[;,)%!#]|(?:function|subroutine|program|module|procedure)\b))/i.test(words)) return i;
    else if (/^[{)\]]/.test(words)) end = i;
    else break;
  }
  // MATLAB and Fortran programs often do not indent: then up to the next function
  if (end === at && /^(?:\S+\s+)*?(?:function|subroutine|program)\b[^{]*$/i.test(lines[at].words)) {
    for (let i = at + 1; i < lines.length && !lines[i].name; i++) {
      end = i;
      if (/^end\s*(?:function|subroutine|program)\b/i.test(lines[i].words)) break;
    }
  }
  return end;
}

// The name of what begins at lines[at], with the names around it: Ising.flip
function fullName(lines, at) {
  const names = [];
  let depth = lines[at].depth + 1;
  for (let i = at; i >= 0 && depth > 0; i--) {
    if (lines[i].depth >= depth || /^[)\]}]/.test(lines[i].words)) continue; // ): ends a definition over several lines
    depth = lines[i].depth;
    names.unshift(lines[i].name);
  }
  return names.filter(Boolean).join(".");
}

// The innermost function or class around a line of the program, as far as the text shows it: {name, at, end} or null.
function functionAt(lines, number) {
  let from = lines.findLastIndex((l) => l.number <= number);
  while (from >= 0 && from + 1 < lines.length && BEFORE.test(lines[from].words)) number = lines[++from].number;
  for (let at = from; at >= 0; at--) {
    if (!lines[at].name) continue;
    const end = blockEnd(lines, at);
    if (lines[end].number >= number) return { name: fullName(lines, at), at, end };
  }
  return null;
}

// ------------------------------------------------------------------ finding linked code again

// What a link keeps of a line: how much deeper it is than the first one (0 to 9, then letters), and its hash.
const sign = (line, depth) => Math.min(35, Math.max(0, line.depth - depth)).toString(36) + line.hash;
const signsOf = (link) => (link.lines || "").split(" ").filter(Boolean);

// What a link keeps of the code from lines[at] to lines[end].
function describe(lines, at, end) {
  return { starts: lines[at].words, lines: lines.slice(at, end + 1).map((l) => sign(l, lines[at].depth)).join(" ") };
}

// Whether two links, or a link and some code that could be linked, are about the same piece of code.
function samePiece(a, b) {
  if ((a.function || "") !== (b.function || "") || !a.part !== !b.part) return false;
  return Boolean(a.function && !a.part) || (a.starts === b.starts && a.lines === b.lines);
}

// Which places of `now` have a line of `then`, both in the same order: the longest such list.
function common(then, now) {
  let from = 0;
  while (from < then.length && from < now.length && then[from] === now[from]) from++;
  let [a, b] = [then.length, now.length];
  while (a > from && b > from && then[a - 1] === now[b - 1]) { a--; b--; }
  const kept = [...now.keys()].filter((j) => j < from || j >= b);
  const [m, n] = [a - from, b - from];
  if (!m || !n || m * n > 4e6) return kept; // that many new lines: all of them count as new
  const best = Array.from({ length: m + 1 }, () => new Uint16Array(n + 1));
  for (let i = m - 1; i >= 0; i--) {
    for (let j = n - 1; j >= 0; j--) {
      best[i][j] = then[from + i] === now[from + j] ? best[i + 1][j + 1] + 1 : Math.max(best[i + 1][j], best[i][j + 1]);
    }
  }
  for (let i = 0, j = 0; i < m && j < n;) {
    if (then[from + i] === now[from + j]) { kept.push(from + j); i++; j++; }
    else if (best[i + 1][j] >= best[i][j + 1]) i++;
    else j++;
  }
  return kept.sort((x, y) => x - y);
}

// Where the function of a link may begin: at lines that define its name, or begin as its first line did ("defsimpson"),
// which also finds it in a language whose definitions this file does not know.
function beginnings(lines, link) {
  const name = last(link.function);
  const first = link.part ? "" : (link.starts || "").replace(/\s+/g, "");
  const cut = first.search(new RegExp(name.replace(/\W/g, "\\$&") + "(?![\\w$])"));
  const head = cut < 0 ? first : first.slice(0, cut + name.length);
  return lines.flatMap((l, i) => (last(l.name) === name ||
    (head && l.plain.startsWith(head) && !/^[\w$]/.test(l.plain.slice(head.length))) ? [i] : []));
}

// Where most of the lines are now, best first: each line that is still there says where the code would begin.
function likely(lines, then, from = 0, to = lines.length - 1) {
  const places = new Map();
  then.forEach((s, k) => places.set(s.slice(1), [...(places.get(s.slice(1)) || []), k]));
  const votes = new Map();
  for (let j = from; j <= to; j++) {
    for (const k of places.get(lines[j].hash) || []) {
      if (j - k < from) continue;
      const vote = votes.get(j - k) || { at: j - k, depth: lines[j].depth - parseInt(then[k][0], 36), count: 0 };
      vote.count++;
      votes.set(j - k, vote);
    }
  }
  return [...votes.values()].sort((a, b) => b.count - a.count || a.at - b.at).slice(0, 6);
}

// Where the code of a link stands as it was, among some places where it may begin: -1 if it does not.
function unchanged(lines, link, places = lines.keys()) {
  const then = signsOf(link);
  const n = then.length;
  for (const at of places) {
    if (!n || at + n > lines.length || !then.every((s, i) => s === sign(lines[at + i], lines[at].depth))) continue;
    const longer = link.function && !link.part && lines[at + n] && lines[at + n].depth > lines[at].depth; // lines added at its end
    if (!longer) return at;
  }
  return -1;
}

// A quick look whether the code of links can stand in a program as it was: (link) => no, or perhaps
function sieve(lines) {
  const hashes = new Set(lines.map((l) => l.hash));
  return (link) => Boolean(link.lines) && signsOf(link).every((s) => hashes.has(s.slice(1)));
}

// Where the code of a link is in a program now:
//   {state: "same", at, end}                         as it was when the link was checked
//   {state: "changed", at, end, changed, missing}    changed: the numbers of the lines that are new or different,
//                                                    missing: how many lines it had that are not there any more
//   {state: "gone", at, end}                         at, end: the function that some linked lines were in, if it is there
function find(lines, link) {
  const then = signsOf(link);
  const n = then.length;
  const half = Math.max(2, n / 2);
  const whole = Boolean(link.function) && !link.part;
  const named = link.function ? beginnings(lines, link) : [];
  const own = named.filter((at) => fullName(lines, at) === link.function);

  // The place that has the most of the lines, if it has enough of them
  const nearest = (places, enough) => {
    let best = null;
    for (let { at, depth } of places) {
      const around = whole && !named.includes(at) && functionAt(lines, lines[Math.min(at + 1, lines.length - 1)].number);
      if (around) [at, depth] = [around.at, lines[around.at].depth];
      const end = whole ? blockEnd(lines, at) : Math.min(lines.length, at + Math.ceil(1.5 * n) + 2) - 1;
      const kept = common(then, lines.slice(at, end + 1).map((l) => sign(l, depth)));
      if (!best || kept.length > best.kept.length) best = { at, end, kept };
    }
    return best && best.kept.length >= enough ? best : null;
  };
  const places = (list) => list.map((at) => ({ at, depth: lines[at].depth }));

  // The function with the full name comes first: another class can have the same method. Then the lines count, wherever
  // they are: the code may have moved, or have a new name.
  const everywhere = [...lines.keys()];
  const bodies = own.map((at) => [at, blockEnd(lines, at)]);
  const rounds = whole
    ? [[own, () => nearest(places(own), 0)],
      [everywhere, () => named.length === 1 && last(link.function) === link.function && nearest(places(named), 0)],
      [[], () => nearest([...places(named), ...likely(lines, then)], half)]]
    : [[bodies.flatMap(([from, to]) => everywhere.slice(from, to + 1)), () => nearest(bodies.flatMap(([from, to]) => likely(lines, then, from, to)), n / 2)],
      [own.length ? [] : everywhere, () => nearest(likely(lines, then), half)]]; // lines that left their function: look again
  for (const [same, near] of rounds) {
    const exact = unchanged(lines, link, same);
    if (exact >= 0) return { state: "same", at: exact, end: exact + n - 1 };
    const found = near();
    if (!found) continue;
    let { at, end, kept } = found;
    if (!whole) { // from the first to the last line that is still there
      end = at + kept[kept.length - 1];
      at += kept[0];
      kept = kept.map((k) => k - kept[0]);
    }
    const still = new Set(kept);
    const changed = n ? lines.slice(at, end + 1).filter((_, i) => !still.has(i)).map((l) => l.number) : [];
    return { state: "changed", at, end, changed, missing: n - kept.length };
  }
  return { state: "gone", ...(bodies.length && !whole ? { at: bodies[0][0], end: bodies[0][1] } : {}) };
}

// ------------------------------------------------------------------ the file

// Windows and macOS take A.py and a.py for one file.
const samePath = (a, b) => (process.platform === "linux" ? a === b : a.toLowerCase() === b.toLowerCase());

// The file for a program's links: the nearest one in its folder or above, within its git repository or else within `home`,
// the folder that is open in VS Code. If there is none, where a new one goes.
function fileFor(program, home = "") {
  const folders = [path.dirname(program)];
  for (let up; (up = path.dirname(folders[folders.length - 1])) !== folders[folders.length - 1];) folders.push(up);
  const open = folders.findIndex((dir) => samePath(dir, home));
  const repository = folders.findIndex((dir) => fs.existsSync(path.join(dir, ".git")));
  const top = Math.max(0, repository < 0 ? open : repository);
  const files = folders.slice(0, top + 1).map((dir) => path.join(dir, FILE));
  return files.find((file) => fs.existsSync(file)) || files[open < 0 ? top : Math.min(open, top)];
}

// A program as the file names it, and back.
const nameIn = (file, program) => path.relative(path.dirname(file), program).split(path.sep).join("/");
const programOf = (file, link) => path.resolve(path.dirname(file), link.file);

function parse(text) {
  let data;
  try {
    data = JSON.parse(text.trim()); // which also takes away the mark that some editors put at the beginning
  } catch (e) { // half-written, or with the marks of a merge conflict
    throw new Error(`${FILE} is not valid JSON, so its links cannot be used: ${e.message}`);
  }
  if (!data || !Array.isArray(data.links)) throw new Error(`${FILE} has no list of links.`);
  if (data.version > VERSION) throw new Error(`${FILE} was written by a newer version of the Research Library. Update yours to use its links.`);
  return data;
}

// The links in a file, none if there is no file. Throws an error that says what is wrong with it. Links to programs outside
// the file's folder are left out: the file can be somebody else's, and the programs it names are opened.
function read(file) {
  const text = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
  if (!text.trim()) return [];
  const inside = (name) => typeof name === "string" && name && !/\\|^\/|^\w:|(?:^|\/)\.\.(?:\/|$)/.test(name);
  return parse(text).links.filter((l) => l && inside(l.file) && typeof l.cite === "string");
}

// Change the links in a file, which is made if it is not there: `edit` gets the list and returns the new one. A file that
// cannot be read stays as it is. The links are kept in one order, so that git can merge the work of several people.
function change(file, edit) {
  const old = fs.existsSync(file) ? fs.readFileSync(file, "utf8") : "";
  const data = old.trim() ? parse(old) : { about: ABOUT, version: VERSION, links: [] };
  const key = (l) => (l ? [l.file, l.function || "", l.starts, l.cite].join("\n") : "");
  data.links = edit(data.links).sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
  const text = JSON.stringify(data, null, 2) + "\n";
  fs.writeFileSync(file, old.includes("\r\n") ? text.replace(/\n/g, "\r\n") : text);
}

module.exports = {
  BEFORE, FILE, blockEnd, change, codeLines, describe, fileFor, find, fullName, functionAt, isProgram, nameIn, programOf, read, samePath,
  samePiece, sieve, texts, unchanged,
};

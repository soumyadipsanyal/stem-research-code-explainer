// Saved links (vscode-extension/links.js): linked code is found again after edits, and the file is handled with care.
// tests/test_links.py runs this with the other tests. Alone: node --test tests/links.test.js
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { test, after } = require("node:test");
const links = require("../vscode-extension/links.js");

const SIMPSON = `import math


def trapezoid(f, a, b, n):
    h = (b - a) / n
    return h * (0.5 * (f(a) + f(b)) + sum(f(a + i * h) for i in range(1, n)))


def simpson(f, a, b, n):
    h = (b - a) / n
    total = f(a) + f(b)
    for i in range(1, n):
        weight = 4 if i % 2 else 2
        total += weight * f(a + i * h)
    return h * total / 3


print(simpson(math.sin, 0, math.pi, 8))
`;

// A link to the function around a line of the text (counted from 1, as editors do)
function linkTo(text, line, file = "simpson.py") {
  const lines = links.codeLines(text, file);
  const f = links.functionAt(lines, line - 1);
  return { function: f.name, ...links.describe(lines, f.at, f.end) };
}

// A link to some lines of a function, or of a program without functions
function linkToLines(text, from, to, file = "simpson.py") {
  const lines = links.codeLines(text, file);
  const f = links.functionAt(lines, from - 1);
  const code = links.describe(lines, lines.findIndex((l) => l.number >= from - 1), lines.findLastIndex((l) => l.number <= to - 1));
  return f ? { function: f.name, part: true, ...code } : code;
}

// What has become of the link: [state, first line, last line, changed lines, lines missing], lines counted from 1
function now(text, link, file = "simpson.py") {
  const lines = links.codeLines(text, file);
  const f = links.find(lines, link);
  if (f.state === "gone") return ["gone"];
  const where = [f.state, lines[f.at].number + 1, lines[f.end].number + 1];
  return f.state === "same" ? where : [...where, f.changed.map((n) => n + 1), f.missing];
}

const edit = (text, ...pairs) => pairs.reduce((t, [a, b]) => {
  assert.equal(t.split(a).length, 2, `"${a}" must be there once`);
  return t.replace(a, () => b);
}, text);

// They are also a sample of what version 0.4.0 wrote: if this fails, all links that people have look changed.
test("the links that come with the demo are right for its programs", () => {
  const file = path.join(__dirname, "..", "demo", links.FILE);
  const all = links.read(file);
  assert.equal(all.length, 4);
  for (const link of all) {
    const program = links.programOf(file, link);
    assert.equal(links.find(links.codeLines(fs.readFileSync(program, "utf8"), program), link).state, "same", `${link.file}, ${link.function}`);
  }
});

test("what does not change the code does not count", () => {
  const link = linkTo(SIMPSON, 12);
  assert.equal(link.function, "simpson");
  assert.deepEqual(now(SIMPSON, link), ["same", 9, 15]);
  const respaced = edit(SIMPSON, ["h * total / 3", "h*total/3"], ["    total = f(a)", "\n    # Simpson's rule\n    total = f(a)"], ["import math\n", "import math\nimport sys\n"]);
  assert.deepEqual(now(respaced, link), ["same", 10, 18]);
  assert.deepEqual(now(SIMPSON.replace(/\n/g, "\r\n"), link), ["same", 9, 15]);
  assert.deepEqual(now(SIMPSON.replace(/ {4}/g, "\t"), link), ["same", 9, 15]);
  const inClass = "class Rules:\n" + SIMPSON.split("\n").slice(8, 15).map((l) => "    " + l).join("\n") + "\n";
  assert.deepEqual(now(inClass, link), ["same", 2, 8]);
});

test("comments and descriptions do not count", () => {
  const same = (file, text, ...pairs) => {
    const lines = links.codeLines(text, file);
    const link = { function: "f", ...links.describe(lines, 0, lines.length - 1) };
    assert.equal(now(edit(text, ...pairs), link, file)[0], "same", file);
  };
  same("a.py", "def f(x):\n    h = x / 2\n    return h\n", ["def f(x):", 'def f(x):  # new\n    """Half of it:\n\n    eq. (2.2).\n    """'], ["x / 2", "x / 2  # eq. (2.2)"]);
  same("a.py", "def f(x):\n    'a # b'\n    return x\n", ["f(x):", "f(x):\n    r'''One line.'''"]);
  same("a.c", "double f(double x) {\n  return x;\n}\n", ["  return x;", "  /* twice\n   * as much */\n  // no\n  return x; // yes"]);
  same("a.jl", "function f(x)\n  x\nend\n", ["  x\n", "  #= twice\n  as much =#\n  x # yes\n"]);
  same("a.m", "function y = f(x)\ny = x';\nend\n", ["y = x';", "%{\ntwice\n%}\ny = x'; % yes"]);
  same("a.f90", "function f(x)\n  f = x\nend function\n", ["f = x", "f = x ! yes"]);
  // but a text is not a comment
  const text = 'def f(x):\n    print("# 1")\n    y = """a\n    b"""\n';
  const link = linkTo(text, 1);
  assert.deepEqual(now(edit(text, ["# 1", "# 2"]), link), ["changed", 1, 4, [2], 1]);
  assert.deepEqual(now(edit(text, ["    b", "    c"]), link), ["changed", 1, 4, [4], 1]);
});

test("a changed function is noticed, with the lines that are new or different", () => {
  const link = linkTo(SIMPSON, 12);
  assert.deepEqual(now(edit(SIMPSON, ["total / 3", "total / 2"]), link), ["changed", 9, 15, [15], 1]);
  assert.deepEqual(now(edit(SIMPSON, ["def simpson(f, a, b, n):", "def simpson(f, a, b, n=100):"]), link), ["changed", 9, 15, [9], 1]);
  assert.deepEqual(now(edit(SIMPSON, ["        weight = 4 if i % 2 else 2\n", ""]), link), ["changed", 9, 14, [], 1]);
  const two = edit(SIMPSON, ["    total = f(a) + f(b)\n", "    assert n % 2 == 0\n    total = f(a) + f(b)\n    count = 2\n"]);
  assert.deepEqual(now(two, link), ["changed", 9, 17, [11, 13], 0]);
});

test("in Python, a line moved out of a loop is a change", () => {
  const link = linkTo(SIMPSON, 12);
  assert.deepEqual(now(edit(SIMPSON, ["        total += weight", "    total += weight"]), link), ["changed", 9, 15, [14], 1]);
});

test("a line added at the end is noticed", () => {
  const measure = "def measure(spins):\n    e = energy(spins)\n    energies.append(e)\n\n\nrun()\n";
  const link = linkTo(measure, 2);
  assert.deepEqual(now(measure, link), ["same", 1, 3]);
  assert.deepEqual(now(edit(measure, ["append(e)\n", "append(e)\n    squares.append(e * e)\n"]), link), ["changed", 1, 4, [4], 0]);
});

test("a function with another name is found by its lines", () => {
  const link = linkTo(SIMPSON, 12);
  const renamed = SIMPSON.replace(/simpson/g, "composite_simpson");
  assert.deepEqual(now(renamed, link), ["changed", 9, 15, [9], 1]);
  const also = edit(renamed, ["    h = (b - a) / n\n    total", '    """Simpson\'s rule."""\n    h = (b - a) / n\n    total']);
  assert.deepEqual(now(also, link), ["changed", 9, 16, [9], 1]);
});

test("a function that was taken out is gone", () => {
  const link = linkTo(SIMPSON, 12);
  const without = SIMPSON.split("\n").slice(0, 7).join("\n");
  assert.deepEqual(now(without, link), ["gone"]);
  assert.deepEqual(now("", link), ["gone"]);
  assert.deepEqual(now("print(simpson(math.sin, 0, 1, 8))\n", link), ["gone"]);
});

test("a quick look says which links can be in a program", () => {
  const mayHave = links.sieve(links.codeLines(SIMPSON, "simpson.py"));
  const other = linkTo("def f(x):\n    h = (b - a) / n\n    return x\n", 2);
  assert.deepEqual([linkTo(SIMPSON, 12), linkToLines(SIMPSON, 11, 14), other, { function: "simpson" }].map(mayHave), [true, true, false, false]);
});

test("methods of the same name are told apart", () => {
  const text = `class Metropolis:
    def step(self):
        i = self.pick()
        if random() < exp(-self.beta * self.cost(i)):
            self.flip(i)


class HeatBath:
    def step(self):
        i = self.pick()
        self.spins[i] = 1 if random() < self.p_up(i) else -1
`;
  const [one, other] = [linkTo(text, 4), linkTo(text, 11)];
  assert.deepEqual([one.function, other.function], ["Metropolis.step", "HeatBath.step"]);
  assert.deepEqual(now(text, one), ["same", 2, 5]);
  assert.deepEqual(now(text, other), ["same", 9, 11]);
  const edited = edit(text, ["self.p_up(i) else -1", "self.p_up(i) else 0"]);
  assert.deepEqual(now(edited, other), ["changed", 9, 11, [11], 1]);
  assert.deepEqual(now(edited, one), ["same", 2, 5]);
});

test("a method is not taken for its twin in another class", () => {
  const twins = ["Ising", "Potts"].map((c) => `class ${c}:\n    def energy(self):\n        e = 0\n        for i, j in self.bonds:\n            e -= self.s[i] * self.s[j]\n        return e\n\n`).join("");
  const link = linkTo(twins, 9);
  assert.equal(link.function, "Potts.energy");
  assert.deepEqual(now(twins, link), ["same", 9, 13]);
  const lines = twins.split("\n");
  lines[11] = "            e -= self.s[i] == self.s[j]";
  assert.deepEqual(now(lines.join("\n"), link), ["changed", 9, 13, [12], 1]);
  // with a new name, its lines count for more than the old name in another class
  const other = twins.replace("self.s[i] * self.s[j]\n        return e", "1\n        return 2 * e");
  const renamed = other.split("\n").map((l, i) => (i === 8 ? "    def total_energy(self):" : l)).join("\n");
  assert.deepEqual(now(renamed, link), ["changed", 9, 13, [9], 1]);
});

test("some lines of a function can be linked", () => {
  const link = linkToLines(SIMPSON, 11, 14);
  assert.equal(link.starts, "total = f(a) + f(b)");
  assert.deepEqual(now(SIMPSON, link), ["same", 11, 14]);
  assert.deepEqual(now(edit(SIMPSON, ["total = f(a) + f(b)", "total = f(b) + f(a)"]), link), ["changed", 12, 14, [], 1]);
  assert.deepEqual(now(edit(SIMPSON, ["        total +=", "        count += 1\n        total +="]), link), ["changed", 11, 15, [14], 0]);
  // a whole block, whose first line has others like it
  const loop = linkToLines(SIMPSON, 12, 14);
  assert.deepEqual(now("for i in range(1, n):\n    print(i)\n\n" + SIMPSON, loop), ["same", 15, 17]);
  assert.deepEqual(now(SIMPSON.split("\n").slice(0, 11).join("\n"), link), ["gone"]);
  // the same lines in another function do not count while its own function is there
  const twice = SIMPSON + SIMPSON.split("\n").slice(8, 15).join("\n").replace("simpson", "again") + "\n";
  assert.deepEqual(now(twice.replace("weight = 4", "weight = 5"), link), ["changed", 11, 14, [13], 1]);
  // lines that are in another function now have to be looked at again
  const moved = edit(SIMPSON, ["    total = f(a) + f(b)\n    for", "    total = helper(f)\n    for"], ["print(simpson", "def helper(f):\n    total = f(a) + f(b)\n\nprint(simpson"]);
  assert.deepEqual(now(moved, linkToLines(SIMPSON, 11, 11)), ["gone"]); // one line is too little to be sure
  const gone = links.find(links.codeLines(moved, "simpson.py"), linkToLines(SIMPSON, 11, 11));
  assert.equal(links.codeLines(moved, "simpson.py")[gone.at].words, "def simpson(f, a, b, n):"); // but their function is known
  // of two lines, one is enough to find them in their function
  const pair = linkToLines(SIMPSON, 13, 14);
  assert.deepEqual(now(edit(SIMPSON, ["weight * f(a + i * h)", "weight * f(i * h)"]), pair), ["changed", 13, 13, [], 1]);
  const body = SIMPSON.split("\n").slice(10, 14).join("\n");
  const taken = edit(SIMPSON, [body, "    total = helper(f)"], ["print(simpson", `def helper(f):\n${body}\n\nprint(simpson`]);
  assert.deepEqual(now(taken, link), ["changed", 16, 19, [], 0]);
  // a property has two functions of one name
  const property = "class A:\n    @property\n    def x(self):\n        a = 1\n        b = 2\n        return 3\n\n    @x.setter\n    def x(self, v):\n        a = 1\n        b = 2\n        self.v = v\n";
  assert.deepEqual(now(property, linkToLines(property, 10, 12)), ["same", 10, 12]);
  // a program without functions
  const script = "n = 10\nh = 1 / n\nt = 0\nfor i in range(n):\n    t += h\nprint(t)\n";
  const part = linkToLines(script, 2, 5, "script.py");
  assert.equal(part.function, undefined);
  assert.deepEqual(now(script, part, "script.py"), ["same", 2, 5]);
  assert.deepEqual(now("import math\n" + edit(script, ["1 / n", "2 / n"]), part, "script.py"), ["changed", 4, 6, [], 1]);
});

test("functions are found in the text of many languages", () => {
  const at = (file, line, text) => {
    const lines = links.codeLines(text, file);
    const f = links.functionAt(lines, line - 1);
    return f && [f.name, lines[f.at].number + 1, lines[f.end].number + 1];
  };
  const python = "@njit\ndef f(\n    x,\n    y,\n):\n    return x\n\nend = 3\n\nclass Ising:\n    def flip(self, i):\n        # turn it\n        self.s[i] *= -1\n";
  assert.deepEqual(at("a.py", 6, python), ["f", 2, 6]);
  assert.equal(at("a.py", 8, python), null);
  assert.deepEqual(at("a.py", 12, python), ["Ising.flip", 11, 13]);
  assert.deepEqual(at("a.py", 10, python), ["Ising", 10, 13]);
  const wrapped = 'class Ising(\n    Model,\n):\n    def flip(self, i):\n        """Uses the\n        function described in\n            Smith.\n        """\n        pass\n';
  assert.deepEqual(at("a.py", 9, wrapped), ["Ising.flip", 4, 9]);
  assert.deepEqual(at("a.py", 7, wrapped), ["Ising.flip", 4, 9]);
  const c = "#include <math.h>\n\nstatic double f(double x)\n{\n    double y = g(x);\n#ifdef FAST\n    y = h(x);\n#endif\n    return y;\n}\n\nint main(void) {\n  if (f(1)) {\n    return 1;\n  } else {\n    return 0;\n  }\n}\n";
  assert.deepEqual(at("a.c", 9, c), ["f", 3, 10]);
  assert.deepEqual(at("a.c", 16, c), ["main", 12, 18]);
  const cpp = "template <typename T>\nvoid Ising<T>::flip(int i) {\n  s[i] = -s[i];\n}\n\nclass Ising {\npublic:\n  void flip(int i);\nprivate:\n  int n;\n};\n";
  assert.deepEqual(at("a.cpp", 3, cpp), ["Ising<T>::flip", 2, 4]);
  assert.deepEqual(at("a.cpp", 1, cpp), ["Ising<T>::flip", 2, 4]);
  assert.deepEqual(at("a.cpp", 10, cpp), ["Ising", 6, 11]);
  assert.deepEqual(at("a.pyx", 2, "cdef inline double simpson(double a, double b):\n    return a\n"), ["simpson", 1, 2]);
  assert.deepEqual(at("a.js", 2, "const f = async (x) => {\n  return x;\n};\n"), ["f", 1, 3]);
  const fortran = "module rules\ncontains\nreal function simpson(f, a, b, n)\nreal :: a, b\ndo i = 1, n\ns = s + f(i)\nend do\nend function simpson\nSUBROUTINE other(x)\nx = 1\nEND SUBROUTINE\nend module\n";
  assert.deepEqual(at("a.f90", 6, fortran), ["simpson", 3, 8]);
  assert.deepEqual(at("a.f90", 10, fortran), ["other", 9, 11]);
  assert.deepEqual(at("a.f90", 2, "real(kind=8) function f(x) result(y)\ny = x\nend function\n"), ["f", 1, 3]);
  assert.deepEqual(at("a.f", 3, "      real*8 function f(x)\nc     twice\n      f = 2 * x\n      end\n"), ["f", 1, 4]);
  const matlab = "function S = simpson(f, a, b, n)\n% Simpson's rule\nh = (b - a) / n;\nfor i = 1:n\n  S = S + f(i);\nend\nend\n\nfunction y = g(x)\ny = x;\n";
  assert.deepEqual(at("a.m", 5, matlab), ["simpson", 1, 7]);
  assert.deepEqual(at("a.m", 10, matlab), ["g", 9, 10]);
  const julia = "module Rules\nf(x) = x^2\nfunction simpson(f, a, b, n)\n    if n > 2\n        n = 2\n    end\n    n\nend\nend\n";
  assert.deepEqual(at("a.jl", 6, julia), ["simpson", 3, 8]);
  assert.deepEqual(at("a.jl", 2, julia), ["f", 2, 2]);
  const r = "simpson <- function(f, a, b, n) {\n  h <- (b - a) / n\n  h\n}\n";
  assert.deepEqual(at("a.R", 2, r), ["simpson", 1, 4]);
  const go = "func (s *Sim) Step(n int) {\n\ts.t++\n}\n";
  assert.deepEqual(at("a.go", 2, go), ["Step", 1, 3]);
  const rust = "impl Sim {\n    pub fn step(&mut self) {\n        self.t += 1;\n    }\n}\n";
  assert.deepEqual(at("a.rs", 3, rust), ["step", 2, 4]);
  assert.deepEqual(at("a.lua", 2, "local function energy(s)\n  return 0\nend\n"), ["energy", 1, 3]);
  // what only looks like a definition
  for (const [file, ...calls] of [
    ["a.py", "x = simpson(f, 0, 1,", "return simpson(f, 0,", "function of the angle", "classes = 3"],
    ["a.c", "x = simpson(f, 0, 1,", "return simpson(f, 0,", "else if (simpson(f,", "printf(\"function f(x)\");", "simpson(f, 0, 1);"],
    ["a.f90", "call simpson(f, a", "x = simpson(f, 0, &", "end function simpson", "module procedure f", "use function_tools"],
    ["a.m", "y(3) = g(x", "x = simpson(f, 0, 1);", "end"],
    ["a.tex", "function f is", "the class of", "This is a test (f"],
  ]) for (const call of calls) assert.equal(links.codeLines(call, file)[0].name, "", call);
});

test("links work in unindented programs and to whole functions in C", () => {
  const matlab = "function S = simpson(f, a, b, n)\nh = (b - a) / n;\nS = h;\nend\n\nfunction y = g(x)\ny = x;\nend\n";
  const link = linkTo(matlab, 2, "s.m");
  assert.deepEqual(now(matlab, link, "s.m"), ["same", 1, 4]);
  assert.deepEqual(now(edit(matlab, ["S = h;", "S = 2 * h;\n% twice"]), link, "s.m"), ["changed", 1, 5, [3], 1]);
  const c = "double area(double r)\n{\n    return 3.14 * r * r;\n}\n\nint main(void)\n{\n    area(1);\n    return 0;\n}\n";
  const area = linkTo(c, 3, "a.c");
  assert.deepEqual(now(c, area, "a.c"), ["same", 1, 4]);
  assert.deepEqual(now(edit(c, ["3.14 *", "M_PI *"]), area, "a.c"), ["changed", 1, 4, [3], 1]);
  assert.deepEqual(now(edit(c, ["double area(double r)", "static double area(double r, double q)"]), area, "a.c"), ["changed", 1, 4, [1], 1]);
});

test("a link written by hand has not been checked", () => {
  assert.deepEqual(now(SIMPSON, { function: "simpson" }), ["changed", 9, 15, [], 0]);
  assert.deepEqual(now(SIMPSON, { function: "nothing" }), ["gone"]);
  assert.deepEqual(now(SIMPSON, {}), ["gone"]);
});

// ------------------------------------------------------------------ the file

const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "rlib-links-"));
after(() => fs.rmSync(TMP, { recursive: true }));
const place = (...parts) => {
  const p = path.join(TMP, ...parts);
  fs.mkdirSync(path.dirname(p), { recursive: true });
  return p;
};

test("the file is the nearest one, within the repository or the open folder", () => {
  const program = place("work", "thesis", "code", "a.py");
  const [work, thesis, code] = ["work", "work/thesis", "work/thesis/code"].map((dir) => path.join(TMP, dir));
  const folder = (home) => path.dirname(links.fileFor(program, home));
  assert.equal(folder(thesis), thesis);
  assert.equal(folder(""), code); // no folder is open
  fs.writeFileSync(path.join(work, links.FILE), ""); // not this project's
  assert.equal(folder(thesis), thesis);
  assert.equal(folder(work), work);
  fs.mkdirSync(path.join(thesis, ".git"));
  assert.equal(folder(work), thesis); // or it would not go with the repository
  assert.equal(folder(code), code);
  fs.writeFileSync(path.join(thesis, links.FILE), "");
  for (const home of [work, thesis, code, ""]) assert.equal(folder(home), thesis);

  const file = path.join(thesis, links.FILE);
  assert.equal(links.nameIn(file, program), "code/a.py");
  assert.equal(links.programOf(file, { file: "code/a.py" }), program);
});

test("links are kept in one order, and what is not known stays", () => {
  const file = place("order", links.FILE);
  assert.deepEqual(links.read(file), []);
  const link = (name, f) => ({ file: name, function: f, cite: "Smith, p. 3", source: { title: "T" } });
  links.change(file, (all) => [...all, link("b.py", "g"), link("a.py", "z"), link("b.py", "f")]);
  assert.deepEqual(links.read(file).map((l) => l.file + l.function), ["a.pyz", "b.pyf", "b.pyg"]);
  const data = JSON.parse(fs.readFileSync(file, "utf8"));
  assert.equal(data.version, 1);
  data.note = "ours";
  data.links[0].why = "by hand";
  fs.writeFileSync(file, JSON.stringify(data, null, 1).replace(/\n/g, "\r\n"));
  links.change(file, (all) => all.filter((l) => l.function !== "g"));
  const text = fs.readFileSync(file, "utf8");
  assert.equal(text.split("\n").length, text.split("\r\n").length);
  assert.equal(JSON.parse(text).note, "ours");
  assert.equal(JSON.parse(text).links[0].why, "by hand");
  assert.equal(JSON.parse(text).links.length, 2);
});

test("a file that cannot be read is left alone", () => {
  const file = place("broken", links.FILE);
  for (const [text, says] of [
    ['{"version": 1, "links": [\n<<<<<<< HEAD\n]}', /not valid JSON/],
    ['{"version": 2, "links": []}', /newer version/],
    ['{"version": 1}', /no list of links/],
  ]) {
    fs.writeFileSync(file, text);
    assert.throws(() => links.read(file), says);
    assert.throws(() => links.change(file, () => []), says);
    assert.equal(fs.readFileSync(file, "utf8"), text);
  }
  // what is not a link is not used, and stays
  fs.writeFileSync(file, String.fromCharCode(0xfeff) + '{"links": [{"file": "a.py"}, 3, null, {"file": "a.py", "cite": "Smith"}]}');
  links.change(file, (all) => all);
  assert.deepEqual(links.read(file), [{ file: "a.py", cite: "Smith" }]);
  assert.equal(JSON.parse(fs.readFileSync(file, "utf8")).links.length, 4);
});

test("a file cannot name programs outside its folder", () => {
  const file = place("foreign", links.FILE);
  const names = ["../a.py", "b/../../a.py", "/etc/passwd", "\\\\server\\share\\a.py", "//server/share/a.py", "C:/a.py", "b/..a/c..py"];
  fs.writeFileSync(file, JSON.stringify({ links: names.map((name) => ({ file: name, cite: "Smith" })) }));
  assert.deepEqual(links.read(file).map((l) => l.file), ["b/..a/c..py"]);
});

test("a notebook is read cell by cell", () => {
  const file = place("analysis.ipynb");
  const cells = [{ cell_type: "markdown", source: ["# Title"] }, { cell_type: "code", source: ["def f(x):\n", "    return x"] }, { cell_type: "code", source: "f(1)" }];
  fs.writeFileSync(file, JSON.stringify({ cells }));
  assert.deepEqual(links.texts(file), [{ text: "def f(x):\n    return x", file: "cell.py" }, { text: "f(1)", file: "cell.py" }]);
  fs.writeFileSync(file, JSON.stringify({ cells: cells.slice(2), metadata: { language_info: { file_extension: ".jl" } } }));
  assert.deepEqual(links.texts(file), [{ text: "f(1)", file: "cell.jl" }]);
  fs.writeFileSync(file, "");
  assert.deepEqual(links.texts(file), []);
});

test("two links are for one piece of code, or not", () => {
  const [f, g] = [linkTo(SIMPSON, 12), linkTo(SIMPSON, 5)];
  assert.ok(links.samePiece(f, { ...f, starts: "def simpson(f):", lines: "" }));
  assert.ok(!links.samePiece(f, g));
  const [part, other] = [linkToLines(SIMPSON, 11, 13), linkToLines(SIMPSON, 12, 14)];
  assert.ok(links.samePiece(part, { ...part }));
  assert.ok(!links.samePiece(part, other));
  assert.ok(!links.samePiece(part, f));
});

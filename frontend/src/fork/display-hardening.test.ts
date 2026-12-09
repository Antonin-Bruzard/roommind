/// <reference types="vite/client" />
import { describe, expect, test } from "vitest";

/**
 * Textual guard: fails when a source file still turns a string into markup. Concatenation
 * tricks (for example `el["inner" + "HTML"]`) are out of reach of a text search on purpose.
 *
 * The only allowed form lives in the help texts, which render the integration's own bundled
 * strings: either `unsafeHTML(localize("schedule.help_…", lang))` or `unsafeHTML(` followed
 * only by concatenated string literals. Any other use fails, as does an aliased import.
 */
const ALLOWED_FILE = "components/room-detail/edit-dialog-help.ts";

const SINKS: Array<{ name: string; re: RegExp }> = [
  { name: "innerHTML", re: /\binnerhtml\b/i },
  { name: "outerHTML", re: /\bouterhtml\b/i },
  { name: "insertAdjacentHTML", re: /insertadjacenthtml/i },
  { name: "document.write", re: /document\s*\.\s*writeln?\b/i },
  { name: "unsafeHTML", re: /\bunsafehtml\b/i },
  { name: "unsafeSVG", re: /\bunsafesvg\b/i },
  { name: "unsafeMathML", re: /\bunsafemathml\b/i },
  { name: "unsafeStatic", re: /\bunsafestatic\b/i },
  { name: "setHTMLUnsafe", re: /sethtmlunsafe/i },
  { name: "parseHTMLUnsafe", re: /parsehtmlunsafe/i },
  { name: "createContextualFragment", re: /createcontextualfragment/i },
  { name: "parseFromString", re: /parsefromstring/i },
  { name: "srcdoc", re: /\bsrcdoc\b/i },
  { name: "ha-markdown", re: /\bha-markdown\b/i },
];

const UNSAFE_IMPORT_RE = /(?:import|export)\s+([^;]*?)\s+from\s+["']([^"']+)["']/g;

function importViolations(file: string, text: string): string[] {
  const out: string[] = [];
  for (const match of text.matchAll(UNSAFE_IMPORT_RE)) {
    const clause = match[1].trim();
    const module = match[2];
    if (/lit\/static-html/.test(module)) out.push(`${file}: import ${module}`);
    if (/lit\/directives\/unsafe-(?:html|svg|mathml)/.test(module)) {
      const canonical = /unsafe-html\.js$/.test(module) && /^\{\s*unsafeHTML\s*\}$/.test(clause);
      if (!(file === ALLOWED_FILE && canonical)) out.push(`${file}: import ${module} (${clause})`);
    }
  }
  return out;
}

/** Argument text between the parenthesis at `open` and its match, quotes respected. */
function argumentAt(text: string, open: number): string | null {
  let depth = 0;
  let quote: string | null = null;
  let escaped = false;
  for (let i = open; i < text.length; i++) {
    const c = text[i];
    if (quote) {
      if (escaped) escaped = false;
      else if (c === "\\") escaped = true;
      else if (c === quote) quote = null;
      continue;
    }
    if (c === '"' || c === "'" || c === "`") quote = c;
    else if (c === "(") depth++;
    else if (c === ")" && --depth === 0) return text.slice(open + 1, i);
  }
  return null;
}

function isLiteralConcatenation(arg: string): boolean {
  if (!/["']/.test(arg)) return false;
  const stripped = arg.replace(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/g, '""');
  return /^\s*(?:""\s*\+\s*)*""\s*$/.test(stripped);
}

function isAllowedHelpArgument(arg: string): boolean {
  let trimmed = arg.trim();
  if (trimmed.endsWith(",")) trimmed = trimmed.slice(0, -1).trim();
  if (/^localize\(\s*"schedule\.help_[a-z0-9_]+"\s*,\s*lang\s*\)$/i.test(trimmed)) return true;
  return isLiteralConcatenation(trimmed);
}

function sourceViolations(file: string, text: string): string[] {
  const out = importViolations(file, text);

  for (const sink of SINKS) {
    if (!sink.re.test(text)) continue;
    if (sink.name === "unsafeHTML" && file === ALLOWED_FILE) continue;
    out.push(`${file}: ${sink.name}`);
  }

  if (file === ALLOWED_FILE) {
    // One occurrence per allowed direct call plus the single named import; anything else
    // (a reference, a callback handed to `.map`, a call split by a comment) is a violation.
    const uses = text.match(/\bunsafeHTML\b/g)?.length ?? 0;
    const direct = text.match(/\bunsafeHTML\(/g)?.length ?? 0;
    if (uses && uses !== direct + 1)
      out.push(`${file}: unsafeHTML used other than as a direct call`);
    for (const call of text.matchAll(/unsafeHTML\s*\(/g)) {
      const open = call.index! + call[0].length - 1;
      const arg = argumentAt(text, open);
      if (arg == null || !isAllowedHelpArgument(arg)) {
        out.push(`${file}: unsafeHTML with an unexpected argument`);
      }
    }
  }
  return out;
}

const SOURCES = import.meta.glob("../**/*.{ts,js,mts,cts,tsx,jsx}", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

const LOCALES = import.meta.glob("../locales/*.json", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

// Derived from the help file so a key added by the upstream is covered.
const HELP_KEYS = [
  ...new Set(
    [
      ...(SOURCES[`../${ALLOWED_FILE}`] ?? "").matchAll(/unsafeHTML\(\s*localize\(\s*"([^"]+)"/g),
    ].map((match) => match[1]),
  ),
];

const INLINE_TAGS = new Set(["code", "strong", "b", "em", "i", "br"]);

describe("string to markup guard", () => {
  test("no source builds markup from a string outside the allowed form", () => {
    const violations: string[] = [];
    for (const [path, text] of Object.entries(SOURCES)) {
      if (path.endsWith(".test.ts")) continue;
      const file = path.replace(/^\.\.\//, "");
      violations.push(...sourceViolations(file, text));
    }
    expect(violations).toEqual([]);
  });

  test("a call with a dynamic argument in the help file is rejected", () => {
    const text =
      'import { unsafeHTML } from "lit/directives/unsafe-html.js";\n' +
      "const x = unsafeHTML(someValue);\n";
    expect(sourceViolations(ALLOWED_FILE, text)).not.toEqual([]);
  });

  test("an aliased import is rejected", () => {
    const text =
      'import { unsafeHTML as render } from "lit/directives/unsafe-html.js";\n' +
      'const x = render("<b>x</b>");\n';
    expect(sourceViolations(ALLOWED_FILE, text)).not.toEqual([]);
  });

  test("a reference or a callback is rejected", () => {
    const imported = 'import { unsafeHTML } from "lit/directives/unsafe-html.js";\n';
    for (const body of [
      "const r = unsafeHTML;\nr(v);\n",
      "values.map(unsafeHTML);\n",
      "unsafeHTML /* c */ (someValue);\n",
    ]) {
      expect(sourceViolations(ALLOWED_FILE, imported + body)).not.toEqual([]);
    }
  });

  test("the allowed help forms pass", () => {
    const text =
      'import { unsafeHTML } from "lit/directives/unsafe-html.js";\n' +
      'const a = unsafeHTML(localize("schedule.help_block", lang));\n' +
      "const b = unsafeHTML('<span>' + 'text' + '</span>');\n";
    expect(sourceViolations(ALLOWED_FILE, text)).toEqual([]);
  });

  test("a markup assignment is rejected", () => {
    expect(sourceViolations("components/other.ts", "el.innerHTML = value;")).not.toEqual([]);
  });

  test("the help file yields its keys", () => {
    expect(HELP_KEYS.length).toBeGreaterThan(0);
  });
});

describe("allowed inline markup in the help strings", () => {
  for (const [path, text] of Object.entries(LOCALES)) {
    const file = path.replace(/^\.\.\//, "");
    const strings = JSON.parse(text) as Record<string, string>;
    test(file, () => {
      for (const key of HELP_KEYS) {
        const value = strings[key] ?? "";
        expect(value, `${file}: ${key} has a placeholder`).not.toMatch(/[{}]/);
        const tags = [...value.matchAll(/<\s*\/?\s*([a-zA-Z0-9]+)/g)].map((m) =>
          m[1].toLowerCase(),
        );
        const unexpected = tags.filter((tag) => !INLINE_TAGS.has(tag));
        expect(unexpected, `${file}: ${key}`).toEqual([]);
        const rest = value.replace(/<\/?(?:code|strong|b|em|i)>|<br\s*\/?>/g, "");
        expect(rest, `${file}: ${key} strict`).not.toMatch(/<[a-zA-Z/!]/);
      }
    });
  }
});

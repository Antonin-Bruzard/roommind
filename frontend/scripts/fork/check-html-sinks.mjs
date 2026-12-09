// Fails the build when frontend/src still builds HTML from a string. Every match must be
// listed in ALLOWLIST with a justification; values coming from Home Assistant state,
// attributes or configuration must go through textContent, a DOM element or a lit template.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../../src", import.meta.url));

const SINKS = ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "unsafeHTML"];

// Files that may use a marker, with the reason. Keep this list minimal.
const ALLOWLIST = [
  {
    file: "components/room-detail/edit-dialog-help.ts",
    sinks: ["unsafeHTML"],
    reason:
      "Renders the integration's own bundled help strings (src/locales/*.json): static content " +
      "shipped with the integration, never Home Assistant state, attributes or configuration.",
  },
];

function walk(dir) {
  const out = [];
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) out.push(...walk(path));
    else if (/\.(ts|js|mjs|tsx|jsx)$/.test(entry)) out.push(path);
  }
  return out;
}

const allowed = (file, marker) =>
  ALLOWLIST.some((entry) => entry.file === file && entry.sinks.includes(marker));

let bad = 0;
for (const path of walk(root)) {
  const file = relative(root, path).split(sep).join("/");
  readFileSync(path, "utf8")
    .split(/\r?\n/)
    .forEach((line, i) => {
      for (const marker of SINKS) {
        if (!line.includes(marker) || allowed(file, marker)) continue;
        console.error(`check-html-sinks: ${file}:${i + 1} builds HTML from a string (${marker})`);
        bad++;
      }
    });
}

if (bad > 0) {
  console.error(
    "check-html-sinks: build text with textContent, a DOM element or a lit template instead.",
  );
  process.exit(1);
}

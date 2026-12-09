// Fails the build when a bundle no longer registers its element: a tree-shaken import once
// left the dashboard card bundle without the card (it built fine, dashboards showed an error).
import { readFileSync } from "node:fs";

const out = process.env.CHECK_BUNDLES_DIR
  ? new URL(`file://${process.env.CHECK_BUNDLES_DIR.replace(/\/?$/, "/")}`)
  : new URL("../../custom_components/roommind/frontend/", import.meta.url);
const bundles = [
  ["roommind-panel.js", "roommind-panel"],
  ["roommind-card.js", "roommind-room-card"],
];

let failed = false;
for (const [file, tag] of bundles) {
  const code = readFileSync(new URL(file, out), "utf8");
  if (!code.includes("customElements.define") || !code.includes(tag)) {
    console.error(`check-bundles: ${file} does not define <${tag}>`);
    failed = true;
  }
}
// The card bundle ships only a subset of the strings: the fork's pill texts must be in it,
// or the pills show bare keys on dashboards.
const card = readFileSync(new URL("roommind-card.js", out), "utf8");
for (const key of ["fork.hero.wake_admin", "fork.hero.guest"]) {
  if (!card.includes(key)) {
    console.error(`check-bundles: roommind-card.js lacks the string ${key}`);
    failed = true;
  }
}
// Both bundles carry the fork's elements: every define must be guarded by customElements.get.
// The minifier may use any quote style (backticks in practice), so the pattern accepts all three.
for (const [file] of bundles) {
  const code = readFileSync(new URL(file, out), "utf8");
  const tags = [...code.matchAll(/customElements\.define\((["'`])(rs-fork-[a-z-]+)\1/g)].map(
    (m) => m[2],
  );
  if (tags.length === 0) {
    console.error(
      `check-bundles: ${file} defines no rs-fork-* element (check the pattern or the bundle)`,
    );
    failed = true;
  }
  for (const tag of tags) {
    const guarded = new RegExp(
      `customElements\\.get\\((["'\`])${tag}\\1\\)\\s*(\\|\\||\\?\\s*void 0\\s*:)\\s*customElements\\.define\\(\\1${tag}\\1`,
    );
    if (!guarded.test(code)) {
      console.error(`check-bundles: ${file} defines ${tag} without a customElements.get guard`);
      failed = true;
    }
  }
}
process.exit(failed ? 1 : 0);

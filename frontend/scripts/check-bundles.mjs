// Fails the build when a bundle no longer registers its element: a tree-shaken import once
// left the dashboard card bundle without the card (it built fine, dashboards showed an error).
import { readFileSync } from "node:fs";

const out = new URL("../../custom_components/roommind/frontend/", import.meta.url);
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
// Both bundles carry the fork's elements: each define must be guarded.
for (const [file] of bundles) {
  const code = readFileSync(new URL(file, out), "utf8");
  if (
    /customElements\.define\("rs-fork-[a-z-]+"/.test(code) &&
    !code.includes('customElements.get("rs-fork-pills")')
  ) {
    console.error(`check-bundles: ${file} defines rs-fork-pills without a guard`);
    failed = true;
  }
}
process.exit(failed ? 1 : 0);

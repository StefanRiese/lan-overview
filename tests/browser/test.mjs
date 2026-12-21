// Browser test of the overview page: starts the server with the test fixtures,
// clicks through it in Chromium and fails on any wrong result or page error.
import { chromium } from "playwright";
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, existsSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";

const root = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const fix = join(root, "tests", "fixtures");
const tmp = mkdtempSync(join(tmpdir(), "lan-overview-"));
const ready = join(tmp, "port");
const server = spawn("python3", ["-m", "lan_overview", "--state", join(tmp, "state"), "--config", join(fix, "config.json"),
  "--sites", join(fix, "sites"), "--port", "0", "--serve-sites", "--ready-file", ready], { cwd: root, stdio: "inherit" });
for (let i = 0; i < 100 && !(existsSync(ready) && readFileSync(ready, "utf8")); i++) await new Promise((r) => setTimeout(r, 100));
const URL = `http://127.0.0.1:${readFileSync(ready, "utf8")}/`;

const errors = [];
const browser = await chromium.launch();
let step = "start";
try {
  const ctx = await browser.newContext({ viewport: { width: 1100, height: 900 } });
  const p = await ctx.newPage();
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("dialog", (d) => d.accept());
  const titles = async (sec) => p.locator(`#${sec} a.card h3`).allTextContents();
  const waitText = (sel, text) => p.locator(sel).filter({ hasText: text }).first().waitFor();

  step = "page loads with the starting config";
  await p.goto(URL);
  await waitText("#sites h3", "Alpha & Co");
  assert.equal(await p.title(), "Test overview");
  assert.deepEqual(await titles("sites"), ["Alpha & Co", "Beta renamed"]);
  assert.deepEqual(await titles("network"), ["Net one", "Router two"]);
  assert.deepEqual(await titles("mine"), ["Mine one"]);
  assert.equal(await p.locator("#sites a.card").first().getAttribute("target"), "_blank");
  assert.ok(await p.locator('#network a.card:has(h3:text-is("Net one")) img').evaluate((i) => i.complete && i.naturalWidth > 0));
  assert.equal(await p.locator('#network a.card:has(h3:text-is("Router two")) .noicon svg').count(), 1, "router symbol by name");
  assert.equal(await p.locator('#sites a.card:has(h3:text-is("Beta renamed")) .noicon svg').count(), 1, "chosen symbol");
  assert.equal(await p.locator(".tools:visible").count(), 0, "no edit buttons outside edit mode");

  step = "settings: title, section name, hide a section";
  await p.click("#gear");
  await p.fill("#settings-form input[name=title]", "My home");
  await p.fill("#settings-form input[name=name-network]", "Devices");
  await p.uncheck("#settings-form input[name=show-mine]");
  await p.click('#settings-form button[value=save]');
  await waitText("#title", "My home");
  assert.equal(await p.title(), "My home");
  assert.equal(await p.locator('section[data-section=network] .name').textContent(), "Devices");
  assert.ok(await p.locator('section[data-section=mine]').isHidden());

  step = "edit mode: add a link with an automatic icon";
  await p.click("#gear");
  await p.check("#settings-form input[name=show-mine]");
  await p.click('#settings-form button[value=save]');
  await p.click("#gear");
  await p.click("#edit-cards");
  assert.ok(await p.locator("#editbar").isVisible());
  await p.click('[data-add=mine]');
  await p.fill("#item-form input[name=title]", "Mein Drucker");
  await p.fill("#item-form input[name=url]", "127.0.0.1:9");
  assert.equal(await p.locator("#iconprev svg").count(), 1, "preview shows the printer symbol");
  await p.click("#item-save");
  await waitText("#mine h3", "Mein Drucker");
  assert.equal(await p.locator('#mine a.card:has(h3:text-is("Mein Drucker")) .noicon svg').count(), 1);

  step = "edit a link: move it to the other section";
  await p.locator('#mine .tools button[aria-label="Edit Mein Drucker"]').click();
  assert.equal(await p.inputValue("#item-form input[name=title]"), "Mein Drucker");
  await p.selectOption("#item-form select[name=section]", "network");
  await p.click("#item-save");
  await waitText("#network h3", "Mein Drucker");

  step = "site settings: rename and hide";
  await p.locator('#sites .tools button[aria-label="Edit Alpha & Co"]').click();
  await p.fill("#item-form input[name=title]", "Alpha site");
  await p.check("#item-form input[name=hidden]");
  await p.click("#item-save");
  await waitText("#sites h3", "Alpha site");

  step = "arrange: arrows and drag";
  await p.locator('#network a.card').nth(1).locator('.mv button[aria-label^="Move earlier"]').click();
  await p.locator('#network a.card').nth(0).dragTo(p.locator('#network a.card').nth(2), { targetPosition: { x: 250, y: 60 } });
  await p.waitForTimeout(300);
  const arranged = await titles("network");
  const pages = ctx.pages().length;
  await p.locator("#network a.card").first().click({ position: { x: 100, y: 30 } });
  await p.waitForTimeout(300);
  assert.equal(ctx.pages().length, pages, "a click while editing opens nothing");

  step = "remove a link";
  await p.locator('#mine .tools button[aria-label="Remove Mine one"]').click();
  await p.locator("section[data-section=mine] .empty").waitFor({ state: "visible" });

  step = "everything kept after a reload, hidden site gone outside edit mode";
  await p.click("#done");
  await p.reload();
  await waitText("#title", "My home");
  assert.deepEqual(await titles("network"), arranged);
  assert.deepEqual(await titles("sites"), ["Beta renamed"]);

  step = "a normal click opens a new tab";
  const [popup] = await Promise.all([ctx.waitForEvent("page"), p.locator("#sites a.card").first().click()]);
  assert.match(popup.url(), /\/beta\/$/);
  await popup.close();

  step = "backup: download and load";
  const cfg = await (await p.request.get(URL + "api/config")).json();
  assert.equal(cfg.settings.title, "My home");
  cfg.settings.title = "Restored";
  const file = join(tmp, "backup.json");
  (await import("node:fs")).writeFileSync(file, JSON.stringify(cfg));
  await p.click("#gear");
  await p.setInputFiles("#config-file", file);
  await waitText("#title", "Restored");

  step = "theme: dark, light and automatic";
  const bg = () => p.evaluate(() => getComputedStyle(document.body).backgroundColor);
  const setTheme = async (t) => {
    await p.click("#gear");
    await p.locator(`#settings-form .segmented label:has(input[value=${t}])`).click();
    assert.ok(await p.locator(`#settings-form input[name=theme][value=${t}]`).isChecked());
    await p.click('#settings-form button[value=save]');
    await p.waitForTimeout(300);
  };
  await p.emulateMedia({ colorScheme: "light" });
  await setTheme("dark");
  assert.equal(await bg(), "rgb(27, 27, 29)", "dark chosen");
  await p.reload();
  await waitText("#title", "Restored");
  assert.equal(await bg(), "rgb(27, 27, 29)", "dark kept after reload");
  await setTheme("light");
  await p.emulateMedia({ colorScheme: "dark" });
  assert.equal(await bg(), "rgb(245, 244, 241)", "light chosen beats a dark device");
  await setTheme("auto");
  assert.equal(await bg(), "rgb(27, 27, 29)", "automatic follows the dark device");
  await p.emulateMedia({ colorScheme: "light" });
  assert.equal(await bg(), "rgb(245, 244, 241)", "automatic follows the light device");

  step = "status page: linked from the footer, pages answer";
  await p.setViewportSize({ width: 1100, height: 900 });
  await p.click('#footer a:text-is("Server status")');
  await p.waitForURL(/\/_overview\/status\.html$/);
  await p.locator("#pages tbody tr").first().waitFor();
  assert.deepEqual(await p.locator("#pages tbody tr td:nth-child(2)").allTextContents(), ["/", "/alpha/", "/beta/", "/empty/"]);
  await p.locator("#pages .pill:not(:text('checking…'))").nth(3).waitFor();
  const answers = await p.locator("#pages tbody tr td:nth-child(3)").allTextContents();
  assert.ok(answers.slice(0, 3).every((a) => a.startsWith("OK")), `answers: ${answers}`);
  assert.equal(answers[3], "error 404", "a folder without index.html does not answer");
  assert.ok(await p.locator("#server .fact").count() >= 2);
  await p.screenshot({ path: join(tmp, "..", "lan-overview-status.png"), fullPage: true });
  await p.goBack();
  await waitText("#title", "Restored");

  step = "phones: no descriptions";
  await p.setViewportSize({ width: 390, height: 800 });
  assert.equal(await p.locator("a.card p:visible").count(), 0);

  assert.deepEqual(errors, [], "page errors");
  console.log("browser test: all steps passed");
} catch (err) {
  console.error(`browser test failed at: ${step}`);
  console.error(err);
  process.exitCode = 1;
} finally {
  await browser.close();
  server.kill();
  rmSync(tmp, { recursive: true, force: true });
}

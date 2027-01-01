// Mounted under apps/apply/e2e in the fresh test checkout. Stdout is a private
// pipe to pytest. Never report URLs, input, rendered text, requests or stacks.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { chromium, expect } from "@playwright/test";

const input = createInterface({ input: process.stdin });
const lines = input[Symbol.asyncIterator]();
const counts = {
  controls: 0, menus: 0, posts: 0, blocked: 0, page_errors: 0, english_reason_arabic_only: 0, health_status: 0,
};
const wait = expect.configure({ timeout: 10000 });
const report = (step, line = 0, caller = 0) =>
  process.stdout.write(JSON.stringify({ step, ...counts, line, caller }) + "\n");
async function persisted(step) {
  report(step);
  assert.equal((await lines.next()).value, "ok");
}

async function journey(browser, { base, language, width, phone, digits, poster, slug, name }) {
  assert.equal(base, "http://127.0.0.1:25587");
  assert(["en", "fa"].includes(language) && [375, 1440].includes(width));
  const copy = JSON.parse(readFileSync("src/i18n/messages/" + language + ".json", "utf8"));
  const mobile = width === 375;
  const fa = language === "fa";
  const prefix = fa ? "" : "/en";
  const localized = (value) => fa ? value.replace(/[0-9]/g, (d) => "۰۱۲۳۴۵۶۷۸۹"[Number(d)]) : value;
  const context = await browser.newContext({
    locale: fa ? "fa-IR" : "en-US",
    timezoneId: "Asia/Tehran",
    viewport: { width, height: mobile ? 812 : 940 },
    isMobile: mobile, hasTouch: mobile, reducedMotion: "reduce", serviceWorkers: "block",
  });
  await context.route("**/*", (route) => {
    if (route.request().url().startsWith(base + "/")) return route.continue();
    counts.blocked++;
    return route.abort();
  });
  const page = await context.newPage();
  const writes = [];
  page.on("pageerror", () => counts.page_errors++);
  page.on("response", (response) => {
    if (response.request().method() === "POST") {
      writes.push(response.status());
      counts.posts++;
    }
  });
  page.setDefaultTimeout(10000);
  const loc = (selector) => page.locator(selector);
  const field = (key) => loc('input[name="' + key + '"]');
  const primary = loc("main form button[type=submit]:not([name])");
  const fix = loc('main a[href$="/fix"]');
  const start = field("earliest_start_native");

  async function frame(posts, step) {
    await wait(loc("main h1")).toBeVisible();
    await wait(loc("html")).toHaveAttribute("lang", language);
    await wait(loc("html")).toHaveAttribute("dir", fa ? "rtl" : "ltr");
    await wait(loc("main [role=alert]")).toHaveCount(0);
    await wait(loc("#language")).toBeEnabled();
    if (step) {
      await wait(loc('[data-slot=steps] li[aria-current=step] p')).toHaveText(copy.apply.steps[step]);
    }
    assert(await page.evaluate(async (width) => {
      await document.fonts.ready;
      return innerWidth === width && document.documentElement.scrollWidth <= width + 1 &&
        [...document.querySelectorAll("[data-slot=steps] p")].every((p) => p.scrollWidth <= p.clientWidth + 1);
    }, width));
    assert.deepEqual(writes, Array(posts).fill(303));
    assert.equal(counts.blocked + counts.page_errors, 0);
  }

  async function control(target) {
    await wait(target).toBeVisible();
    await wait(target).toBeEnabled();
    await wait(target).toHaveAccessibleName(/\S/);
    await target.scrollIntoViewIfNeeded();
    assert(await target.evaluate((element) => {
      const choice = element.matches('input[type="checkbox"],input[type="radio"]');
      const hit = choice ? element.closest("label") : element;
      const box = hit.getBoundingClientRect();
      const r = element.getBoundingClientRect();
      const middle = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return box.width >= 24 && box.height >= 44 && box.left >= -1 && box.right <= innerWidth + 1
        && middle && element.contains(middle);
    }));
    counts.controls++;
  }

  async function use(target, key = "Enter") {
    await control(target);
    if (mobile) await target.tap();
    else await target.press(key);
  }

  async function fill(target, text) {
    await control(target);
    if (mobile) await target.tap();
    else await target.focus();
    await wait(target).toBeFocused();
    await target.fill(text);
  }

  async function menu(id, list, itemCount) {
    const trigger = loc("#" + id);
    const items = loc("#" + list + ' [role^="menuitem"]');
    await use(trigger);
    await wait(trigger).toHaveAttribute("aria-expanded", "true");
    await wait(items).toHaveCount(itemCount);
    await wait(items.first()).toBeFocused();
    for (const item of await items.all()) await control(item);
    await page.keyboard.press("End");
    await wait(items.last()).toBeFocused();
    await page.keyboard.press("Escape");
    await wait(trigger).toBeFocused();
    await wait(trigger).toHaveAttribute("aria-expanded", "false");
    await wait(loc("#" + list)).toBeHidden();
    counts.menus++;
  }

  async function notice(key) {
    await wait.poll(() => new URL(page.url()).searchParams.get("notice")).toBe(key);
    const status = loc("main [data-slot=alert][role=status]");
    await wait(status).toBeVisible();
    await wait(status).toHaveText(copy.notices[key]);
  }

  async function calendar() {
    const open = loc("button.date-trigger");
    const dialog = page.getByRole("dialog");
    const day = dialog.locator(".days button:focus");
    await use(open);
    await wait(dialog).toBeVisible();
    await wait(dialog).toHaveAccessibleName(/\S/);
    await wait(day).toBeVisible();
    await page.keyboard.press("Escape");
    await wait(open).toBeFocused();
    await wait(start).toHaveValue("");
    await use(open);
    await wait(day).toHaveAttribute("aria-current", "date");
    const today = await day.getAttribute("data-iso");
    await page.keyboard.press("ArrowDown");
    const next = await day.getAttribute("data-iso");
    assert.equal(Date.parse(next) - Date.parse(today), 7 * 86400000);
    await use(day);
    await wait(open).toBeFocused();
    await wait(start).toHaveValue(next);
    return next;
  }

  report("board");
  const board = await page.goto(base + prefix + "/b/" + poster);
  assert.equal(board.status(), 200);
  await frame(0);
  report("menus");
  await menu("theme", "appearance", 3);
  await menu("language", "locales", 2);
  report("listing");
  const ad = prefix + "/j/" + slug;
  await use(loc('a[href="' + ad + '"]'));
  await wait(loc("main article h1")).toBeVisible();
  await frame(0);
  await use(loc('a[href="' + ad + '/apply"]'));
  report("phone");
  await frame(0, "phone");
  await control(field("continue_sms"));
  await wait(field("continue_sms")).not.toBeChecked();
  await fill(field("phone"), fa ? localized("0" + phone.slice(3)) : phone);
  if (!mobile) {
    await page.keyboard.press("Tab");
    await wait(field("continue_sms")).toBeFocused();
    await page.keyboard.press("Tab");
    await wait(primary).toBeFocused();
  }
  await use(primary);
  report("code");
  await frame(1, "code");
  await page.reload();
  await frame(1, "code");
  await fill(field("code"), localized(digits));
  await use(primary);
  report("questions");
  await frame(2, "answers");
  const choices = [
    loc('[name=legal_age_band][value=adult]'), loc('[name=shifts][value=morning]'),
    loc('[name="document:health_card"][value=have]'), loc('[name="custom:1"][value=yes]'),
  ];
  await fill(field("name"), name);
  const branch = loc('[name=branch_prefs]:checked');
  await control(branch);
  const branchId = await branch.inputValue();
  for (const item of choices) {
    await use(item, "Space");
    await wait(item).toBeChecked();
  }
  await fill(field("shift_coverage"), localized("1"));
  await control(field("pool"));
  await wait(field("pool")).not.toBeChecked();
  report("calendar");
  const selected = await calendar();
  async function answers() {
    for (const item of choices) await wait(item).toBeChecked();
    await wait(branch).toHaveAttribute("value", branchId);
    await wait(field("shift_coverage")).toHaveValue("1");
    await wait(start).toHaveValue(selected);
  }
  report("save");
  await use(loc('button[value=save]'));
  await notice("draft_saved");
  await frame(3, "answers");
  await page.reload();
  await frame(3, "answers");
  await wait(field("name")).toHaveValue(name);
  await wait(field("pool")).not.toBeChecked();
  await answers();
  await persisted("draft");
  report("submit");
  await use(primary);
  await notice("applied");
  const portal = new URL(page.url()).pathname;
  assert(portal.startsWith(prefix + "/me/"));
  const status = loc("main .card .badge").first();
  await frame(4);
  await wait(status).toHaveText(copy.status.not_eligible);
  // The displayed rule explanation is separate from the employer's own branch name and title.
  const reason = loc("main section.card").first().locator("li > span.text-muted");
  await wait(reason).toBeVisible();
  const message = await reason.innerText();
  assert(message.trim());
  if (!fa && /\p{Script=Arabic}/u.test(message) && !/\p{Script=Latin}/u.test(message)) {
    counts.english_reason_arabic_only++;
  }
  await page.reload();
  await frame(4);
  await wait(status).toHaveText(copy.status.not_eligible);
  await wait(fix).toBeVisible();
  await persisted("submitted");
  report("fix");
  await use(fix);
  await wait(field("shift_coverage")).toBeVisible();
  await frame(4);
  await answers();
  await fill(field("shift_coverage"), localized("5"));
  await use(primary);
  report("result");
  await notice("answers_fixed");
  await frame(5);
  await wait(status).toHaveText(copy.status.eligible);
  await wait(fix).toHaveCount(0);
  await page.reload();
  assert.equal(new URL(page.url()).pathname, portal);
  await frame(5);
  await wait(status).toHaveText(copy.status.eligible);
  await wait(fix).toHaveCount(0);
  await persisted("corrected");
  await context.close();
}

let browser;
try {
  const scenario = JSON.parse((await lines.next()).value);
  report("ready");
  assert.equal(scenario.base, "http://127.0.0.1:25587");
  const health = await fetch(scenario.base + "/api/healthz", { redirect: "manual", signal: AbortSignal.timeout(10000) });
  counts.health_status = health.status;
  assert.equal(health.status, 200);
  assert.deepEqual(await health.json(), { status: "ok" });
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM, args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  await journey(browser, scenario);
  report("done");
} catch (error) {
  const trace = [...String(error.stack).matchAll(/team-apply\.mjs:(\d+)/g)];
  report("failed", Number(trace[0]?.[1] || 0), Number(trace[1]?.[1] || 0));
  process.exitCode = 1;
} finally {
  input.close();
  process.stdin.pause();
  await browser?.close();
}

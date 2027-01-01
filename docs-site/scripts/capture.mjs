// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync, readdirSync, mkdirSync } from "node:fs";
import { hostname, networkInterfaces, userInfo } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = fileURLToPath(new URL(".", import.meta.url));
const site = join(here, "..");
const argv = process.argv.slice(2);
const option = (name, fallback) => {
  const at = argv.indexOf(`--${name}`);
  return at >= 0 && argv[at + 1] ? argv[at + 1] : fallback;
};
const base = option("url", "http://127.0.0.1:5171").replace(/\/$/, "");
const out = option("out", join(site, "src", "assets", "screens"));
const user = option("user", null);
const only = option("only", "").split(",").filter(Boolean);
const password = process.env.SIFT_CAPTURE_PASSWORD;
if (!user || !password) {
  console.error(
    "Name the account with --user and set SIFT_CAPTURE_PASSWORD to its password; the password is never taken as an argument.",
  );
  process.exit(2);
}

const playwrightAt =
  process.env.SIFT_PLAYWRIGHT ??
  join(site, "..", "frontend", "node_modules", "playwright", "index.mjs");
const { chromium } = await import(pathToFileURL(playwrightAt).href);

const menu = JSON.parse(
  readFileSync(join(site, "generated", "sidebar.json"), "utf-8"),
);
const routeOf = Object.fromEntries(
  Object.entries(menu.routes).map(([href, page]) => [page, href]),
);

function picturesOnPages() {
  const pages = join(site, "src", "content", "docs");
  const names = new Set();
  for (const file of readdirSync(pages, { recursive: true })) {
    if (!/\.mdx?$/.test(file)) continue;
    const text = readFileSync(join(pages, file), "utf-8");
    for (const [, name] of text.matchAll(/assets\/screens\/([\w-]+)\.jpg/g))
      names.add(name);
  }
  return names;
}

function shots() {
  const list = [
    ["get-started-add-your-folders", "/settings/library"],
    ["get-started-your-first-download", "/downloads"],
    ["get-started-sift-on-your-phone", "/browse", 390],
  ];
  for (const page of menu.library)
    list.push([page.replace("/", "-"), routeOf[`/${page}/`]]);
  for (const group of menu.settings) {
    for (const page of group.items)
      list.push([page.replace("/", "-"), `/${page}`]);
  }
  const shown = picturesOnPages();
  const taken = list.filter(
    ([name]) => shown.has(name) && (only.length === 0 || only.includes(name)),
  );
  const unknown = only.filter((name) => !taken.some(([one]) => one === name));
  if (unknown.length > 0) {
    console.error(`No page shows: ${unknown.join(", ")}`);
    process.exit(2);
  }
  return taken;
}

const MOST_NOTICES = 12;

async function closeNotices(page) {
  const within = (area, name) =>
    page.locator(area).getByRole("button", { name, exact: true });
  const buttons = within(".card.notice", "Not now")
    .or(within("[data-guide-step]", "Dismiss"))
    .or(within('main .line:has(> a[href^="/insights/recaps/"])', "Close"))
    .or(within("main .announcement", "Close"));
  for (let closed = 0; closed < MOST_NOTICES; closed += 1) {
    if ((await buttons.count()) === 0) return;
    await buttons
      .first()
      .click({ timeout: 3000 })
      .catch(() => {});
    await page.waitForTimeout(600);
  }
  if ((await buttons.count()) > 0)
    console.log(`${new URL(page.url()).pathname}: a notice is still open`);
}

const CELLS_WAIT_MS = 20000;

async function fillTheWall(page) {
  const random = page.getByRole("button", { name: "Play random files" });
  const asks = await random
    .waitFor({ state: "visible", timeout: 3000 })
    .then(() => true)
    .catch(() => false);
  await closeNotices(page);
  await page.getByRole("combobox", { name: "Choose layout" }).first().click();
  await page.getByRole("option", { name: "1x3" }).first().click();
  await page.keyboard.press("Escape");
  if (asks) await random.click();
  const play = page.getByRole("button", { name: "Play everything" }).first();
  if (await play.isVisible().catch(() => false)) await play.click();
  await page
    .waitForFunction(
      () => {
        const cells = [
          ...document.querySelectorAll(".wall video, .wall img"),
        ].filter((one) => one.getBoundingClientRect().width > 0);
        const shown = cells.filter((one) =>
          one instanceof HTMLVideoElement
            ? one.readyState >= 2 && one.currentTime > 0.5
            : one.complete && one.naturalWidth > 0,
        );
        return shown.length >= 3;
      },
      null,
      { timeout: CELLS_WAIT_MS },
    )
    .catch(() => console.log("library-theater: not every cell drew in time"));
  await page.keyboard.press("f");
  await page.waitForFunction(() => document.fullscreenElement !== null, null, {
    timeout: 5000,
  });
  await page.waitForTimeout(1500);
  const view = page.viewportSize();
  await page.mouse.move(view.width / 2, view.height - 12, { steps: 4 });
  await page.waitForTimeout(700);
  const rest = await page.evaluate(() => {
    const bar = document.querySelector(".stage-bar");
    const box = bar?.getBoundingClientRect();
    if (!box) return null;
    const y = box.top + box.height / 2;
    for (let x = box.right - 4; x > box.left; x -= 8) {
      const under = document.elementFromPoint(x, y);
      if (
        under &&
        bar.contains(under) &&
        !under.closest('button, [role="slider"], input')
      ) {
        return { x, y };
      }
    }
    return null;
  });
  if (rest) await page.mouse.move(rest.x, rest.y, { steps: 4 });
  await page.waitForTimeout(800);
  const whole = await page.evaluate(
    () =>
      [...document.querySelectorAll("[data-theater-wall] .cell")].filter(
        (cell) => {
          const box = cell.getBoundingClientRect();
          return box.width > 0 && box.left >= -1 && box.right <= innerWidth + 1;
        },
      ).length,
  );
  if (whole !== 3)
    throw new Error(
      `${whole} whole cells on the wall, and the page says three`,
    );
}

async function figuresAtRest(page) {
  const read = () =>
    page.evaluate(() => document.querySelector("main")?.innerText ?? "");
  let before = await read();
  for (let look = 0; look < 20; look += 1) {
    await page.waitForTimeout(700);
    const now = await read();
    if (now === before) return;
    before = now;
  }
  console.log("library-insights: the figures were still moving");
}

async function atItsOwnEntry(page, name) {
  const entry = page.locator(
    'nav[aria-label="Settings sections"] [aria-current="page"]',
  );
  if ((await entry.count()) === 0)
    console.log(`${name}: no entry is marked in the list of sections`);
  else await entry.first().scrollIntoViewIfNeeded();
  await page.waitForTimeout(300);
}

async function asked(path) {
  const answer = await context.request.get(`${base}/api${path}`);
  return answer.ok() ? answer.json() : null;
}

async function examplesHere() {
  const examples = [];
  const { roots } = (await asked("/library/roots")) ?? { roots: [] };
  for (const root of roots)
    if (root.path) examples.push([root.path, "D:\\Media"]);
  const { libraries } = (await asked("/libraries")) ?? { libraries: [] };
  for (const one of libraries) {
    const above = one.data_dir.replace(/(?:[\\/][^\\/]+){2}$/, "");
    if (/[\\/]/.test(above)) examples.push([above, "C:"]);
  }
  const parts = await asked("/performance/hardware");
  if (parts?.cpu_model) examples.push([parts.cpu_model, "8-core processor"]);
  const cards = (parts?.gpu_cards ?? []).map((card) => card.name);
  for (const card of [parts?.gpu_name, ...cards])
    if (card) examples.push([card, "NVIDIA GeForce RTX"]);
  return examples.sort(([one], [other]) => other.length - one.length);
}

async function drawExamples(page, examples) {
  await page.evaluate((pairs) => {
    const drawn = (text) =>
      pairs.reduce((now, [real, shown]) => now.replaceAll(real, shown), text);
    const walker = document.createTreeWalker(
      document.body,
      NodeFilter.SHOW_TEXT,
    );
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const shown = drawn(node.data);
      if (shown !== node.data) node.data = shown;
    }
    for (const box of document.querySelectorAll("input, textarea"))
      if (box.type !== "password" && drawn(box.value) !== box.value)
        box.value = drawn(box.value);
  }, examples);
}

async function exampleComputer(page) {
  await page
    .locator('[data-testid="hardware"] dt')
    .first()
    .waitFor({ timeout: 10000 });
  await page.evaluate(() => {
    const example = {
      CPU: "8-core processor",
      Memory: "16 GB",
      GPU: "NVIDIA GeForce RTX, 8 GB",
    };
    const rows = document.querySelectorAll('[data-testid="hardware"] dt');
    for (const row of rows) {
      const shown = example[row.textContent.trim()];
      if (shown && row.nextElementSibling)
        row.nextElementSibling.textContent = shown;
    }
  });
}

async function tellsOnThisComputer(page, examples) {
  const addresses = Object.values(networkInterfaces())
    .flat()
    .filter((one) => one && !one.internal && one.family === "IPv4")
    .map((one) => one.address);
  const kinds = [
    ["a folder or a part of this computer", examples.map(([real]) => real)],
    ["this computer's name", [hostname()]],
    ["the Windows user", [userInfo().username]],
    ["a network address", addresses],
  ];
  return page.evaluate((words) => {
    const escaped = (word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const inView = (element) => {
      if (!element?.checkVisibility()) return false;
      const box = element.getBoundingClientRect();
      return box.bottom > 0 && box.top < innerHeight && box.right > 0;
    };
    const seen = [];
    const walker = document.createTreeWalker(
      document.body,
      NodeFilter.SHOW_TEXT,
    );
    for (let node = walker.nextNode(); node; node = walker.nextNode())
      if (node.data.trim() && inView(node.parentElement)) seen.push(node.data);
    for (const box of document.querySelectorAll("input, textarea"))
      if (inView(box)) seen.push(box.value);
    const text = seen.join("\n");
    return words
      .filter(([, list]) =>
        list.some(
          (word) =>
            word &&
            new RegExp(`(?<!\\w)${escaped(word)}(?!\\w)`, "i").test(text),
        ),
      )
      .map(([kind]) => kind);
  }, kinds);
}

const preparations = {
  "library-theater": fillTheWall,
  "library-insights": figuresAtRest,
  "settings-performance": exampleComputer,
};

// quirk: Playwright's own Chromium has no H.264, so an H.264 clip stays on its first frame
async function launch() {
  if (process.env.SIFT_CHROMIUM)
    return chromium.launch({ executablePath: process.env.SIFT_CHROMIUM });
  try {
    return await chromium.launch({ channel: "chrome" });
  } catch {
    console.log(
      "No installed Chrome; Playwright's Chromium cannot play the wall's clips.",
    );
    return chromium.launch();
  }
}
const wanted = shots();
const browser = await launch();
const context = await browser.newContext({
  viewport: { width: 1600, height: 1000 },
});
const login = await context.request.post(`${base}/api/auth/login`, {
  data: { username: user, password },
});
if (!login.ok()) {
  console.error(`Sign-in refused at ${base}: ${login.status()}`);
  await browser.close();
  process.exit(1);
}
mkdirSync(out, { recursive: true });
const examples = await examplesHere();
let failed = 0;
for (const [name, address, width] of wanted) {
  const page = await context.newPage();
  try {
    await page.setViewportSize(
      width ? { width, height: 844 } : { width: 1600, height: 1000 },
    );
    const answer = await page.goto(`${base}${address}`, {
      waitUntil: "load",
      timeout: 30000,
    });
    await page.waitForTimeout(1500);
    await closeNotices(page);
    await preparations[name]?.(page);
    if (address.startsWith("/settings/")) await atItsOwnEntry(page, name);
    await drawExamples(page, examples);
    const tells = await tellsOnThisComputer(page, examples);
    if (tells.length > 0) throw new Error(`it shows ${tells.join(", ")}`);
    const seen = await page.evaluate(() => {
      const area =
        document.querySelector('[role="dialog"]') ??
        document.querySelector("main");
      const heading = area?.querySelector("h1, h2")?.textContent ?? "";
      return {
        heading: heading.replace(/[^\x20-\x7E]/g, "").trim(),
        pictures: area?.querySelectorAll("img").length ?? 0,
        words: (area?.innerText ?? "").split(/\s+/).filter(Boolean).length,
      };
    });
    await page.screenshot({
      path: join(out, `${name}.jpg`),
      type: "jpeg",
      quality: 85,
    });
    console.log(
      `${name}: ${address} ${answer?.status() ?? "-"} heading="${seen.heading}" pictures=${seen.pictures} words=${seen.words}`,
    );
  } catch (error) {
    failed += 1;
    console.log(`${name}: ${address} FAILED ${String(error).split("\n")[0]}`);
  } finally {
    await page.close();
  }
}
const viewer = await asked("/auth/me");
const left = await context.request.post(`${base}/api/auth/logout`, {
  headers: { "x-csrf-token": viewer?.csrf_token ?? "" },
});
if (!left.ok()) console.log(`The sign-out was refused: ${left.status()}`);
await browser.close();
console.log(`${wanted.length - failed} photographs in ${out}`);
process.exit(failed ? 1 : 0);

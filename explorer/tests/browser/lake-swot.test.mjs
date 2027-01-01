import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const origin = "http://aquascope.test";
const root = new URL("../../", import.meta.url);

test("SWOT reservoir card shows lake level and area from a dam GRanD ID", async () => {
  const modulePath = process.env.AQ_PLAYWRIGHT_MODULE;
  const { chromium } = await import(modulePath ? pathToFileURL(modulePath).href : "playwright");
  const browser = await chromium.launch({ executablePath: process.env.AQ_CHROMIUM_EXECUTABLE || undefined });
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(5000);
    await page.route("**/*", async (route) => {
      const url = new URL(route.request().url());
      if (url.origin !== origin) return route.abort();
      if (url.pathname === "/") {
        const html = await readFile(new URL("index.html", root), "utf8");
        return route.fulfill({ contentType: "text/html", body: html
          .replace(/<script\b[^>]*>[\s\S]*?<\/script>/g, "").replace(/<link\b[^>]*>/g, "") });
      }
      if (url.pathname === "/config.js" || /^\/src\/[\w-]+\.js$/.test(url.pathname)) {
        return route.fulfill({ path: fileURLToPath(new URL(url.pathname.slice(1), root)), contentType: "text/javascript" });
      }
      return route.abort();
    });
    await page.goto(origin);
    await page.evaluate(async () => {
      globalThis.messages = [];
      globalThis.mode = "ok";
      globalThis.Worker = class {
        postMessage(msg) {
          const reply = (type, result) => queueMicrotask(() => this.onmessage({ data: {
            id: msg.id, type, result, message: type === "error" ? result : undefined,
          } }));
          messages.push(msg);
          if (msg.type === "init") return reply("ready");
          if (msg.type === "river" && msg.op === "snap") return reply("result", {
            snapped: true, river_id: 570053653, snap_lat: msg.args.lat, snap_lon: 171, distance_m: 10,
          });
          if (msg.type === "river" && msg.op === "trace") return reply("result", {
            message: "Traced.", dams: [{
              name: "Willow dam", reservoir: "Willow Flowage", lat: 45.72, lon: -89.88,
              along_km: 12, capacity_mcm: 80, grand_id: globalThis.grandId,
            }],
          });
          if (msg.type === "swot_lakes") return reply("result", msg.grand_id === "1453"
            ? { status: "matched", lakes: [{ lake_id: "7421108633", lake_name: "WILLOW FLOWAGE", ref_area_km2: 21.4 }] }
            : { status: "no_lake", lakes: [] });
          if (msg.type === "hydrocron") {
            if (mode === "error") return reply("error", "source unavailable");
            if (mode === "empty") return reply("result", { status: "no_observations" });
            return reply("result", { status: "ok", observations: [
              { time: "2024-07-16T14:53:01Z", wse: 465.247, area_total: 23.152, quality_flag: 0,
                units: { wse: "m", area_total: "km^2" } },
            ] });
          }
          return reply("result", { error: "mocked river flow unavailable" });
        }
      };
      const { startRiver, initRiver } = await import("/src/river.js?v=__BUILD__");
      const panel = document.getElementById("panel-point");
      panel.hidden = false;
      initRiver();
      const tab = panel.querySelector('[role="tab"][data-tab="river"]');
      globalThis.openDam = async (grandId, display = "ok") => {
        globalThis.grandId = grandId;
        globalThis.mode = display;
        const result = await startRiver("pt", -42, 171);
        if (!result?.snapped) throw new Error("Failed to snap the test reach");
        tab.setAttribute("aria-selected", "true");
        let el = document.getElementById("pt-river");
        while (el && el !== panel) { el.hidden = false; el = el.parentElement; }
        document.querySelector("#pt-river .river-trace-btn").click();
        for (let i = 0; i < 40; i++) {
          if (document.querySelector("#pt-river .river-dams button")) return;
          await new Promise((resolve) => setTimeout(resolve, 25));
        }
        throw new Error("Dam list did not appear");
      };
    });
    const feature = page.locator("#pt-river .river-dam-swot");
    await page.evaluate(() => globalThis.openDam(1453));
    await page.locator("#pt-river .river-dams button").click();
    await feature.getByRole("cell", { name: "2024-07-16T14:53:01Z" }).waitFor({ state: "attached" });
    assert.equal(await feature.getByRole("cell", { name: "465.247 m" }).count(), 1);
    assert.equal(await feature.getByRole("cell", { name: "23.152 km^2" }).count(), 1);
    assert.equal(await feature.getByRole("cell", { name: "0", exact: true }).count(), 1);
    assert.equal(await page.evaluate(() => messages.filter((m) => m.type === "hydrocron"
      && m.feature === "PriorLake" && m.feature_id === "7421108633").length), 1);

    await page.evaluate(() => globalThis.openDam(null));
    await page.locator("#pt-river .river-dams button").click();
    await feature.getByText("no GRanD ID", { exact: false }).waitFor({ state: "attached" });
    assert.equal(await page.evaluate(() => messages.filter((m) => m.type === "swot_lakes").length), 1);

    await page.evaluate(() => globalThis.openDam(1453, "empty"));
    await page.locator("#pt-river .river-dams button").click();
    await feature.getByText("no observations in the past 90 days", { exact: false }).waitFor({ state: "attached" });

    await page.evaluate(() => globalThis.openDam(1453, "error"));
    await page.locator("#pt-river .river-dams button").click();
    await feature.getByText("Could not read the SWOT lake sources.").waitFor({ state: "attached" });
    await page.evaluate(() => { globalThis.mode = "ok"; });
    await feature.getByRole("button", { name: "Retry" }).click();
    await feature.getByRole("cell", { name: "465.247 m" }).waitFor({ state: "attached" });
  } finally {
    await browser.close();
  }
});

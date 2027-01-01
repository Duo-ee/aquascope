import test from "node:test";
import assert from "node:assert/strict";
import { completeLakeRows, makeLakeSwotLoader, pickLake } from "../src/lake-swot.js";

const WILLOW = 1453;
const LAKE = "7421108633";
const WINDOW = ["2024-07-01T00:00:00Z", "2024-08-15T00:00:00Z"];
const match = {
  status: "matched",
  lakes: [
    { lake_id: LAKE, lake_name: "WILLOW FLOWAGE", ref_area_km2: 21.4 },
    { lake_id: "7421100002", lake_name: null, ref_area_km2: 0.8 },
  ],
};
const point = {
  time: "2024-07-16T14:53:01Z", wse: 465.247, area_total: 23.15, quality_flag: 0,
  units: { wse: "m", area_total: "km^2" },
};

test("the largest PLD lake is chosen and incomplete SWOT rows are dropped", async () => {
  const lookups = [], observations = [];
  const load = makeLakeSwotLoader(async (id) => { lookups.push(id); return match; }, async (...args) => {
    observations.push(args);
    return { status: "ok", observations: [point, { ...point, time: null }, { ...point, wse: null, area_total: null }] };
  });
  const a = load(WILLOW, ...WINDOW), b = load(String(WILLOW), ...WINDOW);
  for (const result of await Promise.all([a, b])) {
    assert.equal(result.status, "ok");
    assert.equal(result.lakeId, LAKE);
    assert.deepEqual(result.rows, [point]);
  }
  await load(WILLOW, ...WINDOW);
  assert.deepEqual(lookups, ["1453"]);
  assert.deepEqual(observations, Array(3).fill([LAKE, ...WINDOW]));
});

test("missing GRanD IDs and unmatched reservoirs skip Hydrocron", async () => {
  const load = makeLakeSwotLoader(async (id) => ({ status: id === "1453" ? "no_lake" : "matched", lakes: [] }),
    () => assert.fail("Hydrocron should not be called"));
  assert.deepEqual(await load(null, ...WINDOW), { status: "no_grand_id" });
  assert.deepEqual(await load(0, ...WINDOW), { status: "no_grand_id" });
  assert.deepEqual(await load(WILLOW, ...WINDOW), { status: "no_lake", lakes: [] });
});

test("empty windows and incomplete returned rows are distinguished", async () => {
  const loadEmpty = makeLakeSwotLoader(async () => match, async () => ({ status: "no_observations" }));
  const loadIncomplete = makeLakeSwotLoader(async () => match,
    async () => ({ status: "ok", observations: [{ ...point, time: null }] }));
  assert.equal((await loadEmpty(WILLOW, ...WINDOW)).status, "no_observations");
  assert.equal((await loadIncomplete(WILLOW, ...WINDOW)).status, "no_complete_observations");
});

test("lookup errors are retriable; Hydrocron errors do not invalidate a successful mapping", async () => {
  let lookups = 0, observations = 0;
  const load = makeLakeSwotLoader(async () => {
    if (++lookups === 1) throw new Error("Archive offline");
    return match;
  }, async () => {
    if (++observations === 1) throw new Error("Hydrocron offline");
    return { status: "ok", observations: [point] };
  });
  await assert.rejects(load(WILLOW, ...WINDOW), /Archive offline/);
  await assert.rejects(load(WILLOW, ...WINDOW), /Hydrocron offline/);
  assert.equal((await load(WILLOW, ...WINDOW)).status, "ok");
  assert.equal(lookups, 2);
});

test("area-only rows stay, and pickLake ignores invalid IDs", () => {
  assert.deepEqual(completeLakeRows([{ ...point, wse: null }]), [{ ...point, wse: null }]);
  assert.equal(pickLake([{ lake_id: "bad" }, match.lakes[1], match.lakes[0]]).lake_id, LAKE);
});

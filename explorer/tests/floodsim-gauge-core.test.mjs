import { test } from "node:test";
import assert from "node:assert/strict";

import { NEAR_GAUGE_KM, nearestDischargeGauge } from "../src/floodsim-gauge-core.js";

const reach = { lat: 51.86, lon: -2.24 };
const usgs = { source: "usgs", station_id: "USGS-1", name: "River at Town", lat: 51.87, lon: -2.23,
  variables: ["discharge"] };
const far = { ...usgs, station_id: "USGS-far", lat: 53.5, lon: -2.24 };
const level = { source: "uk_ea", station_id: "L1", name: "Level only", lat: 51.861, lon: -2.241,
  variables: ["water_level"] };

test("the nearest discharge gauge within the card's cut-off is offered", () => {
  const hit = nearestDischargeGauge([far, level, usgs], new Set(), reach.lat, reach.lon);
  assert.equal(hit.r.station_id, "USGS-1");
  assert.ok(hit.d < 2);
});

test("a hidden, distant or level-only gauge is not offered", () => {
  assert.equal(nearestDischargeGauge([usgs], new Set(["usgs"]), reach.lat, reach.lon), null);
  assert.equal(nearestDischargeGauge([far], new Set(), reach.lat, reach.lon), null);
  assert.equal(nearestDischargeGauge([level], new Set(), reach.lat, reach.lon), null);
  assert.equal(nearestDischargeGauge([usgs], new Set(), reach.lat, reach.lon, 0.1), null);
  assert.equal(NEAR_GAUGE_KM, 50);
});

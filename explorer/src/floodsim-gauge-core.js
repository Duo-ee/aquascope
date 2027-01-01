// Flood it on the gauge (#868): which discharge gauge a snapped reach may use, with no DOM so node can test it.
// The river-distance and drainage-area match check is a later slice; until then a gauge farther than
// NEAR_GAUGE_KM (the map card's own cut-off) is left out.

export const NEAR_GAUGE_KM = 50;

function haversineKm(lat1, lon1, lat2, lon2) {
  const R = 6371, d2r = Math.PI / 180;
  const dLat = (lat2 - lat1) * d2r, dLon = (lon2 - lon1) * d2r;
  const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * d2r) * Math.cos(lat2 * d2r) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

function measuresDischarge(row) {
  const vars = row && row.variables;
  if (!Array.isArray(vars) || !vars.length) return true;
  return vars.includes("discharge");
}

/** The nearest visible discharge gauge within maxKm of a reach, or null. */
export function nearestDischargeGauge(stations, hidden, lat, lon, maxKm = NEAR_GAUGE_KM) {
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  let best = null;
  for (const r of stations || []) {
    if (hidden && hidden.has && hidden.has(r.source)) continue;
    if (!Number.isFinite(r.lat) || !Number.isFinite(r.lon) || !measuresDischarge(r)) continue;
    const d = haversineKm(lat, lon, r.lat, r.lon);
    if (!best || d < best.d) best = { d, r };
  }
  return best && best.d <= maxKm ? best : null;
}

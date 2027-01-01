// Reservoir SWOT lookup: GRanD ID to PLD lake IDs, then Hydrocron PriorLake
// observations. Incomplete rows stay out of the table; quality flags stay raw.

export function completeLakeRows(observations) {
  return (observations || [])
    .filter((row) => row && row.time && row.quality_flag != null && row.quality_flag !== ""
      && ((Number.isFinite(row.wse) && row.units?.wse)
        || (Number.isFinite(row.area_total) && row.units?.area_total)))
    .sort((a, b) => a.time.localeCompare(b.time));
}

export function pickLake(lakes) {
  const rows = [...(lakes || [])].filter((lake) => /^[0-9]{10}$/.test(lake?.lake_id ?? ""));
  rows.sort((a, b) => (b.ref_area_km2 ?? -1) - (a.ref_area_km2 ?? -1)
    || String(a.lake_id).localeCompare(String(b.lake_id)));
  return rows[0] || null;
}

export function makeLakeSwotLoader(lookup, observe) {
  const mappings = new Map();
  function mapping(id) {
    if (!mappings.has(id)) {
      if (mappings.size >= 128) mappings.delete(mappings.keys().next().value);
      const request = Promise.resolve().then(() => lookup(id)).catch((err) => {
        if (mappings.get(id) === request) mappings.delete(id);
        throw err;
      });
      mappings.set(id, request);
    }
    return mappings.get(id);
  }
  return async (grandId, start, end) => {
    if (grandId == null || grandId === "" || grandId === 0 || grandId === "0") {
      return { status: "no_grand_id" };
    }
    const match = await mapping(String(grandId));
    if (match.status === "no_grand_id") return { status: "no_grand_id" };
    if (match.status === "no_lake") return { status: "no_lake", lakes: match.lakes || [] };
    if (match.status !== "matched") throw new Error("Unexpected SWOT lake lookup");
    const lake = pickLake(match.lakes);
    if (!lake) return { status: "no_lake", lakes: match.lakes || [] };
    const response = await observe(lake.lake_id, start, end);
    if (response.status === "no_observations") {
      return { status: "no_observations", lakeId: lake.lake_id, lakes: match.lakes };
    }
    if (response.status !== "ok") throw new Error("Unexpected Hydrocron response");
    const rows = completeLakeRows(response.observations);
    return rows.length
      ? { status: "ok", lakeId: lake.lake_id, lakeName: lake.lake_name, lakes: match.lakes, rows }
      : { status: "no_complete_observations", lakeId: lake.lake_id, lakes: match.lakes };
  };
}

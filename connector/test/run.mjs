// Calls every tool on a running connector and prints a short summary.
// Usage: node test/run.mjs [base-url]   (default http://127.0.0.1:8787)
const BASE = process.argv[2] || "http://127.0.0.1:8787";
let id = 0;
async function rpc(method, params) {
  const t = Date.now();
  const r = await fetch(`${BASE}/mcp`, { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream" },
    body: JSON.stringify({ jsonrpc: "2.0", id: ++id, method, params }) });
  const body = await r.json();
  return { body, ms: Date.now() - t };
}
async function call(name, args) {
  const { body, ms } = await rpc("tools/call", { name, arguments: args });
  const res = body.result;
  const text = res.content[0].text;
  console.log(`\n### ${name} ${JSON.stringify(args)}  (${ms} ms)${res.isError ? "  ERROR" : ""}`);
  console.log(text.length > 1800 ? text.slice(0, 1800) + " ..." : text);
  return res.isError ? null : JSON.parse(text);
}
const init = await rpc("initialize", { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test", version: "0" } });
console.log("initialize:", JSON.stringify(init.body.result).slice(0, 300));
const list = await rpc("tools/list", {});
console.log("tools:", list.body.result.tools.map((t) => t.name).join(", "));
await call("describe_data", {});
const fp = await call("find_parcels", { min_acres: 500, substation_min_kv: 345, max_miles_to_substation: 2, max_miles_to_large_gas_pipeline: 2, limit: 3 });
await call("find_parcels", { counties: ["Reeves", "Ward"], min_acres: 1000, owner_types: ["company"], sort_by: "nearest_large_gas_pipeline", limit: 3 });
await call("find_parcels", { near: { lat: 31.42, lon: -103.49, radius_mi: 10 }, min_acres: 200, limit: 2 });
if (fp?.parcels?.[0]) await call("site_report", { parcel_id: fp.parcels[0].parcel_id });
await call("site_report", { lat: 32.78, lon: -96.80 });
await call("substations", { name: "Zorn" });
await call("substations", { near: { lat: 31.9, lon: -102.1, radius_mi: 15 }, min_kv: 138, limit: 3 });
await call("county_profile", { county: "Crockett" });
await call("rank_counties", { weights: { gas_pipe_large_miles: 3, queue_congestion: 2, land_parcels_500ac: 1, ozone_severity: 2 }, limit: 5 });
await call("queue_projects", { fuel: "Gas", min_mw: 300, limit: 3 });
await call("site_report", { lat: 40.7, lon: -74.0 });
await call("find_parcels", { state: "OK" });

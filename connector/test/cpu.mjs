// Measures CPU time per tool call in Node, cold (first call) and warm, with assets read from disk.
import { readFile } from "node:fs/promises";
import { setAssets } from "../src/data.js";
import { TOOLS } from "../src/tools.js";
setAssets({ fetch: async (req) => {
  const p = new URL(req.url).pathname;
  try { return new Response(await readFile("public" + p)); } catch { return new Response("nf", { status: 404 }); }
}});
const T = Object.fromEntries(TOOLS.map((t) => [t.name, t.handler]));
const cases = [
  ["find_parcels", { min_acres: 500, substation_min_kv: 345, max_miles_to_substation: 2, max_miles_to_large_gas_pipeline: 2, limit: 10 }],
  ["find_parcels", { min_acres: 100, limit: 50 }],
  ["find_parcels", { near: { lat: 31.42, lon: -103.49, radius_mi: 30 }, limit: 20 }],
  ["site_report", { parcel_id: "48389-1539" }],
  ["site_report", { lat: 31.9, lon: -102.1 }],
  ["substations", { name: "Zorn" }],
  ["county_profile", { county: "Reeves" }],
  ["rank_counties", { weights: { gas_pipe_large_miles: 1, queue_congestion: 1 } }],
  ["queue_projects", { fuel: "Gas" }],
];
for (const pass of ["cold", "warm"]) {
  for (const [name, args] of cases) {
    const u0 = process.cpuUsage(); const t0 = performance.now();
    await T[name](args);
    const u = process.cpuUsage(u0);
    console.log(pass.padEnd(5), name.padEnd(15), `cpu ${((u.user + u.system) / 1000).toFixed(1)} ms`, `wall ${(performance.now() - t0).toFixed(1)} ms`, JSON.stringify(args).slice(0, 70));
  }
}

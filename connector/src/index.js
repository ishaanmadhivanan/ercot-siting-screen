// Texas siting connector (ERCOT and the rest of Texas): a stateless MCP server (Streamable HTTP, JSON responses)
// running on Cloudflare Workers. Data files live in ../public/data and are read
// through the ASSETS binding.

import { setAssets, getMeta } from "./data.js";
import { TOOLS } from "./tools.js";
import { RELEASE_SHA } from "./release.js";

const SERVER = { name: "ercot-siting", title: "ERCOT siting map", version: "5.0.0-pilot" };
const PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const INSTRUCTIONS = [
  "Public siting data for all 50 states and DC: substations by voltage with interconnection-queue load (live PJM, MISO, SPP, CAISO and NYISO queues; Texas also ERCOT and El Paso; utilities outside the markets and ISO-NE from Berkeley Lab's end-of-2025 dataset),",
  "gas transmission lines, power plants, which grid or utility balancing authority serves each county, airports, towns and ozone status.",
  "Parcel search (land parcels of 100+ acres with distances to gas lines, substations, roads, towns and airports, and floodplain share) exists in 24 states:",
  "Texas, Ohio, Indiana, Wisconsin, North Carolina, West Virginia, Mississippi, Arkansas, Florida, Montana, North Dakota, Utah, Colorado, Connecticut, Delaware, Hawaii, Iowa (2017 data),",
  "Massachusetts, Minnesota (counties that publish openly), Nebraska, New Jersey, Virginia, Vermont and Washington; elsewhere use site_report with a point.",
  "Wholesale power prices by county come from each grid operator's public prices (PJM zones, MISO and SPP hubs, NYISO zones, CAISO load areas; ICE indexes for ISO-NE and the West); utility areas outside organized markets have none.",
  "Data-center campuses, utility large-load figures and state policy timelines exist for Texas, Ohio, Virginia, Georgia, Arizona, Pennsylvania, Illinois, Indiana, North Carolina, South Carolina, Tennessee, Nevada, Nebraska, Iowa, Wisconsin, Minnesota, Oklahoma, Louisiana, Mississippi, Alabama, Kentucky, Missouri, Michigan, New York, Colorado, Utah, Oregon and Washington.",
  "Site reports and county profiles in most states outside Texas also give generator interconnection costs ($/kW) from Berkeley Lab's studies of PJM, MISO, SPP, NYISO, PacifiCorp, BPA and Duke. Texas also has pipe diameters and water; other states (not Alaska) have principal aquifers from USGS's 2003 national map. Call describe_data with a state for its sources and gaps.",
  "Pass state when a question names neither a point, a parcel ID nor a county unique to one state.",
  "It is a first screen, not due diligence: it cannot confirm grid capacity, gas supply, or whether land is for sale.",
  "Cite the data source and date from describe_data when giving numbers.",
  "The data refreshes itself on a schedule; when a result includes data_notes or notes that start with '*', the data behind them is potentially outdated: pass that caveat on next to the numbers it affects.",
  "Project screening tools (Texas only, against the Texas parcel index): for a Texas project, review extract_requirements clauses before screen_project. Call analyze_constraints and relax_constraints for sensitivity. For compare_sites and pareto_sites, pass the prior screen or search voltage as constraints.substation_min_kv when comparing indexed distances. State the voltage alongside distances. Use verify_site_claims only with redacted excerpts and explicit scope. Report gaps, source dates and the thresholds that alter eligibility. Never infer contiguous area or power availability from gross area or proximity.",
  "Use site_history for curated evidence. For watch_site, save the returned baseline on the client and supply it to site_changes. No server subscription is created.",
  "Individual landowners' names and addresses are deliberately not included; point users to the county office named in each parcel's owner_lookup, with the parcel ID.",
].join(" ");
const TOOL_INDEX = new Map(TOOLS.map((t) => [t.name, t]));

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Accept, Mcp-Session-Id, Mcp-Protocol-Version, Authorization",
  "Access-Control-Expose-Headers": "Mcp-Session-Id",
};

function json(body, status = 200, extra = {}) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", ...CORS, ...extra } });
}

const ok = (id, result) => ({ jsonrpc: "2.0", id, result });
const fail = (id, code, message) => ({ jsonrpc: "2.0", id: id ?? null, error: { code, message } });

async function handle(msg) {
  const { id, method, params = {} } = msg || {};
  if (typeof method !== "string" || msg.jsonrpc !== "2.0") return fail(id, -32600, "Invalid request");
  const isNotification = id === undefined;
  if (isNotification) return null;
  if (params === null || typeof params !== "object" || Array.isArray(params)) return fail(id, -32602, "Invalid params");

  switch (method) {
    case "initialize": {
      const wanted = params.protocolVersion;
      return ok(id, {
        protocolVersion: PROTOCOLS.includes(wanted) ? wanted : PROTOCOLS[0],
        capabilities: { tools: { listChanged: false } },
        serverInfo: SERVER,
        instructions: INSTRUCTIONS,
      });
    }
    case "ping":
      return ok(id, {});
    case "tools/list":
      return ok(id, {
        tools: TOOLS.map(({ name, title, description, inputSchema, annotations }) => ({ name, title, description, inputSchema, annotations })),
      });
    case "tools/call": {
      const tool = TOOL_INDEX.get(params.name);
      if (!tool) return fail(id, -32602, `Unknown tool: ${params.name}`);
      try {
        const result = await tool.handler(params.arguments || {});
        return ok(id, { content: [{ type: "text", text: JSON.stringify(result) }] });
      } catch (e) {
        return ok(id, { content: [{ type: "text", text: `Error: ${e.message}` }], isError: true });
      }
    }
    default:
      if (isNotification || method.startsWith("notifications/")) return null;
      return fail(id, -32601, `Method not found: ${method}`);
  }
}

export default {
  async fetch(request, env) {
    setAssets(env.ASSETS);
    const url = new URL(request.url);
    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });

    if (url.pathname === "/mcp") {
      if (request.method !== "POST") return new Response("Use POST for MCP requests.", { status: 405, headers: { Allow: "POST", ...CORS } });
      let body;
      try {
        body = await request.json();
      } catch {
        return json(fail(null, -32700, "Parse error"), 400);
      }
      if (Array.isArray(body)) {
        if (!body.length) return json(fail(null, -32600, "Invalid request"), 400);
        const out = (await Promise.all(body.map(handle))).filter(Boolean);
        return out.length ? json(out) : new Response(null, { status: 202, headers: CORS });
      }
      const out = await handle(body);
      return out ? json(out) : new Response(null, { status: 202, headers: CORS });
    }

    if (url.pathname === "/health") {
      const meta = await getMeta();
      return json({ ok: true, release: RELEASE_SHA, built: meta.built, regions: meta.regions.map((r) => r.state) });
    }
    return env.ASSETS.fetch(request);
  },
};

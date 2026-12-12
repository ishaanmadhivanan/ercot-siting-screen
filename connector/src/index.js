// Texas siting connector (ERCOT and the rest of Texas): a stateless MCP server (Streamable HTTP, JSON responses)
// running on Cloudflare Workers. Data files live in ../public/data and are read
// through the ASSETS binding.

import { setAssets, getMeta } from "./data.js";
import { TOOLS } from "./tools.js";

const SERVER = { name: "ercot-siting", title: "ERCOT siting map", version: "3.1.0" };
const PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
const INSTRUCTIONS = [
  "Public siting data for Texas (all of it: ERCOT, SPP, MISO and western grids) and Ohio (PJM): land parcels of 100+ acres",
  "with distances to gas pipelines and substations, substations with interconnection-queue load, gas transmission lines, power plants,",
  "which grid each county is on, ozone status, floodplain share, power and gas prices, and data-center campuses and policy.",
  "Texas also has gas pipe diameters, water (aquifers, districts, county water plans) and county scores; Ohio does not.",
  "Pass state (TX or OH) when a question names neither a point, a parcel ID nor a county.",
  "It is a first screen, not due diligence: it cannot confirm grid capacity, gas supply, or whether land is for sale.",
  "Cite the data source and date from describe_data when giving numbers.",
  "Individual landowners' names and addresses are deliberately not included; point users to the county appraisal district (Texas) or county auditor (Ohio) with the parcel ID.",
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
  if (!method || msg.jsonrpc !== "2.0") return fail(id, -32600, "Invalid request");
  const isNotification = id === undefined;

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
        const out = (await Promise.all(body.map(handle))).filter(Boolean);
        return out.length ? json(out) : new Response(null, { status: 202, headers: CORS });
      }
      const out = await handle(body);
      return out ? json(out) : new Response(null, { status: 202, headers: CORS });
    }

    if (url.pathname === "/health") {
      const meta = await getMeta();
      return json({ ok: true, built: meta.built, regions: meta.regions.map((r) => r.state) });
    }
    return env.ASSETS.fetch(request);
  },
};

// The connector's tools: definitions (what the AI model sees) and handlers.

import {
  getMeta, getRegion, getTable, getCountyIndex, getCounty, getParcels, getParcelText,
  getPointCell, getPipeCell, ringKeys, getJSON, getWater, waterCodesAt, getPrices, getDataCenters, getAquifers, getIxCosts, aquiferAt,
  matchCounties, pickCounty, nameNote,
} from "./data.js";
import { milesBetween, milesToLine, pointInRing, round1 } from "./geo.js";

const OWNER_LABEL = { G: "government", C: "company", T: "trust_or_estate", I: "individual", U: "not_listed" };
const OWNER_FROM_LABEL = Object.fromEntries(Object.entries(OWNER_LABEL).map(([k, v]) => [v, k]));
const KV_COL = { 69: "ds69", 138: "ds138", 345: "ds345" };
const STATE_LIST = "all 50 states and DC (parcels in TX, OH, IN, WI, NC, WV, MS, AR, FL, MT, ND, UT, CO, CT, DE, HI, IA, MA, MN, NE, NJ, VA, VT, WA)";
const STATE_PROP = { type: "string", description: `Two-letter state code (${STATE_LIST}). Optional when a point, parcel ID or county name already says which state; needed for county names that exist in several states (Washington, Jefferson, Franklin...).` };
const READ_ONLY = { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false };
// Column order of rows inside grid cells (same as the build script).
const COLS = {
  substations: ["id", "name", "operator", "kv", "kv_text", "kind", "fips", "lat", "lon", "queue_n", "queue_mw", "queue_gas_n", "queue_gas_mw", "tap_n", "tap_mw"],
  plants: ["eia_id", "name", "status", "fuel", "mw", "mix", "tech", "first_year", "fips", "lat", "lon", "grid"],
  airports: ["faa_id", "name", "city", "use", "lat", "lon"],
  towns: ["name", "kind", "lat", "lon"],
};
const rowObj = (kind, r) => Object.fromEntries(COLS[kind].map((c, i) => [c, r[i]]));

// ------------------------------------------------------------------ shared helpers
const titleCase = (t) => String(t).toLowerCase().replace(/\b([a-z])/g, (m) => m.toUpperCase());

// ------------------------------------------------------------------ data freshness
// Each dataset carries the date its data describes (vintage), how old it may get before answers flag it
// (max_age_days) and which refresh-job sources cover it. _refresh.json says when the refresh job last
// checked each source. Notes are worked out at question time, so they appear even if refreshes stop.
const DAY_MS = 86400000;
async function getRefresh() {
  try { return await getJSON("_refresh.json"); } catch { return { sources: {} }; }
}
function freshness(ds, refresh, now = Date.now()) {
  if (!ds?.vintage) return null;
  const ids = ds.refresh?.sources || [];
  const dates = ids.map((id) => refresh.sources?.[id]?.checked).filter(Boolean).sort();
  const checked = ids.length && dates.length === ids.length ? dates[0] : null;
  const age = Math.max(0, Math.floor((now - Date.parse(ds.vintage)) / DAY_MS));
  const out = { data_date: ds.vintage, age_days: age };
  if (ids.length) out.last_checked = checked;
  // Only a check that has happened can be overdue: a source that no scheduled run has reached yet (e.g. monthly
  // sources before the first monthly run) is judged by the data's own age below.
  const overdue = refresh.last_run && ids.length && checked &&
    (now - Date.parse(checked)) / DAY_MS > Math.max(7, 3 * (ds.refresh.every_days || 30));
  if (overdue) out.note = `* ${ds.layer}: not re-checked against ${ds.source} since ${checked || "the last build"}; newer data may exist.`;
  else if (age > ds.max_age_days)
    out.note = `* ${ds.layer}: potentially outdated. It is based on ${ds.source} (${ds.as_of}), ${checked
      ? `which was the most recent free version when last checked on ${checked}`
      : "the most recent free version when this layer was built; it is not refreshed automatically"}.`;
  return out;
}
// Notes for the layers an answer used (all layers when none are named). Empty when everything is current.
async function dataNotes(region, layers = null) {
  const refresh = await getRefresh();
  return (region.datasets || [])
    .filter((d) => !layers || layers.some((l) => d.layer.startsWith(l)))
    .map((d) => freshness(d, refresh)?.note).filter(Boolean);
}
// Berkeley Lab generator interconnection costs (scripts/queues/build_lbnl.py): county, transmission owner, nearby studies.
const IX_NOTE = "Grid-upgrade costs assigned to generators in the grid operators' and utilities' interconnection studies (Berkeley Lab), real $/kW. POI = equipment at the connection point; network = wider grid upgrades. Withdrawn projects tend to have higher estimates. A data center's load connection is studied differently, so read these as how costly this part of the grid has been to join, not a quote.";
function ixStats(s) {
  return s ? { studies: s.n, median_total_per_kw: s.median_total, median_network_per_kw: s.median_network, median_poi_per_kw: s.median_poi,
    completed_projects: s.n_completed, median_total_completed_per_kw: s.median_total_completed, study_years: s.study_years } : null;
}
function ixCostsAt(ix, fips, lat, lon) {
  const near = (ix.points || []).map(([x, y, tot, net, mw, fuel, status, year, reg]) =>
    ({ miles: round1(milesBetween(lat, lon, y, x)), total_per_kw: tot, network_per_kw: net, mw, fuel, status, study_year: year, utility: reg }))
    .filter((p) => p.miles <= 25).sort((a, b) => a.miles - b.miles);
  const owners = Object.entries(ix.by_owner || {}).sort((a, b) => b[1].n - a[1].n).slice(0, 6)
    .map(([o, s]) => ({ transmission_owner: o, ...ixStats(s) }));
  return {
    county: ixStats((ix.by_county || {})[fips]),
    state_by_region: Object.fromEntries(Object.entries(ix.by_region || {}).map(([r, s]) => [r, ixStats(s)])),
    largest_transmission_owners: owners,
    studies_within_25mi: near.length ? { count: near.length, median_total_per_kw: Math.round(median(near.map((p) => p.total_per_kw))), closest: near.slice(0, 5) } : null,
    sources: Object.fromEntries(Object.entries(ix.sources || {}).map(([k, v]) => [k === "BA" ? "PacifiCorp, BPA, Duke" : k, `studies through ${v.study_years_through}, ${v.dollars} dollars`])),
    note: IX_NOTE,
  };
}
function median(a) { const s = [...a].sort((x, y) => x - y); const m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; }

// States other than Texas: USGS principal aquifers (national map, 2003).
const AQ_NOTE = "USGS principal aquifers (National Atlas map, 1:2,500,000, 2003): the most recent free national aquifer map. Glacial sand-and-gravel aquifers, important across the northern states, are not on it. It shows which regional aquifer lies under a place, not well yields, depth to water, water rights or permits; check the state water agency and local wells.";
function countyAquifers(aq, fips) {
  return (aq.county[fips] || []).map(([k, share]) => ({ aquifer: aq.aquifers[k][0], rock_type: aq.aquifers[k][1], share_of_county_pct: share }));
}

function waterNames(w, codes) {
  const g = codes.gcd ? w.gcd_list[codes.gcd - 1] : null;
  return {
    major_aquifer: codes.major ? w.major_names[codes.major - 1] : null,
    minor_aquifer: codes.minor ? w.minor_names[codes.minor - 1] : null,
    groundwater_district: g ? titleCase(g.name) : null,
  };
}
const big = (o) => Object.fromEntries(Object.entries(o || {}).filter(([, v]) => v >= 0.01));
function countyWater(w, fips) {
  const c = w.counties[fips];
  if (!c) return null;
  const pct = (v) => (v == null ? null : Math.round(v * 1000) / 10);
  return {
    planning_regions: (c.planning_regions || []).map((r) => `${r} (${w.regions[r] || ""})`),
    demand_acre_feet: { 2030: c.demand_2030_af, 2050: c.demand_2050_af },
    shortfall_acre_feet: { 2030: c.need_2030_af, 2050: c.need_2050_af },
    shortfall_pct_of_demand: { 2030: pct(c.need_share_2030), 2050: pct(c.need_share_2050) },
    shortfall_by_use_2050_acre_feet: { municipal: c.municipal_need_2050_af, manufacturing: c.manufacturing_need_2050_af,
      steam_electric_power: c.steam_electric_need_2050_af, mining: c.mining_need_2050_af },
    major_aquifers_share_of_county: big(c.major_aquifers), minor_aquifers_share_of_county: big(c.minor_aquifers),
    groundwater_districts_share_of_county: Object.fromEntries(Object.entries(big(c.groundwater_districts)).map(([k, v]) => [titleCase(k), v])),
    note: "Shortfall = the 2027 State Water Plan's projected need in a drought of record before new water projects. Share of county = share of the county's area.",
  };
}
// Ohio (PJM): annual zone and hub averages from the market monitor, county -> zone from EIA-861 utility territories.
function pjmZoneYears(p, z) {
  return Object.fromEntries(Object.entries(p.zones).filter(([, v]) => v[z]).map(([y, v]) => [y, { day_ahead_avg: v[z].day_ahead, real_time_avg: v[z].real_time }]));
}
const PJM_NOTE = "Simple annual averages of the price PJM settles on (PLMP), from the Independent Market Monitor's State of the Market reports. PJM's hourly zone prices need a Data Miner key and are not included, so there are no on-peak, off-peak or negative-hour figures. A large load also pays PJM capacity, transmission and utility charges on top.";
function countyPricesPJM(p, fips) {
  const zs = p.county_zones[fips] || [];
  if (!zs.length) return { note: "No PJM pricing zone found for this county." };
  return {
    pjm_zones: zs.map((z) => ({ zone: p.zone_name[z] || z, by_year: pjmZoneYears(p, z) })),
    split_county: zs.length > 1,
    split_note: zs.length > 1 ? "More than one utility serves this county; the zone depends on which utility's wires reach the site." : undefined,
    nearby_hubs: Object.fromEntries(["AEP-DAYTON HUB", "OHIO HUB"].map((h) => [h, Object.fromEntries(Object.entries(p.hubs).filter(([, v]) => v[h]).map(([y, v]) => [y, v[h]]))])),
    unit: "$/MWh",
    aep_data_center_tariff: zs.includes("AEP") ? "AEP Ohio serves at least part of this county: new data centers of 25 MW or more there fall under its Data Center Tariff (pay for at least 85% of contracted demand for up to 12 years)." : undefined,
    note: PJM_NOTE,
  };
}

// Other states (scripts/prices/build_prices_states.py): each county's public price point(s), by year.
function countyPricesMarket(p, fips) {
  const ids = p.county_points[fips] || [];
  const note = p.county_notes?.[fips];
  if (!ids.length) return { note: note || "No public wholesale price point found for this county." };
  return {
    price_points: ids.map((id) => ({ name: p.points[id].name, kind: p.points[id].kind, by_year: p.points[id].by_year })),
    split_county: ids.length > 1,
    split_note: ids.length > 1 ? "More than one price point applies here: the county spans utilities or grids, and the site's own utility decides which." : undefined,
    county_note: note,
    unit: "$/MWh",
    gas: p.gas,
    notes: p.notes,
  };
}

function countyPrices(p, fips, county) {
  if (p.format === "pjm_zone_annual") return countyPricesPJM(p, fips);
  if (p.format === "market_points") return countyPricesMarket(p, fips);
  const hub = p.county_hub[fips];
  if (!hub) return { note: county?.grid && county.grid !== "ERCOT" ? `No price data yet for the ${county.grid} part of Texas.` : "No ERCOT price area found for this county." };
  const zone = p.hub_zone[hub];
  const years = Object.keys(p.dam).sort();
  const pick = (mkt, pt) => Object.fromEntries(years.filter((y) => p[mkt][y]?.[pt]).map((y) => {
    const s = p[mkt][y][pt];
    return [y, { avg: s.avg, on_peak: s.on_peak, off_peak: s.off_peak, pct_at_or_below_zero: Math.round(s.share_at_or_below_zero * 1000) / 10, through: s.last_day }];
  }));
  return {
    price_area_hub: hub, load_zone: zone, unit: "$/MWh",
    day_ahead_hub: pick("dam", hub), real_time_hub: pick("rtm", hub), real_time_load_zone: pick("rtm", zone),
    note: "Hub prices are roughly what a generator earns; load zone prices are roughly what a large load pays before transmission and other charges. On-peak = weekdays, hour ending 7-22. The county's hub comes from ERCOT's CDR reporting zone. Prices at a specific node can differ a lot from the hub, especially in West Texas.",
  };
}
const GRID_NAME = { ERCOT: "ERCOT", SPP: "the Southwest Power Pool (SPP)", MISO: "MISO", WECC: "El Paso Electric on the western grid (WECC)" };
function gridText(c, region) {
  if (!c) return null;
  const all = c.grids || [];
  const names = region?.grid_names ? Object.fromEntries(all.filter((g) => region.grid_names[g] && region.grid_names[g] !== g).map((g) => [g, region.grid_names[g]])) : undefined;
  return { main: c.grid || null, all_in_county: all, split_county: all.length > 1, names: names && Object.keys(names).length ? names : undefined };
}
function mapsLink(lat, lon) {
  return `https://www.google.com/maps/search/?api=1&query=${lat},${lon}`;
}

function appraisalSearch(countyName, office = "County Appraisal District") {
  return `https://www.google.com/search?q=${encodeURIComponent(`${countyName} ${office} property search`)}`;
}

// Which state a request is about: the state argument, else the parcel ID's FIPS prefix,
// else whichever state contains the point, else the county name; Texas by default.
async function pickRegion(a) {
  if (a.near?.radius_mi != null && (!Number.isFinite(a.near.radius_mi) || a.near.radius_mi < 0))
    throw new Error("Invalid radius_mi.");
  if (a.limit != null && (!Number.isInteger(a.limit) || a.limit < 1 || a.limit > 50))
    throw new Error("limit must be an integer from 1 to 50.");

  if (a.near) checkLatLon(a.near.lat, a.near.lon);
  if (a.lat != null || a.lon != null) checkLatLon(a.lat, a.lon);
  if (a.state) return getRegion(a.state);
  const meta = await getMeta();
  const lites = meta.regions;
  if (a.parcel_id) {
    const r = lites.find((x) => x.fips2 === String(a.parcel_id).slice(0, 2));
    if (r) return getRegion(r.state);
  }
  const pt = a.near || (a.lat != null && a.lon != null ? { lat: a.lat, lon: a.lon } : null);
  if (pt) {
    const inBox = lites.filter((r) => !r.bbox || (pt.lon >= r.bbox[0] && pt.lat >= r.bbox[1] && pt.lon <= r.bbox[2] && pt.lat <= r.bbox[3]));
    for (const l of inBox) { const r = await getRegion(l.state); if (await countyAt(r, pt.lat, pt.lon)) return r; }
    throw new Error(`That point (${pt.lat}, ${pt.lon}) is outside the states covered (${STATE_LIST}).`);
  }
  const names = a.counties?.length ? a.counties : a.county ? [a.county] : [];
  if (names.length) {
    // Resolve ambiguity before fetching any regional assets. Common names can
    // otherwise exhaust the Worker subrequest budget on a cold start.
    const want = String(names[0]).trim();
    const hits = /^\d{5}$/.test(want)
      ? lites.filter(l => l.fips2 === want.slice(0, 2))
      : lites.filter(l => matchCounties(l.county_names, want, name => name).length);
    // Only Louisiana has parishes, and only Alaska has boroughs and census areas.
    const only = /\bparish\b/i.test(want) ? "LA" : /\b(borough|census area)\b/i.test(want) ? "AK" : null;
    if (hits.length > 1 && hits.some((r) => r.state === only)) return getRegion(only);
    if (hits.length > 1) throw new Error(`"${names[0]}" is a county name in ${hits.map((r) => r.state).join(", ")}; pass state.`);
    if (hits.length) return getRegion(hits[0].state);
    if (matchCounties(OLD_CT, want, name => name).length) throw new Error(CT_NOTE);
    throw new Error(`No county named "${names[0]}" in the states covered (${STATE_LIST}).`);
  }
  return getRegion("TX");
}
const has = (region, layer) => layer === "aquifers" ? region.layers?.aquifers === true : region.layers?.[layer] !== false;
function needLayer(region, layer, what) {
  if (!has(region, layer)) throw new Error(`${what} is not available for ${region.state} yet. Covered so far for ${region.state}: see describe_data.`);
}

const OLD_CT = ["Fairfield", "Hartford", "Litchfield", "Middlesex", "New Haven", "New London", "Tolland", "Windham"];
const CT_NOTE = "Connecticut's data uses its 9 planning regions, which replaced its 8 counties in federal data in 2022: Capitol (Hartford area), " +
  "South Central Connecticut (New Haven area), Greater Bridgeport, Western Connecticut (Stamford, Danbury), Naugatuck Valley (Waterbury), Northwest Hills, " +
  "Lower Connecticut River Valley (Middletown), Southeastern Connecticut (New London) and Northeastern Connecticut. Use a region name, or site_report with coordinates.";

async function resolveCounty(region, input) {
  const { list } = await getCountyIndex(region);
  const c = pickCounty(list, input);
  if (!c && region.state === "CT" && matchCounties(OLD_CT, input, (n) => n).length) throw new Error(CT_NOTE);
  if (!c) throw new Error(`Unknown county "${input}". Use a county name such as "Reeves" or a 5-digit FIPS code such as "48389".`);
  return c;
}

async function countyAt(region, lat, lon) {
  const cell = await getPointCell(region, ringKeys(region, lon, lat, 0)[0]);
  for (const [fips, rings] of cell.counties || []) if (rings.some((r) => pointInRing(lon, lat, r))) return fips;
  return null;
}

// Point layers from the grid cells around a site, out to `ring` cells.
async function pointsNear(region, lat, lon, ring) {
  const keys = [];
  for (let k = 0; k <= ring; k++) keys.push(...ringKeys(region, lon, lat, k));
  const cells = await Promise.all(keys.map((k) => getPointCell(region, k)));
  const out = { substations: [], plants: [], airports: [], towns: [] };
  for (const c of cells) for (const kind of Object.keys(out)) for (const r of c[kind] || []) out[kind].push(rowObj(kind, r));
  return out;
}

function checkLatLon(lat, lon) {
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180)
    throw new Error("Give lat and lon as decimal degrees, for example lat 31.42, lon -103.49.");
}

// Small max-heap of size k on a score (keeps the k smallest scores).
function topK(indices, score, k) {
  const heap = [];
  const up = (i) => {
    while (i > 0) {
      const p = (i - 1) >> 1;
      if (heap[p][0] >= heap[i][0]) break;
      [heap[p], heap[i]] = [heap[i], heap[p]];
      i = p;
    }
  };
  const down = (i) => {
    for (;;) {
      const l = 2 * i + 1, r = l + 1;
      let m = i;
      if (l < heap.length && heap[l][0] > heap[m][0]) m = l;
      if (r < heap.length && heap[r][0] > heap[m][0]) m = r;
      if (m === i) break;
      [heap[m], heap[i]] = [heap[i], heap[m]];
      i = m;
    }
  };
  for (const idx of indices) {
    const s = score(idx);
    if (heap.length < k) {
      heap.push([s, idx]);
      up(heap.length - 1);
    } else if (s < heap[0][0]) {
      heap[0] = [s, idx];
      down(0);
    }
  }
  return heap.sort((a, b) => a[0] - b[0]).map((h) => h[1]);
}

async function parcelRecord(region, P, i) {
  const c = P.cols;
  const fips = region.county_fips[c.county[i]];
  const { byFips } = await getCountyIndex(region);
  const county = byFips.get(fips) || { name: region.county_names[c.county[i]] };
  const local = c.local[i];
  const text = await getParcelText(region, fips, local);
  const ot = region.parcels.owner_codes[c.owner_type[i]];
  const d = (k) => (c[k][i] === region.parcels.missing_u16 ? null : c[k][i] / 10);
  const lat = c.lat_e5[i] / 1e5, lon = c.lon_e5[i] / 1e5;
  const rec = {
    parcel_id: `${fips}-${local}`,
    county: county?.name,
    grid: gridText(county, region),
    acres: c.acres[i],
    owner_type: OWNER_LABEL[ot],
    owner_name: ot === "G" || ot === "C" ? text.owner || null : null,
    appraisal_parcel_id: text.pid || null,
    geo_id: text.gid || null,
    lat, lon,
    miles_to: {
      gas_pipeline_20in_plus: d("dp20"),
      gas_pipeline_any: d("dpa"),
      substation_69kv_plus: d("ds69"),
      substation_138kv_plus: d("ds138"),
      substation_345kv_plus: d("ds345"),
      main_road: d("drd"),
      town: d("dpl"),
      public_airport: d("dair"),
    },
    floodplain_pct: c.flood_pct[i] === region.parcels.flood_missing ? null : c.flood_pct[i],
    water: has(region, "water") ? waterNames(await getWater(region), { major: c.aq_major[i], minor: c.aq_minor[i], gcd: c.gcd[i] }) : undefined,
    google_maps: mapsLink(lat, lon),
  };
  const office = region.owner_office || "County Appraisal District";
  if (/^https?:/.test(rec.geo_id || "")) { rec.auditor_link = rec.geo_id; rec.geo_id = null; }
  if (ot !== "G" && ot !== "C")
    rec.owner_lookup = `Owner not published. Look up parcel ID ${rec.appraisal_parcel_id} with the ${county?.name} ${office}: ${rec.auditor_link || appraisalSearch(county?.name, office)}`;
  return rec;
}

// ------------------------------------------------------------------ tool: describe_data
async function describeData(a = {}) {
  const [meta, refresh] = await Promise.all([getMeta(), getRefresh()]);
  const want = a.state ? String(a.state).toUpperCase() : null;
  if (want && !meta.regions.some((r) => r.state === want)) throw new Error(`No data for state "${want}". Covered: ${STATE_LIST}.`);
  const full = (r) => ({
    state: r.state, name: r.name || (r.state === "TX" ? "Texas" : r.state === "OH" ? "Ohio" : r.state),
    grid_operators: r.grid_operators, grid_names: r.grid_names, note: r.note,
    parcels: { count: r.n_parcels ?? r.parcels?.n, min_acres: 100 }, layers: (({ county_scores, ...l }) => l)(r.layers || {}), owner_office: r.owner_office,
    queue_match_quality: r.queue_match,
    datasets: (r.datasets || []).map(({ vintage, max_age_days, refresh: rf, ...d }) => ({ ...d, freshness: freshness({ vintage, max_age_days, refresh: rf, ...d }, refresh) || undefined })),
  });
  return {
    name: meta.name.replace("51 states:", "50 states and Washington, DC:"), built: meta.built, website: meta.website, privacy: meta.privacy, limits: meta.limits,
    regions: want ? meta.regions.filter((r) => r.state === want).map(full)
      : meta.regions.map((r) => ({ state: r.state, name: full(r).name, parcels: full(r).parcels.count, grid_operators: r.grid_operators,
        layers: Object.entries(r.layers || {}).filter(([k, v]) => v && k !== "county_scores").map(([k]) => k) })),
    detail_note: want ? undefined : "Call describe_data with state for that state's sources, dates and gaps.",
    refresh: refresh.last_run ? { last_run: refresh.last_run.date, tier: refresh.last_run.tier,
      how: "Queues are checked daily; substations, airports, flood maps, ozone and EIA plant and utility data monthly; parcel sources quarterly. Datasets marked * in freshness notes are potentially outdated." } : undefined,
    owner_types: Object.values(OWNER_LABEL),
  };
}

// ------------------------------------------------------------------ tool: find_parcels
function needParcels(region) {
  if (!region.parcels?.n) throw new Error(`No parcel layer for ${region.name || region.state} yet: it has no free statewide parcel data in this build. Site reports by point (lat/lon), substations, queue projects and county profiles still work there.`);
}

async function findParcels(a) {
  for (const key of ["min_acres","max_acres","max_miles_to_large_gas_pipeline","max_miles_to_gas_pipeline",
    "max_miles_to_substation","max_miles_to_road","min_miles_from_town","max_miles_to_town",
    "min_miles_from_public_airport","max_floodplain_pct"]) {
    if (a[key] != null && (!Number.isFinite(a[key]) || a[key] < 0 || (key === "max_floodplain_pct" && a[key] > 100)))
      throw new Error("Invalid nonnegative threshold: " + key);
  }
  if (a.min_acres != null && a.max_acres != null && a.min_acres > a.max_acres)
    throw new Error("min_acres exceeds max_acres.");
  if (a.bbox != null && (!Array.isArray(a.bbox) || a.bbox.length !== 4 || !a.bbox.every(Number.isFinite) ||
      a.bbox[0] < -180 || a.bbox[2] > 180 || a.bbox[1] < -90 || a.bbox[3] > 90 ||
      a.bbox[0] > a.bbox[2] || a.bbox[1] > a.bbox[3])) throw new Error("Invalid bbox.");
  const region = await pickRegion(a);
  needParcels(region);
  const P = await getParcels(region);
  const c = P.cols;
  const M = region.parcels.missing_u16;
  const limit = Math.min(Math.max(a.limit ?? 10, 1), 50);

  let countySet = null;
  const uncovered = new Set();
  const nameNotes = [];
  if (a.counties?.length) {
    countySet = new Set();
    for (const name of a.counties) {
      const cty = await resolveCounty(region, name);
      const twin = nameNote((await getCountyIndex(region)).list, cty);
      if (twin) nameNotes.push(twin);
      const idx = region.county_fips.indexOf(cty.fips);
      if (cty.fips === "48129") uncovered.add(cty.name);
      else if (idx >= 0) countySet.add(idx);
    }
  }
  const belowFloor = a.max_acres != null && a.max_acres < 100;
  const overlapsFloor = a.min_acres != null && a.min_acres < 100;
  const missingOnly = belowFloor || (uncovered.size && !countySet.size);
  if (a.grid) {
    const g = gridName(a.grid, region);
    const known = new Set([...(region.grid_operators || []), "ERCOT", "SPP", "MISO", "PJM", "WECC"]);
    if (!known.has(g)) throw new Error(`grid for ${region.state} must be one of ${[...known].join(", ")}.`);
    const { list } = await getCountyIndex(region);
    const inGrid = new Set(list.filter((x) => x.grid === g).map((x) => region.county_fips.indexOf(x.fips)).filter((k) => k >= 0));
    countySet = countySet ? new Set([...countySet].filter((k) => inGrid.has(k))) : inGrid;
  }
  const kv = a.substation_min_kv ?? 69;
  if (!KV_COL[kv]) throw new Error("substation_min_kv must be 69, 138 or 345.");
  const subCol = c[KV_COL[kv]];
  // Compare in miles, exactly as the screening engine does.
  const mxPipe20 = a.max_miles_to_large_gas_pipeline;
  const mxPipe = a.max_miles_to_gas_pipeline;
  const mxSub = a.max_miles_to_substation;
  const mxRoad = a.max_miles_to_road;
  const mnTown = a.min_miles_from_town;
  const mxTown = a.max_miles_to_town;
  const mnAir = a.min_miles_from_public_airport;
  const mxFlood = a.max_floodplain_pct;
  let owners = null;
  if (a.owner_types?.length) {
    owners = new Set(a.owner_types.map((t) => {
      const code = OWNER_FROM_LABEL[t];
      if (!code) throw new Error(`Unknown owner type "${t}". Use: ${Object.values(OWNER_LABEL).join(", ")}.`);
      return region.parcels.owner_codes.indexOf(code);
    }));
  }
  let near = null;
  if (a.near) {
    checkLatLon(a.near.lat, a.near.lon);
    const r = a.near.radius_mi ?? 25;
    near = { lat: a.near.lat, lon: a.near.lon, r, dLat: r / 69.05, dLon: r / (69.17 * Math.cos(a.near.lat * Math.PI / 180)) };
  }
  const box = a.bbox?.length === 4 ? a.bbox.map((v) => Math.round(v * 1e5)) : null;
  if (a.max_miles_to_large_gas_pipeline != null) needLayer(region, "pipe_diameter", "Pipe diameter (the 20-inch-plus filter)");
  if (a.aquifer || a.over_major_aquifer != null || a.in_groundwater_district != null) needLayer(region, "water", "Water data (aquifer and district filters)");
  const W = has(region, "water") ? await getWater(region) : null;
  let aqMaj = null, aqMin = null;
  if (a.aquifer) {
    const q = String(a.aquifer).toLowerCase();
    aqMaj = new Set(W.major_names.map((n, k) => (n.toLowerCase().includes(q) ? k + 1 : 0)).filter(Boolean));
    aqMin = new Set(W.minor_names.map((n, k) => (n.toLowerCase().includes(q) ? k + 1 : 0)).filter(Boolean));
    if (!aqMaj.size && !aqMin.size) throw new Error(`No aquifer matches "${a.aquifer}". Major: ${W.major_names.join(", ")}. Minor: ${W.minor_names.join(", ")}.`);
  }
  const wantMajor = a.over_major_aquifer, wantGcd = a.in_groundwater_district;
  const amj = c.aq_major, amn = c.aq_minor, gcdc = c.gcd;
  const minAc = a.min_acres ?? 0, maxAc = a.max_acres ?? Infinity;

  const lat_e5 = c.lat_e5, lon_e5 = c.lon_e5, acres = c.acres, cty = c.county, ot = c.owner_type, fl = c.flood_pct;
  const dp20 = c.dp20, dpa = c.dpa, drd = c.drd, dpl = c.dpl, dair = c.dair;
  const hits = new Int32Array(P.n);
  let nh = 0, totalAcres = 0, floodUnknownExcluded = 0;
  const countyCount = new Uint32Array(region.county_fips.length);
  const ownerCount = new Uint32Array(region.parcels.owner_codes.length);
  const nearLat = near ? near.lat * 1e5 : 0, nearLon = near ? near.lon * 1e5 : 0;
  const dLat = near ? near.dLat * 1e5 : 0, dLon = near ? near.dLon * 1e5 : 0;
  for (let i = 0; i < P.n; i++) {
    const ac = acres[i];
    if (ac < minAc || ac > maxAc) continue;
    if (countySet && !countySet.has(cty[i])) continue;
    if (mxPipe20 != null && (dp20[i] === M || dp20[i] / 10 > mxPipe20)) continue;
    if (mxPipe != null && (dpa[i] === M || dpa[i] / 10 > mxPipe)) continue;
    if (mxSub != null && (subCol[i] === M || subCol[i] / 10 > mxSub)) continue;
    if (mxRoad != null && (drd[i] === M || drd[i] / 10 > mxRoad)) continue;
    if (mnTown != null && (dpl[i] === M || dpl[i] / 10 < mnTown)) continue;
    if (mxTown != null && (dpl[i] === M || dpl[i] / 10 > mxTown)) continue;
    if (mnAir != null && (dair[i] === M || dair[i] / 10 < mnAir)) continue;
    if (mxFlood != null && fl[i] === 255) { floodUnknownExcluded++; continue; }
    if (mxFlood != null && fl[i] > mxFlood) continue;
    if (owners && !owners.has(ot[i])) continue;
    if (aqMaj && !aqMaj.has(amj[i]) && !aqMin.has(amn[i])) continue;
    if (wantMajor != null && (amj[i] > 0) !== wantMajor) continue;
    if (wantGcd != null && (gcdc[i] > 0) !== wantGcd) continue;
    if (box && (lon_e5[i] < box[0] || lat_e5[i] < box[1] || lon_e5[i] > box[2] || lat_e5[i] > box[3])) continue;
    if (near) {
      if (Math.abs(lat_e5[i] - nearLat) > dLat || Math.abs(lon_e5[i] - nearLon) > dLon) continue;
      if (milesBetween(near.lat, near.lon, lat_e5[i] / 1e5, lon_e5[i] / 1e5) > near.r) continue;
    }
    hits[nh++] = i;
    totalAcres += ac;
    countyCount[cty[i]]++;
    ownerCount[ot[i]]++;
  }
  const matched = hits.subarray(0, nh);

  const sort = a.sort_by ?? (near ? "distance_from_point" : "acres_desc");
  const score = {
    acres_desc: (i) => -acres[i],
    acres_asc: (i) => acres[i],
    nearest_large_gas_pipeline: (i) => dp20[i],
    nearest_substation: (i) => subCol[i],
    distance_from_point: (i) => (near ? milesBetween(near.lat, near.lon, lat_e5[i] / 1e5, lon_e5[i] / 1e5) : 0),
  }[sort];
  if (sort === "distance_from_point" && !near) throw new Error("Distance sorting requires near with lat and lon.");
  if (!score) throw new Error("sort_by must be acres_desc, acres_asc, nearest_large_gas_pipeline, nearest_substation or distance_from_point.");
  const top = topK(matched, score, limit);

  const byOwner = {};
  ownerCount.forEach((n, k) => { if (n) byOwner[OWNER_LABEL[region.parcels.owner_codes[k]]] = n; });
  const topCounties = [...countyCount.entries()].filter(([, n]) => n).sort((x, y) => y[1] - x[1]).slice(0, 10)
    .map(([ci, n]) => ({ county: region.county_names[ci], parcels: n }));

  const results = await Promise.all(top.map((i) => parcelRecord(region, P, i)));
  for (const r of results) {
    if (near) r.miles_from_point = round1(milesBetween(near.lat, near.lon, r.lat, r.lon));
  }
  return {
    ...(uncovered.size || belowFloor || overlapsFloor ? {
      coverage_status: missingOnly ? "unavailable" : "partial",
      uncovered_counties: [...uncovered],
      coverage_note: [
        uncovered.size ? "Missing county parcel files. Counts apply only to covered counties." : "",
        belowFloor ? "Entire acreage range is below the 100-acre index floor." :
          overlapsFloor ? "Counts exclude parcels below 100 acres." : ""
      ].filter(Boolean).join(" ")
    } : {}),
    next_step: belowFloor ? "Consult county parcel records for properties under 100 acres." : missingOnly ? "Use site_report with coordinates or select a covered county." :
      nh ? undefined : "No indexed matches. Check the 100-acre inventory floor and try relaxing one filter at a time.",
    matched_parcels: missingOnly ? null : nh,
    matched_acres: missingOnly ? null : totalAcres,
    flood_unknown_excluded: missingOnly || mxFlood == null ? undefined : floodUnknownExcluded,
    sorted_by: sort,
    showing: results.length,
    substation_voltage_used: `${kv} kV and up`,
    counties_with_most_matches: topCounties,
    matches_by_owner_type: byOwner,
    parcels: results,
    notes: [
      ...nameNotes,
      "Infrastructure distances use the parcel edge and are stored to 0.1 mile. Thresholds are applied without rounding.",
      ...(near ? ["miles_from_point measures straight-line miles from the search pin to representative parcel coordinates, rounded to 0.1 mile."] : []),
      region.state === "TX" ? "Only parcels of 100 acres or more are included, in every Texas county except Donley (no parcel file)." : `Only parcels of 100 acres or more are included. ${region.note}`,
      ...(a.grid ? ["The grid filter uses each county's main grid; split counties are counted under their main grid only."] : []),
      "A nearby substation or pipeline does not mean spare capacity; this is a screen, not a capacity check.",
      ...await dataNotes(region, ["Parcels", "Gas transmission", "Substations", "Floodplain", "Airports", "Towns"]),
    ],
  };
}

// ------------------------------------------------------------------ tool: site_report
async function findParcelIndex(region, P, parcelId) {
  const [fips, localS] = String(parcelId).split("-");
  const ci = region.county_fips.indexOf(fips);
  const local = Number(localS);
  if (ci < 0 || !Number.isInteger(local)) throw new Error(`Parcel ID "${parcelId}" is not in the form 48001-12.`);
  const c = P.cols;
  for (let i = 0; i < P.n; i++) if (c.county[i] === ci && c.local[i] === local) return i;
  throw new Error(`No parcel ${parcelId} in the data.`);
}

// Gas lines near a point: the 3x3 cells around it (about 15 miles out), then one
// more ring (about 30 miles) if no 20-inch-plus line turned up.
async function nearbyPipes(region, lat, lon) {
  const ops = await getJSON(`${region.path}/pipe_operators.json`);
  const best = new Map();
  let reach = 0;
  for (const ring of [0, 1, 2]) {
    if (ring === 2 && [...best.values()].some((p) => p.diameter_in >= 20)) break;
    const cells = await Promise.all(ringKeys(region, lon, lat, ring).map((k) => getPipeCell(region, k)));
    for (const segs of cells) {
      for (const [op, diam, inter, sys, flat] of segs) {
        const d = milesToLine(lat, lon, flat);
        const key = `${op}|${diam}|${inter}`;
        const prev = best.get(key);
        if (!prev || d < prev.miles) best.set(key, { operator: ops[op], diameter_in: diam == null ? null : Math.round(diam * 100) / 100, interstate: !!inter, system: sys || null, miles: d });
      }
    }
    reach = ring;
  }
  // Only distances inside the searched square are certain.
  const certain = region.cell_deg * reach * 69.05 * Math.cos(lat * Math.PI / 180) * 0.999 + 1e-9;
  const list = [...best.values()].filter((p) => p.miles <= Math.max(certain, 0.1)).sort((x, y) => x.miles - y.miles);
  for (const p of list) p.miles = round1(p.miles);
  return { list, searched_miles: round1(certain) };
}

function nearest(rows, lat, lon, filter = () => true, k = 1, maxMiles = Infinity) {
  const out = [];
  for (const r of rows) {
    if (!filter(r)) continue;
    const d = milesBetween(lat, lon, r.lat, r.lon);
    if (d <= maxMiles) out.push([d, r]);
  }
  out.sort((x, y) => x[0] - y[0]);
  return out.slice(0, k).map(([d, r]) => ({ ...r, miles: round1(d) }));
}

async function siteReport(a) {
  const region = await pickRegion(a);
  let lat = a.lat, lon = a.lon, parcel = null, fips;
  if (a.parcel_id) needParcels(region);
  if (a.parcel_id) {
    const P = await getParcels(region);
    const i = await findParcelIndex(region, P, a.parcel_id);
    parcel = await parcelRecord(region, P, i);
    lat = parcel.lat; lon = parcel.lon;
    fips = region.county_fips[P.cols.county[i]];
  } else {
    checkLatLon(lat, lon);
    fips = await countyAt(region, lat, lon);
    if (!fips && a.state) throw new Error("No county at this point in " + region.state + ". Check the coordinates or retry without the state to detect a state mismatch.");
    if (!fips) throw new Error("No mapped county at this point. Check latitude and longitude.");
  }

  const [county, pts, subs345, lng, pipes] = await Promise.all([
    getCounty(region, fips), pointsNear(region, lat, lon, 1), getTable(region, "substations_345.json"),
    getTable(region, "lng.json"), nearbyPipes(region, lat, lon),
  ]);
  // Point layers searched within the 3x3 cells: certain out to about 15 miles.
  const reach = round1(region.cell_deg * 69.05 * Math.cos(lat * Math.PI / 180));
  const subOut = (s) => ({
    name: s.name || "(unnamed in OpenStreetMap)", operator: s.operator || null, kv: s.kv, kind: s.kind, miles: s.miles,
    queue_projects: s.queue_n, queue_mw: s.queue_mw, queue_gas_projects: s.queue_gas_n, id: s.id,
  });
  // Same voltage cut-offs as the parcel distances (60 and 130 kV catch 69 and 138 kV equipment).
  const substations = {
    "69kv_plus": nearest(pts.substations, lat, lon, (s) => (s.kv ?? 0) >= 60, 3, reach).map(subOut),
    "138kv_plus": nearest(pts.substations, lat, lon, (s) => (s.kv ?? 0) >= 130, 3, reach).map(subOut),
    "345kv_plus": nearest(subs345, lat, lon, () => true, 3, 60).map(subOut),
  };
  const pipe20 = pipes.list.find((p) => p.diameter_in >= 20) || null;

  const at = county.attributes || {};
  const report = {
    location: { lat, lon, county: county.name, county_fips: county.fips, grid: gridText(county, region), google_maps: mapsLink(lat, lon) },
    parcel,
    grid: {
      nearest_substations: substations,
      substation_search_note: `69 and 138 kV substations are searched within about ${reach} miles, 345 kV within 60 miles; an empty list means none that close.`,
      power_plants_within_10mi: nearest(pts.plants, lat, lon, () => true, 15, 10)
        .map((p) => ({ name: p.name, status: p.status, fuel: p.fuel, mw: p.mw, miles: p.miles })),
      county_queue_by_fuel: Object.fromEntries(Object.entries(county.queue_by_fuel || {}).map(([f, [n, mw]]) => [f, { projects: n, mw }])),
    },
    gas: {
      nearest_transmission_line: pipes.list[0] || null,
      nearest_20in_plus_line: pipe20,
      lines_within_5mi: pipes.list.filter((p) => p.miles <= 5).slice(0, 10),
      search_note: `Gas transmission lines searched within about ${pipes.searched_miles} miles; null means none found that close.`,
      nearest_lng_terminal: nearest(lng, lat, lon, () => true, 1, 150)[0] || null,
    },
    air_permit: {
      ozone_status: county.ozone || at.ozone_classification || null,
      nox_offset_ratio: at.nox_offset_ratio ?? null,
      nox_offset_cost_per_tpy: at.nox_offset_cost_per_tpy ?? null,
    },
    water: null,
    power_prices: null,
    surroundings: {
      nearest_town_center: nearest(pts.towns, lat, lon, () => true, 1, reach)[0] || null,
      nearest_public_airport: nearest(pts.airports, lat, lon, (x) => x.use === "Public", 1, reach)[0] || null,
      nearest_airport_any: nearest(pts.airports, lat, lon, () => true, 1, reach)[0] || null,
      search_note: `Towns (measured to a point inside the town) and airports are searched within about ${reach} miles; null means none that close.${parcel ? " For distances from the parcel edge to a town boundary, see parcel.miles_to." : ""}`,
    },
  };

  const W = has(region, "water") ? await getWater(region) : null;
  const here = W ? (parcel ? parcel.water : waterNames(W, waterCodesAt(W, lon, lat))) : {};
  const AQ = !W && has(region, "aquifers") ? await getAquifers(region) : null;
  const aqHere = AQ ? aquiferAt(AQ, lon, lat) : null;
  report.water = W ? { at_site: here, at_site_note: parcel ? "Read at the parcel's center." : "Read from a 2 km grid; check boundaries near a district or aquifer edge.",
    county: countyWater(W, county.fips) }
    : AQ ? { principal_aquifer_at_site: aqHere ? { aquifer: aqHere[0], rock_type: aqHere[1] } : null,
      county_principal_aquifers: countyAquifers(AQ, county.fips), note: AQ_NOTE + " The map is generalized (edges within about 1 km)." }
    : { note: `No water layer for ${region.state} yet.` };
  report.power_prices = has(region, "prices") ? countyPrices(await getPrices(region), county.fips, county) : { note: `No power prices for ${region.state} yet.` };
  if (region.layers?.ixcosts === true) report.grid.interconnection_costs = ixCostsAt(await getIxCosts(region), county.fips, lat, lon);
  const DC = has(region, "datacenters") ? await getDataCenters(region) : { campuses: [], facilities: [] };
  const near50 = DC.campuses.map(campusCapacity).map((x) => ({ ...x, miles: round1(milesBetween(lat, lon, x.lat, x.lon)) }))
    .filter((x) => x.miles <= 50).sort((p, q) => p.miles - q.miles);
  const fac = DC.facilities.map((x) => ({ ...x, miles: round1(milesBetween(lat, lon, x.lat, x.lon)) })).sort((p, q) => p.miles - q.miles)[0];
  report.data_centers = {
    announced_campuses_within_50mi: near50.map((x) => ({ name: x.name, developer: x.developer, mw: x.mw, reported_revision: x.reported_revision, mw_note: x.mw_note, status: x.status, miles: x.miles,
      placed_at: x.location, source: x.source_url })),
    nearest_interconnection_facility: fac ? { name: fac.name, city: fac.city, networks: fac.networks, miles: fac.miles,
      note: "Carrier-neutral facility where networks meet (PeeringDB); a stand-in for access to fiber backbone." } : null,
    policy_note: { TX: "Texas paused data-center grid energization (ERCOT, Aug 2026) and TCEQ permits (Sept to Nov 2026); call data_centers for the dated timeline.",
      OH: "In AEP Ohio's territory, new data centers of 25 MW or more must pay for at least 85% of contracted demand for up to 12 years (PUCO, July 2025). Ohio's HB 15 (2025) allows behind-the-meter generation off the customer's premises. Call data_centers for the dated timeline." }[region.state]
      || (has(region, "datacenters") ? `Call data_centers with state ${region.state} for the dated policy timeline (large-load tariffs, laws) and utility large-load figures.` : `No data-center layer for ${region.state} yet.`),
  };

  // Flags use the parcel's edge distances when there is a parcel, else distances from the point.
  const pm = parcel?.miles_to;
  const subD = (k) => report.grid.nearest_substations[k][0]?.miles ?? Infinity;
  const v = (x) => (x == null ? Infinity : x);
  const d345 = pm ? v(pm.substation_345kv_plus) : subD("345kv_plus");
  const d138 = pm ? v(pm.substation_138kv_plus) : subD("138kv_plus");
  const dGas = pm ? v(pm.gas_pipeline_20in_plus) : v(pipe20?.miles);
  const dAir = pm ? v(pm.public_airport) : v(report.surroundings.nearest_public_airport?.miles);
  const dTown = pm ? v(pm.town) : v(report.surroundings.nearest_town_center?.miles);
  const flags = [];
  if (d345 > 20) flags.push("No 345 kV substation within 20 miles (large loads and plants usually need 345 kV).");
  if (d138 > 10) flags.push("No 138 kV+ substation within 10 miles.");
  if (has(region, "pipe_diameter") && dGas > 10) flags.push("No 20-inch-plus gas transmission line within 10 miles.");
  if (!has(region, "pipe_diameter") && v(pm ? pm.gas_pipeline_any : pipes.list[0]?.miles) > 10) flags.push("No gas transmission line within 10 miles.");
  if (dAir < 3) flags.push("Within 3 miles of a public-use airport: check FAA height limits (Form 7460-1).");
  if (dTown < 1) flags.push(pm ? "Within 1 mile of a town boundary: expect noise limits and community review." : "Within 1 mile of a town center: expect noise limits and community review.");
  if (parcel?.floodplain_pct > 0) flags.push(`${parcel.floodplain_pct}% of the parcel is in FEMA's 1% annual-chance floodplain.`);
  if (!has(region, "flood")) flags.push(`Floodplain not checked: no FEMA layer for ${region.state} yet.`);
  else if (!parcel) flags.push("Floodplain not checked for a bare point; use a parcel ID" + (region.state === "TX" ? " or the website's flood layer." : "."));
  else if (parcel.floodplain_pct == null) flags.push("Floodplain not checked: FEMA has no countywide digital flood map for this county.");
  const oz = String(report.air_permit.ozone_status || "");
  if (oz && !/^attainment/i.test(oz)) flags.push(`County is in ozone nonattainment (${oz}): new gas generation needs NOx offsets.`);
  if ((county.grids || []).length > 1)
    flags.push(`County is split between grids (${county.grids.join(", ")}): confirm with the local utility which grid serves this site.`);
  if (region.state === "TX" && county.grid && county.grid !== "ERCOT")
    flags.push(`County's main grid is ${county.grid}, not ERCOT: interconnection runs through ${GRID_NAME[county.grid] || county.grid}.`);
  if (region.state !== "TX" && county.grid && !["PJM", "MISO", "SPP"].includes(county.grid))
    flags.push(`County's main grid is ${region.grid_names?.[county.grid] || county.grid} (${county.grid}), a utility outside the organized markets: interconnection is through that utility's own queue, which is not in this data.`);
  if (!county.ozone && !at.ozone_classification) flags.push("Ozone status not in this data for this county; check EPA's Green Book.");
  const cw = report.water.county;
  if (cw?.shortfall_pct_of_demand?.[2050] >= 10)
    flags.push(`County water plan projects a ${cw.shortfall_pct_of_demand[2050]}% shortfall by 2050 in a drought: plan for water supply early (or dry cooling).`);
  if (W && !here.major_aquifer && !here.minor_aquifer) flags.push("No mapped aquifer under the site: groundwater supply is unlikely; look for surface water or a utility contract.");
  if (AQ && !aqHere) flags.push("No principal aquifer under the site on USGS's national map: large groundwater supply is less certain (glacial sand-and-gravel aquifers, common in northern states, are not on that map); check local wells, surface water or a utility contract.");
  const big = near50.filter((x) => x.miles <= 25 && (x.mw || 0) >= 500);
  if (big.length) flags.push(`Large announced data-center campus within 25 miles (${big.map((x) => `${x.name}, ${x.mw} MW`).join("; ")}): expect competition for grid capacity, gas, water and labor.`);
  if (here.groundwater_district) flags.push(`Inside ${here.groundwater_district}: wells need its permit and follow its pumping limits.`);
  report.screening_flags = flags;
  report.flag_note = "Flags use this connector's rule-of-thumb thresholds for a first screen. They are not regulatory determinations.";
  report.data_notes = await dataNotes(region);
  return report;
}

// ------------------------------------------------------------------ tool: substations
async function substations(a) {
  if (a.sort_by === "distance" && !a.near) throw new Error("Distance sorting requires near with lat and lon.");
  const region = await pickRegion(a);
  const rows = await getTable(region, "substations.json");
  const limit = Math.min(Math.max(a.limit ?? 10, 1), 50);
  const minKv = a.min_kv ?? 0;
  let fips = null;
  let twinNote;
  if (a.county) {
    const cty = await resolveCounty(region, a.county);
    fips = cty.fips;
    twinNote = nameNote((await getCountyIndex(region)).list, cty);
  }
  const name = a.name ? String(a.name).toLowerCase() : null;
  if (a.near) checkLatLon(a.near.lat, a.near.lon);
  let list = rows.filter((s) =>
    (s.kv ?? 0) >= minKv - 0.5 &&
    (!fips || s.fips === fips) &&
    (!name || s.name.toLowerCase().includes(name) || s.id === a.name) &&
    (!a.with_queue_only || s.queue_n > 0 || s.tap_n > 0));
  if (a.near) {
    const r = a.near.radius_mi ?? 25;
    list = list.map((s) => ({ ...s, miles: milesBetween(a.near.lat, a.near.lon, s.lat, s.lon) })).filter((s) => s.miles <= r);
  }
  const sort = a.sort_by ?? (a.near ? "distance" : "queue_mw");
  list.sort(sort === "distance" ? (x, y) => x.miles - y.miles : sort === "kv" ? (x, y) => (y.kv ?? 0) - (x.kv ?? 0) : (x, y) => y.queue_mw - x.queue_mw);
  const shown = list.slice(0, limit);
  const sq = await getJSON(`${region.path}/sub_queue.json`);
  const withProjects = a.include_projects ?? shown.length <= 3;
  const proj = (p) => ({ inr: p[0], name: p[1], fuel: p[2], mw: p[3], expected_online: p[4], match_confidence: p[5] });
  return {
    next_step: list.length ? undefined : "Check the substation name, voltage and search area. A missing map record does not establish absence.",
    matched: list.length,
    showing: shown.length,
    substations: shown.map((s) => ({
      id: s.id, name: s.name || "(unnamed in OpenStreetMap)", operator: s.operator || null, kv: s.kv, kv_text: s.kv_text, kind: s.kind,
      county_fips: s.fips, lat: s.lat, lon: s.lon, miles: s.miles != null ? round1(s.miles) : undefined,
      queue: { direct_projects: s.queue_n, direct_mw: s.queue_mw, gas_projects: s.queue_gas_n, gas_mw: s.queue_gas_mw, tap_projects: s.tap_n, tap_mw: s.tap_mw },
      projects: withProjects && sq[s.id] ? { direct: (sq[s.id].direct || []).map(proj), on_lines_tapped_nearby: (sq[s.id].tap || []).map(proj) } : undefined,
      google_maps: mapsLink(s.lat, s.lon),
    })),
    notes: [
      "Substations and voltages come from OpenStreetMap. Queue projects are matched to substations by connection-point name and voltage, so counts are a floor.",
      "'Tap' projects connect on a line near this substation, not at it.",
      "Queue load shows competition for grid capacity; it does not show how much capacity is left.",
      ...await dataNotes(region, ["Substations", "Interconnection queue"]),
    ],
  };
}

// ------------------------------------------------------------------ tool: county_profile
async function countyProfile(a) {
  const region = await pickRegion(a);
  const idx = await resolveCounty(region, a.county);
  const [cty, metrics] = await Promise.all([getCounty(region, idx.fips), getJSON(`${region.path}/metrics.json`)]);
  const mIdx = new Map(metrics.map((m) => [m.metric_key, m]));
  const factors = Object.entries(cty.factors || {}).map(([k, v]) => ({
    key: k, label: mIdx.get(k)?.label || k, value: v, unit: mIdx.get(k)?.unit || null,
    better: mIdx.get(k)?.better_direction || null, category: mIdx.get(k)?.category || null,
  }));
  return {
    county: cty.name, fips: cty.fips, name_note: nameNote((await getCountyIndex(region)).list, cty), grid: gridText(cty, region), population: cty.pop, square_miles: cty.sqmi,
    ozone_status: cty.ozone,
    attributes: cty.attributes,
    factors,
    operating_mw_by_fuel: cty.plants_operating_mw || {},
    proposed_mw_by_fuel_eia: cty.plants_proposed_mw || {},
    interconnection_queue_by_fuel: Object.fromEntries(Object.entries(cty.queue_by_fuel || {}).map(([f, [k, mw]]) => [f, { projects: k, mw }])),
    largest_gas_pipeline_operators: (cty.top_pipe_operators || []).map(([op, miles, diam]) => ({ operator: op, miles, largest_diameter_in: diam })),
    parcels_100ac_plus: cty.fips === "48129" ? null : cty.parcel_stats || null,
    parcel_coverage_note: cty.fips === "48129" ? "Donley parcel file unavailable." : undefined,
    water: has(region, "water") ? countyWater(await getWater(region), cty.fips)
      : has(region, "aquifers") ? { county_principal_aquifers: countyAquifers(await getAquifers(region), cty.fips), note: AQ_NOTE }
      : `No water layer for ${region.state} yet.`,
    power_prices: has(region, "prices") ? countyPrices(await getPrices(region), cty.fips, cty) : `No power prices for ${region.state} yet.`,
    interconnection_costs: region.layers?.ixcosts === true ? (({ studies_within_25mi, ...r }) => r)(ixCostsAt(await getIxCosts(region), cty.fips, 0, 0)) : undefined,
    floodplain_mapped: cty.flood_mapped,
    data_notes: await dataNotes(region),
  };
}

// ------------------------------------------------------------------ tool: queue_projects
function gridName(grid, region) {
  const name = String(grid).trim().toUpperCase();
  return region.state === "TX" && ["EL PASO ELECTRIC", "EPE"].includes(name) ? "WECC" : name;
}

async function queueProjects(a) {
  const region = await pickRegion(a);
  const rows = await getTable(region, "queue.json");
  const grid = gridName(a.grid, region);
  let fips = null;
  let twinNote;
  if (a.county) {
    const cty = await resolveCounty(region, a.county);
    fips = cty.fips;
    twinNote = nameNote((await getCountyIndex(region)).list, cty);
  }
  const fuel = a.fuel ? String(a.fuel).trim().toLowerCase().replace(/^natural[ -]+gas$/, "gas") : null;
  if (fuel && rows.length && !rows.some(q => String(q.fuel).toLowerCase().includes(fuel))) {
    const labels = [...new Set(rows.map(q => q.fuel).filter(Boolean))].sort();
    throw new Error("No matching fuel label in " + region.state + ". Available labels include " + labels.slice(0, 25).join(", "));
  }
  const sub = a.substation_id || null;
  if (a.near) checkLatLon(a.near.lat, a.near.lon);
  let list = rows.filter((q) =>
    (!fips || q.fips === fips) &&
    (!a.grid || String(q.grid).toUpperCase() === grid) &&
    (!fuel || String(q.fuel).toLowerCase().includes(fuel)) &&
    (a.min_mw == null || q.mw >= a.min_mw) &&
    (!sub || q.substation_id === sub) &&
    (!a.name || `${q.name} ${q.poi_text}`.toLowerCase().includes(String(a.name).toLowerCase())));
  if (a.near) {
    const r = a.near.radius_mi ?? 25;
    list = list.filter((q) => Number.isFinite(q.lat) && Number.isFinite(q.lon))
      .map((q) => ({ ...q, miles: milesBetween(a.near.lat, a.near.lon, q.lat, q.lon) })).filter((q) => q.miles <= r);
    list.sort((x, y) => x.miles - y.miles);
  } else list.sort((x, y) => (y.mw || 0) - (x.mw || 0));
  const totalMw = list.reduce((s, q) => s + (q.mw || 0), 0);
  const byFuel = {};
  const byGrid = {};
  for (const q of list) {
    byFuel[q.fuel] = Math.round(((byFuel[q.fuel] || 0) + (q.mw || 0)) * 10) / 10;
    byGrid[q.grid] = Math.round(((byGrid[q.grid] || 0) + (q.mw || 0)) * 10) / 10;
  }
  const meta = await getMeta();
  const datasets = meta.regions.find((r) => r.state === region.state)?.datasets || [];
  const sources = datasets.filter((d) => ["Interconnection queue", "Utility interconnection queues"].includes(d.layer) && d.source !== "none");
  const unresolved = rows.filter((q) => q.match === "state_only").length;
  return {
    next_step: list.length ? undefined : "Try a statewide search and check grid names. Some records lack county or point assignments.",
    matched_projects: list.length,
    total_mw: Math.round(totalMw * 10) / 10,
    mw_by_fuel: byFuel,
    mw_by_grid: byGrid,
    projects: list.slice(0, Math.min(a.limit ?? 15, 50)).map((q) => ({
      queue_id: q.inr, grid: q.grid, name: q.name, fuel: q.fuel, technology: q.tech, mw: q.mw, expected_online: q.cod,
      status: q.status, phase: q.phase, county: q.county,
      ...(q.match === "state_only" ? { source_county: q.source_county, source_fips: q.source_fips } : {}),
      connection_point: q.poi_text, kv: q.kv, location_confidence: q.match, substation_id: q.substation_id,
      miles: q.miles != null ? round1(q.miles) : undefined,
    })),
    notes: [
      ...(twinNote ? [twinNote] : []),
      ...sources.map((d) => `Source: ${d.source} (as of ${d.as_of || "see describe_data"}).`),
      ...(unresolved ? [`${unresolved} requests in this state lack a current county match. Source labels are historical or unresolved. County and distance filters exclude these requests.`] : []),
      "Most queued projects are never built.",
      "MISO hides the location of its newest requests until later, so some MISO projects are missing.",
      "location_confidence 'none' means the connection point could not be placed; those projects sit at the county center.",
      ...await dataNotes(region, ["Interconnection queue", "Utility interconnection queues"]),
    ],
  };
}

// ------------------------------------------------------------------ definitions
const NEAR = {
  type: "object", description: "Limit to a circle around a point.",
  properties: { lat: { type: "number" }, lon: { type: "number" }, radius_mi: { type: "number", minimum: 0, default: 25 } },
  required: ["lat", "lon"],
};

export const TOOLS = [
  {
    name: "describe_data",
    title: "What data this connector has",
    description: "Coverage, sources, data dates, limits and privacy rules of the siting data. Without state: the states covered and which layers each has. With state: that state's sources, dates, how current each dataset is, and known gaps. Call this when unsure what can be answered, and to cite sources and dates.",
    inputSchema: { type: "object", properties: { state: STATE_PROP } },
    annotations: READ_ONLY,
    handler: describeData,
  },
  {
    name: "find_parcels",
    title: "Find land parcels by siting criteria",
    description:
      "Search every land parcel of 100+ acres in one state (Texas about 375,000; Montana and North Dakota about 220,000 each; Ohio 35,000; see describe_data) by grid, size, distance to gas transmission pipelines and substations by voltage, roads, towns, airports, floodplain share, owner type, aquifer, groundwater district, county or area. Returns the number of matches, where they are, and the top parcels with distances, owner type, business or government owner names, parcel IDs for the county appraisal district, and map links. Use for questions like 'find 500-acre sites within 2 miles of a 345 kV substation and a 20-inch gas line'. Pipe diameters and water exist for Texas only; floodplain share exists wherever FEMA has a countywide digital map. Owner names are missing in Indiana and North Dakota (owner type from the property class only).",
    inputSchema: {
      type: "object",
      properties: {
        state: STATE_PROP,
        counties: { type: "array", items: { type: "string" }, description: "County names or 5-digit FIPS codes." },
        grid: { type: "string", description: "Only counties whose main grid is this one: ERCOT, SPP, MISO, PJM, WECC (El Paso, Texas), or a utility balancing-authority code outside the organized markets (e.g. DUK, CPLE, FPL, TVA, SOCO, PACE, NWMT; see describe_data with state)." },
        aquifer: { type: "string", description: "Only parcels over this aquifer (major or minor; part of the name is enough, e.g. 'Ogallala', 'Edwards-Trinity')." },
        over_major_aquifer: { type: "boolean", description: "true: only parcels over one of Texas's nine major aquifers; false: only parcels not over one." },
        in_groundwater_district: { type: "boolean", description: "true: only parcels inside a groundwater conservation district (pumping needs its permit); false: only outside one." },
        near: NEAR,
        bbox: { type: "array", items: { type: "number" }, description: "[west, south, east, north] in degrees." },
        min_acres: { type: "number" },
        max_acres: { type: "number" },
        max_miles_to_large_gas_pipeline: { type: "number", description: "Gas transmission line of 20 inches or more." },
        max_miles_to_gas_pipeline: { type: "number", description: "Any gas transmission line." },
        substation_min_kv: { type: "integer", enum: [69, 138, 345], default: 69, description: "Voltage class used by max_miles_to_substation and nearest_substation sorting." },
        max_miles_to_substation: { type: "number" },
        max_miles_to_road: { type: "number", description: "Main road (OpenStreetMap primary/secondary/trunk)." },
        min_miles_from_town: { type: "number" },
        max_miles_to_town: { type: "number" },
        min_miles_from_public_airport: { type: "number" },
        max_floodplain_pct: { type: "number", description: "Largest share of the parcel in FEMA's 1% floodplain (0 = none). Parcels without mapped data are excluded when this filter is set." },
        owner_types: { type: "array", items: { type: "string", enum: ["government", "company", "trust_or_estate", "individual", "not_listed"] } },
        sort_by: { type: "string", enum: ["acres_desc", "acres_asc", "nearest_large_gas_pipeline", "nearest_substation", "distance_from_point"] },
        limit: { type: "integer", default: 10, minimum: 1, maximum: 50 },
      },
    },
    annotations: READ_ONLY,
    handler: findParcels,
  },
  {
    name: "site_report",
    title: "Screening report for one site",
    description:
      "Everything near one site: nearest substations at 69, 138 and 345 kV with their interconnection-queue load, nearest gas transmission lines (operator, diameter, interstate), power plants within 10 miles, county queue, which grid the county is on, power prices for the area, water (aquifer, groundwater district, county water-plan shortfall), ozone status and NOx offset cost, nearest town and airports, and screening flags. Give a parcel_id from find_parcels (adds acres, owner type and floodplain share) or a lat/lon.",
    inputSchema: {
      type: "object",
      properties: { state: STATE_PROP, parcel_id: { type: "string", description: "Like 48389-102." }, lat: { type: "number" }, lon: { type: "number" } },
    },
    annotations: READ_ONLY,
    handler: siteReport,
  },
  {
    name: "substations",
    title: "Substations and their queue load",
    description:
      "Find substations by name, county, area or minimum voltage, with the interconnection-queue projects matched to each (direct and on lines tapped nearby). Use to check grid competition at a connection point.",
    inputSchema: {
      type: "object",
      properties: {
        state: STATE_PROP,
        name: { type: "string", description: "Part of the substation name, or its id." },
        county: { type: "string" },
        near: NEAR,
        min_kv: { type: "number" },
        with_queue_only: { type: "boolean", default: false },
        include_projects: { type: "boolean", description: "List each queued project. Default: only when 3 or fewer substations match." },
        sort_by: { type: "string", enum: ["queue_mw", "distance", "kv"] },
        limit: { type: "integer", default: 10, minimum: 1, maximum: 50 },
      },
    },
    annotations: READ_ONLY,
    handler: substations,
  },
  {
    name: "county_profile",
    title: "County siting profile",
    description:
      "One county's grid (main grid, every grid or utility balancing authority present, and whether it is split), siting factors (gas pipe miles, queue, land, ozone, population), power prices and water where available, operating and proposed plants by fuel, queue by fuel, largest pipeline operators, and parcel counts.",
    inputSchema: { type: "object", properties: { state: STATE_PROP, county: { type: "string" } }, required: ["county"] },
    annotations: READ_ONLY,
    handler: countyProfile,
  },
  {
    name: "queue_projects",
    title: "Interconnection queue projects",
    description:
      "Search generation interconnection queues, decoded into one format: in Texas every grid (ERCOT, SPP, MISO, El Paso Electric); in the other states the live PJM, MISO, SPP, CAISO and NYISO queues, plus utilities outside those markets and ISO-NE (Duke, Southern Company, TVA, FPL, PacifiCorp, APS, NV Energy, BPA, Xcel Colorado and about 30 more) from Berkeley Lab's dataset as of the end of 2025, which is not live. Filter by state, grid, county, fuel, size, area, substation or name; totals by fuel and by grid.",
    inputSchema: {
      type: "object",
      properties: {
        state: STATE_PROP,
        county: { type: "string" },
        grid: { type: "string", description: "PJM, MISO, SPP, CAISO, NYISO, ERCOT, ISO-NE, or a utility as named in the results (e.g. Duke, SOCO, TVA, FPL, PacifiCorp, APS, NVE, BPA, PSCo)." },
        fuel: { type: "string", description: "Gas, Solar, Wind, Battery, ..." },
        min_mw: { type: "number" },
        near: NEAR,
        substation_id: { type: "string" },
        name: { type: "string", description: "Part of the project name or connection point." },
        limit: { type: "integer", default: 15, minimum: 1, maximum: 50 },
      },
    },
    annotations: READ_ONLY,
    handler: queueProjects,
  },
  {
    name: "power_prices",
    title: "Wholesale power and gas prices",
    description:
      "Wholesale power prices for a state, by year since 2024. Texas: ERCOT hubs and load zones (average, weekday on-peak and off-peak, share of hours at or below $0). PJM states (including Ohio): PJM zone and hub annual averages, day-ahead and real-time. MISO, SPP, NYISO and CAISO: trading hubs, zones or utility load areas from hourly day-ahead prices (MISO also real-time). ISO-NE and the West outside CAISO: ICE next-day on-peak index at the nearest hub. Southeast and other utility areas outside organized markets have no public wholesale price, and the answer says so. Natural gas prices (Henry Hub spot; price paid by power plants in the state). Use to compare regions or to see what a plant might earn or a large load might pay. For one site's price area, use site_report or county_profile.",
    inputSchema: { type: "object", properties: { state: STATE_PROP, market: { type: "string", enum: ["day_ahead", "real_time"], description: "Omit for available references (Texas defaults to day-ahead). Explicit requests exclude other markets." } } },
    annotations: { readOnlyHint: true, openWorldHint: false },
    handler: powerPrices,
  },
  {
    name: "data_centers",
    title: "Data center campuses, network hubs and data-center policy",
    description:
      "Announced, under-construction and large operating data center campuses in Texas, Ohio, Virginia, Georgia, Arizona, Pennsylvania, Illinois, Indiana, North Carolina, South Carolina, Tennessee, Nevada, Nebraska, Iowa, Wisconsin, Minnesota, Oklahoma, Louisiana, Mississippi, Alabama, Kentucky, Missouri, Michigan, New York, Colorado, Utah, Oregon and Washington (developer, tenant, MW, power plan, status, one source link each), carrier-neutral interconnection facilities as a stand-in for fiber access, utility large-load totals (ERCOT, AEP Ohio, Dominion, Georgia Power, APS/SRP, PPL, ComEd, Indiana utilities, Santee Cooper, TVA, NV Energy, Xcel, Southern Company, Entergy, Grant PUD...), and a dated timeline of state policy actions on data centers (tariffs for large loads, tax exemptions and pauses, court rulings, new laws). Filter by county or by distance from a point.",
    inputSchema: { type: "object", properties: {
      state: STATE_PROP, county: { type: "string" }, near: NEAR, min_mw: { type: "number" },
      include: { type: "array", items: { type: "string", enum: ["campuses", "facilities", "policy", "large_load"] }, description: "Default: all." },
    } },
    annotations: { readOnlyHint: true, openWorldHint: false },
    handler: dataCenters,
  },
];

// Keep the original announcement separate from the reported revision in the seed.
function campusCapacity(x) {
  if (x.id !== "fermi_matador" || x.mw !== 11000 || !x.mw_note?.includes("17 GW in March 2026")) return x;
  return { ...x,
    reported_revision: { mw: 17000, reported_month: "2026-03", source: x.source_url, status: "reported plan, unverified" },
    mw_note: "Original announcement 11,000 MW. A March 2026 report cites a revised plan of 17,000 MW. Verify current scope with the developer."
  };
}

async function dataCenters(a) {
  const region = await pickRegion(a);
  needLayer(region, "datacenters", "The data-center layer");
  const DC = await getDataCenters(region);
  const want = new Set(a.include?.length ? a.include : ["campuses", "facilities", "policy", "large_load"]);
  let fips = null;
  let twinNote;
  if (a.county) {
    const cty = await resolveCounty(region, a.county);
    fips = cty.fips;
    twinNote = nameNote((await getCountyIndex(region)).list, cty);
  }
  if (a.near) checkLatLon(a.near.lat, a.near.lon);
  const r = a.near?.radius_mi ?? 25;
  const dist = (x) => (a.near ? round1(milesBetween(a.near.lat, a.near.lon, x.lat, x.lon)) : undefined);
  const inRadius = x => !a.near || (Number.isFinite(x.lat) && Number.isFinite(x.lon) &&
    milesBetween(a.near.lat, a.near.lon, x.lat, x.lon) <= r);
  const keep = x => (!fips || x.fips === fips) && inRadius(x);
  const out = { name_note: twinNote };
  if (want.has("campuses")) {
    const campuses = DC.campuses.map(campusCapacity).filter(keep);
    out.campuses = campuses.filter(x => a.min_mw == null || (x.mw || 0) >= a.min_mw)
      .map((x) => ({ name: x.name, developer: x.developer, tenant_or_partner: x.tenant_or_partner || null, county: x.county, mw: x.mw,
        reported_revision: x.reported_revision, mw_note: x.mw_note, power: x.power, status: x.status, status_as_of: x.status_as_of, placed_at: x.location,
        lat: x.lat, lon: x.lon, miles: dist(x), notes: x.notes || null, source: x.source_url }))
      .sort((p, q) => (a.near ? p.miles - q.miles : (q.mw || 0) - (p.mw || 0)));
    const revisions = campuses.filter(x => x.mw < a.min_mw && x.reported_revision?.mw >= a.min_mw);
    if (revisions.length) {
      out.revision_candidates = revisions.map(x => ({name:x.name, county:x.county, original_mw:x.mw,
        reported_revision:x.reported_revision, miles:dist(x)}));
      out.revision_note = "These plans reach the threshold only under reported revisions. Verify before including them in totals.";
    }
    out.campus_note = DC.sources.campuses;
  }
  if (want.has("facilities")) {
    let facilities = DC.facilities.filter(inRadius);
    if (fips) {
      // Facility records have coordinates but no county. Use the same polygons as site_report.
      const counties = await Promise.all(facilities.map(x => countyAt(region, x.lat, x.lon)));
      facilities = facilities.filter((x, i) => counties[i] === fips);
      out.facilities_without_county = counties.filter(c => !c).length;
    }
    out.matched_facilities = facilities.length;
    if (!facilities.length) out.facility_next_step = "Check mapped coverage or widen the search. Fiber service requires separate confirmation.";
    out.interconnection_facilities = facilities
      .map((x) => ({ ...x, miles: dist(x) })).sort((p, q) => (a.near ? p.miles - q.miles : (q.networks || 0) - (p.networks || 0))).slice(0, 15);
    out.internet_exchanges = a.near || fips ? undefined : DC.exchanges;
    out.facility_note = "PeeringDB carrier-neutral facilities, a stand-in for fiber backbone access; no free long-haul fiber map exists.";
  }
  if (want.has("policy")) out.policy_timeline = DC.policy;
  if (want.has("large_load")) out[region.state === "TX" ? "ercot_large_load" : "utility_large_load"] = DC.large_load;
  return out;
}

async function powerPrices(a) {
  const region = await pickRegion(a);
  needLayer(region, "prices", "Power prices");
  const p = await getPrices(region);
  if (a.market !== undefined && !["day_ahead", "real_time"].includes(a.market))
    throw new Error("market must be day_ahead or real_time.");
  const market = a.market;
  const selectYears = years => {
    if (!market) return years;
    const selected = {};
    for (const [year, values] of Object.entries(years)) {
      const fields = Object.entries(values).filter(([k,v]) => k.startsWith(market + "_") && v != null);
      if (fields.length) selected[year] = {...Object.fromEntries(fields), through: values.through};
    }
    return selected;
  };
  if (p.format === "market_points") {
    const counties = {};
    for (const ids of Object.values(p.county_points)) for (const id of ids) counties[id] = (counties[id] || 0) + 1;
    const noPrice = Object.keys(p.county_notes || {}).filter((f) => !p.county_points[f]).length;
    const points = Object.entries(p.points).sort((x, y) => (counties[y[0]] || 0) - (counties[x[0]] || 0))
        .map(([id, v]) => ({ name: v.name, kind: v.kind, counties: counties[id] || 0, by_year: selectYears(v.by_year) }));
    const available = points.filter(v => Object.keys(v.by_year).length);
    const missing = points.filter(v => !Object.keys(v.by_year).length).map(v => v.name);
    return {
      state: region.state, unit: "$/MWh", requested_market: market,
      market_status: !available.length ? "unavailable" : !market ? undefined : missing.length ? "partial" : "available",
      market_note: !points.length ? "Wholesale electricity prices are unavailable for this state. Any gas figures are separate." : market && !available.length ? "No " + market + " series for this state. Omit market to inspect available price references." : undefined,
      points_without_requested_market: market && missing.length ? missing : undefined,
      price_points: market ? available : points,
      market_hubs_for_context: market ? undefined : Object.values(p.context_points || {}),
      counties_without_a_public_price: noPrice || undefined,
      gas: p.gas, sources: p.sources, notes: p.notes,
      how_counties_are_matched: "PJM: the zone of the investor-owned utility covering 10%+ of the county. MISO and SPP: nearest trading hub. NYISO: the zone NYISO's queue names for projects in the county. CAISO: the utility load area (PG&E, SCE, SDG&E). ISO-NE and the West outside CAISO: the nearest ICE trading hub. Call site_report or county_profile for one place.",
    };
  }
  if (p.format === "pjm_zone_annual") {
    const counties = {};
    for (const zs of Object.values(p.county_zones)) for (const z of zs) counties[p.zone_name[z] || z] = (counties[p.zone_name[z] || z] || 0) + 1;
    return {
      market: `PJM (${region.state})`, unit: "$/MWh",
      requested_market: market,
      zones: Object.fromEntries(Object.keys(p.zone_name).map((z) => [p.zone_name[z], selectYears(pjmZoneYears(p, z))])),
      hubs: market ? Object.fromEntries(Object.entries(p.hubs).map(([year, hubs]) => [year,
        Object.fromEntries(Object.entries(hubs).filter(([,v]) => v[market] != null).map(([name,v]) => [name,{[market]:v[market]}]))])) : p.hubs, counties_per_zone: counties,
      pjm_western_hub_next_day_on_peak: market ? undefined : { what: "ICE next-day on-peak index (weekday daytime hours only), yearly average of traded days, via EIA", by_year: p.ice_pjm_western_hub_on_peak },
      gas: p.gas,
      notes: [PJM_NOTE, "Western Hub is PJM's main trading hub (east of Ohio); AEP-Dayton Hub is the Ohio reference price.",
        "Zones: AEP = AEP Ohio; ATSI = FirstEnergy's Ohio utilities; DAY = AES Ohio; DEOK = Duke Energy Ohio. Co-ops and towns are priced in the zone their wires connect to."],
    };
  }
  const mkt = a.market === "real_time" ? "rtm" : "dam";
  const out = {};
  for (const [y, pts] of Object.entries(p[mkt]).sort()) {
    out[y] = Object.fromEntries(Object.entries(pts).filter(([k]) => /^(HB_(WEST|NORTH|SOUTH|HOUSTON|PAN|HUBAVG)|LZ_(WEST|NORTH|SOUTH|HOUSTON))$/.test(k))
      .map(([k, s]) => [k, { avg: s.avg, on_peak: s.on_peak, off_peak: s.off_peak, pct_at_or_below_zero: Math.round(s.share_at_or_below_zero * 1000) / 10, through: s.last_day }]));
  }
  const counties = {};
  for (const h of Object.values(p.county_hub)) counties[h] = (counties[h] || 0) + 1;
  return {
    market: mkt === "dam" ? "ERCOT day-ahead" : "ERCOT real-time", unit: "$/MWh", by_year: out,
    counties_per_hub: counties,
    gas: p.gas,
    notes: ["HB_ = trading hub (what a generator roughly earns); LZ_ = load zone (roughly what a large load pays before transmission and other charges).",
      "No prices yet for the SPP, MISO or El Paso parts of Texas.",
      "West Texas (Waha) and Houston Ship Channel gas prices are sold by price reporters and are not included; Waha has often traded well below Henry Hub."],
  };
}

import { projectTools } from './project.js';
TOOLS.push(...projectTools(dataNotes));

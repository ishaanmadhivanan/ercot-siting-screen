// Read-only monitoring. A client carries its baseline between calls. No per-user
// state or scheduled jobs are kept in the public Worker.
import { EVENTS } from "./history-seed.js";
import { getMeta, getRegion } from "./data.js";

const PILOT = "2026-12-18";
const SNAPSHOT_VERSION = 1;
const PROVENANCE = "Curated examples, not an exhaustive inventory. Reported, phased and campus MW can overlap. Do not add them or infer power availability.";
const WATCH_NOTE = "Save the snapshot locally and pass it back to site_changes. No subscription or delivery was created.";
const CONFIG = "Use one project site_id, a Texas parcel_id, or a Texas lat/lon pair.";
const own = (obj, key) => Object.hasOwn(obj, key);

function date(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value) ||
      !Number.isFinite(Date.parse(value)) || new Date(value).toISOString().slice(0, 10) !== value)
    throw new Error("Expected a calendar date in YYYY-MM-DD format.");
  return value;
}

function identifier(value, pattern, name) {
  if (typeof value !== "string" || !pattern.test(value)) throw new Error("Invalid " + name);
  return value.toUpperCase();
}

export function siteHistory({site_id, state, as_of} = {}, rows = EVENTS) {
  const cutoff = as_of === undefined ? null : date(as_of);
  const key = site_id === undefined ? null : identifier(site_id, /^[a-z]{2}-[a-z0-9]{2,16}$/i, "site_id");
  const region = state === undefined ? null : identifier(state, /^[a-z]{2}$/i, "state");
  const matching = rows.filter(e => (!region || e.state === region) && (!key || e.site_id === key));
  const visible = matching.filter(e => !cutoff || (e.source_date && e.source_date <= cutoff && e.event_date <= cutoff));
  const events = visible.map(e => {
    // The contemporary name of a later tenant would give away the outcome.
    if (e.site_id === "TX-ABI" && e.event === "local_approval_reported")
      return {...e, project: "Lancium", evidence_note: "Local agreement with Lancium."};
    return {...e};
  }).sort((a,b) => a.event_date.localeCompare(b.event_date) || a.site_id.localeCompare(b.site_id));
  return {
    status: events.length ? "records_found" : "no_eligible_evidence",
    as_of: cutoff, collection_edition: PILOT, site_ids: [...new Set(events.map(e => e.site_id))],
    events, notes: [PROVENANCE, cutoff
      ? "Includes only events and sources dated on or before the cutoff. Sources without publication dates were excluded. Partial event dates retain their reported precision."
      : "Full pilot includes records with unknown publication dates. They cannot establish what was known on a historical date."],
  };
}

function targetOf(a) {
  if (a.site_id !== undefined) {
    if (a.parcel_id !== undefined || a.lat !== undefined || a.lon !== undefined) throw new Error(CONFIG);
    const site_id = identifier(a.site_id, /^[a-z]{2}-[a-z0-9]{2,16}$/i, "site_id");
    if (a.state !== undefined && site_id.slice(0, 2) !== identifier(a.state, /^[a-z]{2}$/i, "state"))
      throw new Error("State does not match site_id.");
    return {site_id};
  }
  if (a.as_of !== undefined) throw new Error("Historical cutoffs apply only to curated site_id values. Map layers are current snapshots.");
  if (a.state !== undefined) identifier(a.state, /^tx$/i, "Texas watch state");
  if (a.parcel_id !== undefined) {
    if (a.lat !== undefined || a.lon !== undefined) throw new Error(CONFIG);
    return {state:"TX", parcel_id:identifier(a.parcel_id, /^48\d{3}-\d{1,10}$/, "Texas parcel_id")};
  }
  if (!Number.isFinite(a.lat) || !Number.isFinite(a.lon) || a.lat < 25 || a.lat > 37 || a.lon < -107 || a.lon > -93)
    throw new Error(CONFIG);
  return {state:"TX", lat:a.lat, lon:a.lon};
}

// Compare only reproducible observations. Exclude age, generated prose,
// ownership information and the time of the call from the comparison.
export function mapObservations(report) {
  if (!String(report.location.county_fips).startsWith("48")) throw new Error("Expected a point in Texas.");
  const p = report.parcel;
  const nearest = report.grid.nearest_substations;
  return {
    location: {lat:report.location.lat, lon:report.location.lon, county_fips:report.location.county_fips},
    appraisal_id: p?.appraisal_parcel_id ?? null,
    gross_acres: p?.acres ?? null,
    floodplain_pct: p?.floodplain_pct ?? null,
    county_queue_by_fuel: report.grid.county_queue_by_fuel,
    nearest_138kv_plus: nearest["138kv_plus"][0] ?? null,
    nearest_345kv_plus: nearest["345kv_plus"][0] ?? null,
    gas_pipeline_miles: p ? p.miles_to.gas_pipeline_any : report.gas.nearest_transmission_line?.miles ?? null,
    ozone_status: report.air_permit.ozone_status,
    announced_campuses_within_50mi: report.data_centers.announced_campuses_within_50mi,
  };
}

export async function watchSite(args = {}) {
  const target = targetOf(args);
  const common = {version:SNAPSHOT_VERSION, target};
  if (target.site_id) {
    // Default to dated records only. Do not mix in undated evidence on refresh.
    const history = siteHistory({...target, as_of: args.as_of === undefined ? PILOT : args.as_of});
    return {
      status:history.status,
      snapshot:{...common, as_of:history.as_of, edition:PILOT,
        observations:Object.fromEntries(history.events.map(e => [[e.component,e.event,e.event_date].join("/"),e]))},
      notes:[...history.notes,WATCH_NOTE],
    };
  }
  // Resolve after registry initialization. tools.js also registers HISTORY_TOOLS.
  const { TOOLS } = await import("./tools.js");
  const [report, meta, tx] = await Promise.all([
    TOOLS.find(t => t.name === "site_report").handler(target), getMeta(), getRegion("TX")
  ]);
  return {
    status:"snapshot_ready",
    snapshot:{...common, edition:meta.built, observations:mapObservations(report)},
    layers:tx.datasets.map(({layer,source,vintage}) => ({layer,source,vintage})),
    notes:[WATCH_NOTE,"Mapped indicators can change due to source revisions. Queue MW concern generation. Neither a nearby facility nor a queue confirms load service.",...report.data_notes],
  };
}

// JSON objects may be re-keyed by a client. Field order must not cause false alarms.
function stable(v) {
  return JSON.stringify(v, (_, item) => item && typeof item === "object" && !Array.isArray(item)
    ? Object.fromEntries(Object.keys(item).sort().map(k => [k,item[k]])) : item);
}
export function diffSnapshots(before, after) {
  if (before.version !== after.version || stable(before.target) !== stable(after.target))
    throw new Error("Cannot compare different targets or snapshot versions.");
  const a = before.observations, b = after.observations;
  if (before.target.parcel_id && (a.appraisal_id !== b.appraisal_id ||
      (!a.appraisal_id && stable(a.location) !== stable(b.location))))
    throw new Error("Parcel identity changed. Verify its current ID before starting a new watch.");
  const changes = [];
  for (const k of new Set([...Object.keys(a),...Object.keys(b)])) {
    if (!own(a,k)) changes.push({field:k,kind:"added",after:b[k]});
    else if (!own(b,k)) changes.push({field:k,kind:"removed"});
    else if (stable(a[k]) !== stable(b[k])) changes.push({field:k,kind:"updated",after:b[k]});
  }
  return changes;
}

export async function siteChanges({snapshot,as_of} = {}) {
  if (snapshot?.version !== SNAPSHOT_VERSION || !snapshot.target || !snapshot.observations ||
      typeof snapshot.observations !== "object" || Array.isArray(snapshot.observations) ||
      JSON.stringify(snapshot).length > 250000) throw new Error("Pass a valid watch_site snapshot.");
  const args = targetOf(snapshot.target);
  if (args.site_id) {
    const prior = date(snapshot.as_of);
    if (date(as_of === undefined ? PILOT : as_of) < prior) throw new Error("Comparison date precedes the earlier snapshot.");
  }
  const current = await watchSite({...args,as_of});
  const changes = diffSnapshots(snapshot,current.snapshot);
  return {...current, changes, changed:changes.length > 0, previous_edition:snapshot.edition,
    comparison_note:"Compared with caller-supplied baseline. A removal may reflect a source correction. No change only applies to the observed fields."};
}

const site = {type:"string",description:"Curated ID such as TX-ABI. Call site_history to discover IDs."};
const state = {type:"string",description:"Two-letter state code."};
const as_of = {type:"string",format:"date",description:"Inclusive publication cutoff, YYYY-MM-DD. Curated projects only."};
const tool = (name,title,description,properties,handler,required=[]) => ({
  name,title,description,inputSchema:{type:"object",properties,required,additionalProperties:false},
  annotations:{readOnlyHint:true,destructiveHint:false,idempotentHint:true,openWorldHint:false},handler,
});
export const HISTORY_TOOLS = [
  tool("site_history","Project evidence timeline","Read a curated pilot of dated US development events. Optional state, project and source cutoff. Empty means unknown. Never sum campus and phase MW.",{site_id:site,state,as_of},siteHistory),
  tool("watch_site","Capture a site baseline","Use one curated site_id (dated evidence only) or a current Texas point or parcel. Save snapshot client-side. No alerts or external actions.",{site_id:site,state,as_of,lat:{type:"number"},lon:{type:"number"},parcel_id:{type:"string"}},watchSite),
  tool("site_changes","Compare a saved baseline","Pass the entire snapshot from watch_site or site_changes. Rechecks the bundled records, returning changes and a replacement snapshot. Dates only for historical evidence.",{snapshot:{type:"object"},as_of},siteChanges,["snapshot"]),
];

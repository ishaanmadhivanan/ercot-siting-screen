import assert from "node:assert/strict";
import {readFile} from "node:fs/promises";
import {setAssets} from "../src/data.js";
import {HISTORY_TOOLS, siteHistory, watchSite, siteChanges, diffSnapshots} from "../src/history.js";

setAssets({fetch:async req => new Response(await readFile(new URL("../public"+new URL(req.url).pathname,import.meta.url)))});
const all=siteHistory();
assert.deepEqual(HISTORY_TOOLS.map(t=>t.name), ["site_history","watch_site","site_changes"]);
assert.equal(all.site_ids.length,12);
assert.equal(all.events.length,34);
assert.equal(siteHistory({state:"tx"}).site_ids.length,10);
assert.equal(siteHistory({site_id:"TX-SMT"}).events[1].event,"not_heard");
assert.equal(siteHistory({site_id:"TX-SMT",as_of:"2026-12-18"}).status,"no_eligible_evidence");
assert.equal(siteHistory({site_id:"TX-XXX"}).status,"no_eligible_evidence");
assert.ok(all.events.every(e=>/^https:\/\//.test(e.source_url) && (!e.mw || e.mw_basis)));
assert.throws(()=>siteHistory({as_of:"2025-02-29"}),/calendar date/);
assert.throws(()=>siteHistory({as_of:"2024"}),/calendar date/);
const abi={site_id:"TX-ABI"};
assert.ok(!JSON.stringify(siteHistory({...abi,as_of:"2022-01-01"})).includes("Crusoe"));
const initial=await watchSite({...abi,as_of:"2024-12-31"});
assert.equal(Object.keys(initial.snapshot.observations).length,2);
const later=await siteChanges({snapshot:initial.snapshot,as_of:"2025-03-18"});
assert.deepEqual(later.changes.map(c=>c.after.event),["construction_started","construction_underway"]);
assert.equal(later.changes[0].after.event_date,"2024-06");
assert.deepEqual((await siteChanges({snapshot:later.snapshot,as_of:"2025-03-18"})).changes,[]);
await assert.rejects(siteChanges({snapshot:later.snapshot,as_of:"2024-12-31"}),/precedes/);
await assert.rejects(watchSite({...abi,lat:32,lon:-96}),/Use one/);
await assert.rejects(watchSite({lat:32,lon:-96,as_of:"2022-01-01"}),/Historical/);
await assert.rejects(watchSite({parcel_id:"12345-0"}),/Texas/);
await assert.rejects(siteChanges({snapshot:{}}),/valid/);
for (const target of [{lat:32.78,lon:-96.80},{parcel_id:"48113-0"}]){
  const {snapshot}=await watchSite(target);
  assert.equal(snapshot.observations.location.county_fips,"48113");
  assert.ok(!JSON.stringify(snapshot).includes("owner_name"));
  const previous=JSON.parse(JSON.stringify(snapshot));
  previous.observations.county_queue_by_fuel=Object.fromEntries(Object.entries(previous.observations.county_queue_by_fuel).reverse());
  assert.equal((await siteChanges({snapshot:previous})).changed,false);
  previous.observations.county_queue_by_fuel={test:{projects:1,mw:10}};
  assert.deepEqual((await siteChanges({snapshot:previous})).changes.map(c=>c.field),["county_queue_by_fuel"]);
  if(target.parcel_id){
    previous.observations.appraisal_id="different";
    assert.throws(()=>diffSnapshots(previous,snapshot),/identity changed/);
  }
}
console.log("History and monitoring checks passed: 12 projects, 34 events, publication replay, Texas point and parcel.");

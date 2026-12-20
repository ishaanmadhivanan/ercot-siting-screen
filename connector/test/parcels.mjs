import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {setAssets,getRegion,getParcels} from '../src/data.js';
import {TOOLS} from '../src/tools.js';
setAssets({fetch:async r=>{
  try{return new Response(await readFile('connector/public'+new URL(r.url).pathname));}
  catch{return new Response('',{status:404});}
}});
const find=TOOLS.find(t=>t.name==='find_parcels').handler;
await assert.rejects(async()=>find({max_floodplain_pct:101}),/Invalid/);
await assert.rejects(async()=>find({bbox:[10,20,0,30]}),/bbox/);
await assert.rejects(async()=>find({near:{lat:NaN,lon:0}}),/decimal degrees/);
const region=await getRegion('TX'), {cols:c,n}=await getParcels(region);
const index=c.flood_pct.findIndex(v=>v===255);
assert.ok(index>=0,'Texas fixture includes unmapped parcels');
const county=region.county_fips[c.county[index]];
const base=await find({state:'TX',counties:[county],limit:1});
const filtered=await find({state:'TX',counties:[county],max_floodplain_pct:100,limit:1});
assert.ok(filtered.flood_unknown_excluded>0);
assert.equal(filtered.matched_parcels+filtered.flood_unknown_excluded,base.matched_parcels);
assert.ok(filtered.parcels.every(p=>p.floodplain_pct!==null));
console.log('Parcel missing-data and input validation checks passed.');

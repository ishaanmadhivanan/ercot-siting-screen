import fs from 'node:fs';
import crypto from 'node:crypto';
import assert from 'node:assert/strict';
import {parcelRows} from '../src/project.js';
import {analyze,classify,frontier} from '../src/screen.js';

const base=new URL('../public/data/tx/',import.meta.url);
const region=JSON.parse(fs.readFileSync(new URL('_region.json',base)));
const bytes=fs.readFileSync(new URL('parcels.bin',base));
const buffer=bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength);
const cols={};
for(const c of region.parcels.layout)
  cols[c.name]=new ({i32:Int32Array,u16:Uint16Array,u8:Uint8Array}[c.type])(buffer,c.offset,region.parcels.n);
const names=new Set(['Caldwell','Taylor','Bell','Hays','Ellis','Reeves','Ward','Montgomery','Orange','Dallas','Tarrant','Williamson']);
const selected=new Set(region.county_names.flatMap((n,i)=>names.has(n)?[i]:[]));
const sites=[...parcelRows(region,{cols,n:region.parcels.n},selected)];
const hash=crypto.createHash('sha256').update(bytes).digest('hex');

// Independent reference implementation using explicit comparisons.
function reference(s,c){
  const checks=[];
  const min=(v,n)=>checks.push(v==null?null:v>=n);
  const max=(v,n)=>checks.push(v==null?null:v<=n);
  if(c.min_acres!=null)min(s.acres,c.min_acres);
  if(c.min_contiguous_acres!=null){
    if(s.contiguous_acres==null && s.acres!=null && s.acres<c.min_contiguous_acres)checks.push(false);
    else min(s.contiguous_acres,c.min_contiguous_acres);
  }
  if(c.max_miles_to_substation!=null)
    max(s.substation_kv===(c.substation_min_kv??138)?s.substation_mi:null,c.max_miles_to_substation);
  if(c.max_miles_to_gas_pipeline!=null)max(s.gas_mi,c.max_miles_to_gas_pipeline);
  if(c.max_miles_to_road!=null)max(s.road_mi,c.max_miles_to_road);
  if(c.max_floodplain_pct!=null)max(s.flood_pct,c.max_floodplain_pct);
  if(c.min_firm_mw!=null)min(s.firm_mw,c.min_firm_mw);
  if(c.by_year!=null)max(s.service_year,c.by_year);
  if(c.max_cost_usd!=null)max(s.cost_usd,c.max_cost_usd);
  if(c.max_months_to_power!=null)max(s.months_to_power,c.max_months_to_power);
  return checks.includes(false)?'fail':checks.includes(null)?'unknown':'pass';
}
const cases=[
  {name:'Large campus',c:{min_acres:500,max_miles_to_substation:5}},
  {name:'Tight grid proximity',c:{min_acres:300,max_miles_to_substation:2,substation_min_kv:138}},
  {name:'Unmeasured 345 kV class',c:{min_acres:300,max_miles_to_substation:2,substation_min_kv:345}},
  {name:'Flood-sensitive',c:{min_acres:200,max_floodplain_pct:5,max_miles_to_road:2}},
  {name:'Gas proximity',c:{min_acres:400,max_miles_to_gas_pipeline:3}},
  {name:'Buildable pad required',c:{min_acres:300,min_contiguous_acres:200}},
  {name:'Firm power by 2031',c:{min_acres:300,min_firm_mw:200,by_year:2031}},
  {name:'Deliberately impossible acreage',c:{min_acres:1000000000}},
];
const report=[];
let comparisons=0;
for(const {name,c} of cases){
  const actual=analyze(sites,c,{},3);
  const expected={pass:0,unknown:0,fail:0};
  for(const site of sites){
    const status=reference(site,c);
    expected[status]++;
    assert.equal(classify(site,c).status,status,name+' '+site.id);
    comparisons++;
  }
  assert.deepEqual(actual.counts,expected,name);
  report.push({name,constraints:c,...expected});
}
const loose=analyze(sites,{min_acres:300,max_miles_to_substation:5},{max_miles_to_substation:8},0);
assert.equal(loose.sensitivity[0].lost,0);
assert.ok(loose.together.pass>=loose.counts.pass);
// Synthetic evidence tests only. These records do not describe real parcels.
const synthetic=[
  {id:'verified',acres:500,contiguous_acres:250,firm_mw:220,service_year:2030,cost_usd:90},
  {id:'missing',acres:500},
  {id:'late',acres:500,contiguous_acres:250,firm_mw:220,service_year:2033,cost_usd:70},
  {id:'too-small',acres:100},
];
const constraints={min_contiguous_acres:200,min_firm_mw:200,by_year:2031};
const labels=synthetic.map(s=>classify(s,constraints).status);
assert.deepEqual(labels,['pass','unknown','fail','fail']);
assert.deepEqual(frontier(synthetic,['cost_usd','acres']).unresolved,['missing','too-small']);
const output={snapshot_sha256:hash,indexed_sites:sites.length,counties:selected.size,
  cases:report,reference_comparisons:comparisons,mismatches:0,
  synthetic_evidence_labels:labels,sensitivity:{base:loose.counts,relaxed:loose.together},
  limitations:['Shared input data, not independent verification of source accuracy',
    'No real utility commitments or buildable-pad surveys',
    'No measured professional time savings or adoption']};
fs.writeFileSync(new URL('../../docs/self-simulation-results.json',import.meta.url),JSON.stringify(output,null,2)+'\n');
console.table(report.map(({name,pass,unknown,fail})=>({name,pass,unknown,fail})));
console.log('Reference comparisons:',comparisons,'mismatches: 0');

import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import {decisionPackage} from '../src/decision.js';
import {TOOLS} from '../src/tools.js';
import {setAssets} from '../src/data.js';
setAssets({fetch:async r=>{
  try{return new Response(await fs.readFile('connector/public'+new URL(r.url).pathname));}
  catch{return new Response('',{status:404});}
}});
const r=decisionPackage([
  {id:'A',acres:500,firm_mw:220},{id:'B',acres:600},{id:'C',acres:100,firm_mw:300}
],{min_acres:300,min_firm_mw:200},{origin:'test'},2);
assert.deepEqual(r.counts,{pass:1,unknown:1,fail:1});
assert.deepEqual(r.shortlist.map(s=>s.id),['A','B']);
assert.equal(r.shortlist[1].next_checks[0].requirement,'min_firm_mw');
assert.equal(r.shortlist[0].observations.min_firm_mw.value,220);
assert.equal(r.blockers.min_acres.failed,1);
assert.match(r.markdown,/3 sites checked: 1 meets every requirement, 1 could but has/);
assert.match(r.markdown,/At least 200 MW of firm power: not known for 1/);
assert.throws(()=>decisionPackage([],{},{}));
assert.throws(()=>decisionPackage([],{min_acres:1},{},0));
const tool=TOOLS.find(t=>t.name==='create_decision_package');
const real=await tool.handler({counties:['Caldwell'],constraints:{min_acres:200,max_miles_to_substation:5,min_firm_mw:200},limit:3});
assert.ok(real.counts.unknown>0);
assert.equal(real.counts.pass,0);
assert.ok(real.shortlist.every(s=>s.missing.includes('min_firm_mw')));
assert.match(real.markdown,/not in the data for any parcel/);
assert.doesNotMatch(real.markdown,/min_|max_|undefined|NaN/);
console.log('Decision package checks passed.');

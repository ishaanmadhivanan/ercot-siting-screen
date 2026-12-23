import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {TOOLS} from '../src/tools.js';
import {setAssets,pickCounty} from '../src/data.js';

const assetReads=[];
setAssets({fetch: async req => {
  const path=new URL(req.url).pathname;
  assetReads.push(path);
  return new Response(await readFile(new URL('../public'+path,import.meta.url)));
}});
const api=Object.fromEntries(TOOLS.map(t=>[t.name,t.handler]));
const near={lat:32.7767,lon:-96.797,radius_mi:1};
const tx={state:'TX'};
const counties=['Caldwell'];

// Run first in this test file's isolated process so no state assets are cached.
test('ambiguous counties require only the national metadata on a cold start',async()=>{
  await assert.rejects(api.find_parcels({counties:['Washington'],min_acres:500}),/Washington.*TX.*pass state/);
  await assert.rejects(api.county_profile({county:'Jefferson County'}),/Jefferson County.*pass state/);
  assert.equal(assetReads.length,1);
  assert.equal(assetReads[0],'/data/meta.json');
  const explicit=await api.find_parcels({...tx,counties:['Washington'],min_acres:500});
  assert.ok(explicit.matched_parcels>0);
  const byCode=await api.find_parcels({counties:['48477'],min_acres:500});
  assert.deepEqual(byCode,explicit);
  assert.equal((await api.county_profile({county:'Travis County'})).fips,'48453');
});

test('Dallas facilities respect radius and county together',async()=>{
  const args={...tx,include:['facilities']};
  const circle=await api.data_centers({...args,near});
  assert.ok(circle.matched_facilities>0);
  assert.ok(circle.interconnection_facilities.every(x=>x.miles<=1));
  const county=await api.data_centers({...args,county:'Dallas'});
  assert.ok(county.matched_facilities>=circle.matched_facilities);
  const other=await api.data_centers({...args,near,county:'Travis'});
  assert.equal(other.matched_facilities,0);
});

test('invalid limits, radii and distance sorts fail before search',async()=>{
  for(const name of ['find_parcels','queue_projects','substations']){
    for(const limit of [-1,0,1.5,51])await assert.rejects(api[name]({...tx,limit}),/limit/);
  }
  for(const name of ['find_parcels','queue_projects','substations','data_centers'])
    await assert.rejects(api[name]({...tx,near:{...near,radius_mi:-1}}),/radius/);
  await assert.rejects(api.substations({...tx,sort_by:'distance'}),/near/);
  await assert.rejects(api.find_parcels({...tx,sort_by:'distance_from_point'}),/near/);
});

test('market selection excludes other series without modifying cached records',async()=>{
  const prices=(state,market)=>api.power_prices({state,market});
  const ca=await prices('CA','real_time');
  assert.equal(ca.market_status,'unavailable');
  assert.deepEqual(ca.price_points,[]);
  assert.ok((await prices('CA','day_ahead')).price_points.length);
  const ny=await prices('NY','real_time');
  assert.equal(ny.market_status,'partial');
  assert.ok(ny.price_points.length && ny.points_without_requested_market.length);
  for(const p of ny.price_points)for(const row of Object.values(p.by_year)){
    assert.ok(Number.isFinite(row.real_time_avg));
    assert.equal(row.day_ahead_avg,undefined);
  }
  const oh=await prices('OH','real_time');
  assert.doesNotMatch(JSON.stringify([oh.zones,oh.hubs]),/day_ahead/);
  assert.match(JSON.stringify((await prices('OH')).hubs),/day_ahead/);
  assert.match((await prices('TX','real_time')).market,/real-time/);
  await assert.rejects(prices('TX','spot'),/market/);
});

test('search and screening agree at sub-tenth thresholds',async()=>{
  for(const miles of [4.94,4.95,4.99,5]){
    const constraints={min_acres:200,substation_min_kv:138,max_miles_to_substation:miles};
    const search=await api.find_parcels({...tx,counties,...constraints});
    const screen=await api.screen_project({counties,constraints});
    assert.equal(search.matched_parcels,screen.counts.pass);
    assert.ok(screen.counts.pass>0);
  }
});

test('uncovered counties differ from zero matches',async()=>{
  const missing=await api.find_parcels({...tx,counties:['48129']});
  assert.equal(missing.coverage_status,'unavailable');
  assert.equal(missing.matched_parcels,null);
  const mixed=await api.find_parcels({...tx,counties:['Donley','Caldwell']});
  assert.equal(mixed.coverage_status,'partial');
  assert.equal(mixed.matched_parcels,(await api.find_parcels({...tx,counties})).matched_parcels);
  assert.equal((await api.county_profile({...tx,county:'Donley'})).parcels_100ac_plus,null);
  await assert.rejects(api.screen_project({counties:['Donley'],constraints:{min_acres:200}}),/no parcel file/);
});

test('reports retain scope and explain exclusions',async()=>{
  const pkg=await api.create_decision_package({counties,constraints:{min_acres:99999,max_miles_to_substation:5}});
  for(const pattern of [/Caldwell County/,/138 kV/,/No parcel is left/])assert.match(pkg.markdown,pattern);
  const r=await api.compare_sites({sites:[{id:'A',acres:100,cost_usd:5}],constraints:{min_acres:300},objectives:['acres','cost_usd']});
  assert.deepEqual(r.evaluated[0].failed,['min_acres']);
});

test('utility aliases and coverage labels',async()=>{
  const queues=grid=>api.queue_projects({...tx,grid});
  const a=await queues('El Paso Electric');
  assert.ok(a.matched_projects>0);
  assert.deepEqual(a,await queues('WECC'));
  assert.match((await api.describe_data({})).name,/50 states and Washington, DC/);
});

test('natural gas and Gas return the same projects, totals and MW',async()=>{
  const search=fuel=>api.queue_projects({...tx,fuel,limit:50});
  const gas=await search('Gas');
  assert.ok(gas.matched_projects>0);
  assert.deepEqual(await search('natural gas'),gas);
  assert.deepEqual(await search(' Natural-Gas '),gas);
  await assert.rejects(search('unrecognized fuel'),/Available labels/);
});

test('indexed comparisons accept a voltage class without a mileage cutoff',async()=>{
  const args={parcel_ids:['48055-35','48055-153'],objectives:['acres','substation_mi']};
  const baseline=await api.compare_sites(args);
  assert.match(baseline.metadata.voltage_note,/138/);
  const constraints={substation_min_kv:345};
  const comparison=await api.compare_sites({...args,constraints});
  assert.equal(comparison.metadata.substation_min_kv,345);
  assert.ok(comparison.evaluated.every(row=>row.substation_kv===345));
  assert.deepEqual(comparison.evaluated.map(row=>row.substation_mi),[4.8,4.5]);
  assert.deepEqual(comparison.pareto.efficient,args.parcel_ids);
  await assert.rejects(api.compare_sites({...args,constraints:{substation_min_kv:500}}),/Invalid/);
  await assert.rejects(api.screen_project({counties,constraints}),/max_miles/);
});

test('sub-100-acre inventory gaps cannot be mistaken for zero matches',async()=>{
  const args={...tx,counties:['Travis'],min_acres:50};
  const low=await api.find_parcels({...args,max_acres:90});
  assert.equal(low.coverage_status,'unavailable');
  assert.equal(low.matched_parcels,null);
  assert.equal(low.matched_acres,null);
  const partial=await api.find_parcels({...args,max_acres:100});
  assert.equal(partial.coverage_status,'partial');
  const covered=await api.find_parcels({...args,min_acres:100,max_acres:100});
  assert.equal(covered.coverage_status,undefined);
  assert.equal(partial.matched_parcels,covered.matched_parcels);
});

test('reported campus revisions remain distinct from original MW and respect geography',async()=>{
  const args={...tx,include:['campuses'],min_mw:12000};
  const result=await api.data_centers(args);
  const row=result.revision_candidates.find(x=>x.name.includes('Matador'));
  assert.equal(row.original_mw,11000);
  assert.equal(row.reported_revision.mw,17000);
  assert.match(row.reported_revision.status,/unverified/);
  assert.ok(result.campuses.every(x=>x.mw>=12000));
  assert.equal((await api.data_centers({...args,county:'Dallas'})).revision_candidates,undefined);
  assert.equal((await api.data_centers({...args,min_mw:18000})).revision_candidates,undefined);
});

test('empty electricity coverage is explicit even without a market selection',async()=>{
  const result=await api.power_prices({state:'AK'});
  assert.equal(result.market_status,'unavailable');
  assert.match(result.market_note,/electricity prices are unavailable/);
  assert.deepEqual(result.price_points,[]);
});

test('state mismatch points to recovery without claiming nationwide absence',async()=>{
  const point={lat:40.7128,lon:-74.006};
  await assert.rejects(api.site_report({...tx,...point}),/TX.*retry without the state/);
  assert.equal((await api.site_report(point)).location.county_fips,'36061');
});

test('pin distance and infrastructure distance use different origins',async()=>{
  const result=await api.find_parcels({state:'VA',near:{lat:39.0438,lon:-77.4874,radius_mi:15},limit:2});
  assert.ok(result.parcels.length);
  assert.match(result.notes.join(' '),/miles_from_point.*representative parcel coordinates/);
  assert.match(result.notes.join(' '),/Infrastructure distances use the parcel edge/);
});

test('counties win over independent cities of the same name, and the answer says so',async()=>{
  const fips=async(state,county)=>(await api.county_profile({state,county})).fips;
  for(const [state,name,county,city] of [['VA','Fairfax','51059','51600'],['VA','Franklin','51067','51620'],['VA','Richmond','51159','51760'],
    ['VA','Roanoke','51161','51770'],['MD','Baltimore','24005','24510'],['MO','St. Louis','29189','29510']]){
    assert.equal(await fips(state,name),county);
    assert.equal(await fips(state,name+' County'),county);
    assert.equal(await fips(state,name+' City'),city);
    assert.equal(await fips(state,'City of '+name),city);
    assert.equal(await fips(state,city),city);
    assert.match((await api.county_profile({state,county:name})).name_note,new RegExp(city));
  }
  for(const [name,code] of [['James City','51095'],['Charles City County','51036'],['Alexandria','51510']])assert.equal(await fips('VA',name),code);
  assert.equal((await api.county_profile({state:'NV',county:'Carson City'})).name_note,undefined);
});

test('county names match across spelling variants',async()=>{
  const fips=async args=>(await api.county_profile(args)).fips;
  assert.equal(await fips({county:'Caddo Parish'}),'22017');
  assert.equal(await fips({state:'MO',county:'Saint Louis'}),'29189');
  assert.equal(await fips({state:'GA',county:'De Kalb'}),'13089');
  assert.equal(await fips({county:'Dona Ana'}),'35013');
  assert.equal(await fips({state:'AK',county:'Juneau City and Borough'}),'02110');
  await assert.rejects(api.county_profile({state:'CT',county:'Hartford'}),/planning regions/);
  await assert.rejects(api.county_profile({county:'Hartford County'}),/planning regions/);
});

test('every county in every state resolves, and every state answers',async()=>{
  const {regions}=await api.describe_data({});
  assert.equal(regions.length,51);
  for(const {state} of regions){
    const dir=new URL('../public/data/'+state.toLowerCase()+'/',import.meta.url);
    const list=JSON.parse(await readFile(new URL('county_index.json',dir)));
    for(const [fips,name] of list)
      assert.equal(pickCounty(list.map(([f,n])=>({fips:f,name:n})),Number(fips.slice(2))>=510&&!/city$/i.test(name)?name+' City':name).fips,fips,state+' '+name);
    const [fips]=list[0];
    assert.equal((await api.county_profile({state,county:fips})).fips,fips);
    const subs=await api.substations({state,limit:1});
    const {lat,lon}=subs.substations[0];
    assert.ok((await api.site_report({state,lat,lon})).location.county_fips,state);
    await api.queue_projects({state,limit:1});
    await api.power_prices({state});
  }
});

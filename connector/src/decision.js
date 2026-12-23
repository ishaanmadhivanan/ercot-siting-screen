import {RULES,classify,validateRules} from './screen.js';
const note='This is a first look using public data. It does not confirm power, land ownership or permits.';
const QUESTIONS={
  min_firm_mw:'Ask the utility whether it can serve this load here, and get the answer in writing.',
  by_year:'Ask the utility for a service date and any upgrades that have to come first.',
  min_contiguous_acres:'Get a survey showing how much of the land is buildable in one piece.',
  max_floodplain_pct:'Check the current FEMA map for this parcel.',
  max_miles_to_substation:'Confirm the substation and its voltage with the utility.',
  max_miles_to_gas_pipeline:'Confirm the line and whether it can serve the site with the pipeline operator.',
  max_miles_to_road:'Confirm the site has legal road access.',
  max_cost_usd:'Get a dated cost estimate.',
  max_months_to_power:'Get a dated service schedule from the utility.',
  min_acres:'Confirm the acreage.'
};
const num=v=>Number(v).toLocaleString('en-US',{maximumFractionDigits:2});
// Each requirement as asked for, and what was found at a site.
const ASKED={
  min_acres:v=>`At least ${num(v)} acres`,
  min_contiguous_acres:v=>`At least ${num(v)} acres in one piece`,
  max_miles_to_substation:(v,kv)=>`Within ${num(v)} miles of a ${kv} kV or larger substation`,
  max_miles_to_gas_pipeline:v=>`Within ${num(v)} miles of a gas transmission line`,
  max_miles_to_road:v=>`Within ${num(v)} miles of a main road`,
  max_floodplain_pct:v=>v?`No more than ${num(v)}% in the floodplain`:'None of the site in the floodplain',
  max_cost_usd:v=>`No more than $${num(v)}`,
  max_months_to_power:v=>`Power within ${num(v)} months`,
  min_firm_mw:v=>`At least ${num(v)} MW of firm power`,
  by_year:v=>`In service by ${v}`
};
const FOUND={
  min_acres:v=>`${num(v)} acres`,
  min_contiguous_acres:v=>`${num(v)} acres in one piece`,
  max_miles_to_substation:(v,kv)=>`${num(v)} miles to a ${kv} kV or larger substation`,
  max_miles_to_gas_pipeline:v=>`${num(v)} miles to a gas transmission line`,
  max_miles_to_road:v=>`${num(v)} miles to a main road`,
  max_floodplain_pct:v=>`${num(v)}% in the floodplain`,
  max_cost_usd:v=>`$${num(v)}`,
  max_months_to_power:v=>`Power in ${num(v)} months`,
  min_firm_mw:v=>`${num(v)} MW of firm power`,
  by_year:v=>`In service in ${v}`
};
const plural=(n,word)=>`${num(n)} ${word}${n===1?'':'s'}`;
const cleanText=v=>String(v??'').replace(/[\r\n\t]/g,' ').replace(/[\\`*_{}\[\]<>|]/g,'\\$&');
export function decisionPackage(sites,c,metadata,limit=5){
  validateRules(c);
  if(!Object.keys(c).some(k=>k!=='substation_min_kv'))throw Error('Select at least one constraint');
  if(!Number.isInteger(limit)||limit<1||limit>20)throw Error('limit must be 1–20');
  const counts={pass:0,unknown:0,fail:0}, candidates=[];
  const blockers=Object.fromEntries(Object.keys(c).filter(k=>k!=='substation_min_kv').map(k=>[k,{failed:0,missing:0}]));
  const order=(a,b)=>(a.status==='pass'?0:1)-(b.status==='pass'?0:1) ||
    a.missing.length-b.missing.length || (b.acres??-1)-(a.acres??-1) || String(a.id).localeCompare(String(b.id),'en');
  for(const site of sites){
    const row=classify(site,c);
    counts[row.status]++;
    for(const k of row.failed)blockers[k].failed++;
    for(const k of row.missing)blockers[k].missing++;
    if(row.status==='fail')continue;
    if(candidates.length<limit || order(row,candidates[candidates.length-1])<0){
      candidates.push(row);
      candidates.sort(order);
      if(candidates.length>limit)candidates.pop();
    }
  }
  const shortlist=candidates.map(s=>({id:s.id,county:s.county,status:s.status,acres:s.acres,
    lat:s.lat,lon:s.lon,source:s.source,met:s.met,missing:s.missing,
    observations:Object.fromEntries(s.met.map(k=>[k,{field:RULES[k],value:s[RULES[k]],threshold:c[k]}])),
    next_checks:s.missing.map(k=>({requirement:k,action:QUESTIONS[k]}))}));
  const kv=c.substation_min_kv??metadata.substation_min_kv??138;
  const total=counts.pass+counts.unknown+counts.fail;
  const thing=metadata.counties||metadata.parcel_ids?'parcel':'site';
  const where=metadata.counties?metadata.counties.map(cleanText).join(', ')+(metadata.counties.length>1?' Counties':' County')+', Texas':plural(total,thing);
  const lines=['# Site screen: '+where,'',
    `${plural(total,thing)} checked: ${num(counts.pass)} meet${counts.pass===1?'s':''} every requirement, ${num(counts.unknown)} could but ${counts.unknown===1?'has':'have'} something left to check, and ${num(counts.fail)} ${counts.fail===1?'is':'are'} ruled out.`,'',
    '## Requirements','',
    ...Object.entries(blockers).map(([k,v])=>{
      const parts=[];
      if(v.failed)parts.push(`rules out ${num(v.failed)}`);
      if(v.missing)parts.push(v.missing===total?'not in the data for any '+thing:`not known for ${num(v.missing)}`);
      return `- ${ASKED[k](c[k],kv)}${parts.length?': '+parts.join(', '):''}`;
    }),'',
    `A ${thing} can miss more than one requirement.`,''];
  if(shortlist.length){
    lines.push('## Where to look first','',
      `Showing ${shortlist.length} of ${num(counts.pass+counts.unknown)}, those with the least left to check first, then the largest.`,'');
    for(const s of shortlist){
      lines.push('### '+(s.county?`Parcel ${cleanText(s.id)}, ${cleanText(s.county)} County`:cleanText(s.id)),'',
        ...(s.acres!=null&&!s.met.includes('min_acres')?['- '+FOUND.min_acres(s.acres)]:[]),
        ...Object.entries(s.observations).map(([k,v])=>'- '+FOUND[k](v.value,kv)),
        ...(Number.isFinite(s.lat)&&Number.isFinite(s.lon)?[`- [Map](https://www.google.com/maps/search/?api=1&query=${s.lat},${s.lon})`]:[]),
        ...(s.source?['- Source: '+cleanText(s.source)]:[]));
      if(s.missing.length)lines.push('','Still to check:','',...s.next_checks.map(n=>'- '+n.action));
      lines.push('');
    }
  }else lines.push(`No ${thing} is left. The list above shows which requirement rules out the most.`,'');
  lines.push('## About this screen','',cleanText(metadata.notice??note),'');
  if(metadata.sources?.length)lines.push('Data used:','',...metadata.sources.map(s=>`- ${cleanText(s.layer)}: ${cleanText(s.source)}, ${cleanText(s.as_of).replace(/\b(\d{4})-\1\b/,'$1')}`));
  lines.push(...(metadata.data_notes??[]).map(n=>'- '+cleanText(n)));
  return {constraints:c,counts,blockers,shortlist,metadata,ranking:'Review order only',markdown:lines.join('\n')};
}

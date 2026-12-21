import {RULES,classify,validateRules} from './screen.js';
const note='Preliminary screen. Verify utility service, site control and permitting independently.';
const QUESTIONS={
  min_firm_mw:'Request a utility study or agreement confirming firm import MW for this site and phase.',
  by_year:'Request the dated service schedule and prerequisite upgrades from the utility.',
  min_contiguous_acres:'Obtain a survey and exclusions overlay showing a connected buildable pad.',
  max_floodplain_pct:'Check the current flood map and a parcel-level overlay.',
  max_miles_to_substation:'Verify the mapped voltage and route with the utility; proximity does not establish capacity.',
  max_miles_to_gas_pipeline:'Verify route, access and service with the pipeline operator.',
  max_miles_to_road:'Verify legal road access and the mapped distance.',
  max_cost_usd:'Obtain a dated estimate with scope and exclusions.',
  max_months_to_power:'Obtain a dated utility service schedule.',
  min_acres:'Confirm gross parcel area against the current survey.'
};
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
  const lines=['# Site screening decision package','',
    'Preliminary screen. Pass means recorded fields meet the specified thresholds. Utility service, site control and permitting require separate verification.','',
    '## Scope and rules','',
    'Origin: '+cleanText(metadata.origin),'Snapshot: '+cleanText(metadata.built??'not supplied'),'',
    ...(metadata.counties ? ['Texas counties — '+metadata.counties.map(cleanText).join(', ')] : []),
    ...(metadata.parcel_ids ? ['Texas parcel IDs — '+metadata.parcel_ids.map(cleanText).join(', ')] : []),
    ...(c.max_miles_to_substation!=null ? ['Minimum substation voltage — '+(c.substation_min_kv??metadata.substation_min_kv??138)+' kV'] : []),
    ...Object.entries(c).map(([k,v])=>'- '+cleanText(k)+' = '+v),'',
    '## Results','',
    'Evaluated '+(counts.pass+counts.unknown+counts.fail)+' sites. Showing '+shortlist.length+' of '+(counts.pass+counts.unknown)+' candidates that passed or need verification.','',
    'Pass: '+counts.pass+' | Unknown: '+counts.unknown+' | Fail: '+counts.fail,'',
    'Candidates are ordered by pass before unknown, then fewer missing requirements, then larger recorded acreage and ID. This is a review order, not an investment ranking.',''];
  lines.push('## Requirement blockers','',...Object.entries(blockers).map(([k,v])=>
    '- '+k+' — failed '+v.failed+', missing '+v.missing),'');
  for(const s of shortlist){
    lines.push('### '+cleanText(s.id)+' — '+s.status,'',
      'County: '+cleanText(s.county??'not supplied')+' | Gross acres: '+(s.acres??'unknown'),
      'Met: '+(s.met.map(cleanText).join(', ')||'none'),
      ...Object.entries(s.observations).map(([k,v])=>'- '+k+': recorded '+v.value+', threshold '+v.threshold),
      'Missing: '+(s.missing.map(cleanText).join(', ')||'none'),
      'Source: '+cleanText(s.source??'See scope sources'),'',
      ...s.next_checks.map(n=>'- '+cleanText(n.action)),'');
  }
  if(!shortlist.length)lines.push('No non-failing candidates in this scope. Review failed thresholds before changing requirements.','');
  lines.push('## Evidence and limitations','',cleanText(metadata.notice??note),
    ...(metadata.sources??[]).map(s=>'- '+cleanText(s.layer)+' | '+cleanText(s.source)+' | '+cleanText(s.as_of)),
    ...(metadata.data_notes??[]).map(n=>'- '+cleanText(n)));
  return {constraints:c,counts,blockers,shortlist,metadata,ranking:'Review order only',markdown:lines.join('\n')};
}

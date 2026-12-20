// Deterministic project rules shared by MCP and the standalone workbook.
// Keep this module free of I/O. Null is evidence missing, never zero.
export const RULES = {
  min_acres: 'acres', min_contiguous_acres: 'contiguous_acres',
  max_miles_to_substation: 'substation_mi', max_miles_to_gas_pipeline: 'gas_mi',
  max_miles_to_road: 'road_mi', max_floodplain_pct: 'flood_pct',
  max_cost_usd: 'cost_usd', max_months_to_power: 'months_to_power',
  min_firm_mw: 'firm_mw', by_year: 'service_year'
};
export const OBJECTIVES = { cost_usd: -1, months_to_power: -1, expansion_mw: 1,
  acres: 1, contiguous_acres: 1, substation_mi: -1, gas_mi: -1, road_mi: -1, flood_pct: -1 };
const numeric = new Set([...Object.values(RULES), ...Object.keys(OBJECTIVES)]);
const finite = v => Number.isFinite(v) && v >= 0;
export function validateRules(c, partial=false) {
  if (!c || typeof c !== 'object' || Array.isArray(c)) throw Error('Pass an object of constraints');
  for(const [k,v] of Object.entries(c)){
    if(!Object.hasOwn(RULES,k) && k!=='substation_min_kv') throw Error('Unsupported constraint: '+k);
    if(!finite(v) || (k==='max_floodplain_pct' && v>100) ||
       (k==='substation_min_kv' && ![69,138,345].includes(v)) ||
       (k==='by_year' && (!Number.isInteger(v)||v<1900||v>2200))) throw Error('Invalid value: '+k);
  }
  if (!partial && c.substation_min_kv!=null && c.max_miles_to_substation==null) throw Error('Specify max_miles_to_substation for a voltage threshold');
}
export function validateSites(sites) {
  if (!Array.isArray(sites)||!sites.length||sites.length>200) throw Error('Supply 1–200 sites');
  const ids = new Set();
  for(const site of sites){
    if(!site || typeof site.id!=='string'||!site.id.trim()||site.id.length>100||ids.has(site.id)) throw Error('Each site needs a unique, nonempty id');
    ids.add(site.id);
    if(site.substation_kv!=null && ![69,138,345].includes(site.substation_kv)) throw Error('Invalid substation_kv for '+site.id);
    for (const [key,v] of Object.entries(site)){
      if(numeric.has(key) && v!=null && (!finite(v)||(key==='flood_pct' && v>100)||
        (key==='service_year' && (!Number.isInteger(v)||v<1900||v>2200)))) throw Error('Invalid '+key+' for '+site.id);
    }
    if(site.acres!=null && site.contiguous_acres>site.acres) throw Error('Contiguous acres exceed gross at '+site.id);
  }
}
function compile(c){
  return Object.entries(c).filter(([k])=>k!=='substation_min_kv').map(([key,value])=>
    ({key,field:RULES[key],value,min:key.startsWith('min_'),kv:c.substation_min_kv??138}));
}
function check(site, rule){
  const v=site[rule.field];
  if(rule.field==='substation_mi' && site.substation_kv!==rule.kv) return 'missing';
  if(!finite(v)){
    // Gross area is an upper bound only, never proof of a contiguous pad.
    if(rule.field==='contiguous_acres' && finite(site.acres) && site.acres<rule.value)return 'failed';
    return 'missing';
  }
  return (rule.min ? v<rule.value : v>rule.value) ? 'failed' : 'met';
}
export function classify(site,c) {
  const out={...site,failed:[],missing:[],met:[]};
  for (const rule of compile(c)) out[check(site,rule)].push(rule.key);
  out.status=out.failed.length?'fail':out.missing.length?'unknown':'pass';
  return out;
}
const blank = ()=>({pass:0,unknown:0,fail:0});
export function analyze(sites,constraints,alternatives={},limit=5){
  validateRules(constraints);
  validateRules(alternatives,true);
  const rules=compile(constraints);
  if(!rules.length)throw Error('Select at least one constraint');
  const tests=Object.entries(alternatives).map(([field,to])=>{
    const from=constraints[field];
    if(from==null||field==='substation_min_kv')throw Error('Change only an active numerical threshold: '+field);
    return {field,from,to,...blank(),gained:0,lost:0,examples:[]};
  });
  const counts=blank(),examples={pass:[],unknown:[],fail:[]};
  const audit=Object.fromEntries(rules.map(r=>[r.key,{failed:0,missing:0,sole_failure:0,sole_unknown:0}]));
  const together=blank(), changes=new Map(tests.map(t=>[t.field,{...rules.find(r=>r.key===t.field),value:t.to}]));
  const status=(f,m)=>f?'fail':m?'unknown':'pass';
  const results={};
  let total=0;
  for (const site of sites){
    total++;
    let f=0,m=0,jf=0,jm=0,blocker;
    for (const rule of rules){
      const k=rule.key, v=results[k]=check(site,rule);
      if(v!=='met'){
        audit[k][v]++;blocker=k;
        if(v==='failed')f++;else m++;
      }
      const next=changes.has(k)?check(site,changes.get(k)):v;
      if(next==='failed')jf++;else if(next==='missing')jm++;
    }
    const base=status(f,m); counts[base]++;together[status(jf,jm)]++;
    if(f+m===1)audit[blocker][f?'sole_failure':'sole_unknown']++;
    if(examples[base].length<limit)examples[base].push(classify(site,constraints));
    for (const t of tests){
      const old=results[t.field],after=check(site,changes.get(t.field));
      const s=status(f-(old==='failed')+(after==='failed'),m-(old==='missing')+(after==='missing'));
      t[s]++;
      if(base!=='pass'&&s==='pass'){
        t.gained++;
        if(t.examples.length<limit)t.examples.push(site.id);
      }
      if(base==='pass'&&s!=='pass')t.lost++;
    }
  }
  return {total,counts,audit,examples,sensitivity:tests,together};
}
export function frontier(sites,objectives){
  const keys=objectives??['cost_usd','months_to_power','expansion_mw'];
  if(!Array.isArray(keys)||keys.length<2||keys.length>6||new Set(keys).size!==keys.length||
     keys.some(k=>!Object.hasOwn(OBJECTIVES,k)))throw Error('Choose 2–6 distinct supported objectives');
  const complete=sites.filter(s=>keys.every(k=>finite(s[k])) &&
    (!keys.includes('substation_mi') || [69,138,345].includes(s.substation_kv)));
  if(keys.includes('substation_mi') && new Set(complete.map(s=>s.substation_kv)).size>1)throw Error('Use the same substation voltage class');
  const efficient=[],dominated=[],unresolved=sites.filter(s=>!complete.includes(s)).map(s=>s.id);
  for(const a of complete){
    const b=complete.find(b=>keys.every(k=>b[k]*OBJECTIVES[k]>=a[k]*OBJECTIVES[k])&&keys.some(k=>b[k]!==a[k]));
    if(b)dominated.push({id:a.id,dominated_by:b.id});else efficient.push(a.id);
  }
  return {directions:Object.fromEntries(keys.map(k=>[k,OBJECTIVES[k]>0?'maximize':'minimize'])),efficient,dominated,unresolved};
}

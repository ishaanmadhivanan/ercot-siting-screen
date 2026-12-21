import {decisionPackage} from './decision.js';
import {getMeta,getRegion,getParcels} from './data.js';
import {RULES,OBJECTIVES,analyze,classify,frontier,validateSites,validateRules} from './screen.js';

export function* parcelRows(region,P,selected,kv=138,ids=null) {
  const c=P.cols,M=region.parcels.missing_u16,subs=c['ds'+kv];
  const miles = v => v===M?null:v/10;
  for(let i=0;i<P.n;i++){
    const k=c.county[i];
    if(selected && !selected.has(k))continue;
    const id=region.county_fips[k]+'-'+c.local[i];
    if(ids && !ids.has(id))continue;
    yield {id,county:region.county_names[k],acres:c.acres[i],substation_kv:kv,
      substation_mi:miles(subs[i]),road_mi:miles(c.drd[i]),gas_mi:miles(c.dpa[i]),
      flood_pct:c.flood_pct[i]===region.parcels.flood_missing?null:c.flood_pct[i],
      lat:c.lat_e5[i]/1e5,lon:c.lon_e5[i]/1e5};
  }
}
const positive={type:'number',minimum:0};
const ruleFields=Object.fromEntries(Object.keys(RULES).map(k=>[k,positive]));
ruleFields.substation_min_kv={type:'integer',enum:[69,138,345],default:138};
const rules={type:'object',properties:ruleFields,additionalProperties:false};
const rows={type:'array',minItems:1,maxItems:200,items:{type:'object',required:['id'],
 properties:{id:{type:'string'},...Object.fromEntries(Object.values(RULES).concat('expansion_mw').map(k=>[k,{type:['number','null'],minimum:0}])),
 substation_kv:ruleFields.substation_min_kv,source:{type:'string'}}}};
const list={type:'array',items:{type:'string'},minItems:1};
const scope={counties:{...list,maxItems:8,description:'One to eight TX county names or FIPS codes.'},
 parcel_ids:{...list,maxItems:200,description:'Explicit Texas connector parcel IDs.'},
 sites:{...rows,description:'Caller-provided rows. Omitted measurements remain unknown. Distances use miles, power uses facility MW. Supply substation_kv with substation_mi to identify the voltage class.'},
 constraints:rules,limit:{type:'integer',minimum:1,maximum:20}};
const objectives={type:'array',items:{type:'string',enum:Object.keys(OBJECTIVES)},minItems:2,maxItems:6};
const note='First screen only. Pass means supplied criteria met on recorded fields. Gross acres do not establish contiguous area. Distance does not establish firm MW. Confirm utility, service year, approval and site control independently.';
function tool(name,title,description,properties,required,handler){
  return {name,title,description,inputSchema:{type:'object',properties,required,additionalProperties:false},
    annotations:{readOnlyHint:true,destructiveHint:false,idempotentHint:true,openWorldHint:false},
    handler:a=>{
      if(!a||typeof a!=='object'||required.some(k=>a[k]==null)||Object.keys(a).some(k=>!Object.hasOwn(properties,k)))throw Error('Check fields for '+name+'. Required: '+required.join(', '));
      return handler(a);
    }};
}
function stringList(values,max){
  if(!Array.isArray(values)||!values.length||values.length>max||values.some(v=>typeof v!=='string'||!v.trim()))throw Error('Expected 1–'+max+' identifiers');
  return new Set(values);
}
async function inputs(a,dataNotes){
  if([a.sites,a.counties,a.parcel_ids].filter(Boolean).length!==1)throw Error('Provide exactly one input: sites, TX counties or TX parcel_ids');
  const kv=a.constraints?.substation_min_kv??138;
  if(a.sites){
    validateSites(a.sites);
    return {list:a.sites,metadata:{origin:'User-supplied observations, not independently authenticated',notice:note}};
  }
  const region=await getRegion('TX');
  const selected=new Set(),ids=a.parcel_ids?stringList(a.parcel_ids,200):null;
  if(!ids)for(const name of stringList(a.counties,8)){
    const k=region.county_names.findIndex((n,i)=>n.toLowerCase()===name.trim().toLowerCase().replace(/ county$/,'')||region.county_fips[i]===name.trim());
    if(k<0)throw Error('Unknown Texas county '+name);
    if(region.county_fips[k]==='48129')throw Error('Donley County has no parcel file. Remove it to screen covered counties.');
    selected.add(k);
  }
  const P=await getParcels(region);
  let list=parcelRows(region,P,ids?null:selected,kv,ids);
  if(ids){
    list=[...list];
    const missing=[...ids].filter(id=>!list.some(s=>s.id===id));
    if(missing.length)throw Error('Missing from 100+ acre TX index: '+missing.join(', '));
  }
  const layers=['Parcels','Substations','Gas transmission','Floodplain','County factors'];
  return {list,metadata:{origin:'TX parcel index',counties:ids?undefined:[...selected].map(i=>region.county_names[i]),parcel_ids:ids?[...ids]:undefined,substation_min_kv:kv,built:(await getMeta()).built,minimum_indexed_acres:100,
    notice:note+' Smaller parcels are outside this inventory. Only stored distances (0.1 mile) and rounded flood shares are screened. IDs may change between builds. No parcel assembly.',
    sources:region.datasets.filter(d=>layers.some(l=>d.layer.startsWith(l))).map(({layer,source,as_of})=>({layer,source,as_of})),
    data_notes:await dataNotes(region,layers)}};
}
function compare(sites,c,objectives) {
  const evaluated=sites.map(s=>classify(s,c));
  const eligible=evaluated.filter(s=>s.status==='pass');
  return {evaluated,pareto:frontier(eligible,objectives),eligible:eligible.length,
    next_checks:[...new Set(evaluated.filter(s=>s.status==='unknown').flatMap(s=>s.missing))].map(field=>({
      field,site_ids:evaluated.filter(s=>s.status==='unknown'&&s.missing.includes(field)).map(s=>s.id),
      question:({min_firm_mw:'Which signed utility document confirms the requested firm import MW at this site and phase?',
        by_year:'Which provider document specifies first service, buildout dates and prerequisite upgrades?',
        min_contiguous_acres:'Can a dated survey and exclusions overlay demonstrate a connected buildable pad?'})[field]??'Can a dated source establish '+RULES[field]+' for this site?'
    }))};
}
export function projectTools(dataNotes){
  const screen=async a=>{
    validateRules(a.constraints);
    if(a.limit!=null && (!Number.isInteger(a.limit)||a.limit<1||a.limit>20))throw Error('limit must be 1–20');
    const {list,metadata}=await inputs(a,dataNotes);
    return {metadata,constraints:a.constraints,...analyze(list,a.constraints,a.alternatives??{},a.limit??5)};
  };
  const usage='Choose ONE input: TX counties, explicit TX parcel_ids, or supplied sites. Distances are miles. Indexed substation searches default to 138+ kV; supplied sites require substation_kv. Unmeasured criteria stay unknown. Always report metadata caveats.';
  const both={...scope,alternatives:{...rules,description:'One replacement threshold per active field. Voltage class stays fixed.'}};
  const shortlist={sites:rows,parcel_ids:scope.parcel_ids,constraints:rules,objectives};
  return [
    tool('create_decision_package','Create a site decision package',
      'Produce a bounded preliminary shortlist and Markdown report with evidence gaps, source dates and next checks. '+usage,
      scope,['constraints'],async a=>{
        validateRules(a.constraints);
        const {list,metadata}=await inputs(a,dataNotes);
        return decisionPackage(list,a.constraints,metadata,a.limit??5);
      }),
    tool('screen_project','Screen a project','Apply all mandatory thresholds with distinct pass, unknown and fail counts. Examples are in source order. '+usage,scope,['constraints'],screen),
    tool('analyze_constraints','Find binding requirements','Count independent blockers, including sole failures and sole unknowns. Optional alternatives show gains and losses. '+usage,both,['constraints'],screen),
    tool('relax_constraints','Test changed thresholds','Test each alternative independently then jointly. Gained and lost counts compare with the unchanged baseline. '+usage,both,['constraints','alternatives'],screen),
    ...['pareto_sites','compare_sites'].map(name=>tool(name,name==='pareto_sites'?'Find non-dominated alternatives':'Compare a shortlist',
      'Compare 1–200 supplied sites or TX parcel_ids. Apply hard constraints first. Set objectives on comparable numeric fields. Defaults to cost, time and expansion for supplied rows, acres and substation distance for TX IDs. For indexed distances pass the previous screen voltage in constraints.substation_min_kv even without a mileage limit. Defaults to 138+ kV. Missing objectives stay outside the frontier.',shortlist,[],async a=>{
        const c=a.constraints??{};
        // Indexed comparison can select a distance column without excluding any sites.
        const indexedDistance=!!a.parcel_ids && (!a.objectives || a.objectives.includes('substation_mi'));
        validateRules(c,indexedDistance);
        const {list,metadata}=await inputs(a,dataNotes);
        if(indexedDistance && c.substation_min_kv==null)
          metadata.voltage_note='Default 138+ kV. Carry the earlier screen voltage in constraints.substation_min_kv to compare the same class.';
        const result=compare(list,c,a.objectives??(a.parcel_ids?['acres','substation_mi']:undefined));
        if(name==='pareto_sites'){
          result.excluded=result.evaluated.filter(s=>s.status!=='pass').map(({id,status,failed,missing})=>({id,status,failed,missing}));
          delete result.evaluated;
        }
        return {metadata,...result};
      }))
  ];
}

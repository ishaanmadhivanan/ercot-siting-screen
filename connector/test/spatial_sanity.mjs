import fs from 'node:fs';
const base=new URL('../public/data/tx/',import.meta.url);
const r=JSON.parse(fs.readFileSync(new URL('_region.json',base)));
const b=fs.readFileSync(new URL('parcels.bin',base));
const buf=b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength),cols={};
for(const c of r.parcels.layout)cols[c.name]=new ({i32:Int32Array,u16:Uint16Array,u8:Uint8Array}[c.type])(buf,c.offset,r.parcels.n);
const features=JSON.parse(fs.readFileSync(new URL('../../web/data/substations.geojson',import.meta.url))).features;
const points=features.filter(f=>f.geometry?.type==='Point' && Number.isFinite(f.properties?.kv));
function distance(lat,lon,y,x){
  const rad=Math.PI/180,dy=(y-lat)*rad,dx=(x-lon)*rad;
  const h=Math.sin(dy/2)**2+Math.cos(lat*rad)*Math.cos(y*rad)*Math.sin(dx/2)**2;
  return 3958.7613*2*Math.asin(Math.sqrt(Math.min(1,h)));
}
const names=new Set(['Caldwell','Taylor','Bell','Hays','Ellis','Reeves','Ward','Montgomery','Orange','Dallas','Tarrant','Williamson']);
const selected=new Set(r.county_names.flatMap((n,i)=>names.has(n)?[i]:[]));
const indices=[];
for(let i=0;i<r.parcels.n;i++)if(selected.has(cols.county[i]))indices.push(i);
const sampled=indices.filter((_,i)=>i%37===0);
const results=[];
for(const kv of [138,345]){
  const eligible=points.filter(f=>f.properties.kv>=kv);
  let checked=0,violations=0;
  const examples=[];
  // A point on the parcel should not be materially closer to a mapped
  // substation than the parcel edge, allowing rounding and projection error.
  for(const i of sampled){
    const s={id:r.county_fips[cols.county[i]]+'-'+cols.local[i],lat:cols.lat_e5[i]/1e5,lon:cols.lon_e5[i]/1e5};
    const edge=cols['ds'+kv][i];
    if(edge===r.parcels.missing_u16 || !eligible.length)continue;
    const nearest=Math.min(...eligible.map(f=>distance(s.lat,s.lon,f.geometry.coordinates[1],f.geometry.coordinates[0])));
    checked++;
    if(nearest+0.2+0.03*nearest<edge/10){
      violations++;
      if(examples.length<10)examples.push({id:s.id,edge_mi:edge/10,point_mi:+nearest.toFixed(2)});
    }
  }
  results.push({kv,mapped_points:eligible.length,checked,violations,examples});
}
const output={method:'Point-to-point haversine against local web substation GeoJSON; compares with stored parcel-edge distances. Tolerance 0.2 mi + 3% of point distance.',results,
  limits:'Both layers derive from the same project. This is an internal consistency check, with voltage and geometry interpretation limitations.'};
fs.writeFileSync(new URL('../../docs/spatial-sanity-results.json',import.meta.url),JSON.stringify(output,null,2)+'\n');
console.log(JSON.stringify(output,null,2));

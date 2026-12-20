import {pathToFileURL} from 'node:url';

export async function verifyConnector(base,fetcher=fetch,expectedRelease=null){
  const url=new URL(base);
  if(url.protocol!=='https:' && !(url.protocol==='http:' && ['localhost','127.0.0.1'].includes(url.hostname)))
    throw Error('Use an HTTPS Worker origin');
  if(url.username||url.password||url.pathname!=='/'||url.search||url.hash)throw Error('Use an origin without credentials or a path');
  const request=async(path,options={})=>{
    const res=await fetcher(new URL(path,url),{...options,signal:AbortSignal.timeout(20000)});
    if(!res.ok)throw Error(path+' returned HTTP '+res.status);
    return res.json();
  };
  const health=await request('/health');
  if(health.ok!==true || !Array.isArray(health.regions)||!health.regions.includes('TX'))throw Error('Invalid health response');
  if(expectedRelease && health.release!==expectedRelease)throw Error('Live release does not match expected commit');
  let id=0;
  const rpc=async(method,params={})=>{
    const body=await request('/mcp',{method:'POST',headers:{'Content-Type':'application/json',Accept:'application/json, text/event-stream'},
      body:JSON.stringify({jsonrpc:'2.0',id:++id,method,params})});
    if(body.error||!body.result)throw Error('MCP '+method+' failed');
    return body.result;
  };
  const init=await rpc('initialize',{protocolVersion:'2025-06-18',capabilities:{},clientInfo:{name:'release-check',version:'1'}});
  if(init.protocolVersion!=='2025-06-18')throw Error('Unexpected protocol version');
  const list=await rpc('tools/list');
  if(!list.tools?.some(t=>t.name==='create_decision_package'))throw Error('Decision tool missing');
  const call=await rpc('tools/call',{name:'create_decision_package',arguments:{
    sites:[{id:'release-check',acres:100}],constraints:{min_acres:50,min_firm_mw:100},limit:1}});
  if(call.isError)throw Error('Decision tool returned an error');
  const report=JSON.parse(call.content?.[0]?.text??'null');
  if(report?.counts?.unknown!==1 || report?.counts?.pass!==0)throw Error('Decision evidence check failed');
  return {built:health.built,regions:health.regions.length,decisionTool:'ok'};
}
if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href){
  try{console.log(JSON.stringify(await verifyConnector(process.env.CONNECTOR_URL??process.argv[2],fetch,process.env.EXPECTED_RELEASE_SHA)));}
  catch(e){console.error('Connector verification failed:',e.message);process.exitCode=1;}
}

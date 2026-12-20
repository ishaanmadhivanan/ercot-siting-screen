import assert from 'node:assert/strict';
import worker from '../src/index.js';
import {verifyConnector} from '../../scripts/verify_connector.mjs';
import {readFile} from 'node:fs/promises';
const assets={fetch:async req=>{
  try{return new Response(await readFile('connector/public'+new URL(req.url).pathname));}
  catch{return new Response('',{status:404});}
}};
const fetcher=(url,options)=>worker.fetch(new Request(url,options),{ASSETS:assets});
assert.equal((await verifyConnector('http://localhost',fetcher)).decisionTool,'ok');
await assert.rejects(()=>verifyConnector('http://localhost',fetcher,'wrong-sha'),/release/);
await assert.rejects(()=>verifyConnector('http://example.com',fetcher),/HTTPS/);
await assert.rejects(()=>verifyConnector('https://example.com',async()=>new Response('',{status:503})),/503/);
console.log('Deployment verification checks passed.');

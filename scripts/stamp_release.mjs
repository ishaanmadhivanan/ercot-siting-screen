import {writeFileSync} from 'node:fs';
const sha=process.argv[2];
if(!/^[a-f0-9]{40}$/i.test(sha??''))throw Error('Expected a full Git commit SHA');
writeFileSync(new URL('../connector/src/release.js',import.meta.url),
  '// Generated during deployment.\nexport const RELEASE_SHA='+JSON.stringify(sha)+';\n');

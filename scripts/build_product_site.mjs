import {execFileSync} from 'node:child_process';
import {copyFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url));
execFileSync(process.execPath,['connector/pilot/build.mjs'],{cwd:root,stdio:'inherit'});
copyFileSync(new URL('../connector/pilot/index.html',import.meta.url),new URL('../web/product/screen.html',import.meta.url));
console.log('Product site built in web/product/');

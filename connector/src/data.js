// Loads the data files bundled with the Worker (connector/public/data) and
// keeps them in memory for as long as the Worker instance lives. Files are
// split so that each question loads only the small pieces it needs: the
// free Cloudflare plan allows 10 ms of CPU time per request.

const cache = new Map();
let assets = null;

export function setAssets(binding) {
  assets = binding;
}

async function fetchAsset(path) {
  const res = await assets.fetch(new Request(`https://assets.local/data/${path}`));
  if (!res.ok) throw new Error(`Data file not found: ${path}`);
  return res;
}

function once(key, loader) {
  if (!cache.has(key)) {
    const p = loader().catch((e) => {
      cache.delete(key);
      throw e;
    });
    cache.set(key, p);
  }
  return cache.get(key);
}

export const getJSON = (path) => once(path, async () => (await fetchAsset(path)).json());

export const getMeta = () => getJSON("meta.json");

export async function getRegion(state = "TX") {
  const meta = await getMeta();
  const s = String(state || "TX").toUpperCase();
  const lite = meta.regions.find((r) => r.state === s);
  if (!lite) {
    const have = meta.regions.map((r) => r.state).join(", ");
    throw new Error(`No data for state "${s}" yet. Covered so far: ${have}.`);
  }
  // meta.json holds a light entry per state; the full one (cell lists, county list, parcel layout) is in <st>/_region.json.
  const region = lite.fips2 ? await getJSON(`${lite.path}/_region.json`) : lite;
  if (!region._sets) region._sets = { point: new Set(region.point_cells), pipe: new Set(region.pipe_cells) };
  return region;
}

// Row tables are stored as {columns, rows}; turn them into objects once.
export const toObjects = (t) => t.rows.map((r) => Object.fromEntries(t.columns.map((c, i) => [c, r[i]])));
export const getTable = (region, name) => once(`${region.path}/${name}:table`, async () => toObjects(await getJSON(`${region.path}/${name}`)));

// County names compare without case, accents, spaces or punctuation: "St. Louis" = "Saint Louis", "DeKalb" = "De Kalb",
// "Dona Ana" = "Doña Ana". wantsCity is true for "Fairfax City" or "City of Fairfax".
const plain = (s) => String(s ?? "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim()
  .replace(/\bsaint(e?)\b/g, "st$1");
const squash = (s) => s.replace(/[^a-z0-9]/g, "");
const nameKeys = new Map();        // 3,000+ names are compared when no state is given: work each key out once
const nameKey = (name) => {
  if (!nameKeys.has(name)) nameKeys.set(name, squash(plain(name)));
  return nameKeys.get(name);
};
export function countyKeys(input) {
  const full = plain(input);
  const short = full.replace(/^(county|parish|borough|city) of /, "")
    .replace(/[\s,]+(city and borough|census area|planning region|municipality|county|parish|borough|city)$/, "");
  return { full: squash(full), short: squash(short), wantsCity: /^city of |[\s,]city$/.test(full) };
}
// Counties called `input` in a list of names: the name as written first ("James City", "Carson City"), then without its suffix.
export function matchCounties(list, input, nameOf = (c) => c.name) {
  const { full, short } = countyKeys(input);
  const exact = list.filter((c) => nameKey(nameOf(c)) === full);
  return exact.length ? exact : list.filter((c) => nameKey(nameOf(c)) === short);
}
// Independent cities (Baltimore, St. Louis, and Fairfax, Franklin, Richmond and Roanoke in Virginia) share a county's name.
// Their FIPS codes end in 510 or higher. The county wins unless the question says "city".
export function pickCounty(list, input) {
  const s = String(input ?? "").trim();
  const byCode = list.find((c) => c.fips === s);
  if (byCode) return byCode;
  const hits = matchCounties(list, s);
  const isCity = (c) => Number(c.fips.slice(2)) >= 510;
  return hits.find((c) => isCity(c) === countyKeys(s).wantsCity) || hits[0] || null;
}
export function nameNote(list, c) {
  const twin = list.find((x) => x.fips !== c.fips && x.name === c.name);
  if (!twin) return undefined;
  const city = Number(c.fips.slice(2)) >= 510;
  return `This is ${city ? `the independent city of ${c.name}` : `${c.name} County`} (${c.fips}). ${city ? `${c.name} County` : `The independent city of ${c.name}`} is separate: ask for "${c.name} ${city ? "County" : "City"}" or ${twin.fips}.`;
}

export const getCountyIndex = (region) =>
  once(`${region.path}/county_index`, async () => {
    const rows = await getJSON(`${region.path}/county_index.json`);
    const list = rows.map(([fips, name, ercot, ozone, grid, grids]) => ({ fips, name, ercot, ozone, grid, grids: grids || [] }));
    return { list, byFips: new Map(list.map((c) => [c.fips, c])) };
  });

export const getCounty = (region, fips) => getJSON(`${region.path}/counties/${fips}.json`);

// Parcels: one binary file of typed-array columns (layout in meta.json).
export const getParcels = (region) =>
  once(`${region.path}/parcels`, async () => {
    const buf = await (await fetchAsset(`${region.path}/parcels.bin`)).arrayBuffer();
    const n = region.parcels.n;
    const cols = {};
    for (const c of region.parcels.layout) {
      const T = c.type === "i32" ? Int32Array : c.type === "u16" ? Uint16Array : Uint8Array;
      cols[c.name] = new T(buf, c.offset, n);
    }
    return { n, cols };
  });

// Water: county facts, aquifer and district names, and a grid for bare points.
export const getWater = (region) =>
  once(`${region.path}/water`, async () => {
    const w = await getJSON(`${region.path}/water.json`);
    const buf = await (await fetchAsset(`${region.path}/water_grid.bin`)).arrayBuffer();
    const g = w.grid, n = g.cols * g.rows, cols = {};
    for (const c of g.layout) cols[c.name] = new (c.type === "u16" ? Uint16Array : Uint8Array)(buf, c.offset, n);
    return { ...w, cells: cols };
  });

export function waterCodesAt(w, lon, lat) {
  const g = w.grid;
  const i = Math.floor((lon - g.origin[0]) / g.cell_deg), j = Math.floor((lat - g.origin[1]) / g.cell_deg);
  if (i < 0 || j < 0 || i >= g.cols || j >= g.rows) return { major: 0, minor: 0, gcd: 0 };
  const k = j * g.cols + i;
  return { major: w.cells.major[k], minor: w.cells.minor[k], gcd: w.cells.gcd[k] };
}

export const getPrices = (region) => getJSON(`${region.path}/prices.json`);
export const getDataCenters = (region) => getJSON(`${region.path}/datacenters.json`);
export const getAquifers = (region) => getJSON(`${region.path}/aquifers.json`);
export const getIxCosts = (region) => getJSON(`${region.path}/ixcosts.json`);

// Point in polygon (rings: outer ring first, then holes), for the national aquifer map.
function inRing(ring, x, y) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
export function aquiferAt(aq, lon, lat) {
  for (const [k, rings] of aq.polys) {
    if (inRing(rings[0], lon, lat) && !rings.slice(1).some((h) => inRing(h, lon, lat))) return aq.aquifers[k];
  }
  return null;
}

// Owner name and parcel IDs for one parcel, from a small chunk file.
export async function getParcelText(region, fips, local) {
  const chunk = Math.floor(local / region.text_chunk);
  const t = await getJSON(`${region.path}/parcel_text/${fips}_${chunk}.json`);
  const k = local - chunk * region.text_chunk;
  return { pid: t.pid[k], gid: t.gid[k], owner: t.owner[k] };
}

// Grid cells (region.cell_deg degrees): point layers and gas pipelines.
export const cellKey = (region, lon, lat, di = 0, dj = 0) =>
  `${Math.floor(lon / region.cell_deg) + di}_${Math.floor(lat / region.cell_deg) + dj}`;

// Newer builds group cells into blocks of region.block x region.block cells per file (one file = {cell key: content}).
const blockKey = (region, key) => {
  const [i, j] = key.split("_").map(Number);
  return `${Math.floor(i / region.block)}_${Math.floor(j / region.block)}`;
};
async function getCell(region, dir, key, empty) {
  if (!region._sets[dir === "cells" ? "point" : "pipe"].has(key)) return empty;
  if (!region.block) return getJSON(`${region.path}/${dir}/${key}.json`);
  const blk = await getJSON(`${region.path}/${dir}/${blockKey(region, key)}.json`);
  return blk[key] ?? empty;
}

export const getPointCell = (region, key) => getCell(region, "cells", key, {});

export const getPipeCell = (region, key) => getCell(region, "pipes", key, []);

// Keys of the cells in a square ring (ring 0 = the cell itself).
export function ringKeys(region, lon, lat, ring) {
  const out = [];
  for (let di = -ring; di <= ring; di++)
    for (let dj = -ring; dj <= ring; dj++)
      if (Math.max(Math.abs(di), Math.abs(dj)) === ring) out.push(cellKey(region, lon, lat, di, dj));
  return out;
}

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
  const region = meta.regions.find((r) => r.state === s);
  if (!region) {
    const have = meta.regions.map((r) => r.state).join(", ");
    throw new Error(`No data for state "${s}" yet. Covered so far: ${have}.`);
  }
  if (!region._sets) region._sets = { point: new Set(region.point_cells), pipe: new Set(region.pipe_cells) };
  return region;
}

// Row tables are stored as {columns, rows}; turn them into objects once.
export const toObjects = (t) => t.rows.map((r) => Object.fromEntries(t.columns.map((c, i) => [c, r[i]])));
export const getTable = (region, name) => once(`${region.path}/${name}:table`, async () => toObjects(await getJSON(`${region.path}/${name}`)));

export const getCountyIndex = (region) =>
  once(`${region.path}/county_index`, async () => {
    const rows = await getJSON(`${region.path}/county_index.json`);
    const list = rows.map(([fips, name, ercot, ozone, grid, grids]) => ({ fips, name, ercot, ozone, grid, grids: grids || [] }));
    return { list, byFips: new Map(list.map((c) => [c.fips, c])), byName: new Map(list.map((c) => [c.name.toLowerCase(), c])) };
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

export const getPointCell = (region, key) =>
  region._sets.point.has(key) ? getJSON(`${region.path}/cells/${key}.json`) : Promise.resolve({});

export const getPipeCell = (region, key) =>
  region._sets.pipe.has(key) ? getJSON(`${region.path}/pipes/${key}.json`) : Promise.resolve([]);

// Keys of the cells in a square ring (ring 0 = the cell itself).
export function ringKeys(region, lon, lat, ring) {
  const out = [];
  for (let di = -ring; di <= ring; di++)
    for (let dj = -ring; dj <= ring; dj++)
      if (Math.max(Math.abs(di), Math.abs(dj)) === ring) out.push(cellKey(region, lon, lat, di, dj));
  return out;
}

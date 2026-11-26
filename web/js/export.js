// "Download what's on the map": point layers that are switched on, inside the current view.
import { toCsv, toKml, toKmz, download } from "./util.js";

const POINT_LAYERS = { plants: "Operating power plant", plants_proposed: "Proposed power plant", substations: "Substation",
  queue: "Queue project", airports: "Airport", lng: "LNG terminal" };

export async function exportPoints(state, kind) {
  // Exactly what is drawn: switched-on layers, legend classes that are ticked, inside the current view.
  const map = state.map;
  const rows = [];
  const seen = new Set();
  for (const [id, label] of Object.entries(POINT_LAYERS)) {
    if (!state.on.has(id) || !map.getLayer(`${id}-dot`)) continue;
    for (const f of map.queryRenderedFeatures({ layers: [`${id}-dot`] })) {
      const [lon, lat] = f.geometry.coordinates;
      const key = `${id}|${lon}|${lat}|${f.properties.id ?? f.properties.inr ?? f.properties.name}`;
      if (seen.has(key)) continue;
      seen.add(key);
      rows.push({ layer: label, ...f.properties, latitude: lat, longitude: lon });
    }
  }
  if (!rows.length) { alert("No points from the switched-on layers are showing in the map view. Switch on plants, substations, queue projects, airports or LNG, or zoom out."); return; }
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const stamp = new Date().toISOString().slice(0, 10);
  if (kind === "csv") download(`map_points_${stamp}.csv`, toCsv(rows, keys.map((k) => [k, k])), "text/csv");
  if (kind === "kmz") {
    const marks = rows.map((r) => ({ name: `${r.layer}: ${r.name || r.id || ""}`, lat: r.latitude, lon: r.longitude,
      fields: keys.filter((k) => !["latitude", "longitude"].includes(k)).map((k) => [k, r[k]]) }));
    download(`map_points_${stamp}.kmz`, toKmz(toKml("Points from the ERCOT siting map", marks)));
  }
  if (kind === "geojson") {
    download(`map_points_${stamp}.geojson`, JSON.stringify({ type: "FeatureCollection", features: rows.map((r) => {
      const { latitude, longitude, ...props } = r;
      return { type: "Feature", geometry: { type: "Point", coordinates: [longitude, latitude] }, properties: props };
    }) }), "application/geo+json");
  }
}

// Small geometry helpers. Distances are in miles, using a local flat-earth
// approximation (good to well under 1% over the tens of miles used here).

export const MI_PER_DEG_LAT = 69.05;

export function milesBetween(lat1, lon1, lat2, lon2) {
  const k = Math.cos(((lat1 + lat2) / 2) * Math.PI / 180) * 69.17;
  const dx = (lon2 - lon1) * k;
  const dy = (lat2 - lat1) * MI_PER_DEG_LAT;
  return Math.sqrt(dx * dx + dy * dy);
}

// Distance from a point to a polyline given as flat [lon*1e5, lat*1e5, ...].
export function milesToLine(lat, lon, flat) {
  const kx = Math.cos(lat * Math.PI / 180) * 69.17;
  const ky = MI_PER_DEG_LAT;
  let best = Infinity;
  let ax = (flat[0] / 1e5 - lon) * kx;
  let ay = (flat[1] / 1e5 - lat) * ky;
  for (let i = 2; i < flat.length; i += 2) {
    const bx = (flat[i] / 1e5 - lon) * kx;
    const by = (flat[i + 1] / 1e5 - lat) * ky;
    const dx = bx - ax, dy = by - ay;
    const len2 = dx * dx + dy * dy;
    let t = len2 > 0 ? -(ax * dx + ay * dy) / len2 : 0;
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    const px = ax + t * dx, py = ay + t * dy;
    const d = px * px + py * py;
    if (d < best) best = d;
    ax = bx; ay = by;
  }
  return Math.sqrt(best);
}

export function pointInRing(lon, lat, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const xi = ring[i][0], yi = ring[i][1], xj = ring[j][0], yj = ring[j][1];
    if ((yi > lat) !== (yj > lat) && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

export function round1(x) {
  return x == null || !isFinite(x) ? null : Math.round(x * 10) / 10;
}

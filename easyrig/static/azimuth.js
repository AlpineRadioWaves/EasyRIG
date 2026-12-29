// The land as seen from the station: every direction and every distance from the middle is right (azimuthal equidistant).
import { LAND } from "/static/world.js";

const RAD = Math.PI / 180;
let rings = null; // the polygons in degrees, with points close enough together to bend

function read() {
  rings = LAND.split("M").slice(1).map((part) => {
    const raw = part.replace("Z", "").split("L").map((p) => { const [x, y] = p.split(",").map(Number); return [x * 0.36 - 180, 90 - y * 0.36]; });
    return raw.flatMap(([lon, lat], i) => {
      const [toLon, toLat] = raw[(i + 1) % raw.length], n = Math.max(1, Math.ceil(Math.max(Math.abs(toLon - lon), Math.abs(toLat - lat)) / 2));
      return Array.from({ length: n }, (_, k) => [lon + (toLon - lon) * k / n, lat + (toLat - lat) * k / n]);
    });
  });
}

/** Where a place lies: heading in radians from north, and distance as a part of half the way round the world. */
export function bearing(home, lat, lon) {
  const a = home.lat * RAD, b = lat * RAD, d = (lon - home.lon) * RAD;
  const y = Math.sin(d) * Math.cos(b), x = Math.cos(a) * Math.sin(b) - Math.sin(a) * Math.cos(b) * Math.cos(d);
  return [Math.atan2(y, x), Math.atan2(Math.hypot(x, y), Math.sin(a) * Math.sin(b) + Math.cos(a) * Math.cos(b) * Math.cos(d)) / Math.PI];
}

const inside = (ring, x, y) => ring.reduce((yes, [x1, y1], i) => {
  const [x2, y2] = ring[(i + 1) % ring.length];
  return (y1 > y) !== (y2 > y) && x < (x2 - x1) * (y - y1) / (y2 - y1) + x1 ? !yes : yes;
}, false);

/** One path for each piece of land, to be filled with the rule "evenodd"; the middle is at (at, at). */
export function landAround(home, at, radius) {
  if (!rings) read();
  const far = [((home.lon + 360) % 360) - 180, -home.lat];
  return rings.map((ring) => {
    const fine = ring.flatMap(([lon, lat], i) => {
      const [toLon, toLat] = ring[(i + 1) % ring.length], steps = bearing(home, lat, lon)[1] > 0.8 ? 10 : 1; // stretched most near the edge
      return Array.from({ length: steps }, (_, k) => bearing(home, lat + (toLat - lat) * k / steps, lon + (toLon - lon) * k / steps));
    });
    const line = "M" + fine.map(([to, d]) => `${(at + radius * d * Math.sin(to)).toFixed(1)} ${(at - radius * d * Math.cos(to)).toFixed(1)}`).join("L") + "Z";
    // The point on the other side of the world is the whole edge: land there lies outside of its own coast.
    return inside(ring, ...far) ? `M${at - radius} ${at}a${radius} ${radius} 0 1 0 ${2 * radius} 0a${radius} ${radius} 0 1 0 ${-2 * radius} 0Z${line}` : line;
  });
}

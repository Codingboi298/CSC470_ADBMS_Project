import { temp } from "./format";
import outline from "./pakistan.json";

// Outline: Natural Earth, 1:10m, in the version with Pakistan's official borders (public domain)
const LON = [60.3, 80.2] as const;
const LAT = [20.3, 37.5] as const;
const WIDTH = 700;
const STRETCH = Math.cos((30 * Math.PI) / 180); // a degree east is shorter than a degree north here
const SCALE = WIDTH / ((LON[1] - LON[0]) * STRETCH);
const HEIGHT = Math.round((LAT[1] - LAT[0]) * SCALE);
const x = (lon: number) => (lon - LON[0]) * STRETCH * SCALE;
const y = (lat: number) => (LAT[1] - lat) * SCALE;
const path = (points: (readonly [number, number])[]) => points.map(([lon, lat], n) => `${n ? "L" : "M"}${x(lon).toFixed(1)} ${y(lat).toFixed(1)}`).join("");
const SHAPE = outline.map((ring) => `${path(ring as [number, number][])}Z`).join("");

const CITIES: Record<number, { name: string; lat: number; lon: number }> = {
  1: { name: "Karachi", lat: 24.8607, lon: 67.0011 },
  2: { name: "Lahore", lat: 31.5204, lon: 74.3587 },
  3: { name: "Islamabad", lat: 33.6844, lon: 73.0479 },
};
// Cities on the way, the same as in services/demo.py
const VIA: Record<string, [number, number][]> = {
  "1-2": [[68.36, 25.39], [68.85, 27.71], [71.52, 30.16]],
  "1-3": [[68.36, 25.39], [68.85, 27.71], [71.52, 30.16], [73.08, 31.42], [72.7, 32.78]],
  "2-3": [[72.7, 32.78]],
};
function route(from: number, to: number): [number, number][] {
  const middle = VIA[`${Math.min(from, to)}-${Math.max(from, to)}`];
  const end = (id: number): [number, number] => [CITIES[id].lon, CITIES[id].lat];
  return [end(from), ...(from < to ? middle : [...middle].reverse()), end(to)];
}

export type Marker = { id: number; latitude: number; longitude: number; temp_c?: number; label: string; warn?: boolean; bad?: boolean };
const HALO = { paintOrder: "stroke", stroke: "var(--cream)", strokeWidth: 6, strokeLinejoin: "round" } as const;

export function PakistanMap({ routes = [], trail, markers = [], title }: { routes?: [number, number][]; trail?: { latitude: number; longitude: number }[]; markers?: Marker[]; title: string }) {
  return (
    <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={title}>
      <path d={SHAPE} fill="var(--cream)" stroke="var(--pine)" strokeWidth={1.5} strokeLinejoin="round" />
      {routes.map(([a, b]) => (
        <path key={`${a}-${b}`} d={path(route(a, b))} fill="none" stroke="var(--green)" strokeWidth={5} strokeLinejoin="round" strokeDasharray="1 9" strokeLinecap="round" />
      ))}
      {trail && trail.length > 1 && <path d={path(trail.map((p) => [p.longitude, p.latitude] as const))} fill="none" stroke="var(--pine)" strokeWidth={5} strokeLinejoin="round" strokeLinecap="round" />}
      {Object.entries(CITIES).map(([id, city]) => (
        <g key={id}>
          <circle cx={x(city.lon)} cy={y(city.lat)} r={8} fill="var(--cream)" stroke="var(--pine)" strokeWidth={4} />
          <text className="strong-text" x={x(city.lon) + (id === "2" ? 15 : -14)} y={y(city.lat) + (id === "1" ? 26 : 5)} textAnchor={id === "2" ? "start" : "end"} style={{ fontSize: 22, ...HALO }}>
            {city.name}
          </text>
        </g>
      ))}
      {markers.map((m) => {
        const sharp = m.warn || m.bad; // a diamond for trouble, a circle for a normal trip
        return (
          <g key={m.id} transform={`translate(${x(m.longitude).toFixed(1)} ${y(m.latitude).toFixed(1)})`}>
            {m.warn && <circle r={26} fill="none" stroke="var(--pine)" strokeWidth={4} strokeDasharray="8 6" />}
            <rect x={-13} y={-13} width={26} height={26} rx={sharp ? 0 : 13} transform={sharp ? "rotate(45)" : undefined} fill={m.warn ? "var(--leaf)" : "var(--pine)"} stroke={m.warn ? "var(--pine)" : "var(--cream)"} strokeWidth={4} />
            <text className="strong-text" x={34} y={-4} style={{ fontSize: 21, ...HALO }}>{m.label}</text>
            {m.temp_c !== undefined && <text x={34} y={19} style={{ fontSize: 20, ...HALO }}>{temp(m.temp_c)}</text>}
          </g>
        );
      })}
    </svg>
  );
}

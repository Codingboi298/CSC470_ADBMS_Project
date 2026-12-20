import { useState, type PointerEvent, type ReactNode } from "react";
import { duration, range, temp } from "./format";

export type CurvePoint = { at: string; temp_c: number; door_open: boolean; latitude: number; longitude: number };
const WIDE = 760;
const PAD = { left: 52, right: 14, top: 16, bottom: 34 };

function ticks(end: number, about: number): number[] {
  const raw = end / about;
  const size = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((n) => n * size).find((n) => n >= raw)!;
  return Array.from({ length: Math.floor(end / step) + 1 }, (_, n) => Number((n * step).toFixed(6)));
}

/** Cargo temperature over the trip. Time counts from the departure, because a demo trip runs faster than the clock. */
export function TemperatureChart({ points, low, high, narrow }: { points: CurvePoint[]; low: number; high: number; narrow?: boolean }) {
  const W = narrow ? 430 : 760; // in a narrow panel the drawing is scaled down less, so its text stays large
  const H = narrow ? 250 : 290;
  const [over, setOver] = useState<number | null>(null);
  if (points.length < 2) return null;
  const start = new Date(points[0].at).getTime();
  const minutes = points.map((p) => (new Date(p.at).getTime() - start) / 60000);
  const temps = points.map((p) => p.temp_c);
  const end = Math.max(minutes.at(-1)!, 10);
  const room = (high - low) * 0.2;
  const bottom = Math.min(low - room, ...temps);
  const top = Math.max(high + room, ...temps);
  const x = (m: number) => PAD.left + (m / end) * (W - PAD.left - PAD.right);
  const y = (t: number) => PAD.top + ((top - t) / (top - bottom)) * (H - PAD.top - PAD.bottom);
  const line = points.map((p, n) => `${n ? "L" : "M"}${x(minutes[n]).toFixed(1)} ${y(p.temp_c).toFixed(1)}`).join("");
  const move = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const at = ((((event.clientX - box.left) / box.width) * W - PAD.left) / (W - PAD.left - PAD.right)) * end;
    setOver(minutes.reduce((best, m, n) => (Math.abs(m - at) < Math.abs(minutes[best] - at) ? n : best), 0));
  };
  const shown = over !== null && over < points.length ? over : null;
  const inHours = end > 180;
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Cargo temperature from departure until now. Newest: ${temp(temps.at(-1)!)}. Allowed: ${range(low, high)}.`} onPointerMove={move} onPointerLeave={() => setOver(null)}>
        <rect x={PAD.left} y={y(high)} width={W - PAD.left - PAD.right} height={y(low) - y(high)} fill="var(--leaf)" />
        {[low, high].map((limit) => (
          <g key={limit}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(limit)} y2={y(limit)} stroke="var(--pine)" strokeWidth={2} strokeDasharray="7 5" />
            <text className="strong-text" x={PAD.left - 7} y={y(limit) + 5} textAnchor="end">{String(limit).replace("-", "−")}</text>
          </g>
        ))}
        <path d={line} fill="none" stroke="var(--pine)" strokeWidth={3} strokeLinejoin="round" />
        <circle cx={x(minutes.at(-1)!)} cy={y(temps.at(-1)!)} r={6} fill="var(--pine)" stroke="var(--cream)" strokeWidth={2} />
        {ticks(inHours ? end / 60 : end, narrow ? 4 : 6).map((t) => (
          <text key={t} x={x(inHours ? t * 60 : t)} y={H - 10} textAnchor="middle">{inHours ? `${t} h` : `${t} min`}</text>
        ))}
        {shown !== null && (
          <g>
            <line x1={x(minutes[shown])} x2={x(minutes[shown])} y1={PAD.top} y2={H - PAD.bottom} stroke="var(--pine)" strokeWidth={1.5} />
            <circle cx={x(minutes[shown])} cy={y(temps[shown])} r={6} fill="var(--cream)" stroke="var(--pine)" strokeWidth={3} />
          </g>
        )}
      </svg>
      <figcaption className="legend">
        <span>
          <i className="swatch" style={{ background: "var(--leaf)" }} />
          Allowed: {range(low, high)}
        </span>
        <span>{shown !== null ? <b>{`${duration(minutes[shown])} after departure: ${temp(temps[shown])}${points[shown].door_open ? ", door open" : ""}`}</b> : "Point at the chart to read a value"}</span>
      </figcaption>
    </figure>
  );
}

/** Columns for one number per month, each labelled with its value. */
export function Columns({ rows, label }: { rows: { name: string; value: number; text: string }[]; label: string }) {
  const top = Math.max(...rows.map((r) => r.value), 1);
  const slot = WIDE / Math.max(rows.length, 1);
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${WIDE} 250`} role="img" aria-label={`${label}: ${rows.map((r) => `${r.name} ${r.text}`).join(", ")}`}>
        {rows.map((r, n) => {
          const height = (r.value / top) * 178;
          return (
            <g key={r.name}>
              <rect x={n * slot + slot * 0.16} y={216 - height} width={slot * 0.68} height={height} fill="var(--green)" />
              <text className="strong-text" x={(n + 0.5) * slot} y={208 - height} textAnchor="middle" style={{ fontSize: 18 }}>{r.text}</text>
              <text x={(n + 0.5) * slot} y={241} textAnchor="middle" style={{ fontSize: 17 }}>{r.name}</text>
            </g>
          );
        })}
        <line x1={0} x2={WIDE} y1={216} y2={216} stroke="var(--pine)" strokeWidth={2} />
      </svg>
    </figure>
  );
}

/** Horizontal bars with the name in front and the value behind. */
export function Bars({ rows, label }: { rows: { name: ReactNode; value: number; text: ReactNode; strong?: boolean }[]; label: string }) {
  const top = Math.max(...rows.map((r) => r.value), 1e-9);
  return (
    <table aria-label={label}>
      <tbody>
        {rows.map((r, n) => (
          <tr key={n}>
            <td style={{ width: "34%" }}>{r.name}</td>
            <td>
              <div style={{ height: 20, width: `${Math.max((r.value / top) * 100, 0.5)}%`, background: r.strong ? "var(--pine)" : "var(--green)" }} />
            </td>
            <td className="num" style={{ width: 1 }}>{r.text}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

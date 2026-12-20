import { AlertTriangle, Ban, CheckCircle2, ChevronDown, Clock, Info, LoaderCircle, OctagonAlert, Truck, type LucideIcon } from "lucide-react";
import type { FormEvent, ReactNode } from "react";
import { useAction, type ApiError, type Loaded } from "./api";
import { count, range, temp, words } from "./format";

export type Kind = "calm" | "warn" | "bad";
export function Tag({ kind = "calm", icon: Icon, children }: { kind?: Kind; icon: LucideIcon; children: ReactNode }) {
  return (
    <span className={`tag ${kind}`}>
      <Icon size={18} aria-hidden />
      {children}
    </span>
  );
}

const STATES: Record<string, [Kind, LucideIcon, string]> = {
  BOOKED: ["calm", Clock, "Waiting for a truck"],
  DISPATCHED: ["calm", Truck, "On the road"],
  IN_TRANSIT: ["calm", Truck, "On the road"],
  BREACHED: ["bad", OctagonAlert, "Limit broken"],
  DELIVERED: ["calm", CheckCircle2, "Delivered"],
  CANCELLED: ["calm", Ban, "Cancelled"],
};
export const statusWords = (status: string) => STATES[status]?.[2] ?? words(status);

export function ShipmentTag({ status, warning, breaches = 0 }: { status: string; warning?: boolean | null; breaches?: number }) {
  if (warning) return <Tag kind="warn" icon={AlertTriangle}>Getting too warm</Tag>;
  if (status === "DELIVERED" && breaches) return <Tag kind="bad" icon={OctagonAlert}>Delivered, limit broken</Tag>;
  const [kind, icon, text] = STATES[status];
  return <Tag kind={kind} icon={icon}>{text}</Tag>;
}

export function Note({ kind = "calm", children }: { kind?: Kind; children: ReactNode }) {
  const Icon = kind === "bad" ? OctagonAlert : kind === "warn" ? AlertTriangle : Info;
  return (
    <div className={`note ${kind}`} role={kind === "calm" ? "status" : "alert"}>
      <Icon size={22} aria-hidden />
      <div>{children}</div>
    </div>
  );
}

export const Wait = ({ children = "Loading" }: { children?: ReactNode }) => (
  <div className="wait" role="status">
    <LoaderCircle size={22} aria-hidden />
    {children}…
  </div>
);
export const Empty = ({ children }: { children: ReactNode }) => <div className="empty">{children}</div>;

export function Problem({ error, again }: { error: ApiError | string; again?: () => void }) {
  return (
    <Note kind="bad">
      {typeof error === "string" ? error : error.message}{" "}
      {again && (
        <button className="link" onClick={again}>
          Try again
        </button>
      )}
    </Note>
  );
}

/** Shows the data, or why there is none yet. If a refresh fails, the old data stays under the message. */
export function Show<T>({ from, children }: { from: Loaded<T>; children: (data: T) => ReactNode }) {
  return (
    <>
      {from.error && <Problem error={from.error} again={from.refresh} />}
      {from.data !== null ? children(from.data) : from.loading ? <Wait /> : null}
    </>
  );
}

export function Title({ children, text, side }: { children: ReactNode; text?: ReactNode; side?: ReactNode }) {
  return (
    <div className="title">
      <div>
        <h1>{children}</h1>
        {text && <p>{text}</p>}
      </div>
      {side && <div>{side}</div>}
    </div>
  );
}

export function Card({ title, side, children, className = "" }: { title?: ReactNode; side?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {title && (
        <header>
          <h2>{title}</h2>
          {side && <div>{side}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function Field({ label, hint, children, full }: { label: string; hint?: ReactNode; children: ReactNode; full?: boolean }) {
  return (
    <label className={full ? "full" : undefined}>
      {label}
      {children}
      {hint && <small>{hint}</small>}
    </label>
  );
}

/** A form that sends once, shows the server's refusal in its own words, and says what was done. */
export function SendForm({ send, button, children, disabled }: { send: (values: Record<string, string>) => Promise<string | void>; button: ReactNode; children: ReactNode; disabled?: boolean }) {
  const { busy, error, done, run } = useAction();
  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, String(v)]));
    if (await run(() => send(values))) form.reset();
  };
  return (
    <form onSubmit={submit} className="form">
      {children}
      <div className="full line">
        <button className="button" disabled={busy || disabled}>
          {button}
        </button>
      </div>
      {error && <div className="full"><Note kind="bad">{error}</Note></div>}
      {done && <div className="full"><Note>{done}</Note></div>}
    </form>
  );
}

export function ActionButton({ work, children, plain, small, disabled }: { work: () => Promise<string | void>; children: ReactNode; plain?: boolean; small?: boolean; disabled?: boolean }) {
  const { busy, error, done, run } = useAction();
  return (
    <>
      <button type="button" className={`button ${plain ? "plain" : ""} ${small ? "small" : ""}`} disabled={busy || disabled} onClick={() => void run(work)}>
        {children}
      </button>
      {error && <Note kind="bad">{error}</Note>}
      {done && <Note>{done}</Note>}
    </>
  );
}

export function Choices<T extends string>({ value, options, onChange, label }: { value: T; options: readonly (readonly [T, ReactNode])[]; onChange: (value: T) => void; label: string }) {
  return (
    <div className="choices" role="group" aria-label={label}>
      {options.map(([key, text]) => (
        <button key={key} type="button" aria-pressed={key === value} onClick={() => onChange(key)}>
          {text}
        </button>
      ))}
    </div>
  );
}

export type Column<T> = { head: string; cell: (row: T) => ReactNode; num?: boolean };
export function Table<T>({ rows, columns, rowKey, chosen, empty }: { rows: T[]; columns: Column<T>[]; rowKey: (row: T) => string | number; chosen?: (row: T) => boolean; empty: ReactNode }) {
  if (!rows.length) return <Empty>{empty}</Empty>;
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {columns.map((c, n) => (
              <th key={n} className={c.num ? "num" : undefined} scope="col">{c.head}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={rowKey(row)} className={chosen?.(row) ? "chosen" : undefined}>
              {columns.map((c, n) => (
                <td key={n} className={c.num ? "num" : undefined}>{c.cell(row)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Figures({ items }: { items: { label: string; value: ReactNode; note?: ReactNode; strong?: boolean }[] }) {
  return (
    <dl className="figures">
      {items.map((item) => (
        <div key={item.label} className={item.strong ? "strong" : undefined}>
          <dt>{item.label}</dt>
          <dd>
            {item.value}
            {item.note && <small>{item.note}</small>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="facts">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Where the cargo is on its own scale: the filled part is allowed, the hatched part is not. */
export function Strip({ now, low, high }: { now: number; low: number; high: number }) {
  const room = (high - low) * 0.45;
  const place = (value: number) => Math.min(Math.max(((value - low + room) / (high - low + 2 * room)) * 100, 3), 97);
  return (
    <div className="strip" role="img" aria-label={`${temp(now)}. Allowed: ${range(low, high)}.`}>
      <span className="now" style={{ left: `${place(now)}%` }}>{temp(now)}</span>
      <div className="bar">
        <div className="safe" style={{ left: `${place(low)}%`, right: `${100 - place(high)}%` }} />
      </div>
      <span className="limit" style={{ left: `${place(low)}%` }}>{temp(low)}</span>
      <span className="limit" style={{ left: `${place(high)}%` }}>{temp(high)}</span>
    </div>
  );
}

/** The panel on every page that links it to the course. */
export function Shows({ part, children }: { part: string; children: ReactNode }) {
  return (
    <details className="shows">
      <summary>
        <ChevronDown size={20} aria-hidden />
        What this shows: {part}
      </summary>
      <ul>{children}</ul>
    </details>
  );
}

/** Pages of a long list. Each page starts after the last row of the one before. */
export function Pager({ older, newest }: { older?: () => void; newest?: () => void }) {
  if (!older && !newest) return null;
  return (
    <div className="line">
      {newest && <button type="button" className="button plain small" onClick={newest}>Back to the start</button>}
      {older && <button type="button" className="button plain small" onClick={older}>Next page</button>}
    </div>
  );
}

export function Timeline({ items }: { items: { title: ReactNode; text?: ReactNode; open?: boolean }[] }) {
  return (
    <ol className="timeline">
      {items.map((item, n) => (
        <li key={n} className={item.open ? undefined : "done"}>
          {item.title}
          {item.text && <small>{item.text}</small>}
        </li>
      ))}
    </ol>
  );
}

export const many = (n: number, one: string, more = `${one}s`) => `${count(n)} ${n === 1 ? one : more}`;

import { CheckCircle2, CirclePause, CirclePlay, Flag, OctagonAlert, XCircle } from "lucide-react";
import { useState } from "react";
import { call, useApi } from "../api";
import { count, duration, when } from "../format";
import { ActionButton, Card, Choices, Field, Note, Pager, Show, Shows, statusWords, Table, Tag, Title } from "../ui";

type Receiver = { receiver: string; state: string; lag_ms: number };
type Node = { up: boolean; answer_ms?: number };
type System = {
  core: Node; mongo: { up: boolean }; hubs: Record<"khi" | "lhr" | "isb", Node & { receivers?: Receiver[] }>; standby: Node & { follows?: boolean; caught_up?: boolean; receiver?: string | null };
  outbox: { hub_code: string; waiting: number; oldest_seconds: number }[] | null; readings_waiting: number | null; worker: Record<string, { seconds_since_last_run: number; error: string | null }>; checked_at: string;
};
const HUB_NAMES = { khi: "Karachi hub", lhr: "Lahore hub", isb: "Islamabad hub" } as const;
const CITY: Record<string, string> = { khi: "Karachi", lhr: "Lahore", isb: "Islamabad" };
const receiverName = (name: string) => (name.startsWith("sub_") ? `${CITY[name.split("_")[1]]} hub` : "Karachi standby");
const UpTag = ({ up, word }: { up: boolean; word?: string }) => (up ? <Tag icon={CheckCircle2}>{word ?? "Working"}</Tag> : <Tag kind="bad" icon={XCircle}>{word ?? "Does not answer"}</Tag>);

export function SystemPage() {
  const system = useApi<System>("/system", 2500);
  return (
    <>
      <Title side={system.data && <span>Checked at {new Date(system.data.checked_at).toLocaleTimeString("en-GB", { timeZone: "Asia/Karachi" })}</span>}>System and demo</Title>
      <Demo />
      <Show from={system}>
        {(s) => {
          const late = Object.entries(s.worker).filter(([name, w]) => w.error || w.seconds_since_last_run > (name === "reports" ? 330 : 15));
          const worker = Object.keys(s.worker).length > 0;
          const rows: { name: string; role: string; state: React.ReactNode; more: string }[] = [
            { name: "Main database", role: "PostgreSQL, all business data", state: <UpTag up={s.core.up} />, more: s.core.up ? `Answered in ${s.core.answer_ms} ms` : "Bookings stop. Sensor readings and the copies at the hubs go on." },
            ...(["khi", "lhr", "isb"] as const).map((tag) => ({
              name: HUB_NAMES[tag], role: "PostgreSQL, its own fragment and copies of the others", state: <UpTag up={s.hubs[tag].up} />,
              more: s.hubs[tag].up ? (s.hubs[tag].receivers!.map((r) => `${receiverName(r.receiver)} ${r.state === "streaming" ? `${r.lag_ms} ms behind` : r.state}`).join(", ") || "Nobody receives its changes") : "Its changes wait in the outbox and are delivered later.",
            })),
            { name: "Karachi standby", role: "PostgreSQL, ready to take over from Karachi", state: <UpTag up={s.standby.up} word={!s.standby.up ? undefined : !s.standby.follows ? "Has taken over" : s.standby.receiver === "streaming" ? "Following" : "Waiting for Karachi"} />, more: s.standby.up && s.standby.follows ? (s.standby.caught_up ? "Has everything it received" : "Catching up") : "" },
            { name: "Sensor storage", role: "MongoDB, every reading of every truck", state: <UpTag up={s.mongo.up} />, more: s.readings_waiting === null ? "" : `${count(s.readings_waiting)} readings waiting for the check` },
            { name: "Sync worker", role: "Checks readings, raises warnings, updates the hubs", state: !worker ? <Tag kind="warn" icon={OctagonAlert}>Unknown</Tag> : late.length ? <Tag kind="bad" icon={XCircle}>{late.some(([, w]) => !w.error) ? "Does not run" : "Retrying"}</Tag> : <UpTag up />, more: late.map(([name, w]) => `${name}: ${w.error ? "cannot reach its database" : `last seen ${duration(w.seconds_since_last_run / 60)} ago`}`).join(", ") },
          ];
          return (
            <>
              <Card title="Databases and services">
                <Table rows={rows} rowKey={(r) => r.name} empty="" columns={[{ head: "Part", cell: (r) => <><b>{r.name}</b><small>{r.role}</small></> }, { head: "State", cell: (r) => r.state }, { head: "", cell: (r) => r.more }]} />
              </Card>
              <div className="wide">
                <Compare />
                <Card title="Changes waiting for a hub">
                  {s.outbox ? (
                    <Table rows={s.outbox} rowKey={(o) => o.hub_code} empty="" columns={[{ head: "Hub", cell: (o) => HUB_NAMES[o.hub_code.slice(0, 3).toLowerCase() as "khi"] }, { head: "Waiting", cell: (o) => count(o.waiting), num: true }, { head: "Oldest", cell: (o) => (o.waiting ? `${count(o.oldest_seconds)} s` : "–"), num: true }]} />
                  ) : <Note kind="bad">The list is in the main database, which does not answer.</Note>}
                </Card>
              </div>
            </>
          );
        }}
      </Show>
      <Shows part="replication and failure (Part 5)">
        <li>Stop a hub in the terminal with <code>docker stop crlp-pg_lhr-1</code>. This page shows it within seconds, changes for it wait in <code>outbox_events</code>, and after <code>docker start crlp-pg_lhr-1</code> the waiting number falls to zero.</li>
        <li>The web app has no access to Docker, so it cannot stop anything itself.</li>
        <li>The delay comes from <code>pg_stat_replication</code> at the sending hub.</li>
      </Shows>
    </>
  );
}

type Copy = { place: string; up: boolean; row?: { shipment_status: string; breach_count: number; dispatched_at: string | null; delivered_at: string | null } | null };
function Compare() {
  const [number, setNumber] = useState("CRLP-9-0110000");
  const found = useApi<{ copies: Copy[]; equal: boolean }>(`/system/compare/${encodeURIComponent(number)}`, 3000);
  return (
    <Card title="One shipment in every database" side={found.data && (found.data.equal ? <Tag icon={CheckCircle2}>All copies equal</Tag> : <Tag kind="warn" icon={OctagonAlert}>Copies differ</Tag>)}>
      <form className="line" onSubmit={(e) => { e.preventDefault(); setNumber(String(new FormData(e.currentTarget).get("number")).trim()); }}>
        <input name="number" aria-label="Tracking number" defaultValue={number} required maxLength={32} style={{ width: 220, marginTop: 0 }} />
        <button className="button plain small">Compare</button>
      </form>
      <Show from={found}>
        {(f) => (
          <Table
            rows={f.copies}
            rowKey={(c) => c.place}
            empty=""
            columns={[
              { head: "Place", cell: (c) => <b>{c.place}</b> },
              { head: "State", cell: (c) => (!c.up ? "Does not answer" : c.row ? statusWords(c.row.shipment_status) : "Not here") },
              { head: "Left", cell: (c) => when(c.row?.dispatched_at ?? null) },
              { head: "Delivered", cell: (c) => when(c.row?.delivered_at ?? null) },
            ]}
          />
        )}
      </Show>
    </Card>
  );
}

const SCENARIOS = [["cooling-failure", "The cooling fails"], ["normal", "Nothing goes wrong"], ["door-open", "The door is opened for 5 minutes"], ["late", "No signal for 15 minutes"], ["duplicate", "Packets are sent twice"]] as const;
type Scenario = (typeof SCENARIOS)[number][0];
type Settings = { autostart: boolean; scenario: Scenario; speed: number };
type Run = { shipment_id: number; tracking_number: string; scenario: Scenario; state: string; minute: number; road_km: number; packet: number; duplicates: number; error: string | null; began: string };
const RUN_STATES: Record<string, string> = { RUNNING: "Driving", PAUSED: "Paused at the warning", ARRIVED: "Arrived, waiting for the delivery", DONE: "Delivered", STOPPED: "Stopped" };

function Demo() {
  const demo = useApi<{ settings: Settings; runs: Run[]; open: number }>("/demo", 1500);
  const [shown, setShown] = useState(3);
  const change = (settings: Settings, part: Partial<Settings>) => call("PUT", "/demo/settings", { ...settings, ...part }).then(demo.refresh);
  return (
    <Card title="Demo" side={demo.data && <span>{demo.data.open ? `${count(demo.data.open)} demo shipments are open` : "No demo is open"}</span>}>
      <Show from={demo}>
        {(d) => (
          <>
            <div className="line" style={{ alignItems: "end", gap: 20 }}>
              <div style={{ minWidth: 280 }}>
                <Field label="What happens on the next trip">
                  <select value={d.settings.autostart ? d.settings.scenario : "off"} onChange={(e) => void change(d.settings, e.target.value === "off" ? { autostart: false } : { autostart: true, scenario: e.target.value as Scenario })}>
                    {SCENARIOS.map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                    <option value="off">No demo truck: the sensor stays silent</option>
                  </select>
                </Field>
              </div>
              <div><b>Speed</b><Choices label="Speed" value={String(d.settings.speed)} options={[["1", "Slow"], ["2", "Normal"], ["6", "Fast"]]} onChange={(v) => void change(d.settings, { speed: Number(v) })} /></div>
            </div>
            <div className="line">
              <ActionButton work={async () => { const made = await call<{ tracking_number: string }>("POST", "/demo/quick-start"); await demo.refresh(); return `${made.tracking_number} is on the road. Follow it under Live operations.`; }}><CirclePlay size={20} aria-hidden />Start a trip now</ActionButton>
              <ActionButton plain work={async () => { const e = await call<{ delivered: number; cancelled: number; bookings: number; trucks: number }>("POST", "/demo/finish"); await demo.refresh(); return `Delivered ${e.delivered}, cancelled ${e.cancelled} shipments, freed ${e.bookings} docks and returned ${e.trucks} trucks.`; }}><Flag size={20} aria-hidden />Finish demo</ActionButton>
            </div>
            <Table
              rows={d.runs.slice(0, shown)}
              rowKey={(r) => r.shipment_id}
              empty="No demo truck has driven yet. One starts when a driver starts a trip, or with the button above."
              columns={[
                { head: "Shipment", cell: (r) => <><span className="code">{r.tracking_number}</span><small>{SCENARIOS.find(([key]) => key === r.scenario)![1]}</small></> },
                { head: "State", cell: (r) => <Tag kind={r.state === "PAUSED" ? "warn" : "calm"} icon={r.state === "PAUSED" ? CirclePause : r.state === "RUNNING" ? CirclePlay : CheckCircle2}>{RUN_STATES[r.state]}</Tag> },
                { head: "Trip time", cell: (r) => <>{duration(r.minute)}<small>of {duration(r.road_km)}</small></> },
                { head: "Packets", cell: (r) => <>{count(r.packet)}{r.duplicates > 0 && <small>{r.duplicates} duplicates refused</small>}{r.error && <small>{r.error}</small>}</>, num: true },
                { head: "", num: true, cell: (r) => r.state === "PAUSED" && <ActionButton plain small work={async () => { await call("POST", `/demo/runs/${r.shipment_id}/continue`); await demo.refresh(); }}>Drive on, nobody acts</ActionButton> },
              ]}
            />
            <Pager older={d.runs.length > shown ? () => setShown(20) : undefined} newest={shown > 3 ? () => setShown(3) : undefined} />
            <p>A demo trip pauses at the first warning until someone acts. "Finish demo" closes everything through the normal procedures and deletes nothing.</p>
          </>
        )}
      </Show>
    </Card>
  );
}

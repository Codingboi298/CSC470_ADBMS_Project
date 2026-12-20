import { CalendarClock, CheckCircle2, LogIn, Users, XCircle } from "lucide-react";
import { useState } from "react";
import { call, readSession, useAction, useApi } from "../api";
import { CARGO, clock, count, kg, range, today } from "../format";
import { ActionButton, Card, Choices, Empty, Field, Figures, Note, Show, Shows, Table, Tag, Title } from "../ui";

type Load = { shipment_id: number; tracking_number: string; cargo_category: string; cargo_weight_kg: number; req_min_temp_c: number; req_max_temp_c: number; company_name: string; departing: boolean; from_city: string; to_city: string };
type Booking = { reservation_id: number; dock_id: number; dock_code: string; slot_start_utc: string; slot_end_utc: string; reservation_status: string; tracking_number: string; cargo_category: string; company_name: string; departing: boolean };
type Day = { hub: { hub_id: number; city: string; hub_name: string }; docks: { dock_id: number; dock_status: string }[]; bookings: Booking[]; waiting: Load[] };
const HUBS = [["1", "Karachi"], ["2", "Lahore"], ["3", "Islamabad"]] as const;

export function HubDayPage() {
  const [day, setDay] = useState(today);
  const [hub, setHub] = useState<(typeof HUBS)[number][0]>("1"); // only an administrator may look at another hub
  const plan = useApi<Day>(`/hub/day?day=${day}&hub_id=${hub}`, 4000);
  const [chosen, setChosen] = useState<Load | null>(null);
  const admin = readSession()?.hub_id === null;
  return (
    <>
      <Title
        side={
          <div className="line" style={{ alignItems: "end" }}>
            {admin && <Choices label="Hub" value={hub} options={HUBS} onChange={(h) => { setHub(h); setChosen(null); }} />}
            <Field label="Day"><input type="date" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} /></Field>
          </div>
        }
      >
        Gate and docks{plan.data ? `, ${plan.data.hub.city}` : ""}
      </Title>
      <Show from={plan}>
        {(p) => {
          const here = p.bookings.filter((b) => b.reservation_status === "CHECKED_IN").length;
          return (
            <>
              <Figures
                items={[
                  { label: "Expected", value: count(p.bookings.filter((b) => b.reservation_status === "CONFIRMED").length), strong: true },
                  { label: "At a dock now", value: count(here) },
                  { label: "Finished", value: count(p.bookings.filter((b) => b.reservation_status === "COMPLETED").length) },
                  { label: "Docks that work", value: `${p.docks.filter((d) => d.dock_status === "OPERATIONAL").length} of ${p.docks.length}` },
                ]}
              />
              <div className="wide">
                <div className="stack">
                  <Card title="Dock plan of the day">
                    <Table
                      rows={p.bookings}
                      rowKey={(b) => b.reservation_id}
                      empty="No dock is booked for this day."
                      columns={[
                        { head: "Time", cell: (b) => <span className="code">{clock(b.slot_start_utc)} to {clock(b.slot_end_utc)}</span> },
                        { head: "Dock", cell: (b) => <span className="code">{b.dock_code}</span> },
                        { head: "Shipment", cell: (b) => <><span className="code">{b.tracking_number}</span><small>{CARGO[b.cargo_category]}, {b.departing ? "leaving" : "arriving"}</small></> },
                        { head: "State", cell: (b) => (b.reservation_status === "CONFIRMED" ? <Tag icon={CalendarClock}>Expected</Tag> : b.reservation_status === "CHECKED_IN" ? <Tag kind="warn" icon={LogIn}>At the dock</Tag> : <Tag icon={CheckCircle2}>Finished</Tag>) },
                        {
                          head: "", num: true,
                          cell: (b) => b.reservation_status === "CONFIRMED" && (
                            <span className="line" style={{ justifyContent: "end", gap: 6 }}>
                              <ActionButton small work={async () => { await call("POST", `/bookings/${b.reservation_id}/check-in`); await plan.refresh(); }}>Check in</ActionButton>
                              <ActionButton small plain work={async () => { await call("POST", `/bookings/${b.reservation_id}/cancel`); await plan.refresh(); }}>Cancel</ActionButton>
                            </span>
                          ),
                        },
                      ]}
                    />
                  </Card>
                  <SameSlot hub={hub} refresh={plan.refresh} />
                </div>
                <div className="stack">
                  {chosen && <BookDock key={chosen.shipment_id} load={chosen} hub={p.hub.hub_id} day={day} done={async () => { setChosen(null); await plan.refresh(); }} />}
                  <Card title="Newest loads without a dock">
                    <Table
                      rows={p.waiting.slice(0, 8)}
                      rowKey={(l) => l.shipment_id}
                      chosen={(l) => l.shipment_id === chosen?.shipment_id}
                      empty="Every load has a dock."
                      columns={[
                        { head: "Shipment", cell: (l) => <><span className="code">{l.tracking_number}</span><small>{CARGO[l.cargo_category]}, {kg(l.cargo_weight_kg)}, {l.departing ? `to ${l.to_city}` : `from ${l.from_city}`}</small></> },
                        { head: "", cell: (l) => <button className="button plain small" onClick={() => setChosen(l)}>Give a dock</button>, num: true },
                      ]}
                    />
                  </Card>
                </div>
              </div>
            </>
          );
        }}
      </Show>
      <Shows part="no double booking (Parts 2 and 4)">
        <li>The table <code>dock_reservations</code> has an exclusion constraint: two active bookings of one dock may not overlap, even by a minute. It also holds when two users are equally fast.</li>
        <li><code>fn_get_compatible_docks</code> offers only docks that are free, cold enough and strong enough for the load.</li>
        <li>Each booking is copied to the database of this hub within about a second.</li>
      </Shows>
    </>
  );
}

type Dock = { dock_id: number; dock_code: string; temp_zone_min_c: number; temp_zone_max_c: number; max_capacity_kg: number };

function BookDock({ load, hub, day, done }: { load: Load; hub: number; day: string; done: () => Promise<void> }) {
  const [start, setStart] = useState(() => {
    const now = Number(clock(new Date().toISOString()).slice(0, 2));
    return `${String(Math.min(now + 1, 23)).padStart(2, "0")}:00`;
  });
  const [hours, setHours] = useState("1");
  const from = new Date(`${day}T${start}:00+05:00`);
  const slot = { start: from.toISOString(), end: new Date(from.getTime() + Number(hours) * 3600_000).toISOString() };
  const docks = useApi<Dock[]>(`/shipments/${load.shipment_id}/docks?hub_id=${hub}&start=${slot.start}&end=${slot.end}`);
  return (
    <Card title={`Dock for ${load.tracking_number}`} side={<button className="link" onClick={done}>Close</button>}>
      <p>{CARGO[load.cargo_category]}, {kg(load.cargo_weight_kg)}, {range(load.req_min_temp_c, load.req_max_temp_c)}</p>
      <div className="form">
        <Field label="From"><input type="time" value={start} onChange={(e) => e.target.value && setStart(e.target.value)} /></Field>
        <Field label="For"><select value={hours} onChange={(e) => setHours(e.target.value)}>{["1", "2", "4"].map((h) => <option key={h} value={h}>{h} {h === "1" ? "hour" : "hours"}</option>)}</select></Field>
      </div>
      <Show from={docks}>
        {(list) => (
          <Table
            rows={list.slice(0, 6)}
            rowKey={(d) => d.dock_id}
            empty="No suitable dock is free at this time."
            columns={[
              { head: "Free dock", cell: (d) => <b>{d.dock_code}</b> },
              { head: "Holds", cell: (d) => <>{range(d.temp_zone_min_c, d.temp_zone_max_c)}<small>up to {kg(d.max_capacity_kg)}</small></> },
              { head: "", num: true, cell: (d) => <ActionButton small work={async () => { await call("POST", `/shipments/${load.shipment_id}/dock`, { dock_id: d.dock_id, ...slot }); await done(); }}>Book</ActionButton> },
            ]}
          />
        )}
      </Show>
    </Card>
  );
}

type Attempt = { user: string; tracking_number: string; session: number; ms: number; booked: boolean; message: string; code?: string };
type Race = { dock_code: string; start: string; end: string; results: Attempt[] };

function SameSlot({ hub, refresh }: { hub: string; refresh: () => Promise<void> }) {
  const [race, setRace] = useState<Race | null>(null);
  const { busy, error, run } = useAction();
  const go = () => run(async () => {
    setRace(await call<Race>("POST", `/hub/same-slot?hub_id=${hub}`));
    await refresh();
  });
  return (
    <Card title="Two users, same slot">
      <p>Two clerks book the same dock for the same hour, at the same moment, in two separate database sessions.</p>
      <button className="button" disabled={busy} onClick={go}><Users size={20} aria-hidden />Let both book now</button>
      {error && <Note kind="bad">{error}</Note>}
      {race ? (
        <>
          <p><b>Dock {race.dock_code}, {clock(race.start)} to {clock(race.end)}</b></p>
          <div className="versus">
            {race.results.map((r) => (
              <div key={r.user} className={`card ${r.booked ? "" : "dark"}`} data-testid="attempt">
                <h3>{r.user}</h3>
                <p>{r.booked ? <Tag icon={CheckCircle2}>Booked</Tag> : <Tag kind="bad" icon={XCircle}>Refused</Tag>}</p>
                <p>{r.tracking_number}</p>
                {!r.booked && <p>{r.message}</p>}
                <p><small>Session {r.session}, {r.ms} ms{r.code ? `, ${r.code}` : ""}</small></p>
              </div>
            ))}
          </div>
        </>
      ) : <Empty>The answer of the database to each clerk appears here.</Empty>}
    </Card>
  );
}

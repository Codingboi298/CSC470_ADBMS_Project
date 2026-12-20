import { AlertTriangle, CheckCircle2, Clock, FileText, OctagonAlert, Truck, UserRound, Warehouse, XCircle } from "lucide-react";
import { useState } from "react";
import { call, openPage, useApi } from "../api";
import { TemperatureChart, type CurvePoint } from "../charts";
import { CARGO, clock, count, duration, kg, pkr, pkrShort, range, temp, when } from "../format";
import { PakistanMap } from "../map";
import { ActionButton, Card, Choices, Empty, Facts, Field, Figures, many, Note, Pager, SendForm, Show, Shows, Strip, Table, Tag, Title } from "../ui";
import type { Trip } from "./driver";

type Waiting = {
  shipment_id: number; tracking_number: string; company_name: string; from_city: string; to_city: string; cargo_category: string; cargo_weight_kg: number; req_min_temp_c: number; req_max_temp_c: number;
  declared_value_pkr: number; created_at: string; sla_deadline_utc: string; at_dock: string | null;
};
type DriverRow = { driver_id: number; full_name: string; phone: string; city: string; driver_status: string; trip_status: string | null; tracking_number: string | null };
type Board = { waiting: Waiting[]; waiting_total: number; trips: (Trip & { phone: string })[]; drivers: DriverRow[]; trucks: { city: string; free: number; on_road: number; workshop: number }[] };
const HUB_CHOICES = [["", "All hubs"], ["1", "Karachi"], ["2", "Lahore"], ["3", "Islamabad"]] as const;

export function BoardPage() {
  const [hub, setHub] = useState<(typeof HUB_CHOICES)[number][0]>("");
  const [before, setBefore] = useState<number | null>(null);
  const [chosen, setChosen] = useState<Waiting | null>(null);
  const board = useApi<Board>(`/dispatch/board?limit=8${hub && `&hub_id=${hub}`}${before ? `&before=${before}` : ""}`, 4000);
  return (
    <>
      <Title side={<Choices label="Hub" value={hub} options={HUB_CHOICES} onChange={(h) => { setHub(h); setBefore(null); setChosen(null); }} />}>Dispatch board</Title>
      <Show from={board}>
        {(b) => (
          <>
            <div className="wide">
              <Card title="Loads waiting for a truck" side={<b>{count(b.waiting_total)}</b>}>
                <Table
                  rows={b.waiting}
                  rowKey={(s) => s.shipment_id}
                  chosen={(s) => s.shipment_id === chosen?.shipment_id}
                  empty="No load is waiting here."
                  columns={[
                    { head: "Shipment", cell: (s) => <><span className="code">{s.tracking_number}</span><small>{s.company_name}</small></> },
                    { head: "Route", cell: (s) => <>{s.from_city} to {s.to_city}<small>{s.at_dock ? `At dock ${s.at_dock}` : "Not at a dock"}</small></> },
                    { head: "Cargo", cell: (s) => <>{CARGO[s.cargo_category]}, {kg(s.cargo_weight_kg)}<small>{range(s.req_min_temp_c, s.req_max_temp_c)}</small></> },
                    { head: "", cell: (s) => <button className="button plain small" onClick={() => setChosen(s)}>Plan</button>, num: true },
                  ]}
                />
                <Pager older={b.waiting.length === 8 ? () => setBefore(b.waiting.at(-1)!.shipment_id) : undefined} newest={before ? () => setBefore(null) : undefined} />
              </Card>
              {chosen ? (
                <PlanTrip key={chosen.shipment_id} load={chosen} drivers={b.drivers} done={async () => { setChosen(null); await board.refresh(); }} />
              ) : (
                <Card title="Trucks">
                  <Table
                    rows={b.trucks}
                    rowKey={(t) => t.city}
                    empty="No trucks."
                    columns={[
                      { head: "Home hub", cell: (t) => t.city },
                      { head: "Free", cell: (t) => count(t.free), num: true },
                      { head: "On the road", cell: (t) => count(t.on_road), num: true },
                      { head: "Workshop", cell: (t) => count(t.workshop), num: true },
                    ]}
                  />
                  <p>Choose "Plan" next to a load to give it a truck and a driver.</p>
                </Card>
              )}
            </div>
            <Card title="Open trips">
              <Table
                rows={b.trips}
                rowKey={(t) => t.trip_id}
                empty="No trip is planned or on the road."
                columns={[
                  { head: "Shipment", cell: (t) => <><span className="code">{t.tracking_number}</span><small>{t.from_city} to {t.to_city}</small></> },
                  { head: "Driver", cell: (t) => <>{t.driver}<small>{t.phone}</small></> },
                  { head: "Truck", cell: (t) => t.truck },
                  { head: "State", cell: (t) => <TripTag trip={t} /> },
                  { head: "", num: true, cell: (t) => (t.trip_status === "DRIVING" ? <a href="#/live">Follow</a> : <ActionButton plain small work={async () => { await call("POST", `/dispatch/trips/${t.trip_id}/cancel`, { reason: "Cancelled by the dispatcher" }); await board.refresh(); }}>Cancel the plan</ActionButton>) },
                ]}
              />
            </Card>
            <Card title="Drivers">
              <Table
                rows={b.drivers}
                rowKey={(d) => d.driver_id}
                empty="No drivers."
                columns={[
                  { head: "Driver", cell: (d) => <b>{d.full_name}</b> },
                  { head: "Home hub", cell: (d) => d.city },
                  { head: "Phone", cell: (d) => d.phone },
                  { head: "State", cell: (d) => (d.driver_status !== "ACTIVE" ? <Tag icon={XCircle}>On leave</Tag> : d.trip_status ? <Tag icon={Truck}>On {d.tracking_number}</Tag> : <Tag icon={CheckCircle2}>Free</Tag>) },
                ]}
              />
            </Card>
          </>
        )}
      </Show>
      <Shows part="unique partial indexes (Parts 2 and 3)">
        <li>Three unique partial indexes on <code>driver_trips</code> allow one open trip for each driver, truck and load. Two dispatchers can plan at the same moment, and the database still refuses the second.</li>
        <li><code>sp_assign_trip</code> checks that the truck can hold the temperature and the weight. The truck leaves only after the driver has checked it.</li>
        <li>Pages of this list start after the last row seen, so the last page is as fast as the first.</li>
      </Shows>
    </>
  );
}

function TripTag({ trip }: { trip: Trip }) {
  if (trip.trip_status === "ASSIGNED") return <Tag icon={Clock}>Driver must check the truck</Tag>;
  if (trip.trip_status === "READY") return <Tag icon={CheckCircle2}>Truck checked, ready to leave</Tag>;
  if (trip.warning_id) return <Tag kind="warn" icon={AlertTriangle}>Getting too warm</Tag>;
  if (trip.breach_count) return <Tag kind="bad" icon={OctagonAlert}>Limit broken</Tag>;
  return <Tag icon={Truck}>On the road</Tag>;
}

type Candidate = { reefer_id: number; unit_code: string; home_hub: string; min_temp_capability_c: number; max_temp_capability_c: number; payload_capacity_kg: number };

function PlanTrip({ load, drivers, done }: { load: Waiting; drivers: DriverRow[]; done: () => Promise<void> }) {
  const trucks = useApi<Candidate[]>(`/shipments/${load.shipment_id}/trucks?limit=6`);
  const free = drivers.filter((d) => d.driver_status === "ACTIVE" && !d.trip_status).sort((a, b) => Number(b.city === load.from_city) - Number(a.city === load.from_city));
  return (
    <Card title={`Plan ${load.tracking_number}`} side={<button className="link" onClick={done}>Close</button>}>
      <p>{CARGO[load.cargo_category]}, {kg(load.cargo_weight_kg)}, {range(load.req_min_temp_c, load.req_max_temp_c)}. Promised by {when(load.sla_deadline_utc)}.</p>
      <Show from={trucks}>
        {(list) =>
          !list.length ? <Empty>No free truck can carry this load.</Empty> : (
            <SendForm
              button="Assign truck and driver"
              disabled={!free.length}
              send={async (v) => {
                await call("POST", "/dispatch/trips", { shipment_id: load.shipment_id, reefer_id: Number(v.truck), driver_id: Number(v.driver), customs_code: v.customs, total_packages: Number(v.packages) });
                await done();
              }}
            >
              <Field label="Truck" full hint="Only free trucks that fit the cargo. The closest fit comes first.">
                <select name="truck">{list.map((t) => <option key={t.reefer_id} value={t.reefer_id}>{t.unit_code}, {t.home_hub.slice(0, 3)}, {range(t.min_temp_capability_c, t.max_temp_capability_c)}, {kg(t.payload_capacity_kg)}</option>)}</select>
              </Field>
              <Field label="Driver" full>
                <select name="driver">{free.map((d) => <option key={d.driver_id} value={d.driver_id}>{d.full_name}, {d.city}</option>)}</select>
              </Field>
              <Field label="Customs code"><input name="customs" required minLength={3} maxLength={30} defaultValue="PK-3002" /></Field>
              <Field label="Packages"><input name="packages" type="number" min={1} max={100000} required defaultValue={40} /></Field>
            </SendForm>
          )
        }
      </Show>
    </Card>
  );
}

type Report = { report_id: number; kind: string; note: string | null; reported_at: string; driver: string; tracking_number: string };
export type Value = { state: string; shipments: number; value_pkr: number };
type Operations = { trips: (Trip & { phone: string; declared_value_pkr: number })[]; reports: Report[]; value: Value[] };
const REPORT_NAMES: Record<string, string> = { COOLING: "Cooling", BREAKDOWN: "Breakdown", ROAD_CLOSED: "Road closed", OTHER: "Other" };

export function LivePage() {
  const live = useApi<Operations>("/live", 1500);
  const [chosen, setChosen] = useState<number | null>(null);
  return (
    <>
      <Title>Live operations</Title>
      <Show from={live}>
        {(o) => {
          const trip = o.trips.find((t) => t.shipment_id === chosen) ?? o.trips[0];
          const warned = o.trips.filter((t) => t.warning_id);
          const value = (state: string) => o.value.find((v) => v.state === state)!;
          return (
            <>
              <Figures
                items={[
                  { label: "Trucks with a live sensor", value: count(o.trips.length) },
                  { label: "Under early warning", value: pkrShort(value("Under early warning").value_pkr), note: many(value("Under early warning").shipments, "shipment"), strong: warned.length > 0 },
                  { label: "Saved by early action", value: pkrShort(value("Saved by early action").value_pkr), note: many(value("Saved by early action").shipments, "shipment") },
                ]}
              />
              {!o.trips.length ? (
                <Empty>No truck is sending readings. Trips appear here when a driver starts.</Empty>
              ) : (
                <div className="wide">
                  <div className="stack">
                    {trip && <TripPanel key={trip.shipment_id} trip={trip} refresh={live.refresh} />}
                  </div>
                  <div className="stack">
                    <div className="map">
                      <PakistanMap
                        title="Trucks on the road"
                        routes={[[1, 2], [1, 3], [2, 3]]}
                        markers={o.trips.filter((t) => t.live).map((t) => ({ id: t.shipment_id, latitude: t.live!.latitude, longitude: t.live!.longitude, temp_c: t.live!.temp_c, label: t.truck, warn: !!t.warning_id, bad: t.breach_count > 0 }))}
                      />
                    </div>
                    <Card title="Trucks on the road">
                      <Table
                        rows={o.trips}
                        rowKey={(t) => t.shipment_id}
                        chosen={(t) => t.shipment_id === trip?.shipment_id}
                        empty=""
                        columns={[
                          { head: "Truck", cell: (t) => <><button className="link" onClick={() => setChosen(t.shipment_id)}>{t.truck}</button><small>{t.driver}</small></> },
                          { head: "Now", cell: (t) => (t.live ? temp(t.live.temp_c) : "No reading"), num: true },
                          { head: "State", cell: (t) => <TripTag trip={t} /> },
                        ]}
                      />
                    </Card>
                    {o.reports.length > 0 && (
                      <Card title="Reports from drivers">
                        <ul className="stack">{o.reports.map((r) => <li key={r.report_id}><b>{REPORT_NAMES[r.kind]}</b>, {r.driver}, {clock(r.reported_at)}{r.note ? `. ${r.note}` : ""}</li>)}</ul>
                      </Card>
                    )}
                  </div>
                </div>
              )}
            </>
          );
        }}
      </Show>
      <Shows part="early warning and rescue (Parts 2, 4 and 6)">
        <li>The position and temperature are the newest document of each truck in MongoDB. The warning is a row in <code>early_warnings</code> in PostgreSQL, written by the worker.</li>
        <li><code>fn_rescue_options</code> lists docks and trucks that really can be booked, quickest first. "In time" compares the drive with the minutes that are left.</li>
        <li>A rescue is one transaction: the load, both trucks, the warning and the driver's trip change together. The value counts as saved when the cargo arrives without a breach.</li>
      </Shows>
    </>
  );
}

function TripPanel({ trip: t, refresh }: { trip: Operations["trips"][number]; refresh: () => Promise<void> }) {
  const curve = useApi<CurvePoint[]>(`/live/${t.shipment_id}/curve`, 2000);
  const outside = t.live?.minutes_left === 0;
  const trouble = !!t.warning_id || outside;
  return (
    <>
      {trouble && <Rescue trip={t} outside={outside} refresh={refresh} />}
      <Card title={`${t.truck}, ${t.from_city} to ${t.to_city}`} side={<TripTag trip={t} />}>
        {t.live ? (
          <>
            <Strip now={t.live.temp_c} low={t.req_min_temp_c} high={t.req_max_temp_c} />
            <Facts
              items={[
                ["Shipment", t.tracking_number], ["Cargo", `${CARGO[t.cargo_category]}, ${pkr(t.declared_value_pkr)}`], ["Driver", `${t.driver}, ${t.phone}`],
                ["Cooling unit", t.live.cooling === "FAULT" ? "Reports a fault" : t.live.cooling === "OK" ? "Running" : "Unknown"], ["Still to drive", `${count(t.live.km_left)} km, ${duration(t.live.km_left)}`],
              ]}
            />
            {curve.data && <TemperatureChart points={curve.data} low={t.req_min_temp_c} high={t.req_max_temp_c} />}
          </>
        ) : <p>The truck has not sent a reading yet.</p>}
        <div><ActionButton plain small work={() => openPage(`/shipments/${t.shipment_id}/record`)}><FileText size={18} aria-hidden />Compliance record</ActionButton></div>
      </Card>
    </>
  );
}

type Option = { action_type: "DOCK" | "TRUCK"; hub_code: string; dock_id: number | null; reefer_id: number | null; code: string; distance_km: number; minutes_away: number; slot_start: string | null; slot_end: string | null; in_time?: boolean };
type Options = { minutes_left: number | null; options: Option[]; advice: string | null };

function Rescue({ trip: t, outside, refresh }: { trip: Trip; outside: boolean; refresh: () => Promise<void> }) {
  const found = useApi<Options>(`/shipments/${t.shipment_id}/rescue`, 5000);
  const act = (o: Option) => async () => {
    if (o.action_type === "TRUCK") await call("POST", `/shipments/${t.shipment_id}/rescue/truck`, { reefer_id: o.reefer_id, note: null });
    else await call("POST", `/shipments/${t.shipment_id}/rescue/dock`, { dock_id: o.dock_id, start: o.slot_start, end: o.slot_end, note: null });
    await refresh();
  };
  return (
    <Card className="alarm" title={outside ? `${t.truck}: the limit is broken` : `${t.truck}: act before the limit is reached`} side={<AlertTriangle size={30} aria-hidden />}>
      <Show from={found}>
        {(f) => (
          <>
            {f.minutes_left !== null && f.minutes_left > 0 && <p><span className="huge">{Math.floor(f.minutes_left)}</span> minutes left</p>}
            {f.advice && <Note>{f.advice}</Note>}
            <Table
              rows={f.options.slice(0, 6)}
              rowKey={(o) => o.code}
              empty="No dock or truck can take this load now."
              columns={[
                { head: "Option", cell: (o) => <span className="line">{o.action_type === "TRUCK" ? <Truck size={20} aria-hidden /> : <Warehouse size={20} aria-hidden />}<span><b>{o.action_type === "TRUCK" ? "Spare truck" : "Cold dock"} {o.code}</b><small>{o.hub_code.slice(0, 3)}, {count(o.distance_km)} km away</small></span></span> },
                { head: "There in", cell: (o) => duration(o.minutes_away), num: true },
                { head: "", cell: (o) => (o.in_time === undefined ? "" : o.in_time ? <Tag icon={CheckCircle2}>In time</Tag> : <Tag kind="bad" icon={XCircle}>Too late</Tag>) },
                { head: "", cell: (o) => <ActionButton small work={act(o)}>{o.action_type === "TRUCK" ? "Move the load" : "Send it there"}</ActionButton>, num: true },
              ]}
            />
          </>
        )}
      </Show>
      {t.warning_id && (
        <div className="line">
          <UserRound size={20} aria-hidden />
          <span>Did the driver get the cooling to work again?</span>
          <ActionButton plain small work={async () => { await call("POST", `/warnings/${t.warning_id}/close`, { reason: "The driver restarted the cooling unit" }); await refresh(); }}>Close the warning</ActionButton>
        </div>
      )}
    </Card>
  );
}

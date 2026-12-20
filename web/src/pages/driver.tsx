import { AlertTriangle, CheckCircle2, DoorOpen, OctagonAlert } from "lucide-react";
import { useRef, useState, type PointerEvent } from "react";
import { call, useAction, useApi } from "../api";
import { go } from "../app";
import { CARGO, count, duration, kg, range, temp, when } from "../format";
import { ActionButton, Card, Empty, Facts, Field, Note, Show, Shows, Strip, Tag } from "../ui";
import type { Live } from "./customer";

export type Trip = {
  trip_id: number; trip_status: "ASSIGNED" | "READY" | "DRIVING" | "FINISHED"; total_packages: number; driver: string; truck: string; reefer_id: number; shipment_id: number; tracking_number: string;
  cargo_category: string; cargo_weight_kg: number; req_min_temp_c: number; req_max_temp_c: number; from_city: string; to_city: string; road_km: number; warning_id: number | null; breach_count: number;
  live: Live | null; reports: { kind: string; note: string | null; reported_at: string }[];
  rescue: { action_type: string; new_truck: string | null; dock_code: string | null; dock_city: string | null; note: string | null } | null;
  proof: { receiver_name: string; packages_received: number; signed_at: string } | null;
};
const useTrip = (everyMs: number) => useApi<{ trip: Trip | null }>("/driver/trip", everyMs);

function Load({ trip }: { trip: Trip }) {
  return (
    <Card title={`${trip.from_city} to ${trip.to_city}`}>
      <Facts items={[["Truck", trip.truck], ["Shipment", trip.tracking_number], ["Cargo", CARGO[trip.cargo_category]], ["Packages", `${count(trip.total_packages)}, ${kg(trip.cargo_weight_kg)}`], ["Keep it at", range(trip.req_min_temp_c, trip.req_max_temp_c)], ["Road", `${count(trip.road_km)} km`]]} />
    </Card>
  );
}
const NoTrip = () => <Empty>You have no trip now. The dispatcher will send you one.</Empty>;

export function TripPage() {
  const trip = useTrip(4000);
  return (
    <>
      <Show from={trip}>
        {({ trip: t }) =>
          !t ? <NoTrip /> : (
            <>
              <Load trip={t} />
              {t.trip_status === "ASSIGNED" && <CheckForm key={t.trip_id} trip={t} refresh={trip.refresh} />}
              {t.trip_status === "READY" && (
                <Card title="Ready to leave">
                  <p><Tag icon={CheckCircle2}>Truck checked</Tag></p>
                  <ActionButton work={async () => { await call("POST", `/driver/trips/${t.trip_id}/start`); go("driver/road"); }}>Start the trip</ActionButton>
                </Card>
              )}
              {t.trip_status === "DRIVING" && <a className="button big" href="#/driver/road">You are on the road</a>}
              {t.trip_status === "FINISHED" && <Note><b>Trip finished.</b> {t.proof ? `${t.proof.receiver_name} signed on ${when(t.proof.signed_at)}.` : "The shipment was delivered."} Your next trip will appear here.</Note>}
            </>
          )
        }
      </Show>
      <Shows part="status rules and triggers (Part 2)">
        <li>A trip can only go from assigned to checked, driving and finished. The table <code>status_rules</code> and a trigger refuse every other step.</li>
        <li>If a check fails, <code>sp_check_truck</code> sends the truck to the workshop and the load back to the dispatcher, in one transaction.</li>
      </Shows>
    </>
  );
}

const CHECKS = [["cooling_ok", "Cooling runs and holds the temperature"], ["doors_ok", "Doors close and the seals are whole"], ["tyres_ok", "Tyres and brakes are in order"]] as const;

function CheckForm({ trip, refresh }: { trip: Trip; refresh: () => Promise<void> }) {
  const [ok, setOk] = useState<Record<string, boolean>>({});
  const [note, setNote] = useState("");
  const { busy, error, run } = useAction();
  const complete = CHECKS.every(([key]) => ok[key]);
  const send = () => run(async () => {
    await call("POST", `/driver/trips/${trip.trip_id}/check`, { cooling_ok: !!ok.cooling_ok, doors_ok: !!ok.doors_ok, tyres_ok: !!ok.tyres_ok, note: note || null });
    await refresh();
  });
  return (
    <Card title="Check the truck">
      <div>
        {CHECKS.map(([key, text]) => (
          <label key={key} className="check">
            <input type="checkbox" checked={!!ok[key]} onChange={(e) => setOk({ ...ok, [key]: e.target.checked })} />
            {text}
          </label>
        ))}
      </div>
      {complete ? (
        <button className="button big" disabled={busy} onClick={send}>All good</button>
      ) : (
        <>
          <Field label="What is wrong?" hint="Tick what is in order. If something is not, describe it and report the truck."><textarea rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} /></Field>
          <button className="button big plain" disabled={busy || note.trim().length < 3} onClick={send}>Report this truck</button>
        </>
      )}
      {error && <Note kind="bad">{error}</Note>}
    </Card>
  );
}

export function RoadPage() {
  const trip = useTrip(1000);
  return (
    <>
      <Show from={trip}>{({ trip: t }) => (!t || t.trip_status !== "DRIVING" ? <Empty>You are not on the road. Check the truck and start the trip first.</Empty> : <OnTheRoad trip={t} refresh={trip.refresh} />)}</Show>
      <Shows part="a warning before the breach (Parts 2 and 6)">
        <li>Each packet of the sensor goes to MongoDB. The worker looks at the trend and calls <code>sp_raise_warning</code> while the cargo is still within its limits.</li>
        <li>After a rescue, a trigger on <code>rescue_actions</code> moves this trip to the new truck, so the page changes by itself.</li>
        <li>In a demo the trip runs faster than real time.</li>
      </Shows>
    </>
  );
}

const KINDS = [["COOLING", "Cooling"], ["BREAKDOWN", "Breakdown"], ["ROAD_CLOSED", "Road closed"], ["OTHER", "Other"]] as const;

function OnTheRoad({ trip: t, refresh }: { trip: Trip; refresh: () => Promise<void> }) {
  const live = t.live;
  const outside = live !== null && live.minutes_left === 0;
  const warned = t.warning_id !== null && !outside;
  return (
    <>
      {outside ? (
        <Card className="dark"><h2 className="line"><OctagonAlert size={28} aria-hidden />Outside the limits</h2><p>Keep the doors closed. Call the dispatcher now.</p></Card>
      ) : warned ? (
        <Card className="alarm">
          <h2 className="line" role="alert"><AlertTriangle size={28} aria-hidden />The cargo is getting too warm</h2>
          {live?.minutes_left != null && <p><span className="huge">{Math.floor(live.minutes_left)}</span> minutes until the limit</p>}
          <p>Keep the doors closed and drive on slowly. The dispatcher is choosing a spare truck or a cold dock.</p>
        </Card>
      ) : null}
      {t.rescue && !warned && !outside && (
        <Note kind="warn">
          {t.rescue.action_type === "TRUCK" ? <><b>The load is in truck {t.rescue.new_truck} now.</b> Go on to {t.to_city}.</> : <><b>Drive to dock {t.rescue.dock_code} in {t.rescue.dock_city}.</b> The cargo is cooled there.</>}
          {t.rescue.note ? ` ${t.rescue.note}` : ""}
        </Note>
      )}
      <Card title={t.truck} side={live?.door_open ? <Tag kind="warn" icon={DoorOpen}>Door open</Tag> : outside ? <Tag kind="bad" icon={OctagonAlert}>Too warm</Tag> : warned ? <Tag kind="warn" icon={AlertTriangle}>Rising</Tag> : live ? <Tag icon={CheckCircle2}>All good</Tag> : undefined}>
        {live ? (
          <>
            <p className="huge">{temp(live.temp_c)}</p>
            <Strip now={live.temp_c} low={t.req_min_temp_c} high={t.req_max_temp_c} />
            <Facts items={[[`To ${t.to_city}`, live.km_left < 5 ? "You have arrived" : `${count(live.km_left)} km, ${duration(live.km_left)}`], ["Shipment", t.tracking_number]]} />
          </>
        ) : <p>Waiting for the first reading of the sensor.</p>}
      </Card>
      {live && live.km_left < 5 && <a className="button big" href="#/driver/deliver">Hand over the cargo</a>}
      <Card title="Report a problem">
        <div className="line">
          {KINDS.map(([kind, name]) => (
            <ActionButton key={kind} plain small work={async () => { await call("POST", `/driver/trips/${t.trip_id}/report`, { kind }); await refresh(); return `Sent to the dispatcher: ${name.toLowerCase()}.`; }}>{name}</ActionButton>
          ))}
        </div>
      </Card>
    </>
  );
}

export function DeliverPage() {
  const trip = useTrip(3000);
  return (
    <>
      <Show from={trip}>
        {({ trip: t }) =>
          t?.trip_status === "FINISHED" && t.proof ? (
            <Note><b>Delivered.</b> {t.proof.receiver_name} signed for {count(t.proof.packages_received)} packages.</Note>
          ) : !t || t.trip_status !== "DRIVING" ? (
            <Empty>There is nothing to hand over now.</Empty>
          ) : (
            <HandOver trip={t} refresh={trip.refresh} />
          )
        }
      </Show>
      <Shows part="one transaction (Part 4)">
        <li><code>sp_hand_over</code> delivers the shipment, frees the truck, ends the trip and stores the signature. If one step fails, none of them happens.</li>
        <li>The signature is stored as the drawn line in <code>proofs_of_delivery</code>. A check constraint accepts only such a line.</li>
      </Shows>
    </>
  );
}

function HandOver({ trip: t, refresh }: { trip: Trip; refresh: () => Promise<void> }) {
  const [receiver, setReceiver] = useState("");
  const [packages, setPackages] = useState(String(t.total_packages));
  const [note, setNote] = useState("");
  const [signature, setSignature] = useState("");
  const { busy, error, run } = useAction();
  const missing = t.total_packages - Number(packages);
  const far = t.live !== null && t.live.km_left >= 5;
  const send = () => run(async () => {
    await call("POST", `/driver/trips/${t.trip_id}/deliver`, { receiver_name: receiver, packages: Number(packages), signature, note: note || null });
    await refresh();
  });
  return (
    <Card title={`Hand over in ${t.to_city}`}>
      {far && <Note>You are still {count(t.live!.km_left)} km away.</Note>}
      <form onSubmit={(e) => { e.preventDefault(); void send(); }} className="form">
        <Field label="Name of the receiver" full><input value={receiver} onChange={(e) => setReceiver(e.target.value)} required minLength={2} maxLength={80} autoComplete="off" /></Field>
        <Field label="Packages handed over" hint={`${count(t.total_packages)} were loaded`} full><input type="number" min={0} max={t.total_packages} value={packages} onChange={(e) => setPackages(e.target.value)} required /></Field>
        {missing > 0 && <Field label="Why are packages missing?" full><textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} required maxLength={500} /></Field>}
        <div className="full"><b>Signature</b><SignaturePad onChange={setSignature} /></div>
        <button className="button big full" disabled={busy || far || signature.length < 10}>Confirm the delivery</button>
        {error && <div className="full"><Note kind="bad">{error}</Note></div>}
      </form>
    </Card>
  );
}

/** Draws with a finger, a pen or the mouse. The result is one SVG path in a field of 600 by 200. */
function SignaturePad({ onChange }: { onChange: (path: string) => void }) {
  const [path, setPath] = useState("");
  const drawing = useRef(false);
  const at = (event: PointerEvent<SVGSVGElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    const inside = (value: number, most: number) => Math.round(Math.min(Math.max(value, 0), most));
    return `${inside(((event.clientX - box.left) / box.width) * 600, 600)} ${inside(((event.clientY - box.top) / box.height) * 200, 200)}`;
  };
  const add = (text: string) => {
    if (path.length + text.length > 19_000) return;
    setPath(path + text);
    onChange(path + text);
  };
  return (
    <>
      <svg
        className="pad" viewBox="0 0 600 200" role="img" aria-label={path ? "Signature drawn" : "Field for the signature"} data-testid="signature"
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); drawing.current = true; add(`${path ? " " : ""}M ${at(e)}`); }}
        onPointerMove={(e) => drawing.current && add(` L ${at(e)}`)}
        onPointerUp={() => (drawing.current = false)}
        onPointerCancel={() => (drawing.current = false)}
      >
        <line x1={30} x2={570} y1={160} y2={160} stroke="var(--leaf)" strokeWidth={2} />
        <path d={path} fill="none" stroke="var(--pine)" strokeWidth={4} strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <div className="line spread">
        <small>The receiver signs here.</small>
        <button type="button" className="link" onClick={() => { setPath(""); onChange(""); }}>Clear</button>
      </div>
    </>
  );
}

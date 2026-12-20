import { AlertTriangle, CheckCircle2, Truck, Wrench } from "lucide-react";
import { useState } from "react";
import { call, useApi } from "../api";
import { count, day, kg, range, when, words } from "../format";
import { Card, Choices, Empty, Facts, Field, Figures, Pager, SendForm, Show, Shows, Table, Tag, Timeline, Title } from "../ui";

type Unit = {
  reefer_id: number; unit_code: string; unit_type: string; city: string; min_temp_capability_c: number; max_temp_capability_c: number; payload_capacity_kg: number; health_status: string;
  last_calibration_date: string; calibration_due: boolean; reason: string | null; since: string | null;
};
type Fleet = { totals: { trucks: number; free: number; on_road: number; workshop: number; calibration: number }; trucks: Unit[]; calibration_days: number };
type View = "workshop" | "calibration" | "all";

function HealthTag({ status }: { status: string }) {
  return status === "AVAILABLE" ? <Tag icon={CheckCircle2}>Free</Tag> : status === "IN_TRANSIT" ? <Tag icon={Truck}>On the road</Tag> : <Tag kind="warn" icon={Wrench}>In the workshop</Tag>;
}

export function FleetPage() {
  const [view, setView] = useState<View>("workshop");
  const [search, setSearch] = useState("");
  const [after, setAfter] = useState(0);
  const [chosen, setChosen] = useState<number | null>(null);
  const fleet = useApi<Fleet>(`/fleet/trucks?view=${view}&search=${encodeURIComponent(search)}&after=${after}&limit=12`, 8000);
  const restart = () => { setAfter(0); setChosen(null); };
  return (
    <>
      <Title>Trucks</Title>
      <Show from={fleet}>
        {(f) => {
          const unit = f.trucks.find((t) => t.reefer_id === chosen) ?? f.trucks[0];
          return (
            <>
              <Figures
                items={[
                  { label: "In the workshop", value: count(f.totals.workshop), strong: true },
                  { label: "Calibration due", value: count(f.totals.calibration), note: `Older than ${f.calibration_days} days` },
                  { label: "Free", value: count(f.totals.free) },
                  { label: "On the road", value: count(f.totals.on_road) },
                  { label: "All trucks", value: count(f.totals.trucks) },
                ]}
              />
              <div className="line">
                <Choices label="Which trucks" value={view} options={[["workshop", "In the workshop"], ["calibration", "Calibration due"], ["all", "All"]]} onChange={(v) => { setView(v); restart(); }} />
                <form className="line" onSubmit={(e) => { e.preventDefault(); setSearch(String(new FormData(e.currentTarget).get("code")).trim()); restart(); }}>
                  <input name="code" aria-label="Truck number" placeholder="RF-1-0040" maxLength={30} style={{ width: 160, marginTop: 0 }} defaultValue={search} />
                  <button className="button plain small">Find</button>
                </form>
              </div>
              <div className="wide">
                <Card>
                  <Table
                    rows={f.trucks}
                    rowKey={(t) => t.reefer_id}
                    chosen={(t) => t.reefer_id === unit?.reefer_id}
                    empty="No truck matches."
                    columns={[
                      { head: "Truck", cell: (t) => <><button className="link" onClick={() => setChosen(t.reefer_id)}>{t.unit_code}</button><small>{t.city}</small></> },
                      { head: "State", cell: (t) => <HealthTag status={t.health_status} /> },
                      { head: "Why", cell: (t) => (t.reason ? <>{t.reason}<small>{when(t.since)}</small></> : t.health_status === "MAINTENANCE" ? "Was here when the data was loaded" : "–") },
                      { head: "Calibrated", cell: (t) => (t.calibration_due ? <Tag kind="warn" icon={AlertTriangle}>Due: {day(t.last_calibration_date)}</Tag> : day(t.last_calibration_date)) },
                    ]}
                  />
                  <Pager older={f.trucks.length === 12 ? () => { setAfter(after + 12); setChosen(null); } : undefined} newest={after ? restart : undefined} />
                </Card>
                <div className="stack">{unit ? <UnitPanel key={`${unit.reefer_id} ${unit.health_status}`} unit={unit} refresh={fleet.refresh} /> : <Empty>Choose a truck.</Empty>}</div>
              </div>
            </>
          );
        }}
      </Show>
      <Shows part="status rules and triggers (Part 2)">
        <li>After a rescue or a failed check, the database itself sends the truck to the workshop. It cannot be dispatched until <code>sp_return_to_service</code> brings it back with a note on the work.</li>
        <li>Each change comes from the trigger on <code>reefer_units</code>, and the reason is kept in <code>status_audit_log</code>.</li>
      </Shows>
    </>
  );
}

type History = { history: { new_status: string; note: string | null; changed_by: string; changed_at_utc: string }[]; service: { work_done: string; calibrated: boolean; finished_by: string; finished_at: string }[] };

function UnitPanel({ unit: u, refresh }: { unit: Unit; refresh: () => Promise<void> }) {
  const past = useApi<History>(`/fleet/trucks/${u.reefer_id}`);
  return (
    <>
      <Card title={u.unit_code} side={<HealthTag status={u.health_status} />}>
        <Facts items={[["Type", u.unit_type === "REEFER_TRUCK" ? "Refrigerated truck" : "Refrigerated container"], ["Home hub", u.city], ["Can hold", range(u.min_temp_capability_c, u.max_temp_capability_c)], ["Carries", kg(u.payload_capacity_kg)], ["Last calibration", day(u.last_calibration_date)]]} />
      </Card>
      {u.health_status === "IN_TRANSIT" ? null : u.health_status === "AVAILABLE" ? (
        <Card title="Take out of service">
          <SendForm button={<><Wrench size={20} aria-hidden />Send to the workshop</>} send={async (v) => { await call("POST", `/fleet/trucks/${u.reefer_id}/out`, { reason: v.reason }); await refresh(); }}>
            <Field label="Why?" full><textarea name="reason" rows={2} required minLength={5} maxLength={500} /></Field>
          </SendForm>
        </Card>
      ) : (
        <Card title="Return to service">
          <SendForm button={<><CheckCircle2 size={20} aria-hidden />The truck is ready</>} send={async (v) => { await call("POST", `/fleet/trucks/${u.reefer_id}/return`, { work_done: v.work, calibrated: v.calibrated === "on" }); await refresh(); }}>
            <Field label="What was repaired?" full><textarea name="work" rows={2} required minLength={5} maxLength={500} /></Field>
            <label className="tick full"><input type="checkbox" name="calibrated" />The temperature sensor was calibrated today</label>
          </SendForm>
        </Card>
      )}
      <Show from={past}>
        {(p) => (p.history.length + p.service.length > 0 ? (
          <Card title="History">
            <Timeline
              items={[
                ...p.service.map((s) => ({ at: s.finished_at, title: `Workshop: ${s.work_done}`, text: `${s.finished_by}${s.calibrated ? ", sensor calibrated" : ""}` })),
                ...p.history.map((h) => ({ at: h.changed_at_utc, title: h.new_status === "AVAILABLE" ? "Free" : h.new_status === "IN_TRANSIT" ? "On the road" : h.new_status === "MAINTENANCE" ? "To the workshop" : words(h.new_status), text: `${h.changed_by}${h.note ? `. ${h.note}` : ""}` })),
              ].sort((a, b) => b.at.localeCompare(a.at)).map((i) => ({ title: i.title, text: `${when(i.at)}, ${i.text}` }))}
            />
          </Card>
        ) : null)}
      </Show>
    </>
  );
}

import { CheckCircle2, FileText, OctagonAlert, XCircle } from "lucide-react";
import { useState } from "react";
import { call, openPage, useApi } from "../api";
import { TemperatureChart, type CurvePoint } from "../charts";
import { CARGO, count, pkr, range, temp, when, words } from "../format";
import { ActionButton, Card, Choices, Empty, Facts, Field, Note, Pager, SendForm, ShipmentTag, Show, Shows, statusWords, Table, Tag, Timeline, Title } from "../ui";

type Case = {
  last_alert: number; shipment_id: number; tracking_number: string; cargo_category: string; declared_value_pkr: number; shipment_status: string; req_min_temp_c: number; req_max_temp_c: number; company_name: string;
  truck: string | null; alerts: number; severity: string; worst_c: number; detected_at: string; decision: string | null; reason: string | null; corrective_action: string | null; decided_by: string | null; decided_at: string | null;
};
type Cases = { total: { open: number; decided: number }; cases: Case[] };

export function QualityPage() {
  const [state, setState] = useState<"open" | "decided">("open");
  const [cargo, setCargo] = useState("");
  const [before, setBefore] = useState<number | null>(null);
  const [chosen, setChosen] = useState<number | null>(null);
  const list = useApi<Cases>(`/quality/cases?limit=10&state=${state}${cargo && `&cargo=${cargo}`}${before ? `&before=${before}` : ""}`, 5000);
  const restart = () => { setBefore(null); setChosen(null); };
  return (
    <>
      <Title text="Shipments whose temperature limit was broken. A case stays open until someone has decided about the cargo.">Breach cases</Title>
      <Show from={list}>
        {(l) => {
          const picked = l.cases.find((c) => c.shipment_id === chosen) ?? l.cases[0];
          return (
            <>
              <div className="line">
                <Choices label="Cases" value={state} options={[["open", `Open (${count(l.total.open)})`], ["decided", `Decided (${count(l.total.decided)})`]]} onChange={(s) => { setState(s); restart(); }} />
                <select aria-label="Cargo" style={{ width: "auto", marginTop: 0 }} value={cargo} onChange={(e) => { setCargo(e.target.value); restart(); }}>
                  <option value="">All cargo</option>
                  {Object.entries(CARGO).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
                </select>
              </div>
              <div className="wide">
                <Card>
                  <Table
                    rows={l.cases}
                    rowKey={(c) => c.shipment_id}
                    chosen={(c) => c.shipment_id === picked?.shipment_id}
                    empty={state === "open" ? "There is no open case." : "No case has been decided yet."}
                    columns={[
                      { head: "Shipment", cell: (c) => <><button className="link" onClick={() => setChosen(c.shipment_id)}>{c.tracking_number}</button><small>{c.company_name}</small></> },
                      { head: "Cargo", cell: (c) => <>{CARGO[c.cargo_category]}<small>{range(c.req_min_temp_c, c.req_max_temp_c)}</small></> },
                      { head: "At the alert", cell: (c) => <b>{c.worst_c.toFixed(2).replace("-", "−")} °C</b>, num: true },
                      { head: "Severity", cell: (c) => <Tag kind={c.severity === "CRITICAL" ? "bad" : "warn"} icon={OctagonAlert}>{c.severity === "CRITICAL" ? "Critical" : "Warning"}</Tag> },
                      { head: "Found", cell: (c) => when(c.detected_at) },
                    ]}
                  />
                  <Pager older={l.cases.length === 10 ? () => { setBefore(l.cases.at(-1)!.last_alert); setChosen(null); } : undefined} newest={before ? restart : undefined} />
                </Card>
                <div className="stack">{picked ? <CasePanel key={picked.shipment_id} item={picked} refresh={list.refresh} /> : <Empty>Choose a case.</Empty>}</div>
              </div>
            </>
          );
        }}
      </Show>
      <Shows part="triggers and audit trail (Part 2)">
        <li>A trigger on the sensor readings writes the alert and counts the breach on the shipment. Nobody can forget it or skip it.</li>
        <li><code>sp_decide_cargo</code> stores one decision for each shipment, with a reason and a corrective action, and closes all its alerts in the same transaction.</li>
        <li>Every change of a status is written to <code>status_audit_log</code> with the user and the time. The API's database account cannot change or delete those rows.</li>
      </Shows>
    </>
  );
}

function CasePanel({ item: c, refresh }: { item: Case; refresh: () => Promise<void> }) {
  const curve = useApi<CurvePoint[]>(`/live/${c.shipment_id}/curve`);
  const ship = useApi<{ history: { entity: string; new_status: string; note: string | null; changed_by: string; changed_at_utc: string }[] }>(`/shipments/${c.shipment_id}`);
  // The alert holds the first reading outside the limits. The sensor data shows how far it went.
  const over = (value: number) => Math.max(value - c.req_max_temp_c, c.req_min_temp_c - value);
  const worst = (curve.data ?? []).reduce((found, p) => (over(p.temp_c) > over(found) ? p.temp_c : found), c.worst_c);
  const [decision, setDecision] = useState<"RELEASED" | "REJECTED">("REJECTED");
  return (
    <>
      <Card title={c.tracking_number} side={<ShipmentTag status={c.shipment_status} breaches={1} />}>
        <Facts items={[["Cargo", CARGO[c.cargo_category]], ["Value", pkr(c.declared_value_pkr)], ["Allowed", range(c.req_min_temp_c, c.req_max_temp_c)], ["Worst reading", temp(worst)], ["Alerts", count(c.alerts)], ["Truck", c.truck ?? "None"]]} />
        <Show from={curve}>{(points) => (points.length > 1 ? <TemperatureChart points={points} low={c.req_min_temp_c} high={c.req_max_temp_c} narrow /> : <p>The sensor data of this shipment has too few readings for a chart.</p>)}</Show>
        <ActionButton plain small work={() => openPage(`/shipments/${c.shipment_id}/record`)}><FileText size={18} aria-hidden />Compliance record</ActionButton>
      </Card>
      {c.decision ? (
        <Card title="Decision">
          <p>{c.decision === "RELEASED" ? <Tag icon={CheckCircle2}>Released to the customer</Tag> : <Tag kind="bad" icon={XCircle}>Cargo rejected</Tag>}</p>
          <p><b>Reason:</b> {c.reason}</p>
          <p><b>Corrective action:</b> {c.corrective_action}</p>
          <p>{c.decided_by}, {when(c.decided_at)}</p>
        </Card>
      ) : (
        <Card title="Decide about the cargo">
          <Choices label="Decision" value={decision} options={[["REJECTED", "Reject the cargo"], ["RELEASED", "Release the cargo"]]} onChange={setDecision} />
          <SendForm button={decision === "REJECTED" ? "Reject the cargo" : "Release the cargo"} send={async (v) => { await call("POST", `/quality/cases/${c.shipment_id}`, { decision, reason: v.reason, corrective_action: v.action }); await refresh(); }}>
            <Field label="Reason" full><textarea name="reason" rows={2} required minLength={5} maxLength={500} /></Field>
            <Field label="Corrective action" hint="What will stop this from happening again?" full><textarea name="action" rows={2} required minLength={5} maxLength={500} /></Field>
          </SendForm>
        </Card>
      )}
      {ship.data && ship.data.history.length > 0 && (
        <Card title="Audit trail">
          <Timeline items={ship.data.history.map((h) => ({ title: `${h.entity === "shipment" ? "Shipment" : h.entity === "alert" ? "Alert" : h.entity === "dock_reservation" ? "Dock booking" : words(h.entity)}: ${h.entity === "shipment" ? statusWords(h.new_status) : h.new_status.toLowerCase().replaceAll("_", " ")}`, text: `${when(h.changed_at_utc)}, ${h.changed_by}${h.note ? `. ${h.note}` : ""}` }))} />
        </Card>
      )}
      {ship.error && <Note kind="bad">{ship.error.message}</Note>}
    </>
  );
}

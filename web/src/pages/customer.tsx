import { AlertTriangle, CheckCircle2, FileText, OctagonAlert, Plus, XCircle } from "lucide-react";
import { useState } from "react";
import { call, openPage, useApi } from "../api";
import { go } from "../app";
import { TemperatureChart, type CurvePoint } from "../charts";
import { CARGO, count, duration, kg, pkr, range, when } from "../format";
import { PakistanMap } from "../map";
import { ActionButton, Card, Facts, Field, Figures, Note, Pager, SendForm, ShipmentTag, Show, Shows, statusWords, Strip, Table, Tag, Timeline, Title } from "../ui";
import { QuoteFields, QuoteResult, useQuote } from "./public";

type Summary = { company_name: string; credit_limit_pkr: number; owes_pkr: number; shipments: number; on_the_road: number; delivered: number; waiting: number };
type Shipment = {
  shipment_id: number; tracking_number: string; cargo_category: string; cargo_weight_kg: number; declared_value_pkr: number; freight_fee_pkr: number; req_min_temp_c: number; req_max_temp_c: number;
  shipment_status: string; breach_count: number; created_at: string; dispatched_at: string | null; delivered_at: string | null; sla_deadline_utc: string; from_city: string; to_city: string;
  origin_hub_id: number; dest_hub_id: number; truck: string | null; warning_open: boolean | null;
};
export type Live = { temp_c: number; door_open: boolean; humidity_pct: number; at: string; latitude: number; longitude: number; cooling: string | null; minutes_left: number | null; km_left: number };
type Details = Shipment & {
  road_km: number; live: Live | null; curve: CurvePoint[]; history: { new_status: string; note: string | null; changed_at_utc: string }[]; rescues: { action_type: string; decided_at: string; new_truck: string | null }[];
  proof: { receiver_name: string; packages_received: number; signature_path: string; note: string | null; signed_at: string } | null;
  decision: { decision: string; reason: string; decided_at: string } | null; claim: { claim_id: number; amount_pkr: number; claim_status: string; answer: string | null } | null;
};
const creditLeft = (s: Summary) => Math.max(s.credit_limit_pkr - s.owes_pkr, 0);

export function MyShipmentsPage() {
  const summary = useApi<Summary>("/my/summary");
  const [before, setBefore] = useState<number | null>(null);
  const list = useApi<Shipment[]>(`/my/shipments?limit=12${before ? `&before=${before}` : ""}`, 5000);
  return (
    <>
      <Title side={<a className="button" href="#/book"><Plus size={20} aria-hidden />Book a shipment</a>}>My shipments</Title>
      <Show from={summary}>
        {(s) => (
          <Figures
            items={[
              { label: "On the road", value: count(s.on_the_road), strong: true },
              { label: "Waiting for a truck", value: count(s.waiting) },
              { label: "Delivered", value: count(s.delivered) },
              { label: "Credit left", value: pkr(creditLeft(s)), note: `You owe ${pkr(s.owes_pkr)} of ${pkr(s.credit_limit_pkr)}` },
            ]}
          />
        )}
      </Show>
      <Card>
        <Show from={list}>
          {(rows) => (
            <>
              <Table
                rows={rows}
                rowKey={(s) => s.shipment_id}
                empty={<>You have no shipments yet. <a href="#/book">Book your first one.</a></>}
                columns={[
                  { head: "Shipment", cell: (s) => <a className="code" href={`#/my/${s.shipment_id}`}>{s.tracking_number}</a> },
                  { head: "Cargo", cell: (s) => <>{CARGO[s.cargo_category]}<small>{kg(s.cargo_weight_kg)}, {range(s.req_min_temp_c, s.req_max_temp_c)}</small></> },
                  { head: "Route", cell: (s) => `${s.from_city} to ${s.to_city}` },
                  { head: "State", cell: (s) => <ShipmentTag status={s.shipment_status} warning={s.warning_open} breaches={s.breach_count} /> },
                  { head: "Booked", cell: (s) => when(s.created_at) },
                  { head: "Price", cell: (s) => pkr(s.freight_fee_pkr), num: true },
                ]}
              />
              <Pager older={rows.length === 12 ? () => setBefore(rows.at(-1)!.shipment_id) : undefined} newest={before ? () => setBefore(null) : undefined} />
            </>
          )}
        </Show>
      </Card>
      <Shows part="row-level security (Part 2)">
        <li>The API asks PostgreSQL for all shipments, without naming the customer. Policies on 11 tables, such as <code>own_rows</code> on <code>shipments</code>, let the role <code>crlp_portal</code> see only its own rows.</li>
        <li>Sign in as <b>customer2</b> in another tab: the same query gives another list, and the address of this customer's shipment answers "not found".</li>
        <li>The credit comes from the function <code>fn_customer_owes</code>: unpaid bills, plus booked loads that have no bill yet.</li>
      </Shows>
    </>
  );
}

export function BookPage() {
  const summary = useApi<Summary>("/my/summary");
  const quote = useQuote();
  const send = async (values: Record<string, string>) => {
    const made = await call<{ shipment_id: number }>("POST", "/my/shipments", {
      origin_hub_id: Number(values.origin), dest_hub_id: Number(values.dest), cargo_category: values.cargo, weight_kg: Number(values.weight), declared_value_pkr: Number(values.value),
    });
    go(`my/${made.shipment_id}`);
  };
  return (
    <>
      <Title>Book a shipment</Title>
      <div className="wide">
        <Card>
          <SendForm send={send} button="Book this shipment">
            <QuoteFields quote={quote} />
            <Field label="Value of the cargo in PKR" hint="Claims are paid up to this value.">
              <input name="value" type="number" min={1} max={9_999_999_999} step="any" required placeholder="4000000" />
            </Field>
          </SendForm>
        </Card>
        <div className="stack">
          <QuoteResult quote={quote} />
          <Show from={summary}>
            {(s) => <Card title="Your credit"><Facts items={[["Limit", pkr(s.credit_limit_pkr)], ["You owe", pkr(s.owes_pkr)], ["Left", pkr(creditLeft(s))]]} /></Card>}
          </Show>
        </div>
      </div>
      <Shows part="stored procedures and row locks (Parts 2 and 4)">
        <li>One call of <code>sp_customer_book</code> takes the price from <code>rate_card</code>, checks the credit limit and creates the shipment, all in one transaction.</li>
        <li>It locks the customer row first, so two bookings at the same moment cannot both use the last credit. If the limit is reached, the database refuses with CR043.</li>
      </Shows>
    </>
  );
}

export const HISTORY_NAMES: Record<string, string> = { BOOKED: "Booked", DISPATCHED: "Left the hub", IN_TRANSIT: "First sensor reading received", BREACHED: "Temperature limit broken", DELIVERED: "Delivered", CANCELLED: "Cancelled" };

export function MyShipmentPage({ id }: { id: number }) {
  const ship = useApi<Details>(`/my/shipments/${id}`, 2000);
  return (
    <>
      {!ship.data && ship.error && <Title side={<a className="button plain" href="#/my">Back to my shipments</a>}>Shipment</Title>}
      <Show from={ship}>
        {(s) => {
          const moving = ["DISPATCHED", "IN_TRANSIT", "BREACHED"].includes(s.shipment_status);
          const steps = s.history.length ? s.history.map((h) => ({ title: HISTORY_NAMES[h.new_status] ?? statusWords(h.new_status), text: `${when(h.changed_at_utc)}${h.note ? `. ${h.note}` : ""}` })) : [{ title: "Booked", text: when(s.created_at) }];
          const rescues = s.rescues.map((r) => ({ title: r.action_type === "TRUCK" ? `Moved to a spare truck, ${r.new_truck}` : "Sent to a cold dock", text: `${when(r.decided_at)}, before the limit was reached` }));
          if (!s.history.length && s.dispatched_at) steps.push({ title: "Left the hub", text: when(s.dispatched_at) });
          if (!s.history.length && s.delivered_at) steps.push({ title: "Delivered", text: when(s.delivered_at) });
          const delivered = steps.findIndex((step) => step.title === "Delivered");
          const all = delivered < 0 ? [...steps, ...rescues] : [...steps.slice(0, delivered), ...rescues, ...steps.slice(delivered)];
          return (
            <>
              <Title text={`${CARGO[s.cargo_category]}, ${kg(s.cargo_weight_kg)}, from ${s.from_city} to ${s.to_city}`} side={<ShipmentTag status={s.shipment_status} warning={s.warning_open} breaches={s.breach_count} />}>
                {s.tracking_number}
              </Title>
              {s.warning_open && <Note kind="warn"><b>The cargo is getting too warm.</b> It is still within its limits. Our dispatcher has been warned and is choosing a spare truck or a cold dock.</Note>}
              {s.breach_count > 0 && <Note kind="bad"><b>The temperature limit was broken.</b> {s.decision ? `Our quality officer has ${s.decision.decision === "RELEASED" ? "released" : "rejected"} the cargo: ${s.decision.reason}` : "Our quality officer will decide about the cargo."}</Note>}
              <div className="wide">
                <div className="stack">
                  <Card title="Temperature" side={s.live && <Tag kind={s.live.minutes_left === 0 ? "bad" : s.warning_open ? "warn" : "calm"} icon={s.live.minutes_left === 0 ? OctagonAlert : s.warning_open ? AlertTriangle : CheckCircle2}>{s.live.minutes_left === 0 ? "Outside its limits" : s.warning_open ? "Rising" : "Within its limits"}</Tag>}>
                    {s.live ? (
                      <>
                        <Strip now={s.live.temp_c} low={s.req_min_temp_c} high={s.req_max_temp_c} />
                        <TemperatureChart points={s.curve} low={s.req_min_temp_c} high={s.req_max_temp_c} />
                      </>
                    ) : (
                      <p>{moving ? "The truck has not sent a reading yet." : s.shipment_status === "BOOKED" ? "Readings start when the truck leaves." : "There are no sensor readings for this shipment."}</p>
                    )}
                  </Card>
                  <Card title="What happened"><Timeline items={all} /></Card>
                </div>
                <div className="stack">
                  <div className="map">
                    <PakistanMap
                      title={`Route from ${s.from_city} to ${s.to_city}`}
                      routes={[[s.origin_hub_id, s.dest_hub_id]]}
                      trail={s.curve}
                      markers={moving && s.live ? [{ id: s.shipment_id, latitude: s.live.latitude, longitude: s.live.longitude, temp_c: s.live.temp_c, label: s.truck ?? "Truck", warn: !!s.warning_open, bad: s.breach_count > 0 }] : []}
                    />
                  </div>
                  <Card>
                    <Facts
                      items={[
                        ...(moving && s.live ? ([["Arrives in", s.live.km_left < 5 ? "Arriving now" : `about ${duration(s.live.km_left)}`], ["Still to drive", `${count(s.live.km_left)} of ${count(s.road_km)} km`]] as [string, string][]) : []),
                        ["Promised by", when(s.sla_deadline_utc)], ["Allowed temperature", range(s.req_min_temp_c, s.req_max_temp_c)], ["Value of the cargo", pkr(s.declared_value_pkr)], ["Price", pkr(s.freight_fee_pkr)],
                      ]}
                    />
                  </Card>
                  {s.proof && (
                    <Card title="Signed for">
                      <svg className="proof" viewBox="0 0 600 200" role="img" aria-label="Signature of the receiver"><path d={s.proof.signature_path} fill="none" stroke="var(--pine)" strokeWidth={4} /></svg>
                      <p>{s.proof.receiver_name}, {count(s.proof.packages_received)} packages, {when(s.proof.signed_at)}{s.proof.note ? `. ${s.proof.note}` : ""}</p>
                    </Card>
                  )}
                  {s.live && (
                    <Card title="Certificate">
                      <p>Every temperature, warning and decision of this trip on one page to print.</p>
                      <div className="stack">
                        <ActionButton work={() => openPage(`/my/shipments/${s.shipment_id}/record`)}><FileText size={20} aria-hidden />Open the certificate</ActionButton>
                      </div>
                    </Card>
                  )}
                  {s.claim && <Card title="Your claim"><p><ClaimTag status={s.claim.claim_status} /> {pkr(s.claim.amount_pkr)}</p>{s.claim.answer && <p>{s.claim.answer}</p>}</Card>}
                </div>
              </div>
            </>
          );
        }}
      </Show>
      <Shows part="two databases on one page (Parts 2 and 6)">
        <li>The shipment, its history and the signature come from PostgreSQL. The temperatures come from the MongoDB collection <code>sensor_logs</code>, through the index on shipment and time.</li>
        <li>The readings are only fetched after PostgreSQL has confirmed that this shipment belongs to this customer.</li>
      </Shows>
    </>
  );
}

export function ClaimTag({ status }: { status: string }) {
  return status === "APPROVED" ? <Tag icon={CheckCircle2}>Approved</Tag> : status === "REJECTED" ? <Tag kind="bad" icon={XCircle}>Rejected</Tag> : <Tag kind="warn" icon={AlertTriangle}>Waiting for an answer</Tag>;
}

type Bill = { manifest_id: number; shipment_id: number; tracking_number: string; billing_amount_pkr: number; issued_at: string; bill_status: string; received_at: string | null };
type Claims = {
  claims: { claim_id: number; shipment_id: number; tracking_number: string; amount_pkr: number; reason: string; claim_status: string; answer: string | null; submitted_at: string }[];
  can_claim: { shipment_id: number; tracking_number: string; declared_value_pkr: number; breach_count: number }[];
};
export function BillTag({ status }: { status: string }) {
  return status === "PAID" ? <Tag icon={CheckCircle2}>Paid</Tag> : status === "REFUNDED" ? <Tag icon={CheckCircle2}>Refunded</Tag> : <Tag kind="warn" icon={AlertTriangle}>Not paid</Tag>;
}

export function InvoicesPage() {
  const [before, setBefore] = useState<number | null>(null);
  const bills = useApi<Bill[]>(`/my/bills?limit=10${before ? `&before=${before}` : ""}`);
  const claims = useApi<Claims>("/my/claims");
  return (
    <>
      <Title>Invoices and claims</Title>
      <Card title="Invoices">
        <Show from={bills}>
          {(rows) => (
            <>
              <Table
                rows={rows}
                rowKey={(b) => b.manifest_id}
                empty="You have no invoices yet. One is made when a truck leaves with your cargo."
                columns={[
                  { head: "Invoice", cell: (b) => <span className="code">{b.manifest_id}</span> },
                  { head: "Shipment", cell: (b) => <a href={`#/my/${b.shipment_id}`}>{b.tracking_number}</a> },
                  { head: "Date", cell: (b) => when(b.issued_at) },
                  { head: "State", cell: (b) => <BillTag status={b.bill_status} /> },
                  { head: "Amount", cell: (b) => pkr(b.billing_amount_pkr), num: true },
                ]}
              />
              <Pager older={rows.length === 10 ? () => setBefore(rows.at(-1)!.manifest_id) : undefined} newest={before ? () => setBefore(null) : undefined} />
            </>
          )}
        </Show>
      </Card>
      <Show from={claims}>
        {(c) => (
          <div className="wide">
            <Card title="Claims">
              <Table
                rows={c.claims}
                rowKey={(k) => k.claim_id}
                empty="You have not made a claim."
                columns={[
                  { head: "Shipment", cell: (k) => <a href={`#/my/${k.shipment_id}`}>{k.tracking_number}</a> },
                  { head: "Reason", cell: (k) => <>{k.reason}{k.answer && <small>Our answer: {k.answer}</small>}</> },
                  { head: "State", cell: (k) => <ClaimTag status={k.claim_status} /> },
                  { head: "Amount", cell: (k) => pkr(k.amount_pkr), num: true },
                ]}
              />
            </Card>
            <Card title="Make a claim">
              <SendForm
                button="Send the claim"
                disabled={!c.can_claim.length}
                send={async (v) => {
                  await call("POST", "/my/claims", { shipment_id: Number(v.shipment), amount_pkr: Number(v.amount), reason: v.reason });
                  await claims.refresh();
                  return "Your claim was sent. The answer will appear here.";
                }}
              >
                <Field label="Shipment" full hint="Delivered shipments. Those with a broken limit come first.">
                  <select name="shipment" required>
                    {c.can_claim.map((s) => <option key={s.shipment_id} value={s.shipment_id}>{s.tracking_number}{s.breach_count ? ", limit broken" : ""}</option>)}
                  </select>
                </Field>
                <Field label="Amount in PKR" full><input name="amount" type="number" min={1} step="any" required /></Field>
                <Field label="What happened to the cargo?" full><textarea name="reason" rows={3} required maxLength={500} /></Field>
              </SendForm>
            </Card>
          </div>
        )}
      </Show>
      <Shows part="constraints and business rules (Part 2)">
        <li>The procedure <code>sp_submit_claim</code> only accepts a delivered shipment of this customer, up to its declared value. A unique constraint allows one claim for each shipment.</li>
        <li>A bill never changes after it is written, because the hubs hold copies of it. Paying adds a row to <code>bill_payments</code>, and the view <code>vw_bills</code> joins the two.</li>
      </Shows>
    </>
  );
}

import { useState } from "react";
import { readSession, useApi } from "../api";
import { Bars, Columns } from "../charts";
import { CARGO, count, day, month, pkr, pkrShort, range, when, words } from "../format";
import { Card, Choices, Figures, many, Show, Shows, Table, Title } from "../ui";
import type { Value } from "./dispatch";

type Month = { month: string; shipments: number; revenue_pkr: number; delivered: number; on_time: number; breached: number };
const share = (part: number, whole: number) => (whole ? (100 * part) / whole : 0);
const pct = (value: number) => `${value.toFixed(1)}%`;
const total = (rows: Month[], key: Exclude<keyof Month, "month">) => rows.reduce((sum, r) => sum + Number(r[key]), 0);
const millions = (value: number) => `${(value / 1e6).toLocaleString("en-US", { maximumFractionDigits: 0 })} M`;

type HubData = {
  hub: { hub_id: number; city: string; hub_name: string }; months: Month[]; others: { city: string; on_time_pct: number; breach_pct: number }[];
  docks: { zone: string; temp_zone_min_c: number; temp_zone_max_c: number; docks: number; working: number; hours_booked: number; bookings: number }[]; booked_period: { first: string; last: string };
};
const HUBS = [["1", "Karachi"], ["2", "Lahore"], ["3", "Islamabad"]] as const;

export function HubPerformancePage() {
  const [hub, setHub] = useState<(typeof HUBS)[number][0]>("1");
  const [measure, setMeasure] = useState<"on_time" | "breached">("on_time");
  const admin = readSession()?.hub_id === null; // a hub manager sees the own hub
  const data = useApi<HubData>(`/manager/hub?hub_id=${hub}`);
  return (
    <>
      <Title side={admin && <Choices label="Hub" value={hub} options={HUBS} onChange={setHub} />}>Hub performance{data.data ? `, ${data.data.hub.city}` : ""}</Title>
      <Show from={data}>
        {(d) => (
          <>
            <Figures
              items={[
                { label: "Delivered on time", value: pct(share(total(d.months, "on_time"), total(d.months, "delivered"))), note: `${count(total(d.months, "delivered"))} deliveries`, strong: true },
                { label: "With a broken limit", value: pct(share(total(d.months, "breached"), total(d.months, "shipments"))), note: many(total(d.months, "breached"), "shipment") },
                { label: "Shipments from here", value: count(total(d.months, "shipments")) },
                { label: "Revenue from here", value: pkrShort(total(d.months, "revenue_pkr")) },
              ]}
            />
            <div className="wide">
              <Card title="Month by month" side={<Choices label="Measure" value={measure} options={[["on_time", "On time"], ["breached", "Broken limits"]]} onChange={setMeasure} />}>
                <Columns
                  label={measure === "on_time" ? "Deliveries on time" : "Shipments with a broken limit"}
                  rows={d.months.map((m) => { const value = measure === "on_time" ? share(m.on_time, m.delivered) : share(m.breached, m.shipments); return { name: month(m.month), value, text: pct(value) }; })}
                />
                <p>{measure === "on_time" ? "Share of the deliveries that arrived before the promised time." : "Share of the shipments whose temperature limit was broken."}</p>
              </Card>
              <Card title="Compared with the other hubs">
                <Table
                  rows={d.others}
                  rowKey={(o) => o.city}
                  chosen={(o) => o.city === d.hub.city}
                  empty="No data."
                  columns={[{ head: "Hub", cell: (o) => o.city }, { head: "On time", cell: (o) => pct(o.on_time_pct), num: true }, { head: "Broken limits", cell: (o) => pct(o.breach_pct), num: true }]}
                />
              </Card>
            </div>
            <Card title="Use of the docks">
              <Table
                rows={d.docks}
                rowKey={(z) => z.zone}
                empty="No docks."
                columns={[
                  { head: "Zone", cell: (z) => <b>{z.zone}</b> },
                  { head: "Holds", cell: (z) => range(z.temp_zone_min_c, z.temp_zone_max_c) },
                  { head: "Docks that work", cell: (z) => `${z.working} of ${z.docks}`, num: true },
                  { head: "Bookings", cell: (z) => count(z.bookings), num: true },
                  { head: "Hours booked", cell: (z) => count(z.hours_booked), num: true },
                  { head: "Hours for each dock", cell: (z) => count(z.hours_booked / z.docks), num: true },
                ]}
              />
              {d.booked_period.first && <p>Bookings from {day(d.booked_period.first)} to {day(d.booked_period.last)}.</p>}
            </Card>
          </>
        )}
      </Show>
      <Shows part="aggregation (Part 2)">
        <li>The months come from the view <code>vw_company_months</code>, which counts with <code>FILTER</code> in one pass over 110,000 shipments. Cancelled shipments are left out.</li>
        <li>This hub also keeps these shipments in its own database. They are its fragment of the table (Part 5).</li>
      </Shows>
    </>
  );
}

type Saved = { shipment_id: number; tracking_number: string; cargo_category: string; declared_value_pkr: number; company_name: string; delivered_at: string; how: string };
type Overview = { months: Month[]; value: Value[]; saved: Saved[] };

export function OverviewPage() {
  const data = useApi<Overview>("/executive/overview", 8000);
  return (
    <>
      <Title>Company overview</Title>
      <Show from={data}>
        {(d) => {
          const value = (state: string) => d.value.find((v) => v.state === state)!;
          const saved = value("Saved by early action");
          return (
            <>
              <Figures
                items={[
                  { label: "Cargo saved by early action", value: pkrShort(saved.value_pkr), note: many(saved.shipments, "shipment"), strong: true },
                  { label: "Revenue", value: pkrShort(total(d.months, "revenue_pkr")), note: many(total(d.months, "shipments"), "shipment") },
                  { label: "Delivered on time", value: pct(share(total(d.months, "on_time"), total(d.months, "delivered"))) },
                  { label: "With a broken limit", value: pct(share(total(d.months, "breached"), total(d.months, "shipments"))) },
                ]}
              />
              <div className="wide">
                <Card title="Revenue by month, in million PKR">
                  <Columns label="Revenue in million PKR" rows={d.months.map((m) => ({ name: month(m.month), value: m.revenue_pkr, text: millions(m.revenue_pkr) }))} />
                </Card>
                <Card title="Value on the road">
                  <Bars label="Value on the road" rows={["Under early warning", "Under alert"].map((s) => ({ name: <>{s === "Under alert" ? "Limit broken" : "Under early warning"}<small>{many(value(s).shipments, "shipment")}</small></>, value: value(s).value_pkr, text: pkrShort(value(s).value_pkr), strong: s === "Under alert" }))} />
                  <p>Declared value of the cargo that is on the road now and has an open warning or alert.</p>
                </Card>
              </div>
              <Card title="Cargo that was saved">
                <Table
                  rows={d.saved}
                  rowKey={(s) => s.shipment_id}
                  empty="Nothing yet. A shipment is counted here when staff acted on a warning and the cargo arrived without a breach."
                  columns={[
                    { head: "Shipment", cell: (s) => <><span className="code">{s.tracking_number}</span><small>{s.company_name}</small></> },
                    { head: "Cargo", cell: (s) => CARGO[s.cargo_category] },
                    { head: "How", cell: (s) => s.how },
                    { head: "Delivered", cell: (s) => when(s.delivered_at) },
                    { head: "Value", cell: (s) => pkr(s.declared_value_pkr), num: true },
                  ]}
                />
              </Card>
            </>
          );
        }}
      </Show>
      <Shows part="views for decisions (Part 2)">
        <li>The view <code>vw_value_at_risk</code> counts a load as saved only if staff acted on an early warning and it was delivered without any breach.</li>
        <li>Revenue is the sum of the freight prices. Costs are not part of this project, so no profit is shown.</li>
      </Shows>
    </>
  );
}

type RouteData = {
  routes: { from_city: string; to_city: string; shipments: number; revenue_pkr: number; on_time_pct: number; breach_pct: number }[];
  customers: { company_name: string; customer_tier: string; shipments: number; revenue_pkr: number; place: number; share_pct: number }[];
};
export function RoutesPage() {
  const data = useApi<RouteData>("/executive/routes");
  return (
    <>
      <Title>Routes and top customers</Title>
      <Show from={data}>
        {(d) => (
          <>
            <Card title="Routes by revenue">
              <Table
                rows={d.routes}
                rowKey={(r) => r.from_city + r.to_city}
                empty="No routes."
                columns={[
                  { head: "Route", cell: (r) => <b>{r.from_city} to {r.to_city}</b> },
                  { head: "Shipments", cell: (r) => count(r.shipments), num: true },
                  { head: "Revenue", cell: (r) => pkrShort(r.revenue_pkr), num: true },
                  { head: "On time", cell: (r) => pct(r.on_time_pct), num: true },
                  { head: "Broken limits", cell: (r) => pct(r.breach_pct), num: true },
                ]}
              />
            </Card>
            <Card title="Ten largest customers">
              <Table
                rows={d.customers}
                rowKey={(c) => c.company_name}
                empty="No customers."
                columns={[
                  { head: "Place", cell: (c) => <b>{c.place}</b> },
                  { head: "Customer", cell: (c) => <><b>{c.company_name}</b><small>{words(c.customer_tier)}</small></> },
                  { head: "Shipments", cell: (c) => count(c.shipments), num: true },
                  { head: "Revenue", cell: (c) => pkr(c.revenue_pkr), num: true },
                  { head: "Share of all revenue", cell: (c) => `${c.share_pct.toFixed(2)}%`, num: true },
                ]}
              />
            </Card>
          </>
        )}
      </Show>
      <Shows part="window functions (Part 2)">
        <li>The place of a customer comes from <code>rank() OVER (ORDER BY …)</code> and the share from <code>sum() OVER ()</code>, in one query.</li>
        <li>The routes come from the view <code>vw_routes</code>, which joins the table <code>hubs</code> twice.</li>
      </Shows>
    </>
  );
}

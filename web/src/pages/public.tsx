import { ArrowRight, BellRing, FileCheck2, ThermometerSnowflake } from "lucide-react";
import { useEffect, useState } from "react";
import { useApi } from "../api";
import { go } from "../app";
import { CARGO, count, pkr, range, when } from "../format";
import { PakistanMap } from "../map";
import { Card, Facts, Field, Problem, ShipmentTag, Show, Shows, Table, Timeline, Title, Wait } from "../ui";

type Network = {
  hubs: { hub_id: number; hub_name: string; city: string }[];
  cargo: { cargo_category: string; min_temp_c: number; max_temp_c: number }[];
  rates: { origin_hub_id: number; dest_hub_id: number; cargo_category: string; road_km: number; promise_hours: number }[];
};
type Price = { fee_pkr: number; road_km: number; promise_hours: number; min_temp_c: number; max_temp_c: number };

export function HomePage() {
  const network = useApi<Network>("/public/network");
  return (
    <>
      <section className="hero dark">
        <div>
          <h1>Cold cargo, watched every minute</h1>
          <p>Vaccines, medicine, dairy, meat and fruit between Karachi, Lahore and Islamabad. Sensors report from the road, and our staff act before the cargo gets too warm.</p>
          <div className="line">
            <a className="button" href="#/quote">Get a price <ArrowRight size={20} aria-hidden /></a>
            <a className="button plain" href="#/signin">Sign in</a>
          </div>
        </div>
        <figure><PakistanMap title="Our routes between Karachi, Lahore and Islamabad" routes={[[1, 2], [1, 3], [2, 3]]} /></figure>
      </section>
      <main className="center">
        <Card title="Where is my shipment?"><TrackForm /></Card>
        <Show from={network}>
          {(n) => (
            <div className="wide">
              <Card title="What we carry">
                <Table
                  rows={n.cargo}
                  rowKey={(c) => c.cargo_category}
                  empty="No cargo types."
                  columns={[
                    { head: "Cargo", cell: (c) => <b>{CARGO[c.cargo_category]}</b> },
                    { head: "Kept at", cell: (c) => range(c.min_temp_c, c.max_temp_c) },
                  ]}
                />
              </Card>
              <Card title="Where we drive">
                <Table
                  rows={n.rates.filter((r) => r.cargo_category === "PHARMA" && r.origin_hub_id < r.dest_hub_id)}
                  rowKey={(r) => `${r.origin_hub_id}-${r.dest_hub_id}`}
                  empty="No routes."
                  columns={[
                    { head: "Route", cell: (r) => `${n.hubs.find((h) => h.hub_id === r.origin_hub_id)!.city} and ${n.hubs.find((h) => h.hub_id === r.dest_hub_id)!.city}` },
                    { head: "Road", cell: (r) => `${count(r.road_km)} km`, num: true },
                    { head: "Delivered within", cell: (r) => `${r.promise_hours} hours`, num: true },
                  ]}
                />
              </Card>
            </div>
          )}
        </Show>
        <div className="row">
          {([
            [ThermometerSnowflake, "Measured on the road", "A sensor in each truck sends the temperature, the position and the state of the door."],
            [BellRing, "Warned before it is too late", "When the temperature starts to climb, we know how many minutes are left, and which spare truck or cold dock can be reached in time."],
            [FileCheck2, "Proven at the end", "With the delivery you get a certificate with every temperature and every decision."],
          ] as const).map(([Icon, title, text]) => (
            <div key={title}>
              <Icon size={34} aria-hidden />
              <h2>{title}</h2>
              <p>{text}</p>
            </div>
          ))}
        </div>
        <Shows part="public data only (Part 2)">
          <li>Hubs, temperature ranges and routes are read from the tables <code>hubs</code>, <code>cargo_rules</code>, <code>routes</code> and <code>rate_card</code>. Nothing on this page is typed in by hand.</li>
          <li>This is a student project. The company, its customers, drivers and prices are sample data.</li>
        </Shows>
      </main>
    </>
  );
}

/** What is chosen in a quote form, and the price the database gives for it. */
export function useQuote() {
  const network = useApi<Network>("/public/network");
  const [chosen, setChosen] = useState({ origin: "1", dest: "2", cargo: "VACCINE", weight: "5000" });
  const [settled, setSettled] = useState(chosen);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(chosen), 300); // not one request for every key
    return () => clearTimeout(timer);
  }, [chosen]);
  const weight = Number(settled.weight);
  const complete = settled.origin !== settled.dest && weight > 0 && weight <= 25_000;
  const price = useApi<Price>(complete ? `/public/quote?origin=${settled.origin}&dest=${settled.dest}&cargo=${settled.cargo}&weight_kg=${weight}` : null);
  return { network, chosen, setChosen, price, complete };
}
type Quote = ReturnType<typeof useQuote>;

export function QuoteFields({ quote }: { quote: Quote }) {
  const { network, chosen, setChosen } = quote;
  const set = (key: keyof typeof chosen) => (event: { target: { value: string } }) => setChosen({ ...chosen, [key]: event.target.value });
  const hubs = network.data?.hubs ?? [];
  if (!network.data) return network.error ? <div className="full"><Problem error={network.error} again={network.refresh} /></div> : <Wait />;
  return (
    <>
      <Field label="From"><select name="origin" value={chosen.origin} onChange={set("origin")}>{hubs.map((h) => <option key={h.hub_id} value={h.hub_id}>{h.city}</option>)}</select></Field>
      <Field label="To"><select name="dest" value={chosen.dest} onChange={set("dest")}>{hubs.map((h) => <option key={h.hub_id} value={h.hub_id}>{h.city}</option>)}</select></Field>
      <Field label="Cargo"><select name="cargo" value={chosen.cargo} onChange={set("cargo")}>{network.data.cargo.map((c) => <option key={c.cargo_category} value={c.cargo_category}>{CARGO[c.cargo_category]}</option>)}</select></Field>
      <Field label="Weight in kg" hint="Up to 25,000 kg"><input name="weight" type="number" min={1} max={25000} step="any" required value={chosen.weight} onChange={set("weight")} /></Field>
    </>
  );
}

export function QuoteResult({ quote }: { quote: Quote }) {
  const { price, complete, chosen } = quote;
  return (
    <Card className="dark" title="Your price">
      {!complete ? (
        <p>{chosen.origin === chosen.dest ? "Choose two different cities." : "Enter a weight between 1 and 25,000 kg."}</p>
      ) : (
        <Show from={price}>
          {(p) => (
            <>
              <p className="huge" style={{ fontSize: 58 }}>{pkr(p.fee_pkr)}</p>
              <Facts items={[["Delivered within", `${p.promise_hours} hours`], ["Kept at", range(p.min_temp_c, p.max_temp_c)], ["Road", `${count(p.road_km)} km`]]} />
            </>
          )}
        </Show>
      )}
    </Card>
  );
}

export function QuotePage() {
  const quote = useQuote();
  return (
    <div className="stack">
      <Title>Get a price</Title>
      <div className="wide">
        <Card><form className="form" onSubmit={(e) => e.preventDefault()}><QuoteFields quote={quote} /></form></Card>
        <QuoteResult quote={quote} />
      </div>
      <a className="button" href="#/book">Book as a customer <ArrowRight size={20} aria-hidden /></a>
      <Shows part="a function as the single source (Part 2)">
        <li>The price comes from the function <code>fn_quote</code>: a base fee plus a fee per kilogram from the table <code>rate_card</code>. Booking uses the same function, so both always agree.</li>
        <li>The prices are sample data.</li>
      </Shows>
    </div>
  );
}

function TrackForm({ value = "" }: { value?: string }) {
  return (
    <form className="line" onSubmit={(e) => { e.preventDefault(); go(`track/${encodeURIComponent(String(new FormData(e.currentTarget).get("number")).trim())}`); }}>
      <div style={{ flex: "1 1 260px" }}>
        <Field label="Tracking number"><input name="number" required maxLength={32} placeholder="CRLP-9-0000001" defaultValue={value} /></Field>
      </div>
      <button className="button" style={{ alignSelf: "end", minHeight: 46 }}>Track</button>
    </form>
  );
}

type Tracked = { tracking_number: string; status: string; from_city: string; to_city: string; created_at: string; dispatched_at: string | null; delivered_at: string | null; promised_by: string };
export function TrackPage({ number }: { number?: string }) {
  const found = useApi<Tracked>(number ? `/track/${number}` : null, 5000);
  return (
    <div className="stack">
      <Title>Track a shipment</Title>
      <Card><TrackForm key={number} value={number ? decodeURIComponent(number) : ""} /></Card>
      {number && (
        <Show from={found}>
          {(s) => (
            <Card title={s.tracking_number} side={<ShipmentTag status={s.status} />}>
              <p>{s.from_city} to {s.to_city}. Promised by {when(s.promised_by)}.</p>
              <Timeline
                items={[
                  { title: "Booked", text: when(s.created_at) },
                  { title: "Left the hub", text: s.dispatched_at ? when(s.dispatched_at) : "Not yet", open: !s.dispatched_at },
                  s.status === "CANCELLED" ? { title: "Cancelled" } : { title: "Delivered", text: s.delivered_at ? when(s.delivered_at) : "Not yet", open: !s.delivered_at },
                ]}
              />
            </Card>
          )}
        </Show>
      )}
      <Shows part="a unique index (Part 3)">
        <li>The number is found through the unique B+ tree index <code>uq_shipments_tracking</code>, without reading the other shipments.</li>
        <li>Without a sign-in, only the state, the cities and the times are shown: no customer, cargo or value.</li>
      </Shows>
    </div>
  );
}

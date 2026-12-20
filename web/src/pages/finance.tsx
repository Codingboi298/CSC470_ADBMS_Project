import { AlertTriangle, CheckCircle2, OctagonAlert } from "lucide-react";
import { useState } from "react";
import { call, useApi } from "../api";
import { CARGO, count, pkr, pkrShort, when } from "../format";
import { Card, Choices, Empty, Facts, Field, Figures, many, Pager, SendForm, Show, Shows, Table, Tag, Title } from "../ui";
import { BillTag, ClaimTag } from "./customer";

type Totals = { bills: { bill_status: string; bills: number; amount_pkr: number }[]; claims: { claim_status: string; claims: number; amount_pkr: number }[] };
type Bill = { manifest_id: number; tracking_number: string; company_name: string; billing_amount_pkr: number; issued_at: string; bill_status: string; reference: string | null; received_at: string | null };
type Credit = { customer_id: number; company_name: string; credit_limit_pkr: number; owes_pkr: number; used_pct: number; over_limit: number };
type Claim = {
  claim_id: number; tracking_number: string; company_name: string; cargo_category: string; declared_value_pkr: number; amount_pkr: number; reason: string; claim_status: string; answer: string | null; submitted_at: string;
  breach_count: number; decision: string | null; quality_reason: string | null;
};
type Tab = "bills" | "credit" | "claims";

export function FinancePage() {
  const [tab, setTab] = useState<Tab>("bills");
  const totals = useApi<Totals>("/finance/summary", 8000);
  return (
    <>
      <Title>Bills and claims</Title>
      <Show from={totals}>
        {(t) => {
          const bill = (status: string) => t.bills.find((b) => b.bill_status === status);
          const waiting = t.claims.find((c) => c.claim_status === "SUBMITTED");
          return (
            <Figures
              items={[
                { label: "Not paid yet", value: pkrShort(bill("UNPAID")?.amount_pkr ?? 0), note: many(bill("UNPAID")?.bills ?? 0, "bill"), strong: true },
                { label: "Paid", value: pkrShort(bill("PAID")?.amount_pkr ?? 0), note: many(bill("PAID")?.bills ?? 0, "bill") },
                { label: "Claims without an answer", value: count(waiting?.claims ?? 0), note: pkr(waiting?.amount_pkr ?? 0) },
              ]}
            />
          );
        }}
      </Show>
      <Choices label="Part" value={tab} options={[["bills", "Bills"], ["credit", "Customer credit"], ["claims", "Claims"]]} onChange={setTab} />
      {tab === "bills" ? <Bills changed={totals.refresh} /> : tab === "credit" ? <CreditList /> : <ClaimList changed={totals.refresh} />}
      <Shows part="views and aggregation (Part 2)">
        <li>A bill is written when a truck leaves, in the same transaction as the dispatch. It never changes; a payment is a new row in <code>bill_payments</code>.</li>
        <li>The view <code>vw_bills</code> joins bills and payments. The credit list adds up unpaid bills and booked loads for all customers at once.</li>
        <li>A primary key on the bill number makes sure that a bill cannot be paid twice, even by two people at the same moment.</li>
      </Shows>
    </>
  );
}

function Bills({ changed }: { changed: () => Promise<void> }) {
  const [status, setStatus] = useState<"UNPAID" | "PAID">("UNPAID");
  const [search, setSearch] = useState("");
  const [before, setBefore] = useState<number | null>(null);
  const [chosen, setChosen] = useState<Bill | null>(null);
  const bills = useApi<Bill[]>(`/finance/bills?limit=12&status=${status}&search=${encodeURIComponent(search)}${before ? `&before=${before}` : ""}`);
  const restart = () => { setBefore(null); setChosen(null); };
  return (
    <div className="wide">
      <Card>
        <div className="line">
          <Choices label="Bills" value={status} options={[["UNPAID", "Not paid"], ["PAID", "Paid"]]} onChange={(s) => { setStatus(s); restart(); }} />
          <form className="line" onSubmit={(e) => { e.preventDefault(); setSearch(String(new FormData(e.currentTarget).get("search")).trim()); restart(); }}>
            <input name="search" aria-label="Customer or tracking number" placeholder="Customer or tracking number" maxLength={40} style={{ width: 250, marginTop: 0 }} />
            <button className="button plain small">Find</button>
          </form>
        </div>
        <Show from={bills}>
          {(rows) => (
            <>
              <Table
                rows={rows}
                rowKey={(b) => b.manifest_id}
                chosen={(b) => b.manifest_id === chosen?.manifest_id}
                empty="No bill matches."
                columns={[
                  { head: "Bill", cell: (b) => <><span className="code">{b.manifest_id}</span><small className="code">{b.tracking_number}</small></> },
                  { head: "Customer", cell: (b) => b.company_name },
                  { head: "Date", cell: (b) => when(b.issued_at) },
                  { head: "Amount", cell: (b) => pkr(b.billing_amount_pkr), num: true },
                  { head: "", num: true, cell: (b) => (b.bill_status === "UNPAID" ? <button className="button plain small" onClick={() => setChosen(b)}>Payment</button> : <BillTag status={b.bill_status} />) },
                ]}
              />
              <Pager older={rows.length === 12 ? () => { setBefore(rows.at(-1)!.manifest_id); setChosen(null); } : undefined} newest={before ? restart : undefined} />
            </>
          )}
        </Show>
      </Card>
      {chosen ? (
        <Card title={`Payment for bill ${chosen.manifest_id}`}>
          <Facts items={[["Customer", chosen.company_name], ["Amount", pkr(chosen.billing_amount_pkr)]]} />
          <SendForm
            key={chosen.manifest_id}
            button="The money has arrived"
            send={async (v) => {
              await call("POST", `/finance/bills/${chosen.manifest_id}/pay`, { reference: v.reference });
              setChosen(null);
              await Promise.all([bills.refresh(), changed()]);
            }}
          >
            <Field label="Reference of the bank" full><input name="reference" required minLength={3} maxLength={60} /></Field>
          </SendForm>
        </Card>
      ) : <Empty>Choose a bill to record its payment.</Empty>}
    </div>
  );
}

function CreditList() {
  const [offset, setOffset] = useState(0);
  const credit = useApi<Credit[]>(`/finance/credit?limit=12&offset=${offset}`);
  return (
    <Card title="Who uses how much credit" side={credit.data?.[0] && <b>{many(credit.data[0].over_limit, "customer")} over the limit</b>}>
      <Show from={credit}>
        {(rows) => (
          <>
            <Table
              rows={rows}
              rowKey={(c) => c.customer_id}
              empty="Nobody owes anything."
              columns={[
                { head: "Customer", cell: (c) => c.company_name },
                { head: "Owes", cell: (c) => pkr(c.owes_pkr), num: true },
                { head: "Limit", cell: (c) => pkr(c.credit_limit_pkr), num: true },
                { head: "Used", cell: (c) => `${count(c.used_pct)}%`, num: true },
                { head: "New bookings", cell: (c) => (c.owes_pkr > c.credit_limit_pkr ? <Tag kind="bad" icon={OctagonAlert}>Refused</Tag> : c.used_pct >= 80 ? <Tag kind="warn" icon={AlertTriangle}>Almost full</Tag> : <Tag icon={CheckCircle2}>Allowed</Tag>) },
              ]}
            />
            <Pager older={rows.length === 12 ? () => setOffset(offset + 12) : undefined} newest={offset ? () => setOffset(0) : undefined} />
          </>
        )}
      </Show>
    </Card>
  );
}

function ClaimList({ changed }: { changed: () => Promise<void> }) {
  const claims = useApi<Claim[]>("/finance/claims", 6000);
  const [chosen, setChosen] = useState<number | null>(null);
  const [status, setStatus] = useState<"APPROVED" | "REJECTED">("APPROVED");
  return (
    <Show from={claims}>
      {(rows) => {
        const claim = rows.find((c) => c.claim_id === chosen) ?? rows[0];
        if (!claim) return <Empty>No customer has made a claim yet.</Empty>;
        return (
          <div className="wide">
            <Card>
              <Table
                rows={rows}
                rowKey={(c) => c.claim_id}
                chosen={(c) => c.claim_id === claim.claim_id}
                empty=""
                columns={[
                  { head: "Shipment", cell: (c) => <><button className="link" onClick={() => setChosen(c.claim_id)}>{c.tracking_number}</button><small>{c.company_name}</small></> },
                  { head: "Sent", cell: (c) => when(c.submitted_at) },
                  { head: "State", cell: (c) => <ClaimTag status={c.claim_status} /> },
                  { head: "Amount", cell: (c) => pkr(c.amount_pkr), num: true },
                ]}
              />
            </Card>
            <Card title={`Claim for ${claim.tracking_number}`} side={<ClaimTag status={claim.claim_status} />}>
              <p>{claim.reason}</p>
              <Facts items={[["Asked for", pkr(claim.amount_pkr)], ["Declared value", pkr(claim.declared_value_pkr)], ["Cargo", CARGO[claim.cargo_category]], ["Temperature", claim.breach_count ? "The limit was broken" : "Stayed within its limits"]]} />
              <p><b>Quality officer:</b> {claim.decision ? `${claim.decision === "REJECTED" ? "rejected" : "released"} the cargo. ${claim.quality_reason}` : "no decision"}</p>
              {claim.claim_status === "SUBMITTED" ? (
                <>
                  <Choices label="Answer" value={status} options={[["APPROVED", "Approve"], ["REJECTED", "Reject"]]} onChange={setStatus} />
                  <SendForm button={status === "APPROVED" ? "Approve the claim" : "Reject the claim"} send={async (v) => { await call("POST", `/finance/claims/${claim.claim_id}`, { status, answer: v.answer }); await Promise.all([claims.refresh(), changed()]); }}>
                    <Field label="Answer to the customer" full><textarea name="answer" rows={2} required minLength={5} maxLength={500} /></Field>
                  </SendForm>
                </>
              ) : <p><b>Our answer:</b> {claim.answer}</p>}
            </Card>
          </div>
        );
      }}
    </Show>
  );
}

import { ArrowRight, CheckCircle2, CirclePlay, Hourglass, OctagonAlert, RotateCcw } from "lucide-react";
import { useState, type ReactNode } from "react";
import { call, useAction, useApi } from "../api";
import { go } from "../app";
import { Bars } from "../charts";
import { count, when } from "../format";
import { Card, Choices, Facts, Figures, Note, Show, Shows, Table, Tag, Title } from "../ui";

const PARTS = [["2", "Queries"], ["3", "Indexes"], ["4", "Transactions"], ["5", "Distribution"], ["6", "MongoDB"], ["7", "Failures"]] as const;
type Part = (typeof PARTS)[number][0];
type Recorded = Record<string, { recorded_at: string | null; values: any }>;
const ms = (value: number) => `${value.toLocaleString("en-US", { maximumFractionDigits: value < 10 ? 2 : 0 })} ms`;

export function LabPage({ part }: { part?: string }) {
  const chosen: Part = PARTS.some(([key]) => key === part) ? (part as Part) : "3";
  const recorded = useApi<Recorded>("/lab/recorded");
  return (
    <>
      <Title text="One tab for each part of the course. Everything is measured when you press the button, unless it says “Recorded result”.">Database lab</Title>
      <Choices label="Course part" value={chosen} options={PARTS.map(([key, name]) => [key, `Part ${key}: ${name}`] as const)} onChange={(p) => go(`lab/${p}`)} />
      {chosen === "2" && <Queries />}
      {chosen === "3" && <Speed />}
      {chosen === "4" && <Transactions />}
      {chosen === "5" && <Distribution />}
      {chosen === "6" && <Sensors />}
      <Show from={recorded}>{(r) => <RecordedFor part={chosen} all={r} />}</Show>
      <Shows part="fixed experiments only">
        <li>The browser sends only the name of an experiment, never SQL. Queries on the live data run in read-only transactions with a time limit.</li>
        <li>The transaction experiments write, so they run in a small database of their own, <code>crlp_demo</code>. Its account cannot open the main database.</li>
      </Shows>
    </>
  );
}

function RecordedCard({ title, from, children }: { title: string; from: Recorded[string] | undefined; children: (values: any) => ReactNode }) {
  if (!from) return null;
  return (
    <Card title={title} side={<Tag icon={RotateCcw}>Recorded result{from.recorded_at ? `, ${when(from.recorded_at)}` : ""}</Tag>}>
      {children(from.values)}
    </Card>
  );
}

// ------------------------------------------------------------------------ Part 2
type Query = { id: string; title: string; sql: string };
function Queries() {
  const list = useApi<Query[]>("/lab/queries");
  const [id, setId] = useState("Q1");
  return (
    <Show from={list}>
      {(queries) => {
        const query = queries.find((q) => q.id === id)!;
        return (
          <>
            <Choices label="Query" value={id} options={queries.map((q) => [q.id, q.id] as const)} onChange={setId} />
            <RunQuery key={id} query={query} />
          </>
        );
      }}
    </Show>
  );
}
function RunQuery({ query }: { query: Query }) {
  const [result, setResult] = useState<{ columns: string[]; rows: unknown[][]; total: number; ms: number } | null>(null);
  const { busy, error, run } = useAction();
  return (
    <Card title={query.title.charAt(0).toUpperCase() + query.title.slice(1)}>
      <pre>{query.sql}</pre>
      <button className="button" disabled={busy} onClick={() => run(async () => setResult(await call("POST", `/lab/queries/${query.id}`)))}><CirclePlay size={20} aria-hidden />Run it</button>
      {error && <Note kind="bad">{error}</Note>}
      {result && (
        <>
          <p><b>{count(result.total)} rows in {ms(result.ms)}</b>{result.total > result.rows.length ? `, the first ${result.rows.length} are shown` : ""}</p>
          <Table rows={result.rows.map((cells, n) => ({ cells, n }))} rowKey={(r) => r.n} empty="No rows." columns={result.columns.map((name, n) => ({ head: name.replaceAll("_", " "), num: typeof result.rows[0]?.[n] === "number", cell: (r: { cells: unknown[] }) => (typeof r.cells[n] === "number" ? (r.cells[n] as number).toLocaleString("en-US") : String(r.cells[n] ?? "–")) }))} />
        </>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------------ Part 3
type Experiment = { id: string; title: string; slow_sql: string; fast_sql: string; slow_why: string; fast_why: string };
type Plan = { ms: number; pages: number; rows_read: number; rows: number; steps: { depth: number; step: string; rows: number; ms: number }[] };
function Speed() {
  const list = useApi<Experiment[]>("/lab/speed");
  const [id, setId] = useState("Q5");
  return (
    <Show from={list}>
      {(experiments) => (
        <>
          <Choices label="Question" value={id} options={experiments.map((e) => [e.id, e.title.split(":")[0]] as const)} onChange={setId} />
          <RunSpeed key={id} experiment={experiments.find((e) => e.id === id)!} />
        </>
      )}
    </Show>
  );
}
function RunSpeed({ experiment: e }: { experiment: Experiment }) {
  const [result, setResult] = useState<{ slow: Plan; fast: Plan } | null>(null);
  const { busy, error, run } = useAction();
  const side = (name: string, why: string, sql: string, plan: Plan | undefined, strong: boolean) => (
    <Card title={name}>
      <p>{why}</p>
      {plan && <Figures items={[{ label: "Time", value: ms(plan.ms), strong }, { label: "Rows read", value: count(plan.rows_read) }, { label: "Pages touched", value: count(plan.pages), note: "8 KB each" }]} />}
      <pre>{sql}</pre>
      {plan && (
        <details>
          <summary>The plan of PostgreSQL</summary>
          <ul className="plan">{plan.steps.map((s, n) => <li key={n} style={{ paddingLeft: s.depth * 18 }}>{s.step}: {count(s.rows)} rows, {ms(s.ms)}</li>)}</ul>
        </details>
      )}
    </Card>
  );
  return (
    <>
      <Card title={e.title.split(":").slice(1).join(":").trim().replace(/^./, (c) => c.toUpperCase())}>
        <div className="line">
          <button className="button" disabled={busy} onClick={() => run(async () => setResult(await call("POST", `/lab/speed/${e.id}`)))}><CirclePlay size={20} aria-hidden />{busy ? "Measuring…" : "Measure both now"}</button>
          {result && <b>{result.slow.ms / result.fast.ms >= 1.5 ? `The fast version takes ${count(result.slow.ms / result.fast.ms)} times less time, for the same ${count(result.fast.rows)} rows.` : `Both return ${count(result.fast.rows)} rows.`}</b>}
        </div>
        {error && <Note kind="bad">{error}</Note>}
        {result && <Bars label="Time of both versions" rows={[{ name: "Slow version", value: result.slow.ms, text: ms(result.slow.ms) }, { name: "Fast version", value: result.fast.ms, text: ms(result.fast.ms), strong: true }]} />}
        <p>EXPLAIN ANALYZE runs each version three times on the live data. The middle time is shown.</p>
      </Card>
      <div className="versus">
        {side("Slow version", e.slow_why, e.slow_sql, result?.slow, false)}
        {side("Fast version", e.fast_why, e.fast_sql, result?.fast, true)}
      </div>
    </>
  );
}

// ------------------------------------------------------------------------ Part 4
const STORIES = {
  deadlock: { name: "Deadlock", bad: "Locks in a different order", good: "Locks in the same order", lesson: "With the same order nobody can wait in a circle. Our procedures always lock customer, shipment, truck and trip in this order." },
  "lost-update": { name: "Lost update", bad: "Read, calculate, write", good: "SELECT … FOR UPDATE", lesson: "The second reader waits until the first has finished, and then sees the new number. Our procedures lock the rows they decide about." },
  "non-repeatable-read": { name: "Non-repeatable read", bad: "READ COMMITTED", good: "REPEATABLE READ", lesson: "A report that reads the same row twice gets one answer only when it works on a snapshot." },
  "write-skew": { name: "Write skew", bad: "REPEATABLE READ", good: "SERIALIZABLE", lesson: "Each transaction is right on its own, but together they break the rule. Only SERIALIZABLE notices it. The refused program starts again." },
} as const;
type Story = keyof typeof STORIES;
type Step = { session: "A" | "B"; sql: string; why: string; waited: boolean; outcome: "ok" | "error"; result: string; answered_after?: number };
type Run = { steps: Step[]; final: string; ran_at: string };

function Transactions() {
  const [story, setStory] = useState<Story>("deadlock");
  const [cure, setCure] = useState<"no" | "yes">("no");
  const s = STORIES[story];
  return (
    <>
      <div className="line">
        <Choices label="Experiment" value={story} options={(Object.keys(STORIES) as Story[]).map((key) => [key, STORIES[key].name] as const)} onChange={(v) => { setStory(v); setCure("no"); }} />
        <Choices label="Version" value={cure} options={[["no", `Problem: ${s.bad}`], ["yes", `Cure: ${s.good}`]]} onChange={setCure} />
      </div>
      <Sessions key={`${story} ${cure}`} story={story} cure={cure === "yes"} />
    </>
  );
}

function Sessions({ story, cure }: { story: Story; cure: boolean }) {
  const [result, setResult] = useState<Run | null>(null);
  const [shown, setShown] = useState(0);
  const { busy, error, run } = useAction();
  const start = () => run(async () => {
    setResult(await call<Run>("POST", `/lab/transactions/${story}?cure=${cure}`));
    setShown(1);
  });
  const done = result !== null && shown >= result.steps.length;
  return (
    <Card title={STORIES[story].name}>
      <p>Two real sessions run these steps in PostgreSQL. Walk through what each one was told.</p>
      <div className="line">
        <button className={`button ${result && !done ? "plain" : ""}`} disabled={busy} onClick={start}><CirclePlay size={20} aria-hidden />{busy ? "Running…" : result ? "Run again" : "Run both sessions"}</button>
        {result && !done && <button className="button" onClick={() => setShown(shown + 1)}>Next step <ArrowRight size={20} aria-hidden /></button>}
        {result && !done && <button className="button plain" onClick={() => setShown(result.steps.length)}>Show all</button>}
      </div>
      {error && <Note kind="bad">{error}</Note>}
      {result && (
        <div className="sessions" data-testid="sessions">
          <h3 className="a">Session A</h3>
          <h3 className="b">Session B</h3>
          {result.steps.slice(0, shown).map((step, n) => {
            const stillWaits = step.waited && (step.answered_after ?? 0) > shown - 1;
            const fails = !stillWaits && step.outcome === "error";
            return [
              <span key={`n${n}`} className="n">{n + 1}</span>,
              <div key={n} className={`step ${step.session === "A" ? "a" : "b"} ${stillWaits ? "waits" : fails ? "fails" : ""}`}>
                <code>{step.sql}</code>
                {step.why && <p>{step.why}</p>}
                <p className="line"><b className="line" style={{ gap: 6 }}>
                  {stillWaits ? <Hourglass size={18} aria-hidden /> : fails ? <OctagonAlert size={18} aria-hidden /> : <CheckCircle2 size={18} aria-hidden />}
                  {stillWaits ? "Waits for the other session" : step.waited ? `Waited, then: ${step.result}` : step.result}
                </b></p>
              </div>,
            ];
          })}
        </div>
      )}
      {done && <Note kind={cure ? "calm" : "warn"}><b>{result.final}</b> {cure ? STORIES[story].lesson : "Now run the version with the cure."}</Note>}
    </Card>
  );
}

// ------------------------------------------------------------------------ Part 5
type HubRows = { up: boolean; rows?: { shipments: number; dock_reservations: number; cargo_manifests: number }; receivers?: { receiver: string; state: string; lag_ms: number }[] };
const TAGS = { khi: "Karachi", lhr: "Lahore", isb: "Islamabad" } as const;
function Distribution() {
  const live = useApi<Record<keyof typeof TAGS, HubRows>>("/lab/fragments", 4000);
  return (
    <Show from={live}>
      {(hubs) => {
        const rows = (Object.keys(TAGS) as (keyof typeof TAGS)[]).map((tag) => ({ tag, ...hubs[tag] }));
        const number = (pick: "shipments" | "dock_reservations" | "cargo_manifests") => (r: HubRows) => (r.rows ? count(r.rows[pick]) : "Does not answer");
        return (
          <div className="wide">
            <Card title="Rows that each hub owns, counted now">
              <Table rows={rows} rowKey={(r) => r.tag} empty="" columns={[{ head: "Hub", cell: (r) => <b>{TAGS[r.tag]}</b> }, { head: "Shipments", cell: number("shipments"), num: true }, { head: "Dock bookings", cell: number("dock_reservations"), num: true }, { head: "Bills", cell: number("cargo_manifests"), num: true }]} />
              <p>A shipment belongs to the hub where it starts (horizontal fragmentation). Its bill follows it (derived fragmentation). No row is stored as a fragment at two hubs, and together they are complete.</p>
            </Card>
            <Card title="Delay of the copies">
              <Table
                rows={rows.flatMap((r) => (r.receivers ?? []).map((c) => ({ from: r.tag, ...c })))}
                rowKey={(c) => c.receiver}
                empty="No hub sends changes now."
                columns={[
                  { head: "From", cell: (c) => TAGS[c.from] },
                  { head: "To", cell: (c) => (c.receiver.startsWith("sub_") ? TAGS[c.receiver.split("_")[1] as "khi"] : "Karachi standby") },
                  { head: "Delay", cell: (c) => (c.state === "streaming" ? ms(c.lag_ms) : c.state), num: true },
                ]}
              />
              <p>Zero means that nothing has changed for a while.</p>
            </Card>
          </div>
        );
      }}
    </Show>
  );
}

// ------------------------------------------------------------------------ Part 6
type Way = { ms: number; documents_read: number; keys_read: number };
type SensorLab = { packet: unknown; pipeline: unknown[]; documents: number; index: string; without_index: Way; with_index: Way; rows: { _id: number; readings: number; average_c: number; warmest_c: number }[] };
function Sensors() {
  const [result, setResult] = useState<SensorLab | null>(null);
  const { busy, error, run } = useAction();
  return (
    <>
      <Card title="One aggregation, with and without its index">
        <p>The warmest vaccine readings of each truck near Karachi, over all sensor packets.</p>
        <button className="button" disabled={busy} onClick={() => run(async () => setResult(await call("POST", "/lab/sensors")))}><CirclePlay size={20} aria-hidden />{busy ? "Measuring…" : "Measure both now"}</button>
        {error && <Note kind="bad">{error}</Note>}
        {result && (
          <>
            <Table
              rows={[{ name: "Without the index", ...result.without_index }, { name: `With the index on ${result.index}`, ...result.with_index }]}
              rowKey={(r) => r.name}
              empty=""
              columns={[{ head: "Version", cell: (r) => <b>{r.name}</b> }, { head: "Documents read", cell: (r) => count(r.documents_read), num: true }, { head: "Index keys read", cell: (r) => count(r.keys_read), num: true }, { head: "Time", cell: (r) => ms(r.ms), num: true }]}
            />
            <p>The collection holds {count(result.documents)} packets. Both versions return the same trucks.</p>
          </>
        )}
      </Card>
      {result && (
        <div className="versus">
          <Card title="One packet, as it is stored"><pre>{JSON.stringify(result.packet, null, 2)}</pre></Card>
          <div className="stack">
            <Card title="The pipeline"><pre>{JSON.stringify(result.pipeline, null, 2)}</pre></Card>
            <Card title="Its result"><Table rows={result.rows} rowKey={(r) => r._id} empty="No trucks." columns={[{ head: "Truck", cell: (r) => r._id }, { head: "Readings", cell: (r) => count(r.readings), num: true }, { head: "Average", cell: (r) => `${r.average_c} °C`, num: true }, { head: "Warmest", cell: (r) => `${r.warmest_c} °C`, num: true }]} /></Card>
          </div>
        </div>
      )}
    </>
  );
}

// ---------------------------------------------------------------- saved results
const kb = (bytes: number) => `${(bytes / 1024).toLocaleString("en-US", { maximumFractionDigits: 0 })} KB`;
function RecordedFor({ part, all }: { part: Part; all: Recorded }) {
  if (part === "3")
    return (
      <div className="versus">
        <RecordedCard title="A subquery that runs once for each row" from={all.part3_optimization}>
          {(v) => (
            <>
              <Bars label="Time of question 3" rows={[{ name: "As written first", value: v.Q3.baseline.ms, text: ms(v.Q3.baseline.ms) }, { name: "Rewritten, with an index", value: v.Q3["A+B"].ms, text: ms(v.Q3["A+B"].ms), strong: true }]} />
              <p>Question 3 looks for critical shipments above the average of their hub and cargo. The slow version takes too long to run here.</p>
            </>
          )}
        </RecordedCard>
        <RecordedCard title="An index we did not keep" from={all.part3_rejected_index}>
          {(v) => (
            <Table rows={[{ name: "Without it", ...v.without }, { name: "With it", ...v.with }]} rowKey={(r: any) => r.name} empty="" columns={[{ head: "", cell: (r: any) => <b>{r.name}</b> }, { head: "Read", cell: (r: any) => ms(r.read_ms), num: true }, { head: "Insert", cell: (r: any) => ms(r.insert_ms), num: true }, { head: "Indexes", cell: (r: any) => `${r.index_mb} MB`, num: true }]} />
          )}
        </RecordedCard>
      </div>
    );
  if (part === "4")
    return (
      <div className="versus">
        <RecordedCard title="What safety costs" from={all.part4_concurrency}>
          {(v) => (
            <Table rows={Object.entries<any>(v.isolation_cost).map(([name, r]) => ({ name, ...r }))} rowKey={(r: any) => r.name} empty="" columns={[{ head: "Method", cell: (r: any) => r.name }, { head: "Transactions a second", cell: (r: any) => count(r.tx_per_s), num: true }, { head: "Repeated", cell: (r: any) => count(r.aborts), num: true }, { head: "Updates lost", cell: (r: any) => <b>{count(r.lost)}</b>, num: true }]} />
          )}
        </RecordedCard>
        <RecordedCard title="Back to a point in time" from={all.part4_recovery}>
          {(v) => <Facts items={[["Backup", `${v.backup_s} s`], ["Restore from backup and log", `${v.restore_s} s`], ["Log file archived in", ms(v.archive_ms)]]} />}
        </RecordedCard>
      </div>
    );
  if (part === "5")
    return (
      <div className="versus">
        <RecordedCard title="Three ways to join across hubs" from={all.part5_joins}>
          {(v) => (
            <Table rows={Object.entries<any>(v).map(([name, r]) => ({ name, ...r }))} rowKey={(r: any) => r.name} empty="" columns={[{ head: "Method", cell: (r: any) => <b>{r.name}</b> }, { head: "Rows sent", cell: (r: any) => count(r.rows_sent), num: true }, { head: "Data sent", cell: (r: any) => kb(r.bytes), num: true }, { head: "Measured", cell: (r: any) => ms(r.measured_ms), num: true }]} />
          )}
        </RecordedCard>
        <RecordedCard title="Waiting for a second hub" from={all.part5_replication}>
          {(v) => (
            <>
              <Bars label="Median time of a commit" rows={Object.entries<any>(v.commit_ms).map(([name, r]) => ({ name: name.charAt(0).toUpperCase() + name.slice(1), value: r.median, text: ms(r.median), strong: name.startsWith("quorum") }))} />
              <p>Median of 200 commits. With the quorum, a change is safe at two hubs before it counts as stored.</p>
            </>
          )}
        </RecordedCard>
      </div>
    );
  if (part === "6")
    return (
      <RecordedCard title="The three aggregations of Part 6" from={all.part6_mongodb}>
        {(v) => (
          <Table rows={Object.entries<any>(v).map(([name, r]) => ({ name, ...r }))} rowKey={(r: any) => r.name} empty="" columns={[{ head: "Question", cell: (r: any) => <b>{r.name}</b> }, { head: "Without index", cell: (r: any) => (r.before ? `${ms(r.before.ms)}, ${count(r.before.docs)} documents` : "Not possible"), num: true }, { head: "With index", cell: (r: any) => `${ms(r.after.ms)}, ${count(r.after.docs)} documents`, num: true }, { head: "Index", cell: (r: any) => <code>{r.after.index}</code> }]} />
        )}
      </RecordedCard>
    );
  if (part === "7") return <Drills all={all} />;
  return null;
}

function Drills({ all }: { all: Recorded }) {
  return (
    <>
      <Card title="What happens when a part fails">
        <p>These drills stop containers and cut networks, so they are started in the terminal with <code>.\crlp test drills</code>. Stopping one hub by hand can be watched on the page "System and demo".</p>
      </Card>
      <div className="versus">
        {([["drill_1_hub_stopped", "A hub is stopped"], ["drill_2_network_cut", "The line between hubs is cut"], ["drill_3_primary_lost", "Karachi is lost for good"], ["drill_4_worker_stopped", "The worker is stopped"], ["drill_5_database_restored", "The main database is restored"]] as const).map(([key, title]) => (
          <RecordedCard key={key} title={title} from={all[key]}>
            {(v) => <Facts items={Object.entries<any>(v).filter(([, value]) => typeof value !== "object").map(([name, value]) => drillFact(name, value))} />}
          </RecordedCard>
        ))}
      </div>
    </>
  );
}
const DRILL_FACTS: Record<string, string> = {
  booked_during_failure: "Bookings made meanwhile", caught_up_s: "Hub up to date after", healed_s: "Hubs equal again after", detected_s: "Failure noticed after", rto_s: "Standby in charge after",
  acknowledged: "Changes confirmed at the hub", lost: "Changes lost in the end", back_to_normal_s: "Old server back in place after", alert_after_restart_s: "Alert raised after the restart",
  backup_s: "Backup took", restore_s: "Restore took", archive_ms: "Log file archived in", manifests: "Bills in the restored copy",
};
function drillFact(name: string, value: number | string): [string, ReactNode] {
  const unit = name.endsWith("_ms") ? " ms" : name.endsWith("_s") ? " s" : "";
  return [DRILL_FACTS[name] ?? name, `${value.toLocaleString("en-US")}${unit}`];
}

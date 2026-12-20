import { Activity, BadgeCheck, Banknote, Boxes, Building2, ClipboardList, FlaskConical, LogOut, MapPinned, Route, Snowflake, Warehouse, Wrench, type LucideIcon } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { call, readSession, saveSession, useAction, type Role, type Session } from "./api";
import { BookPage, InvoicesPage, MyShipmentPage, MyShipmentsPage } from "./pages/customer";
import { BoardPage, LivePage } from "./pages/dispatch";
import { DeliverPage, RoadPage, TripPage } from "./pages/driver";
import { FinancePage } from "./pages/finance";
import { FleetPage } from "./pages/fleet";
import { HubDayPage } from "./pages/hub";
import { LabPage } from "./pages/lab";
import { HubPerformancePage, OverviewPage, RoutesPage } from "./pages/managers";
import { HomePage, QuotePage, TrackPage } from "./pages/public";
import { QualityPage } from "./pages/quality";
import { SystemPage } from "./pages/system";
import { Card, Field, Note, Shows } from "./ui";

type Page = { path: string; name: string; icon: LucideIcon; roles: Role[]; show: (rest: string[]) => ReactNode };

/** The pages of each role. The server checks the role again on every request; this list only builds the menu. */
const PAGES: Page[] = [
  { path: "my", name: "My shipments", icon: Boxes, roles: ["CUSTOMER"], show: ([id]) => (id ? <MyShipmentPage id={Number(id)} /> : <MyShipmentsPage />) },
  { path: "book", name: "Book a shipment", icon: ClipboardList, roles: ["CUSTOMER"], show: () => <BookPage /> },
  { path: "invoices", name: "Invoices and claims", icon: Banknote, roles: ["CUSTOMER"], show: () => <InvoicesPage /> },
  { path: "dispatch", name: "Dispatch board", icon: ClipboardList, roles: ["DISPATCHER", "ADMIN"], show: () => <BoardPage /> },
  { path: "live", name: "Live operations", icon: MapPinned, roles: ["DISPATCHER", "ADMIN"], show: () => <LivePage /> },
  { path: "hub", name: "Gate and docks", icon: Warehouse, roles: ["HUB", "ADMIN"], show: () => <HubDayPage /> },
  { path: "quality", name: "Breach cases", icon: BadgeCheck, roles: ["COMPLIANCE", "ADMIN"], show: () => <QualityPage /> },
  { path: "fleet", name: "Trucks", icon: Wrench, roles: ["FLEET", "ADMIN"], show: () => <FleetPage /> },
  { path: "finance", name: "Bills and claims", icon: Banknote, roles: ["FINANCE", "ADMIN"], show: () => <FinancePage /> },
  { path: "performance", name: "Hub performance", icon: Warehouse, roles: ["MANAGER", "ADMIN"], show: () => <HubPerformancePage /> },
  { path: "overview", name: "Company overview", icon: Building2, roles: ["EXECUTIVE", "ADMIN"], show: () => <OverviewPage /> },
  { path: "routes", name: "Routes and customers", icon: Route, roles: ["EXECUTIVE", "ADMIN"], show: () => <RoutesPage /> },
  { path: "system", name: "System and demo", icon: Activity, roles: ["ADMIN"], show: () => <SystemPage /> },
  { path: "lab", name: "Database lab", icon: FlaskConical, roles: ["ADMIN"], show: ([part]) => <LabPage part={part} /> },
];
const START: Record<Role, string> = {
  CUSTOMER: "my", DRIVER: "driver", DISPATCHER: "dispatch", HUB: "hub", COMPLIANCE: "quality", FLEET: "fleet", FINANCE: "finance", MANAGER: "performance", EXECUTIVE: "overview", ADMIN: "system",
};
const ROLE_NAMES: Record<Role, string> = {
  CUSTOMER: "Customer", DRIVER: "Driver", DISPATCHER: "Dispatcher", HUB: "Hub staff", COMPLIANCE: "Quality officer", FLEET: "Fleet manager", FINANCE: "Finance", MANAGER: "Hub manager", EXECUTIVE: "Executive", ADMIN: "IT administrator",
};

const readPath = () => location.hash.replace(/^#\/?/, "").split("/");
export const go = (path: string) => (location.hash = `#/${path}`);

export function App() {
  const [path, setPath] = useState(readPath);
  const [session, setSession] = useState(readSession);
  useEffect(() => {
    const moved = () => {
      setPath(readPath());
      window.scrollTo(0, 0);
    };
    const changed = () => setSession(readSession());
    window.addEventListener("hashchange", moved);
    window.addEventListener("crlp-session", changed);
    return () => {
      window.removeEventListener("hashchange", moved);
      window.removeEventListener("crlp-session", changed);
    };
  }, []);

  const [first, ...rest] = path;
  if (first === "") return <PublicFrame path={first} session={session}><HomePage /></PublicFrame>;
  if (first === "quote") return <PublicFrame path={first} session={session}><main className="center"><QuotePage /></main></PublicFrame>;
  if (first === "track") return <PublicFrame path={first} session={session}><main className="center"><TrackPage number={rest[0]} /></main></PublicFrame>;
  if (!session || first === "signin") return <PublicFrame path="signin" session={session}><main className="center"><SignIn /></main></PublicFrame>;
  if (session.role === "DRIVER") {
    const tab = first === "driver" ? (rest[0] ?? "") : "";
    return (
      <>
        <header className="top dark">
          <span className="brand"><Logo />ColdRoute</span>
          <SignedInAs session={session} />
        </header>
        <main className="phone">
          <h1 className="sr">{tab === "road" ? "On the road" : tab === "deliver" ? "Deliver" : "My trip"}</h1>
          <nav className="tabs" aria-label="Steps of a trip">
            {([["", "1. My trip"], ["road", "2. On the road"], ["deliver", "3. Deliver"]] as const).map(([key, name]) => (
              <a key={key} href={`#/driver${key && `/${key}`}`} aria-current={tab === key ? "page" : undefined}>{name}</a>
            ))}
          </nav>
          {tab === "road" ? <RoadPage /> : tab === "deliver" ? <DeliverPage /> : <TripPage />}
        </main>
      </>
    );
  }
  const mine = PAGES.filter((p) => p.roles.includes(session.role));
  const page = mine.find((p) => p.path === first);
  const content = page ? page.show(rest) : <NotYours known={PAGES.some((p) => p.path === first) || first === "driver"} start={START[session.role]} />;
  if (session.role === "CUSTOMER")
    return (
      <>
        <header className="top dark">
          <a className="brand" href="#/"><Logo />ColdRoute Logistics</a>
          <nav aria-label="Customer pages">
            {mine.map((p) => <a key={p.path} href={`#/${p.path}`} aria-current={p.path === first ? "page" : undefined}>{p.name}</a>)}
          </nav>
          <SignedInAs session={session} />
        </header>
        <main className="center" key={path.join("/")}>{content}</main>
      </>
    );
  const own = session.role === "ADMIN" ? mine.filter((p) => p.roles.length === 1) : mine;
  const others = mine.filter((p) => !own.includes(p));
  const link = (p: Page) => (
    <a key={p.path} className="item" href={`#/${p.path}`} aria-current={p.path === first ? "page" : undefined}>
      <p.icon size={20} aria-hidden />
      {p.name}
    </a>
  );
  return (
    <div className="desk">
      <nav className="side dark" aria-label="Pages">
        <a className="brand" href="#/"><Logo />ColdRoute</a>
        {own.map(link)}
        {others.length > 0 && <div className="group">Desks of the staff</div>}
        {others.map(link)}
        <div className="foot"><SignedInAs session={session} /></div>
      </nav>
      <main key={first}>{content}</main>
    </div>
  );
}

const Logo = () => <Snowflake size={24} aria-hidden />;

function PublicFrame({ path, session, children }: { path: string; session: Session | null; children: ReactNode }) {
  return (
    <>
      <header className="top dark">
        <a className="brand" href="#/"><Logo />ColdRoute Logistics</a>
        <nav aria-label="Main">
          <a href="#/quote" aria-current={path === "quote" ? "page" : undefined}>Get a quote</a>
          <a href="#/track" aria-current={path === "track" ? "page" : undefined}>Track</a>
          {session ? <a href={`#/${START[session.role]}`}>My desk</a> : <a href="#/signin" aria-current={path === "signin" ? "page" : undefined}>Sign in</a>}
        </nav>
      </header>
      {children}
    </>
  );
}

function SignedInAs({ session }: { session: Session }) {
  const name = session.company ?? session.driver ?? ROLE_NAMES[session.role] + (session.city ? `, ${session.city}` : "");
  return (
    <div className="line" style={{ marginLeft: "auto" }}>
      <span>{name}</span>
      <button className="button plain small" onClick={() => { saveSession(null); go("signin"); }}>
        <LogOut size={17} aria-hidden />
        Sign out
      </button>
    </div>
  );
}

function NotYours({ known, start }: { known: boolean; start: string }) {
  return (
    <div className="stack">
      <h1>{known ? "This page belongs to another role" : "This page does not exist"}</h1>
      <a className="button" href={`#/${start}`}>Go to my first page</a>
    </div>
  );
}

const SAMPLES: [string, Role][] = [
  ["customer", "CUSTOMER"], ["customer2", "CUSTOMER"], ["dispatcher", "DISPATCHER"], ["driver", "DRIVER"], ["driver2", "DRIVER"], ["hub", "HUB"],
  ["compliance", "COMPLIANCE"], ["fleet", "FLEET"], ["finance", "FINANCE"], ["manager", "MANAGER"], ["executive", "EXECUTIVE"], ["admin", "ADMIN"],
];

function SignIn() {
  const { busy, error, run } = useAction();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const submit = () =>
    run(async () => {
      const { token, role } = await call<{ token: string; role: Role }>("POST", "/login", { username, password });
      const plain: Session = { token, role, username, company: null, driver: null, city: null, hub_id: null };
      saveSession(plain); // the next request needs the token
      saveSession({ ...plain, ...(await call<Partial<Session>>("GET", "/me")), token });
      go(START[role]);
    });
  return (
    <div className="stack">
      <h1>Sign in</h1>
      <div className="wide">
        <Card>
          <form className="form" onSubmit={(e) => { e.preventDefault(); void submit(); }}>
            <Field label="User name" full><input name="username" autoComplete="username" required maxLength={40} value={username} onChange={(e) => setUsername(e.target.value)} /></Field>
            <Field label="Password" full><input name="password" type="password" autoComplete="current-password" required maxLength={200} value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
            <button className="button full" disabled={busy}>Sign in</button>
            {error && <div className="full"><Note kind="bad">{error}</Note></div>}
          </form>
        </Card>
        <Card title="Sample users">
          <p>Choose one to fill in the user name. The password is the value of APP_PASSWORD in the .env file on this computer.</p>
          <div className="line">
            {SAMPLES.map(([name, role]) => (
              <button key={name} type="button" className="button plain small" aria-pressed={name === username} onClick={() => setUsername(name)}>
                {ROLE_NAMES[role]}{name.endsWith("2") ? " 2" : ""}
              </button>
            ))}
          </div>
        </Card>
      </div>
      <Shows part="roles and privacy">
        <li>Each role gets its own pages. The API checks the role again on every request, so a copied address does not help.</li>
        <li>Passwords are stored as salted scrypt hashes in the table <code>app_users</code>. The sign-in is kept for this browser tab only, so every tab can be a different person.</li>
      </Shows>
    </div>
  );
}

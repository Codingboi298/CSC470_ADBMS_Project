"""The web app in a real browser ("crlp test web"): the whole demo story, every role, main errors, a stopped database."""
from __future__ import annotations

import os
import re
import time
import traceback
import urllib.request
from contextlib import contextmanager

from playwright.sync_api import Browser, Page, TimeoutError as TooLate, expect, sync_playwright

from common import HUBS, core, mongo, pg
from harness import ROOT, Report, docker
from pipeline import API, Session, hubs_equal_core, settle

PASSWORD = os.environ["APP_PASSWORD"]
PALETTE = {"#EDF1D6", "#9DC08B", "#609966", "#40513B"}
SHOTS = ROOT / "07_Evidence_Appendix" / "screenshots"
LAPTOP, PHONE = {"width": 1366, "height": 768}, {"width": 390, "height": 844}
ROLES = {  # what each role must be able to open, and one page that belongs to somebody else
    "customer": (["my", "book", "invoices"], "finance"), "dispatcher": (["dispatch", "live"], "quality"), "hub": (["hub"], "dispatch"), "compliance": (["quality"], "finance"),
    "fleet": (["fleet"], "lab"), "finance": (["finance"], "quality"), "manager": (["performance"], "overview"), "executive": (["overview", "routes"], "system"),
    "admin": (["system", "lab/2", "lab/3", "lab/4", "lab/5", "lab/6", "lab/7", "dispatch", "live", "hub", "quality", "fleet", "finance", "performance", "overview", "routes"], "my"),
}
COLOURS_IN_USE = """() => {
  const found = new Set();
  for (const e of document.querySelectorAll('body *')) {
    if (!e.getClientRects().length) continue;
    const s = getComputedStyle(e);
    const all = [s.color, s.backgroundColor, s.outlineStyle === 'none' ? '' : s.outlineColor];
    for (const side of ['Top', 'Right', 'Bottom', 'Left']) if (parseFloat(s['border' + side + 'Width'])) all.push(s['border' + side + 'Color']);
    if (e.matches('path, rect, circle, text')) all.push(s.fill);
    if (e.matches('path, rect, circle, line')) all.push(s.stroke);
    for (const c of all) { const n = c.match(/[\\d.]+/g); if (c.startsWith('rgb') && Number(n[3] ?? 1) > 0) found.add('#' + n.slice(0, 3).map((v) => Number(v).toString(16).padStart(2, '0')).join('').toUpperCase() + (n[3] && Number(n[3]) < 1 ? ' see-through' : '')); }
  }
  return [...found];
}"""


class Office:
    """One browser with one window for each person. Remembers everything that went wrong in a window."""

    def __init__(self, browser: Browser):
        self.browser, self.problems, self.outside, self.colours, self.leaks = browser, [], set(), set(), []
        self.expected_errors = False

    def window(self, username: str | None = None, size: dict = LAPTOP) -> Page:
        page = self.browser.new_context(viewport=size).new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda e: self.problems.append(f"{username}: {e}"))
        page.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text and self.problems.append(f"{username}: {m.text}"))
        page.on("request", lambda r: r.url.startswith(("http", "ws")) and not r.url.startswith(API + "/") and self.outside.add(r.url))
        page.on("response", lambda r: r.status >= 500 and not self.expected_errors and self.problems.append(f"{username}: {r.status} {r.url}"))
        if username:
            page.goto(f"{API}/#/signin")
            page.fill("[name=username]", username)
            page.fill("[name=password]", PASSWORD)
            page.click("main button:text-is('Sign in')")
            page.wait_for_selector("text=Sign out")
        return page

    def look(self, page: Page) -> bool:
        """Collects the colours on the screen and looks for the password. Says whether the page is wider than the window."""
        self.colours |= set(page.evaluate(COLOURS_IN_USE))
        if PASSWORD in page.content():
            self.leaks.append(page.url)
        return page.evaluate("document.documentElement.scrollWidth > innerWidth")


def show(page: Page, path: str) -> None:
    page.goto(f"{API}/#/{path}")
    page.wait_for_selector("h1, main h2, main .empty")
    expect(page.locator("main .wait")).to_have_count(0, timeout=15_000)


def seen(page: Page, text: str, timeout: float = 10) -> bool:
    try:
        page.get_by_text(text).first.wait_for(timeout=timeout * 1000)
        return True
    except TooLate:
        return False


def picture(page: Page, name: str, full: bool = False) -> None:
    if os.environ.get("WEB_PICTURES") == "yes":
        if full:  # the menu is as high as the window, but the picture is higher
            page.evaluate("document.querySelectorAll('.side').forEach((s) => (s.style.height = 'auto'))")
        page.screenshot(path=SHOTS / f"web_{name}.png", full_page=full)


@contextmanager
def scenario(admin: Page, name: str, speed: str):
    show(admin, "system")
    admin.get_by_label("What happens on the next trip").select_option(name)
    admin.get_by_role("group", name="Speed").get_by_role("button", name=speed).click()
    expect(admin.get_by_role("group", name="Speed").get_by_role("button", name=speed)).to_have_attribute("aria-pressed", "true")
    yield


def story(out: Report, office: Office, s: Session) -> None:
    out.section("The demo story, from booking to the value saved")
    people = {name: office.window(name) for name in ("customer", "dispatcher", "hub", "executive", "admin")}
    customer, dispatcher, hub, executive, admin = people.values()
    driver = office.window("driver", PHONE)
    with scenario(admin, "cooling-failure", "Normal"):
        show(customer, "book")
        customer.fill("[name=value]", "4000000")
        price = customer.locator(".card.dark .huge").inner_text()
        picture(customer, "book")
        customer.click("text=Book this shipment")
        customer.wait_for_url(re.compile(r"#/my/\d+"))
        shipment = int(customer.url.rsplit("/", 1)[1])
        s.shipments.append(shipment)
        number = customer.locator("h1").inner_text()
        out.check("The customer books a vaccine load at the quoted price", seen(customer, "Waiting for a truck") and price in customer.locator("main").inner_text(), f"{number}, {price}")

        show(hub, "hub")
        hub.locator("tr", has_text=number).get_by_role("button", name="Give a dock").click()
        hub.get_by_role("button", name="Book", exact=True).first.click()
        row = hub.locator("tr", has_text=number)
        row.get_by_role("button", name="Check in").click()
        out.check("The hub gives the load a dock and checks it in", _visible(row.get_by_text("At the dock")))

        show(dispatcher, "dispatch")
        dispatcher.locator("tr", has_text=number).get_by_role("button", name="Plan").click()
        dispatcher.locator("[name=driver]").select_option("1")
        picture(dispatcher, "dispatch_board")
        dispatcher.click("text=Assign truck and driver")
        out.check("The dispatcher gives it a truck and a driver", _visible(dispatcher.locator("tr", has_text=number).get_by_text("Driver must check the truck")))

        show(driver, "driver")
        driver.wait_for_selector(f"text={number}")
        first_truck = driver.locator("dt:text-is('Truck') + dd").inner_text()
        for box in driver.locator("input[type=checkbox]").all():
            box.check()
        picture(driver, "driver_check")
        driver.click("text=All good")
        driver.click("text=Start the trip")
        out.check("The driver checks the truck and leaves", seen(driver, "Report a problem"))

        show(dispatcher, "live")
        begun = time.perf_counter()
        driver.get_by_text("The cargo is getting too warm").wait_for(timeout=60_000)
        waited = time.perf_counter() - begun
        dispatcher.get_by_text("act before the limit is reached").wait_for(timeout=10_000)
        left = int(dispatcher.locator(".alarm .huge").inner_text())
        with core() as conn:
            breaches = conn.execute("SELECT breach_count FROM shipments WHERE shipment_id = %s", (shipment,)).fetchone()[0]
        out.check("Driver and dispatcher are warned while the cargo is still within its limits", breaches == 0 and left > 0, f"after {waited:.0f} s, {left} minutes before the limit")
        out.check("The customer sees the warning too", seen(customer, "The cargo is getting too warm."))
        option = dispatcher.locator(".alarm tr", has=dispatcher.get_by_text("In time")).filter(has_text="Spare truck").first
        option.wait_for()
        picture(dispatcher, "warning")
        picture(driver, "driver_warning")
        time.sleep(3)  # the demo truck waits here until somebody acts
        show(admin, "system")
        out.check("The demo truck waits for a decision", seen(admin, "Paused at the warning"))
        option.get_by_role("button", name="Move the load").click()
        driver.get_by_text("The load is in truck").wait_for()
        second_truck = driver.locator("h2").first.inner_text()
        out.check("The load moves to a spare truck, and the driver sees it at once", second_truck != first_truck, f"{first_truck} to {second_truck}")
        with core() as conn:
            s.trucks += [r[0] for r in conn.execute("SELECT reefer_id FROM reefer_units WHERE unit_code IN (%s, %s)", (first_truck, second_truck)).fetchall()]

        driver.get_by_text("Hand over the cargo").click(timeout=90_000)
        driver.get_by_label("Name of the receiver").fill("Sana Malik")
        confirm = driver.get_by_role("button", name="Confirm the delivery")
        out.check("Without a signature the delivery cannot be confirmed", confirm.is_disabled())
        pad = driver.get_by_test_id("signature")
        pad.scroll_into_view_if_needed()
        box = pad.bounding_box()
        driver.mouse.move(box["x"] + 40, box["y"] + 70)
        driver.mouse.down()
        for n in range(1, 24):
            driver.mouse.move(box["x"] + 40 + n * 10, box["y"] + 60 + 28 * (-1) ** (n // 2))
        driver.mouse.up()
        picture(driver, "driver_deliver", True)
        confirm.click()
        out.check("The receiver signs and the driver hands over", seen(driver, "Sana Malik signed for 40 packages"))

        out.check("The customer sees the delivery and the signature", seen(customer, "Signed for") and seen(customer, "Moved to a spare truck"))
        picture(customer, "shipment", True)
        with customer.expect_popup() as popup:
            customer.click("text=Open the certificate")
        paper = popup.value
        paper.wait_for_selector("h1")
        text = paper.locator("body").inner_text()
        out.check("The certificate names the shipment, the rescue and the receiver", all(part in text for part in (number, second_truck, "Sana Malik")))
        picture(paper, "certificate")

        show(executive, "overview")
        out.check("The executive sees the value as saved", _visible(executive.locator("tr", has_text=number).get_by_text("PKR 4,000,000")))
        picture(executive, "overview", True)

    out.section("After the delivery: bill, claim, truck back to service")
    finance, fleet = office.window("finance"), office.window("fleet")
    show(customer, "invoices")
    out.check("The customer has a bill", _visible(customer.locator("tr", has_text=number).get_by_text("Not paid")))
    customer.locator("[name=shipment]").select_option(str(shipment))
    customer.fill("[name=amount]", "5000000")
    customer.fill("[name=reason]", "Two boxes arrived wet")
    customer.click("text=Send the claim")
    out.check("A claim above the declared value is refused, in plain words", _visible(customer.locator(".note.bad")), customer.locator(".note.bad").first.inner_text())
    customer.fill("[name=amount]", "50000")
    customer.click("text=Send the claim")
    out.check("A correct claim is accepted", seen(customer, "Your claim was sent"))
    show(finance, "finance")
    finance.fill("[name=search]", number)
    finance.click("text=Find")
    finance.locator("tr", has_text=number).get_by_role("button", name="Payment").click()
    finance.fill("[name=reference]", "HBL-TEST-1")
    finance.click("text=The money has arrived")
    finance.get_by_role("button", name="Paid", exact=True).click()
    out.check("Finance records the payment", _visible(finance.locator("tr", has_text=number).get_by_text("Paid", exact=True)))
    finance.get_by_role("button", name="Claims", exact=True).click()
    finance.get_by_role("button", name=number).click()
    finance.fill("[name=answer]", "Refund agreed for two boxes")
    finance.click("text=Approve the claim")
    out.check("Finance answers the claim, and the customer reads it", seen(finance, "Our answer:") and _again(customer, "invoices", "Refund agreed for two boxes"))
    show(fleet, "fleet")
    fleet.fill("[name=code]", first_truck)
    fleet.click("text=Find")
    fleet.fill("[name=work]", "Compressor replaced and tested")
    fleet.get_by_label("The temperature sensor was calibrated today").check()
    fleet.click("text=The truck is ready")
    fleet.get_by_role("button", name="All", exact=True).click()
    out.check("The rescued truck went to the workshop and returns", _visible(fleet.locator("tr", has_text=first_truck).get_by_text("Free")))

    out.section("Privacy between customers")
    other = office.window("customer2")
    show(other, f"my/{shipment}")
    out.check("Another customer cannot open the shipment", _visible(other.locator(".note.bad")) and number not in other.locator("main").inner_text(), other.locator(".note.bad").inner_text())
    show(other, "book")
    other.fill("[name=value]", "4000000")
    other.click("text=Book this shipment")
    out.check("A booking over the credit limit is refused", _visible(other.locator(".form .note.bad")), other.locator(".form .note.bad").inner_text())
    with core() as conn:
        out.check("The refused booking left nothing behind", conn.execute("SELECT max(shipment_id) FROM shipments").fetchone()[0] == shipment)


def _visible(locator, timeout: float = 10) -> bool:
    try:
        locator.first.wait_for(timeout=timeout * 1000)
        return True
    except TooLate:
        return False


def _again(page: Page, path: str, text: str) -> bool:
    page.reload()
    show(page, path)
    return seen(page, text)


def same_slot(out: Report, office: Office, s: Session) -> None:
    out.section("Two users, same slot")
    hub, winners = office.window("hub"), []
    show(hub, "hub")
    for n in range(5):
        hub.click("text=Let both book now")
        expect(hub.get_by_role("button", name="Let both book now")).to_be_enabled(timeout=15_000)
        cards = hub.get_by_test_id("attempt")
        out.check(f"Round {n + 1}: one booking, one refusal", cards.get_by_text("Booked", exact=True).count() == 1 and cards.get_by_text("Refused", exact=True).count() == 1)
        winners.append(cards.filter(has=hub.get_by_text("Booked", exact=True)).locator("h3").inner_text())
    hub.get_by_test_id("attempt").first.scroll_into_view_if_needed()
    picture(hub, "same_slot")
    out(f"Winners: {', '.join(winners)}")


def nobody_acts(out: Report, office: Office, s: Session) -> None:
    out.section("Nobody acts: breach, quality decision, Finish demo")
    admin = office.window("admin")
    with scenario(admin, "cooling-failure", "Fast"):
        admin.click("text=Start a trip now")
        note = admin.locator(".note", has_text="is on the road")
        note.wait_for(timeout=20_000)
        number = re.search(r"CRLP-9-\d+", note.inner_text())[0]
        with core() as conn:
            shipment, truck = conn.execute("SELECT shipment_id, reefer_id FROM shipments WHERE tracking_number = %s", (number,)).fetchone()
        s.shipments.append(shipment)
        s.trucks.append(truck)
        admin.locator("tr", has_text=number).get_by_role("button", name="Drive on, nobody acts").click(timeout=60_000)
        quality = office.window("compliance")
        show(quality, "quality")
        quality.get_by_role("button", name=number).click(timeout=60_000)
        out.check("The breach becomes a case for the quality officer", seen(quality, "Decide about the cargo"), number)
        picture(quality, "breach_case", True)
        quality.fill("[name=reason]", "Vaccines were above their limit for too long")
        quality.fill("[name=action]", "Alarm test before each departure")
        quality.locator("form button").click()
        quality.get_by_role("button", name=re.compile("^Decided")).click()
        out.check("The decision is stored with its reason", _visible(quality.locator("tr", has_text=number)) and seen(quality, "Cargo rejected"))
        show(admin, "system")
        picture(admin, "system", True)
        admin.click("text=Finish demo")
        done = admin.locator(".note", has_text="Delivered")
        done.wait_for(timeout=30_000)
        out.check("Finish demo closes the open shipments and frees the truck", seen(admin, "No demo is open"), done.inner_text())
        with core() as conn:
            out.check("The truck can drive again", conn.execute("SELECT health_status FROM reefer_units WHERE reefer_id = %s", (truck,)).fetchone()[0] == "AVAILABLE")


def every_page(out: Report, office: Office, _: Session) -> None:
    out.section("Every role opens its pages, on a laptop and on a phone")
    for username, (paths, foreign) in ROLES.items():
        wide, missing = [], []
        page = office.window(username)
        for path in paths:
            for size in (LAPTOP, PHONE):
                page.set_viewport_size(size)
                show(page, path)
                wide += [f"{path} at {size['width']}"] if office.look(page) else []
            missing += [path] if not page.locator(".shows").count() else []
        show(page, foreign)
        refused = page.locator("h1").inner_text() == "This page belongs to another role"
        out.check(f"{username} opens {len(paths)} pages, and not those of others", not wide and not missing and refused, "; ".join([*(f"too wide: {w}" for w in wide), *(f"no course panel: {m}" for m in missing), *([] if refused else [f"{foreign} is open"])]))
        page.context.close()
    driver = office.window("driver2", PHONE)
    for path in ("driver", "driver/road", "driver/deliver"):
        show(driver, path)
        office.look(driver)
    out.check("driver2: 3 steps, nothing to do yet", seen(driver, "There is nothing to hand over now"))
    visitor = office.window()
    for path in ("", "quote", "track/CRLP-9-0000001", "signin"):
        for size in (LAPTOP, PHONE):
            visitor.set_viewport_size(size)
            show(visitor, path)
            if office.look(visitor):
                out.check(f"Public page {path!r} fits", False)
    visitor.set_viewport_size(LAPTOP)
    show(visitor, "")
    picture(visitor, "home")

    out.section("Errors in plain words")
    show(visitor, "track/CRLP-9-9999999")
    out.check("Unknown tracking number", _visible(visitor.locator(".note.bad")), visitor.locator(".note.bad").inner_text())
    show(visitor, "dispatch")
    out.check("Without a sign-in every desk leads to the sign-in page", visitor.locator("h1").inner_text() == "Sign in")
    visitor.fill("[name=username]", "customer")
    visitor.fill("[name=password]", "wrong")
    visitor.click("main button:text-is('Sign in')")
    out.check("Wrong password", _visible(visitor.locator(".note.bad")), visitor.locator(".note.bad").inner_text())
    visitor.reload()
    show(visitor, "signin")
    for key in ("Tab",) * 12:  # a mouse is not needed
        visitor.keyboard.press(key)
        if visitor.evaluate("document.activeElement.name") == "username":
            break
    visitor.keyboard.type("customer")
    visitor.keyboard.press("Tab")
    visitor.keyboard.type(PASSWORD)
    visitor.keyboard.press("Enter")
    out.check("Sign-in with the keyboard only", seen(visitor, "Sign out"))


def lab(out: Report, office: Office, _: Session) -> None:
    out.section("Database lab")
    page = office.window("admin")
    show(page, "lab/2")
    page.click("text=Run it")
    out.check("Part 2: a query runs on the live data", _visible(page.get_by_text(re.compile(r"rows in"))), page.get_by_text(re.compile(r"rows in")).first.inner_text())
    show(page, "lab/3")
    page.click("text=Measure both now")
    verdict = page.get_by_text(re.compile("times less time"))
    out.check("Part 3: the fast version is faster", _visible(verdict, 60), verdict.first.inner_text())
    picture(page, "lab_indexes", True)
    show(page, "lab/4")
    for name in ("Deadlock", "Lost update", "Non-repeatable read", "Write skew"):
        for version in ("Problem", "Cure"):
            page.get_by_role("button", name=name, exact=True).click()
            page.get_by_role("button", name=re.compile(f"^{version}")).click()
            page.click("text=Run both sessions")
            page.get_by_role("button", name="Next step").click(timeout=20_000)
            page.click("text=Show all")
            verdict = page.locator(".card > .note").last
            out.check(f"Part 4: {name}, {version.lower()}", _visible(verdict), verdict.inner_text())
            if (name, version) == ("Deadlock", "Problem"):
                office.look(page)
                picture(page, "lab_deadlock", True)
    show(page, "lab/5")
    out.check("Part 5: fragments and delays", seen(page, "Rows that each hub owns") and seen(page, "Recorded result"))
    show(page, "lab/6")
    page.click("text=Measure both now")
    out.check("Part 6: the aggregation with and without its index", _visible(page.get_by_text("Without the index"), 60))
    office.look(page)


def databases_down(out: Report, office: Office, _: Session) -> None:
    out.section("A database stops, and the status page shows it")
    page = office.window("admin")
    show(page, "system")
    office.expected_errors = True
    hub = page.locator("tr", has_text="Lahore hub").first
    start, limit = time.perf_counter(), 10
    docker("stop", "--time", "5", "crlp-pg_lhr-1")
    stopped = time.perf_counter()
    down = _visible(hub.get_by_text("Does not answer"), 20)
    took = time.perf_counter() - stopped
    out.check("The stopped Lahore hub is shown within 10 seconds", down and took <= limit, f"{took:.1f} s after it stopped, {time.perf_counter() - start:.1f} s after the command")
    picture(page, "hub_down", True)
    docker("start", "crlp-pg_lhr-1")
    started = time.perf_counter()
    up = _visible(hub.get_by_text("Working"), 30)
    took = time.perf_counter() - started
    out.check("The started hub is shown within 10 seconds", up and took <= limit, f"{took:.1f} s")
    docker("stop", "--time", "20", "crlp-core_db-1")
    try:
        page.reload()
        out.check("Without the main database the page still loads and says so", _visible(page.locator("tr", has_text="Main database").get_by_text("Does not answer"), 25))
    finally:
        docker("start", "crlp-core_db-1")
    out.check("The main database is back", _visible(page.locator("tr", has_text="Main database").get_by_text("Working"), 60))
    office.expected_errors = False
    settle()


def whole_app(out: Report, office: Office) -> None:
    out.section("The whole app")
    root = urllib.request.urlopen(API + "/", timeout=10).read().decode()
    files = {name: urllib.request.urlopen(API + name, timeout=10).read().decode() for name in re.findall(r'(?:src|href)="(/[^"]+\.(?:js|css|svg))"', root)}
    coded = {c.upper() for name, text in files.items() if name.endswith((".css", ".svg")) for c in re.findall(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", text)}
    out.check("Only the four palette colours are on the screen", office.colours <= PALETTE, ", ".join(sorted(office.colours)))
    out.check("Only the four palette colours are in the styles", coded <= PALETTE, ", ".join(sorted(coded)))
    out.check("Nothing is loaded from the internet", not office.outside, ", ".join(sorted(office.outside)[:3]))
    out.check("The shared password is on no page and in no file", not office.leaks and not any(PASSWORD in text for text in (root, *files.values())))
    out.check("No error in any browser window", not office.problems, "; ".join(office.problems[:5]))


def last_booking() -> int:
    with core() as conn:
        return conn.execute("SELECT max(reservation_id) FROM dock_reservations").fetchone()[0]


def demo_settings() -> dict | None:
    with mongo() as client:
        return client["crlp_demo"]["settings"].find_one({"_id": "demo"})


def forget(s: Session, bookings_before: int, settings_before: dict | None) -> None:
    """Removes the bookings of "Two users, same slot" and what the story added to the portal tables. Session.remove() deletes the shipments."""
    settle()
    for hub in HUBS:
        with pg(hub["host"], hub["db"]) as node:
            node.execute(f"DELETE FROM dock_reservations_{hub['tag']} WHERE reservation_id > %s", (bookings_before,))
    with core() as conn:
        for table in ("dock_audit_log", "dock_reservations"):
            conn.execute(f"DELETE FROM {table} WHERE reservation_id > %s", (bookings_before,))
        ids = (s.shipments,)
        conn.execute("DELETE FROM bill_payments WHERE manifest_id IN (SELECT manifest_id FROM cargo_manifests WHERE shipment_id = ANY(%s))", ids)
        for table in ("claims", "cargo_decisions", "proofs_of_delivery"):
            conn.execute(f"DELETE FROM {table} WHERE shipment_id = ANY(%s)", ids)
        for table in ("road_reports", "truck_checks"):
            conn.execute(f"DELETE FROM {table} WHERE trip_id IN (SELECT trip_id FROM driver_trips WHERE shipment_id = ANY(%s))", ids)
        conn.execute("DELETE FROM driver_trips WHERE shipment_id = ANY(%s)", ids)
        conn.execute("DELETE FROM truck_service WHERE reefer_id = ANY(%s)", (s.trucks,))
    with mongo() as client:
        client["crlp_demo"]["runs"].delete_many({"_id": {"$in": s.shipments}})
        client["crlp_demo"]["settings"].delete_many({})  # back to the choices from before the test
        if settings_before:
            client["crlp_demo"]["settings"].insert_one(settings_before)


SECTIONS = {"story": story, "slot": same_slot, "breach": nobody_acts, "roles": every_page, "lab": lab, "down": databases_down}


def main(*wanted: str) -> bool:
    """All sections, or only the named ones. Pictures for the report are taken if WEB_PICTURES=yes."""
    out, s, bookings_before = Report("web_app", "The web app in a real browser"), Session(), last_booking()
    settings_before = demo_settings()
    with sync_playwright() as play:
        browser = play.chromium.launch()
        office = Office(browser)
        out(f"Chromium {browser.version}")
        try:
            for name in wanted or SECTIONS:
                SECTIONS[name](out, office, s)
            whole_app(out, office)
        except Exception:
            # The browser tool puts typed text, so also the password, into its error messages
            out.check("The test ran to its end", False, traceback.format_exc().replace(PASSWORD, "(hidden)"))
            with core() as conn, mongo() as client:
                for ship in s.shipments:
                    state = conn.execute("SELECT shipment_status, breach_count, (SELECT count(*) FROM compliance_breach_alerts a WHERE a.shipment_id = s.shipment_id) FROM shipments s WHERE shipment_id = %s", (ship,)).fetchone()
                    packets = {kind: client["crlp_telemetry"]["sensor_logs"].count_documents({"shipment_id": ship, "sync_state": kind}) for kind in ("NEW", "DONE")}
                    out(f"Shipment {ship}: status, breaches, alerts {state}; readings {packets}")
            for page in (p for c in browser.contexts for p in c.pages):
                out(f"Open window: {page.url}: {' | '.join(page.locator('.note.bad, h1').all_inner_texts())}")
        finally:
            browser.close()
            forget(s, bookings_before, settings_before)
            s.remove()
    equal, detail = hubs_equal_core()
    out.check("All three hubs equal the core database after the demo", equal, detail)
    return out.close()

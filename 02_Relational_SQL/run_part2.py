"""Part 2: runs the advanced queries and the programming tests on a copy of the seed data."""
from harness import Report, drop_lab, make_lab, psql


def main() -> bool:
    make_lab()
    out = Report("part2_queries", "Part 2.2: advanced queries")
    done = psql("crlp_lab", "02_Relational_SQL/02_advanced_queries.sql")
    out(done.stdout)
    out.check("All six queries returned rows", done.returncode == 0 and done.stdout.count(" rows)") == 6 and "(0 rows)" not in done.stdout)
    ok = out.close()

    out = Report("part2_programming_tests", "Part 2.3: views, functions, procedures and triggers")
    done = psql("crlp_lab", "02_Relational_SQL/05_programming_tests.sql")
    out(done.stdout)
    out.check("Success and failure cases", done.returncode == 0 and "FAIL" not in done.stdout)
    ok = out.close() and ok

    out = Report("part2_life_cycle_tests", "Shipment life cycle: status rules, audit, outbox, duplicates and privileges")
    done = psql("crlp_lab", "02_Relational_SQL/06_business_logic_tests.sql")
    out(done.stdout)
    out.check("Success and failure cases", done.returncode == 0 and "FAIL" not in done.stdout)
    ok = out.close() and ok

    out = Report("part2_spoilage_tests", "Early warnings, rescue options and decisions")
    done = psql("crlp_lab", "02_Relational_SQL/08_spoilage_prevention_tests.sql")
    out(done.stdout)
    out.check("Success and failure cases", done.returncode == 0 and "FAIL" not in done.stdout)
    ok = out.close() and ok

    out = Report("part2_portal_tests", "Customers, drivers, quality, fleet and finance, with row-level privacy")
    added = psql("crlp_lab", "02_Relational_SQL/09_company_portals.sql", "core_db", "--single-transaction", "-q")
    done = psql("crlp_lab", "02_Relational_SQL/10_company_portals_tests.sql")
    out(added.stdout + done.stdout)
    out.check("Success and failure cases", added.returncode == done.returncode == 0 and "FAIL" not in done.stdout)
    ok = out.close() and ok
    drop_lab()
    return ok

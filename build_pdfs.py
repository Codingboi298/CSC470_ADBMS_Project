r"""
CSC 470 Advanced Databases - Semester Project PDF Builder (Group 9, Seed 9)
Generates:
  1. 01_Proposal_and_Architecture\Week12_Proposal.pdf (strictly 1 page)
  2. CRLP_Group9_Final_Report.pdf (strictly <= 18 pages)
  3. Evidence preview PNGs in 07_Evidence_Appendix\screenshots\
     and scratch preview folder for visual inspection.
Zero third-party dependencies beyond PyMuPDF and headless Chrome/Edge.
"""

from __future__ import annotations

import html
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent
PROPOSAL_MD = ROOT / "01_Proposal_and_Architecture" / "Week12_Proposal.md"
PROPOSAL_PDF = ROOT / "01_Proposal_and_Architecture" / "Week12_Proposal.pdf"
FINAL_PDF = ROOT / "CRLP_Group9_Final_Report.pdf"
SCREENSHOTS_DIR = ROOT / "07_Evidence_Appendix" / "screenshots"
SCRATCH_PREVIEW_DIR = ROOT / ".build" / "pdf_previews"

BROWSER_PATHS = [
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
]


def find_browser() -> Path:
    for path in BROWSER_PATHS:
        if path.exists():
            return path
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return Path(found)
    raise FileNotFoundError("No Chrome, Edge or Chromium browser was found.")


# ---------------------------------------------------------------------------
# Inline Crisp SVG Diagrams
# ---------------------------------------------------------------------------

def svg_architecture_diagram() -> str:
    return """
<div class="diagram-card">
  <div class="diagram-title">Figure 1.1: Internal DBMS Subsystems &amp; 3-Site Polyglot Deployment Architecture</div>
  <svg viewBox="0 0 920 390" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="CRLP System Architecture">
    <defs>
      <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#334155"/>
      </marker>
      <marker id="arrBlue" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#1D4ED8"/>
      </marker>
      <marker id="arrRed" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#DC2626"/>
      </marker>
    </defs>

    <!-- Client / Edge Layer -->
    <rect x="20" y="12" width="420" height="46" rx="6" fill="#EFF6FF" stroke="#2563EB" stroke-width="1.5"/>
    <text x="230" y="31" text-anchor="middle" font-size="11" font-weight="700" fill="#1E3A8A">Hub Dispatch Terminals &amp; Billing API (OLTP — CP)</text>
    <text x="230" y="47" text-anchor="middle" font-size="9.5" fill="#1E40AF">OP1 Dock Reserve (120 req/s) | OP2 Reefer Dispatch | OP7 3-Site Join</text>

    <rect x="480" y="12" width="420" height="46" rx="6" fill="#ECFDF5" stroke="#059669" stroke-width="1.5"/>
    <text x="690" y="31" text-anchor="middle" font-size="11" font-weight="700" fill="#065F46">Reefer Truck IoT Gateways (Stream — AP / BASE)</text>
    <text x="690" y="47" text-anchor="middle" font-size="9.5" fill="#047857">OP3 2,500 msg/s JSON Sensor Bursts (6.52% Late / Dup / Out-of-Order)</text>

    <line x1="230" y1="58" x2="230" y2="82" stroke="#1D4ED8" stroke-width="1.6" marker-end="url(#arrBlue)"/>
    <line x1="690" y1="58" x2="690" y2="82" stroke="#334155" stroke-width="1.6" marker-end="url(#arr)"/>

    <!-- Internal DBMS Box -->
    <rect x="20" y="84" width="480" height="162" rx="8" fill="#F8FAFC" stroke="#0F2942" stroke-width="1.8"/>
    <rect x="20" y="84" width="480" height="24" rx="8" fill="#0F2942"/>
    <text x="260" y="100" text-anchor="middle" font-size="10.5" font-weight="700" fill="#FFFFFF">INTERNAL RELATIONAL DBMS (SQL Server 2025 / Distributed PostgreSQL 17.5)</text>

    <rect x="35" y="116" width="450" height="34" rx="4" fill="#FFFFFF" stroke="#94A3B8"/>
    <text x="260" y="131" text-anchor="middle" font-size="10" font-weight="700" fill="#0F172A">1. Query Processor: Parser -> Algebraic Rewrite -> Cost Optimizer</text>
    <text x="260" y="144" text-anchor="middle" font-size="8.8" fill="#475569">Selection/Projection Pushdown, SARGable Rewrites, Stats/Histograms, Indexed Views</text>

    <rect x="35" y="158" width="450" height="34" rx="4" fill="#FFFFFF" stroke="#94A3B8"/>
    <text x="260" y="173" text-anchor="middle" font-size="10" font-weight="700" fill="#0F172A">2. Transaction &amp; Lock Manager: Strict 2PL / MVCC / 2PC</text>
    <text x="260" y="186" text-anchor="middle" font-size="8.8" fill="#475569">UPDLOCK/HOLDLOCK, Isolation Levels, Wait-For Graph Deadlock Detector, PREPARE TX</text>

    <rect x="35" y="200" width="450" height="34" rx="4" fill="#FFFFFF" stroke="#94A3B8"/>
    <text x="260" y="215" text-anchor="middle" font-size="10" font-weight="700" fill="#0F172A">3. Buffer Pool &amp; Storage Manager: B+ Trees (h=3) &amp; WAL</text>
    <text x="260" y="228" text-anchor="middle" font-size="8.8" fill="#475569">8 KB Pages, Covering Indexes, Hash Partitions, Checkpoint + FULL/LOG PITR (RPO=0s)</text>

    <!-- Polyglot NoSQL + Sync Worker -->
    <rect x="540" y="84" width="360" height="74" rx="8" fill="#F0FDF4" stroke="#15803D" stroke-width="1.8"/>
    <text x="720" y="103" text-anchor="middle" font-size="10.5" font-weight="700" fill="#14532D">POLYGLOT NoSQL STORE (MongoDB 8.0.10)</text>
    <text x="720" y="120" text-anchor="middle" font-size="9.2" fill="#166534">Collection: crlp_telemetry.sensor_logs (50,000+ JSON Docs)</text>
    <text x="720" y="134" text-anchor="middle" font-size="8.8" fill="#166534">Embedded metrics + GeoJSON 2dsphere | Idempotent (Reefer, TS, Seq)</text>
    <text x="720" y="148" text-anchor="middle" font-size="8.8" fill="#15803D">Minimal Indexes (idx_reefer_rec, 2dsphere) -> Avoids 2.98x Write Amp</text>

    <rect x="540" y="176" width="360" height="70" rx="8" fill="#FEF2F2" stroke="#DC2626" stroke-width="1.5"/>
    <text x="720" y="196" text-anchor="middle" font-size="10.2" font-weight="700" fill="#991B1B">Async Cross-System Breach Sync Worker (Python)</text>
    <text x="720" y="213" text-anchor="middle" font-size="9" fill="#7F1D1D">Deduplicates bursts; pushes ONLY verified breaches (2.46% of readings)</text>
    <text x="720" y="228" text-anchor="middle" font-size="9" fill="#7F1D1D">Fires SQL Server trg_Telemetry_Breach_Audit -> CRITICAL / BREACHED</text>

    <line x1="720" y1="158" x2="720" y2="174" stroke="#DC2626" stroke-width="1.6" marker-end="url(#arrRed)"/>
    <line x1="540" y1="211" x2="502" y2="175" stroke="#DC2626" stroke-width="1.8" marker-end="url(#arrRed)"/>
    <text x="520" y="182" text-anchor="middle" font-size="8" font-weight="700" fill="#B91C1C">OP6</text>

    <!-- Arrows down to 3 sites -->
    <line x1="160" y1="246" x2="155" y2="282" stroke="#334155" stroke-width="1.6" marker-end="url(#arr)"/>
    <line x1="260" y1="246" x2="460" y2="282" stroke="#334155" stroke-width="1.6" marker-end="url(#arr)"/>
    <line x1="360" y1="246" x2="765" y2="282" stroke="#334155" stroke-width="1.6" marker-end="url(#arr)"/>

    <!-- 3 Distributed Sites -->
    <rect x="20" y="284" width="270" height="84" rx="7" fill="#EFF6FF" stroke="#1E40AF" stroke-width="1.6"/>
    <text x="155" y="302" text-anchor="middle" font-size="10.2" font-weight="700" fill="#1E3A8A">Site 1: KHI-HUB (Port :5431)</text>
    <text x="155" y="317" text-anchor="middle" font-size="8.8" fill="#1E40AF">Shipments (45,807) + Manifests (37,582)</text>
    <text x="155" y="331" text-anchor="middle" font-size="8.8" fill="#1E40AF">Customers_Ops (12,000) | PUB pub_khi</text>
    <text x="155" y="346" text-anchor="middle" font-size="8.5" fill="#334155">+ Physical Standby (:5434, 199.1 ms promote)</text>
    <text x="155" y="360" text-anchor="middle" font-size="8.2" fill="#475569">Maritime Imports &amp; Export Cold Storage</text>

    <rect x="325" y="284" width="270" height="84" rx="7" fill="#EFF6FF" stroke="#1E40AF" stroke-width="1.6"/>
    <text x="460" y="302" text-anchor="middle" font-size="10.2" font-weight="700" fill="#1E3A8A">Site 2: LHR-HUB (Port :5432)</text>
    <text x="460" y="317" text-anchor="middle" font-size="8.8" fill="#1E40AF">Shipments (41,999) + Manifests (34,373)</text>
    <text x="460" y="331" text-anchor="middle" font-size="8.8" fill="#1E40AF">Central Customers_Billing_PII (12,000)</text>
    <text x="460" y="346" text-anchor="middle" font-size="8.5" fill="#334155">FDW Coordinator (40.83 ms 3-Site Join)</text>
    <text x="460" y="360" text-anchor="middle" font-size="8.2" fill="#475569">M-2 Corridor &amp; Dry Port Cross-Dock</text>

    <rect x="630" y="284" width="270" height="84" rx="7" fill="#EFF6FF" stroke="#1E40AF" stroke-width="1.6"/>
    <text x="765" y="302" text-anchor="middle" font-size="10.2" font-weight="700" fill="#1E3A8A">Site 3: ISB-HUB (Port :5433)</text>
    <text x="765" y="317" text-anchor="middle" font-size="8.8" fill="#1E40AF">Shipments (22,194) + Manifests (18,045)</text>
    <text x="765" y="331" text-anchor="middle" font-size="8.8" fill="#1E40AF">Customers_Ops (12,000) | SUB sub_isb_khi</text>
    <text x="765" y="346" text-anchor="middle" font-size="8.5" fill="#334155">Async Lag: 3.02 ms avg local</text>
    <text x="765" y="360" text-anchor="middle" font-size="8.2" fill="#475569">Northern Border &amp; Vaccine Distribution</text>

    <!-- WAN Replication bar -->
    <line x1="290" y1="326" x2="323" y2="326" stroke="#1D4ED8" stroke-width="1.6" marker-end="url(#arrBlue)" marker-start="url(#arrBlue)"/>
    <line x1="595" y1="326" x2="628" y2="326" stroke="#1D4ED8" stroke-width="1.6" marker-end="url(#arrBlue)" marker-start="url(#arrBlue)"/>
    <text x="460" y="383" text-anchor="middle" font-size="8.8" font-weight="600" fill="#1E40AF">Inter-City WAN Link (Simulated 35–60 ms RTT | Quorum W=2, R=2 CP for Bookings | Async PUB/SUB for Transit Reads)</text>
  </svg>
</div>
"""


def svg_er_diagram() -> str:
    # 10 normalized tables with PK/FK and clean orthogonal relationships
    return """
<div class="diagram-card">
  <div class="diagram-title">Figure 2.1: CRLP 10-Table Normalized 3NF / BCNF Entity-Relationship Schema</div>
  <svg viewBox="0 0 920 430" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="CRLP 10-Table ER Diagram">
    <defs>
      <marker id="erArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5.5" markerHeight="5.5" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#475569"/>
      </marker>
    </defs>

    <!-- Helper style via inline rects -->
    <!-- Row 1: Hubs, Loading_Docks, Reefer_Units, Customers -->
    <!-- Hubs -->
    <rect x="18" y="14" width="188" height="92" rx="5" fill="#FFFFFF" stroke="#0F2942" stroke-width="1.5"/>
    <rect x="18" y="14" width="188" height="20" rx="5" fill="#0F2942"/>
    <text x="112" y="28" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">Hubs (3 rows)</text>
    <text x="26" y="46" font-size="8.2" font-weight="700" fill="#1E3A8A">PK Hub_ID (INT)</text>
    <text x="26" y="59" font-size="8.2" fill="#334155">UK Hub_Code | Hub_Name</text>
    <text x="26" y="72" font-size="8.2" fill="#334155">City, Province, Region_Zone</text>
    <text x="26" y="85" font-size="8.2" fill="#334155">Created_At (DATETIME2)</text>

    <!-- Loading_Docks -->
    <rect x="242" y="14" width="204" height="92" rx="5" fill="#FFFFFF" stroke="#0F2942" stroke-width="1.5"/>
    <rect x="242" y="14" width="204" height="20" rx="5" fill="#0F2942"/>
    <text x="344" y="28" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">Loading_Docks (150 rows)</text>
    <text x="250" y="46" font-size="8.2" font-weight="700" fill="#1E3A8A">PK Dock_ID (INT)</text>
    <text x="250" y="59" font-size="8.2" font-weight="600" fill="#0369A1">FK Hub_ID -&gt; Hubs</text>
    <text x="250" y="72" font-size="8.2" fill="#334155">UK (Hub_ID, Dock_Code), (Dock_ID, Hub_ID)</text>
    <text x="250" y="85" font-size="8.2" fill="#334155">Temp_Zone_Min/Max_C, Max_Cap_Kg</text>
    <text x="250" y="98" font-size="8.2" fill="#334155">Dock_Status (OPERATIONAL/OFFLINE...)</text>

    <!-- Reefer_Units -->
    <rect x="478" y="14" width="204" height="92" rx="5" fill="#FFFFFF" stroke="#0F2942" stroke-width="1.5"/>
    <rect x="478" y="14" width="204" height="20" rx="5" fill="#0F2942"/>
    <text x="580" y="28" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">Reefer_Units (3,500 rows)</text>
    <text x="486" y="46" font-size="8.2" font-weight="700" fill="#1E3A8A">PK Reefer_ID (INT)</text>
    <text x="486" y="59" font-size="8.2" font-weight="600" fill="#0369A1">FK Home_Hub_ID -&gt; Hubs</text>
    <text x="486" y="72" font-size="8.2" fill="#334155">UK Unit_Code | Unit_Type</text>
    <text x="486" y="85" font-size="8.2" fill="#334155">Min/Max_Temp_Cap_C, Payload_Cap_Kg</text>
    <text x="486" y="98" font-size="8.2" fill="#334155">Health_Status, Last_Calibration_Date</text>

    <!-- Customers -->
    <rect x="708" y="14" width="194" height="92" rx="5" fill="#FFFFFF" stroke="#0F2942" stroke-width="1.5"/>
    <rect x="708" y="14" width="194" height="20" rx="5" fill="#0F2942"/>
    <text x="805" y="28" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">Customers (12,000 rows)</text>
    <text x="716" y="46" font-size="8.2" font-weight="700" fill="#1E3A8A">PK Customer_ID (INT)</text>
    <text x="716" y="59" font-size="8.2" font-weight="600" fill="#0369A1">FK Primary_Hub_ID -&gt; Hubs</text>
    <text x="716" y="72" font-size="8.2" fill="#334155">Company_Name, Customer_Tier</text>
    <text x="716" y="85" font-size="8.2" fill="#334155">UK Tax_NTN | Credit_Limit_PKR</text>
    <text x="716" y="98" font-size="8.2" fill="#334155">Contact_Email, Created_At</text>

    <!-- Row 2: Dock_Reservations, Shipments, Cargo_Manifests -->
    <!-- Dock_Reservations -->
    <rect x="18" y="152" width="234" height="114" rx="5" fill="#FFFBEB" stroke="#B45309" stroke-width="1.6"/>
    <rect x="18" y="152" width="234" height="20" rx="5" fill="#B45309"/>
    <text x="135" y="166" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">Dock_Reservations (104,050 | Contended)</text>
    <text x="26" y="184" font-size="8.2" font-weight="700" fill="#78350F">PK Reservation_ID (BIGINT)</text>
    <text x="26" y="197" font-size="8.2" font-weight="600" fill="#0369A1">FK (Dock_ID, Hub_ID) -&gt; Loading_Docks*</text>
    <text x="26" y="210" font-size="8.2" font-weight="600" fill="#0369A1">FK Shipment_ID -&gt; Shipments</text>
    <text x="26" y="223" font-size="8.2" fill="#334155">Slot_Start_UTC, Slot_End_UTC</text>
    <text x="26" y="236" font-size="8.2" fill="#334155">Reservation_Status, Row_Ver (RV)</text>
    <text x="26" y="250" font-size="7.8" font-weight="700" fill="#92400E">UQ UX_DockRes_ActiveSlot (Filtered)</text>

    <!-- Shipments -->
    <rect x="314" y="148" width="276" height="122" rx="5" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.8"/>
    <rect x="314" y="148" width="276" height="20" rx="5" fill="#1D4ED8"/>
    <text x="452" y="162" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">Shipments (110,000 rows — Core Hub)</text>
    <text x="322" y="180" font-size="8.2" font-weight="700" fill="#1E3A8A">PK Shipment_ID (BIGINT) | UK Tracking_Number</text>
    <text x="322" y="193" font-size="8.2" font-weight="600" fill="#0369A1">FK Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID</text>
    <text x="322" y="206" font-size="8.2" fill="#334155">Cargo_Category (VACCINE/PHARMA/DAIRY...)</text>
    <text x="322" y="219" font-size="8.2" fill="#334155">Req_Min/Max_Temp_C, Cargo_Weight_Kg</text>
    <text x="322" y="232" font-size="8.2" fill="#334155">Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline</text>
    <text x="322" y="245" font-size="8.2" fill="#334155">Shipment_Status, Dispatched_At, Delivered_At</text>
    <text x="322" y="258" font-size="7.8" font-weight="700" fill="#B91C1C">Breach_Count* (Trigger-maintained denorm.)</text>

    <!-- Cargo_Manifests -->
    <rect x="652" y="152" width="250" height="114" rx="5" fill="#FFFFFF" stroke="#0F2942" stroke-width="1.5"/>
    <rect x="652" y="152" width="250" height="20" rx="5" fill="#0F2942"/>
    <text x="777" y="166" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">Cargo_Manifests (90,000 rows)</text>
    <text x="660" y="184" font-size="8.2" font-weight="700" fill="#1E3A8A">PK Manifest_ID (BIGINT)</text>
    <text x="660" y="197" font-size="8.2" font-weight="600" fill="#0369A1">FK/UK Shipment_ID -&gt; Shipments (1:1)</text>
    <text x="660" y="210" font-size="8.2" fill="#334155">Customs_Code, Total_Packages</text>
    <text x="660" y="223" font-size="8.2" fill="#334155">Gross_Weight_Kg, Billing_Amount_PKR</text>
    <text x="660" y="236" font-size="8.2" fill="#334155">Payment_Status, Issued_At</text>
    <text x="660" y="250" font-size="7.8" fill="#475569">CK_CargoManifests_Amount (&gt; 0)</text>

    <!-- Row 3: Dock_Audit_Log, ColdChain_Telemetry_Logs, Compliance_Breach_Alerts -->
    <!-- Dock_Audit_Log -->
    <rect x="18" y="308" width="220" height="96" rx="5" fill="#F8FAFC" stroke="#475569" stroke-width="1.5"/>
    <rect x="18" y="308" width="220" height="20" rx="5" fill="#475569"/>
    <text x="128" y="322" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">Dock_Audit_Log (10,000+ rows)</text>
    <text x="26" y="340" font-size="8.2" font-weight="700" fill="#1E3A8A">PK Audit_ID (BIGINT)</text>
    <text x="26" y="353" font-size="8.2" fill="#334155">Reservation_ID, Dock_ID, Shipment_ID</text>
    <text x="26" y="366" font-size="8.2" fill="#334155">Action_Type, Old_Status, New_Status</text>
    <text x="26" y="379" font-size="8.2" fill="#334155">Changed_By, Changed_At_UTC</text>
    <text x="26" y="393" font-size="7.8" fill="#475569">Written by trg_Dock_Reservation_Guard_And_Audit</text>

    <!-- ColdChain_Telemetry_Logs -->
    <rect x="278" y="304" width="320" height="106" rx="5" fill="#ECFDF5" stroke="#047857" stroke-width="1.7"/>
    <rect x="278" y="304" width="320" height="20" rx="5" fill="#047857"/>
    <text x="438" y="318" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">ColdChain_Telemetry_Logs (320,000 | Largest)</text>
    <text x="286" y="336" font-size="8.2" font-weight="700" fill="#065F46">PK Telemetry_ID (BIGINT)</text>
    <text x="286" y="349" font-size="8.2" font-weight="600" fill="#0369A1">FK Reefer_ID, Shipment_ID, Hub_ID</text>
    <text x="286" y="362" font-size="8.2" fill="#334155">Recorded_At_UTC, Received_At_UTC, Temp_C, Humidity_Pct</text>
    <text x="286" y="375" font-size="8.2" fill="#334155">Latitude, Longitude, Door_Open, Packet_Seq_No, Is_Duplicate</text>
    <text x="286" y="388" font-size="8.2" fill="#334155">Sensor_Payload_JSON (ISJSON=1) | Persisted Rec_Year, Rec_Month</text>
    <text x="286" y="401" font-size="7.8" font-weight="700" fill="#065F46">40.00% Top-1% Hot-Key Skew | 6.52% Late/Dup/Out-of-Order</text>

    <!-- Compliance_Breach_Alerts -->
    <rect x="642" y="308" width="260" height="96" rx="5" fill="#FEF2F2" stroke="#B91C1C" stroke-width="1.5"/>
    <rect x="642" y="308" width="260" height="20" rx="5" fill="#B91C1C"/>
    <text x="772" y="322" text-anchor="middle" font-size="9.5" font-weight="700" fill="#FFFFFF">Compliance_Breach_Alerts (7,871 rows)</text>
    <text x="650" y="340" font-size="8.2" font-weight="700" fill="#991B1B">PK Alert_ID (BIGINT)</text>
    <text x="650" y="353" font-size="8.2" font-weight="600" fill="#0369A1">FK Shipment_ID, Reefer_ID, Telemetry_ID, Hub_ID</text>
    <text x="650" y="366" font-size="8.2" fill="#334155">Observed_Temp_C, Allowed_Min/Max_Temp_C</text>
    <text x="650" y="379" font-size="8.2" fill="#334155">Severity (WARNING/CRITICAL), Resolution_Status</text>
    <text x="650" y="393" font-size="7.8" fill="#991B1B">Generated by trg_Telemetry_Breach_Audit</text>

    <!-- Relationship Connectors -->
    <!-- Hubs -> Loading_Docks (1:N) -->
    <line x1="206" y1="54" x2="240" y2="54" stroke="#475569" stroke-width="1.4" marker-end="url(#erArr)"/>
    <text x="223" y="49" text-anchor="middle" font-size="7.5" font-weight="700" fill="#475569">1:N</text>

    <!-- Hubs -> Shipments -->
    <path d="M 112 106 L 112 126 L 385 126 L 385 146" fill="none" stroke="#475569" stroke-width="1.3" marker-end="url(#erArr)"/>
    <text x="255" y="122" text-anchor="middle" font-size="7.5" font-weight="700" fill="#475569">Origin/Dest 1:N</text>

    <!-- Loading_Docks -> Dock_Reservations -->
    <path d="M 300 106 L 300 135 L 155 135 L 155 150" fill="none" stroke="#B45309" stroke-width="1.4" marker-end="url(#erArr)"/>
    <text x="200" y="144" text-anchor="middle" font-size="7.5" font-weight="700" fill="#B45309">1:N</text>

    <!-- Reefer_Units -> Shipments -->
    <path d="M 550 106 L 550 128 L 490 128 L 490 146" fill="none" stroke="#475569" stroke-width="1.4" marker-end="url(#erArr)"/>
    <text x="530" y="123" text-anchor="middle" font-size="7.5" font-weight="700" fill="#475569">1:N</text>

    <!-- Customers -> Shipments -->
    <path d="M 780 106 L 780 128 L 570 128 L 570 146" fill="none" stroke="#475569" stroke-width="1.4" marker-end="url(#erArr)"/>
    <text x="675" y="123" text-anchor="middle" font-size="7.5" font-weight="700" fill="#475569">1:N</text>

    <!-- Shipments -> Dock_Reservations -->
    <line x1="314" y1="208" x2="254" y2="208" stroke="#475569" stroke-width="1.4" marker-end="url(#erArr)"/>
    <text x="284" y="203" text-anchor="middle" font-size="7.5" font-weight="700" fill="#475569">1:N</text>

    <!-- Shipments -> Cargo_Manifests (1:1) -->
    <line x1="590" y1="208" x2="650" y2="208" stroke="#1D4ED8" stroke-width="1.5" marker-end="url(#erArr)"/>
    <text x="620" y="203" text-anchor="middle" font-size="7.5" font-weight="700" fill="#1D4ED8">1:0..1</text>

    <!-- Dock_Reservations -> Dock_Audit_Log -->
    <line x1="128" y1="266" x2="128" y2="306" stroke="#475569" stroke-width="1.4" marker-end="url(#erArr)"/>
    <text x="142" y="290" font-size="7.5" font-weight="700" fill="#475569">1:N</text>

    <!-- Shipments -> ColdChain_Telemetry_Logs -->
    <line x1="438" y1="270" x2="438" y2="302" stroke="#047857" stroke-width="1.5" marker-end="url(#erArr)"/>
    <text x="454" y="290" font-size="7.5" font-weight="700" fill="#047857">1:N</text>

    <!-- ColdChain_Telemetry_Logs -> Compliance_Breach_Alerts -->
    <line x1="598" y1="356" x2="640" y2="356" stroke="#B91C1C" stroke-width="1.5" marker-end="url(#erArr)"/>
    <text x="619" y="350" text-anchor="middle" font-size="7.5" font-weight="700" fill="#B91C1C">1:N</text>

    <!-- Shipments -> Compliance_Breach_Alerts -->
    <path d="M 550 270 L 550 288 L 760 288 L 760 306" fill="none" stroke="#B91C1C" stroke-width="1.3" stroke-dasharray="4,2" marker-end="url(#erArr)"/>
    <text x="665" y="284" text-anchor="middle" font-size="7.5" font-weight="700" fill="#B91C1C">1:N Breach Tracking</text>

    <text x="460" y="424" text-anchor="middle" font-size="8.2" fill="#475569">*Controlled Denormalizations: Dock_Reservations.Hub_ID (composite FK guard) &amp; Shipments.Breach_Count (trigger-maintained O(1) counter).</text>
  </svg>
</div>
"""


def svg_concurrency_graphs() -> str:
    return """
<div class="diagram-card">
  <div class="diagram-title">Figure 4.1: Conflict Precedence Graphs (S<sub>A</sub> Acyclic vs. S<sub>B</sub> Cyclic) &amp; Live Deadlock Wait-For Graph</div>
  <svg viewBox="0 0 920 205" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Precedence and Deadlock Wait-For Graphs">
    <defs>
      <marker id="gArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#1E40AF"/>
      </marker>
      <marker id="gRed" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#DC2626"/>
      </marker>
    </defs>

    <!-- Panel 1: S_A Acyclic -->
    <rect x="12" y="10" width="320" height="184" rx="7" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.4"/>
    <text x="172" y="29" text-anchor="middle" font-size="9.8" font-weight="700" fill="#1E3A8A">Schedule S_A: Acyclic DAG (Serializable)</text>
    <text x="172" y="43" text-anchor="middle" font-size="8.2" fill="#1E40AF">Equivalent Serial Order: &lt;T1, T3, T2, T4&gt; | Strict 2PL: YES</text>

    <circle cx="56" cy="112" r="20" fill="#FFFFFF" stroke="#1D4ED8" stroke-width="1.8"/>
    <text x="56" y="116" text-anchor="middle" font-size="11" font-weight="700" fill="#1E3A8A">T1</text>

    <circle cx="136" cy="84" r="20" fill="#FFFFFF" stroke="#1D4ED8" stroke-width="1.8"/>
    <text x="136" y="88" text-anchor="middle" font-size="11" font-weight="700" fill="#1E3A8A">T3</text>

    <circle cx="216" cy="140" r="20" fill="#FFFFFF" stroke="#1D4ED8" stroke-width="1.8"/>
    <text x="216" y="144" text-anchor="middle" font-size="11" font-weight="700" fill="#1E3A8A">T2</text>

    <circle cx="294" cy="112" r="20" fill="#FFFFFF" stroke="#1D4ED8" stroke-width="1.8"/>
    <text x="294" y="116" text-anchor="middle" font-size="11" font-weight="700" fill="#1E3A8A">T4</text>

    <line x1="76" y1="104" x2="115" y2="91" stroke="#1E40AF" stroke-width="1.5" marker-end="url(#gArr)"/>
    <line x1="76" y1="117" x2="194" y2="136" stroke="#1E40AF" stroke-width="1.5" marker-end="url(#gArr)"/>
    <path d="M 66 130 Q 175 186 280 130" fill="none" stroke="#1E40AF" stroke-width="1.3" stroke-dasharray="3,2" marker-end="url(#gArr)"/>
    <line x1="154" y1="96" x2="198" y2="127" stroke="#1E40AF" stroke-width="1.5" marker-end="url(#gArr)"/>
    <line x1="156" y1="86" x2="273" y2="107" stroke="#1E40AF" stroke-width="1.5" marker-end="url(#gArr)"/>
    <line x1="236" y1="133" x2="274" y2="119" stroke="#1E40AF" stroke-width="1.5" marker-end="url(#gArr)"/>
    <text x="172" y="182" text-anchor="middle" font-size="7.8" fill="#334155">Edges from conflicts on {D1, R1, S1}</text>

    <!-- Panel 2: S_B Cyclic -->
    <rect x="346" y="10" width="248" height="184" rx="7" fill="#FEF2F2" stroke="#DC2626" stroke-width="1.4"/>
    <text x="470" y="29" text-anchor="middle" font-size="9.8" font-weight="700" fill="#991B1B">Schedule S_B: Cycle T1 &lt;-&gt; T2</text>
    <text x="470" y="43" text-anchor="middle" font-size="8.2" fill="#B91C1C">Not Conflict/View Serializable | No Strict 2PL</text>

    <circle cx="404" cy="112" r="22" fill="#FFFFFF" stroke="#DC2626" stroke-width="2"/>
    <text x="404" y="116" text-anchor="middle" font-size="11" font-weight="700" fill="#991B1B">T1</text>

    <circle cx="536" cy="112" r="22" fill="#FFFFFF" stroke="#DC2626" stroke-width="2"/>
    <text x="536" y="116" text-anchor="middle" font-size="11" font-weight="700" fill="#991B1B">T2</text>

    <path d="M 424 98 Q 470 68 515 98" fill="none" stroke="#DC2626" stroke-width="1.8" marker-end="url(#gRed)"/>
    <text x="470" y="75" text-anchor="middle" font-size="8" font-weight="700" fill="#991B1B">w1(D1) -&gt; w2(D1)</text>

    <path d="M 515 126 Q 470 156 424 126" fill="none" stroke="#DC2626" stroke-width="1.8" marker-end="url(#gRed)"/>
    <text x="470" y="156" text-anchor="middle" font-size="8" font-weight="700" fill="#991B1B">r2(D1) -&gt; w1(D1)</text>
    <text x="470" y="180" text-anchor="middle" font-size="7.8" fill="#7F1D1D">Lost Update on D1 (Upgrade Deadlock)</text>

    <!-- Panel 3: Live Wait-For Graph (Msg 1205) -->
    <rect x="608" y="10" width="300" height="184" rx="7" fill="#FFFBEB" stroke="#B45309" stroke-width="1.4"/>
    <text x="758" y="29" text-anchor="middle" font-size="9.8" font-weight="700" fill="#78350F">Live Wait-For Graph (Msg 1205 Capture)</text>
    <text x="758" y="43" text-anchor="middle" font-size="8.2" fill="#92400E">Fixed via Ascending Lock Ordering (1 -&gt; 2)</text>

    <rect x="624" y="64" width="118" height="44" rx="6" fill="#ECFDF5" stroke="#047857" stroke-width="1.5"/>
    <text x="683" y="82" text-anchor="middle" font-size="9.2" font-weight="700" fill="#065F46">Session A (Survivor)</text>
    <text x="683" y="97" text-anchor="middle" font-size="8" fill="#047857">Holds X-Lock: Dock 1</text>

    <rect x="774" y="64" width="120" height="44" rx="6" fill="#FEE2E2" stroke="#B91C1C" stroke-width="1.7"/>
    <text x="834" y="82" text-anchor="middle" font-size="9.2" font-weight="700" fill="#991B1B">Session B (PID 74)</text>
    <text x="834" y="97" text-anchor="middle" font-size="8" font-weight="700" fill="#B91C1C">VICTIM | Holds Dock 2</text>

    <path d="M 683 108 L 683 142 L 820 142 L 820 110" fill="none" stroke="#DC2626" stroke-width="1.5" marker-end="url(#gRed)"/>
    <text x="758" y="137" text-anchor="middle" font-size="7.8" font-weight="700" fill="#991B1B">Requests Dock 2</text>

    <path d="M 848 108 L 848 164 L 668 164 L 668 110" fill="none" stroke="#DC2626" stroke-width="1.5" marker-end="url(#gRed)"/>
    <text x="758" y="177" text-anchor="middle" font-size="7.8" font-weight="700" fill="#991B1B">Requests Dock 1 -&gt; Aborted by SQL Server (Msg 1205)</text>
  </svg>
</div>
"""


def svg_e2e_pipeline() -> str:
    return """
<div class="diagram-card">
  <div class="diagram-title">Figure 7.1: Live 3-System End-to-End Integration Execution Trace (CRLP-E2E-9001)</div>
  <svg viewBox="0 0 920 132" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="End-to-End Integration Pipeline">
    <defs>
      <marker id="eArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#0F2942"/>
      </marker>
    </defs>

    <rect x="14" y="16" width="204" height="96" rx="7" fill="#EFF6FF" stroke="#1D4ED8" stroke-width="1.6"/>
    <text x="116" y="34" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1E3A8A">Step 1: SQL Server OLTP</text>
    <text x="116" y="50" text-anchor="middle" font-size="8.4" fill="#1E40AF">Reserve Dock_ID=1 + Dispatch</text>
    <text x="116" y="64" text-anchor="middle" font-size="8.4" fill="#1E40AF">Shipment 110011 | Risk = 60</text>
    <rect x="52" y="76" width="128" height="22" rx="11" fill="#1D4ED8"/>
    <text x="116" y="91" text-anchor="middle" font-size="8.5" font-weight="700" fill="#FFFFFF">1,063.2 ms (ACID)</text>

    <line x1="218" y1="64" x2="242" y2="64" stroke="#0F2942" stroke-width="1.8" marker-end="url(#eArr)"/>

    <rect x="244" y="16" width="204" height="96" rx="7" fill="#F0F9FF" stroke="#0284C7" stroke-width="1.6"/>
    <text x="346" y="34" text-anchor="middle" font-size="9.5" font-weight="700" fill="#0C4A6E">Step 2: PostgreSQL Cluster</text>
    <text x="346" y="50" text-anchor="middle" font-size="8.4" fill="#0369A1">Insert #999990 on KHI (:5431)</text>
    <text x="346" y="64" text-anchor="middle" font-size="8.4" fill="#0369A1">Logical Repl -&gt; LHR (:5432)</text>
    <rect x="282" y="76" width="128" height="22" rx="11" fill="#0284C7"/>
    <text x="346" y="91" text-anchor="middle" font-size="8.5" font-weight="700" fill="#FFFFFF">23.95 ms (Repl Lag)</text>

    <line x1="448" y1="64" x2="472" y2="64" stroke="#0F2942" stroke-width="1.8" marker-end="url(#eArr)"/>

    <rect x="474" y="16" width="204" height="96" rx="7" fill="#ECFDF5" stroke="#059669" stroke-width="1.6"/>
    <text x="576" y="34" text-anchor="middle" font-size="9.5" font-weight="700" fill="#065F46">Step 3: MongoDB + Worker</text>
    <text x="576" y="50" text-anchor="middle" font-size="8.4" fill="#047857">3 IoT Docs (Clean, Dup, -9.2 C)</text>
    <text x="576" y="64" text-anchor="middle" font-size="8.4" fill="#047857">Dedup -&gt; Sync 1 Breach -&gt; SQL</text>
    <rect x="512" y="76" width="128" height="22" rx="11" fill="#059669"/>
    <text x="576" y="91" text-anchor="middle" font-size="8.5" font-weight="700" fill="#FFFFFF">485.4 ms (Sync + Trigger)</text>

    <line x1="678" y1="64" x2="702" y2="64" stroke="#0F2942" stroke-width="1.8" marker-end="url(#eArr)"/>

    <rect x="704" y="16" width="202" height="96" rx="7" fill="#FEF2F2" stroke="#DC2626" stroke-width="1.6"/>
    <text x="805" y="34" text-anchor="middle" font-size="9.5" font-weight="700" fill="#991B1B">Step 4: Trigger &amp; OLAP</text>
    <text x="805" y="50" text-anchor="middle" font-size="8.4" fill="#B91C1C">CRITICAL / BREACHED | Risk=80</text>
    <text x="805" y="64" text-anchor="middle" font-size="8.4" fill="#B91C1C">MatView (320,001 rows) Live</text>
    <rect x="741" y="76" width="128" height="22" rx="11" fill="#DC2626"/>
    <text x="805" y="91" text-anchor="middle" font-size="8.5" font-weight="700" fill="#FFFFFF">169.0 ms (Verified)</text>
  </svg>
</div>
"""


# ---------------------------------------------------------------------------
# Minimal Solid Markdown -> HTML Converter (Stdlib Only)
# ---------------------------------------------------------------------------

def render_inline(text: str) -> str:
    # Unescape markdown literal \$ first so prices show as $540, not \$540
    text = text.replace(r"\$", "$")

    # Extract inline code spans first so nothing inside gets mangled
    code_spans: list[str] = []

    def _save_code(m: re.Match[str]) -> str:
        idx = len(code_spans)
        code_spans.append(f"<code>{html.escape(m.group(1))}</code>")
        return f"\x00CODE{idx}\x00"

    text = re.sub(r"`([^`]+)`", _save_code, text)

    # Preserve intentional <br> and <u>...</u>, escape everything else
    text = text.replace("<br>", "\x00BR\x00").replace("<br/>", "\x00BR\x00")
    text = re.sub(r"<u>(.*?)</u>", lambda m: f"\x00U_OPEN\x00{m.group(1)}\x00U_CLOSE\x00", text)

    # Links [label](href) -> styled reference (clean for print)
    def _save_link(m: re.Match[str]) -> str:
        label = m.group(1)
        href = m.group(2)
        if href.startswith("http"):
            return f"\x00A_OPEN\x00{href}\x00A_MID\x00{label}\x00A_CLOSE\x00"
        return f"\x00REF_OPEN\x00{label}\x00REF_CLOSE\x00"

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _save_link, text)

    text = html.escape(text)

    # Bold & Italic
    text = re.sub(r"\*\*\*([^*]+)\*\*\*", r"<strong><em>\1</em></strong>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", text)

    # Subscript-friendly notation S_A, S_B in plain prose stays readable
    # Restore tags & code spans
    text = text.replace("\x00BR\x00", "<br/>")
    text = text.replace("\x00U_OPEN\x00", "<u>").replace("\x00U_CLOSE\x00", "</u>")
    text = text.replace("\x00REF_OPEN\x00", '<span class="file-ref">').replace("\x00REF_CLOSE\x00", "</span>")
    text = re.sub(
        r"\x00A_OPEN\x00(.*?)\x00A_MID\x00(.*?)\x00A_CLOSE\x00",
        r'<a href="\1">\2</a>',
        text,
    )
    for idx, code_html in enumerate(code_spans):
        text = text.replace(f"\x00CODE{idx}\x00", code_html)
    return text


def split_md_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [c.strip() for c in stripped.split("|")]


def is_table_sep(line: str) -> list[str] | None:
    cells = split_md_row(line)
    if not cells:
        return None
    aligns: list[str] = []
    for c in cells:
        c = c.strip()
        if not re.match(r"^:?-{2,}:?$", c):
            return None
        if c.startswith(":") and c.endswith(":"):
            aligns.append("center")
        elif c.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns


def md_to_html(md_text: str, mermaid_replacements: list[str] | None = None) -> str:
    lines = md_text.splitlines()
    out: list[str] = []
    i = 0
    mermaid_idx = 0
    repls = mermaid_replacements or []

    def close_list(stack: list[tuple[str, int]]) -> None:
        while stack:
            tag, _ = stack.pop()
            out.append(f"</{tag}>")

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Raw HTML block pass-through (our injected diagrams/banners/part headers)
        if stripped.startswith("<div ") or stripped.startswith("<svg") or stripped.startswith("<h2"):
            buf = [line]
            if not (stripped.endswith("</div>") or stripped.endswith("</svg>")):
                # Read until blank line
                i += 1
                while i < len(lines) and lines[i].strip():
                    buf.append(lines[i])
                    i += 1
                out.append("\n".join(buf))
                continue
            out.append(line)
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip().lower()
            i += 1
            code_lines: list[str] = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # consume closing ```
            if lang == "mermaid":
                if mermaid_idx < len(repls):
                    out.append(repls[mermaid_idx])
                    mermaid_idx += 1
                continue
            code_body = html.escape("\n".join(code_lines))
            out.append(f'<pre class="code-block"><code>{code_body}</code></pre>')
            continue

        # Horizontal rule
        if re.match(r"^-{3,}$", stripped):
            out.append("<hr/>")
            i += 1
            continue

        # Headings
        hm = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if hm:
            lvl = len(hm.group(1))
            out.append(f"<h{lvl}>{render_inline(hm.group(2))}</h{lvl}>")
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            bq_lines: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                bq_lines.append(lines[i].strip()[1:].strip())
                i += 1
            out.append(f'<blockquote>{render_inline(" ".join(bq_lines))}</blockquote>')
            continue

        # Table
        if "|" in stripped and i + 1 < len(lines):
            aligns = is_table_sep(lines[i + 1])
            if aligns is not None:
                headers = split_md_row(lines[i])
                i += 2
                rows: list[list[str]] = []
                while i < len(lines) and "|" in lines[i] and lines[i].strip():
                    rows.append(split_md_row(lines[i]))
                    i += 1
                tbl = ['<div class="table-wrap"><table><thead><tr>']
                for idx, h in enumerate(headers):
                    al = aligns[idx] if idx < len(aligns) else "left"
                    tbl.append(f'<th style="text-align:{al}">{render_inline(h)}</th>')
                tbl.append("</tr></thead><tbody>")
                for r in rows:
                    tbl.append("<tr>")
                    for idx in range(len(headers)):
                        val = r[idx] if idx < len(r) else ""
                        al = aligns[idx] if idx < len(aligns) else "left"
                        tbl.append(f'<td style="text-align:{al}">{render_inline(val)}</td>')
                    tbl.append("</tr>")
                tbl.append("</tbody></table></div>")
                out.append("".join(tbl))
                continue

        # Lists (ordered & unordered, supporting 1-level nesting)
        lm = re.match(r"^(\s*)(-|\*|\d+\.)\s+(.*)$", line)
        if lm:
            stack: list[tuple[str, int]] = []
            while i < len(lines):
                m_curr = re.match(r"^(\s*)(-|\*|\d+\.)\s+(.*)$", lines[i])
                if not m_curr:
                    # Continuation line indented (or nested blockquote)
                    if lines[i].strip() and lines[i].startswith("  ") and stack:
                        sub_s = lines[i].strip()
                        if sub_s.startswith(">"):
                            q_html = f'<blockquote class="sub-quote">{render_inline(sub_s[1:].strip())}</blockquote>'
                            out[-1] = out[-1][:-5] + q_html + "</li>"
                        else:
                            out[-1] = out[-1][:-5] + " " + render_inline(sub_s) + "</li>"
                        i += 1
                        continue
                    break
                indent = len(m_curr.group(1))
                marker = m_curr.group(2)
                tag = "ol" if marker[0].isdigit() else "ul"
                ol_open = f'<ol start="{marker[:-1]}">' if (tag == "ol" and marker[:-1] != "1") else f"<{tag}>"
                item_html = render_inline(m_curr.group(3))
                if not stack:
                    stack.append((tag, indent))
                    out.append(ol_open)
                elif indent > stack[-1][1]:
                    stack.append((tag, indent))
                    out.append(ol_open)
                elif indent < stack[-1][1]:
                    while stack and indent < stack[-1][1]:
                        t_pop, _ = stack.pop()
                        out.append(f"</{t_pop}>")
                    if not stack or stack[-1][0] != tag:
                        stack.append((tag, indent))
                        out.append(ol_open)
                elif stack[-1][0] != tag:
                    t_pop, _ = stack.pop()
                    out.append(f"</{t_pop}>")
                    stack.append((tag, indent))
                    out.append(ol_open)
                out.append(f"<li>{item_html}</li>")
                i += 1
            close_list(stack)
            continue

        # Paragraph
        para: list[str] = []
        while i < len(lines):
            s = lines[i].strip()
            if (
                not s
                or s.startswith("#")
                or s.startswith("```")
                or s.startswith(">")
                or re.match(r"^-{3,}$", s)
                or re.match(r"^(\s*)(-|\*|\d+\.)\s+", lines[i])
                or ("|" in s and i + 1 < len(lines) and is_table_sep(lines[i + 1]) is not None)
            ):
                break
            para.append(s)
            i += 1
        out.append(f'<p>{" ".join(render_inline(p) for p in para)}</p>')

    return "\n".join(out)


# ---------------------------------------------------------------------------
# Document Builders
# ---------------------------------------------------------------------------

def strip_top_header(md_text: str) -> str:
    """Remove leading `# Title`, metadata lines, and first `---` from per-part reports."""
    lines = md_text.splitlines()
    for idx, ln in enumerate(lines[:12]):
        if ln.strip() == "---":
            return "\n".join(lines[idx + 1 :]).strip()
    return "\n".join(lines[1:]).strip()


def build_proposal_html() -> str:
    raw = PROPOSAL_MD.read_text(encoding="utf-8")
    # Strip H1 & bullet metadata because we render a crisp banner header
    lines = raw.splitlines()
    body_start = 0
    for idx, ln in enumerate(lines):
        if ln.strip() == "---":
            body_start = idx + 1
            break
    body_html = md_to_html("\n".join(lines[body_start:]))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Week 12 Case Study Proposal — Group 9 (CRLP)</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 7.5mm 9.5mm 7.5mm 9.5mm;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 8.2pt;
    line-height: 1.29;
    color: #0F172A;
    margin: 0;
  }}
  .banner {{
    background: linear-gradient(135deg, #0F2942 0%, #1E3A8A 100%);
    color: #FFFFFF;
    padding: 9px 13px;
    border-radius: 6px;
    margin-bottom: 7px;
  }}
  .banner h1 {{
    font-size: 12.6pt;
    margin: 0 0 2px 0;
    letter-spacing: 0.2px;
  }}
  .banner .meta {{
    font-size: 7.9pt;
    color: #DBEAFE;
    margin: 0;
  }}
  .banner strong {{ color: #FFFFFF; }}
  .pill-row {{
    display: flex;
    gap: 6px;
    margin-top: 4px;
    flex-wrap: wrap;
  }}
  .pill {{
    background: rgba(255,255,255,0.14);
    border: 1px solid rgba(255,255,255,0.28);
    padding: 1px 6px;
    border-radius: 10px;
    font-size: 7.1pt;
    color: #FFFFFF;
  }}
  h2 {{
    font-size: 9.0pt;
    color: #0F2942;
    border-bottom: 1.2px solid #CBD5E1;
    margin: 5px 0 3px 0;
    padding-bottom: 1px;
  }}
  p {{ margin: 2px 0 3px 0; }}
  ul, ol {{ margin: 2px 0 3px 0; padding-left: 15px; }}
  li {{ margin: 1px 0; }}
  hr {{ display: none; }}
  code {{
    font-family: "Consolas", monospace;
    font-size: 7.4pt;
    background: #F1F5F9;
    padding: 0 3px;
    border-radius: 3px;
    color: #0F172A;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 3px 0 4px 0;
    font-size: 7.4pt;
  }}
  th {{
    background: #0F2942;
    color: #FFFFFF;
    padding: 3px 5px;
    text-align: left;
    font-weight: 600;
  }}
  td {{
    padding: 2.5px 5px;
    border-bottom: 1px solid #E2E8F0;
    vertical-align: top;
  }}
  tr:nth-child(even) td {{ background: #F8FAFC; }}
  strong {{ color: #0F172A; }}
</style>
</head>
<body>
  <div class="banner">
    <h1>CSC 470: Advanced Databases — Case Study Proposal (Week 12)</h1>
    <p class="meta"><strong>ColdRoute Logistics Pakistan (CRLP)</strong> — Distributed Smart Freight &amp; Cold-Chain Fleet Logistics</p>
    <div class="pill-row">
      <span class="pill">Bahria University, Lahore (BSCS 7th A/B)</span>
      <span class="pill">Group 9 | Seed = 9</span>
      <span class="pill">SQL Server + 3-Node PostgreSQL + MongoDB (3 Systems)</span>
      <span class="pill">550,000+ Planned Rows | 3 Hubs</span>
    </div>
  </div>
  {body_html}
</body>
</html>
"""


def build_final_report_html() -> str:
    part1_md = strip_top_header((ROOT / "01_Proposal_and_Architecture" / "Part1_CaseStudy_and_Architecture.md").read_text(encoding="utf-8"))
    # Remove trailing "See the full ASCII..." line from Part 1 and replace with SVG
    part1_md = re.sub(r"See the full ASCII.*", "", part1_md).strip()

    er_md = strip_top_header((ROOT / "01_Proposal_and_Architecture" / "Architecture_Diagrams" / "er_diagram_and_normalization.md").read_text(encoding="utf-8"))
    # Rename section headings inside ER doc cleanly to 2.1.x style
    er_md = er_md.replace("## 1. Entity-Relationship Diagram (Mermaid)", "### 2.1.1 Entity-Relationship Diagram (10 Normalized Tables)")
    er_md = er_md.replace("## 2. Relational Schema Notation & Mapping to Part 1 Entities", "### 2.1.2 Relational Schema Notation & Entity Mapping")
    er_md = er_md.replace("## 3. 3NF / BCNF Normalization Proof", "### 2.1.3 3NF / BCNF Normalization Proof")
    er_md = er_md.replace("## 4. Explicit Justification of Controlled Denormalizations", "### 2.1.4 Controlled Denormalizations & Integrity Guards")

    # Part 2 SQL queries & views/procs/triggers verified summary from consolidated report
    part2_sql_md = """
### 2.2 Advanced SQL Queries (`02_Relational_SQL\\02_advanced_queries.sql`)
Six queries executed live on `CRLP_DB` (`part2_verification_output.txt`), covering multi-table joins, multi-branch `CASE`, correlated subqueries and non-correlated subqueries:
- **`Q1` (Hub & Cargo Risk Tiering):** Joins `Hubs`, `Shipments`, `Customers` and `Compliance_Breach_Alerts`; a multi-branch `CASE` assigns `TIER_1_SEVERE_PHARMA_RISK`, `TIER_2_MODERATE_COLD_RISK` or `TIER_3_COMPLIANT`.
- **`Q2` (Correlated Subquery):** Finds reefers whose breach alert count exceeds the average of reefers with the same home hub.
- **`Q3` (Non-Correlated Subqueries):** Uses `NOT IN` to exclude customers with a `BREACHED` shipment, and a scalar `AVG` to keep those whose freight spend is at or above the global average.
- **`Q4` (Dock Utilization & Bottlenecks):** Joins `Hubs`, `Loading_Docks`, `Dock_Reservations`, `Shipments` and `Cargo_Manifests`; `CASE` bands each dock as `IDLE`, `MODERATE`, `BUSY` or unavailable.
- **`Q5` (Correlated `EXISTS` / `NOT EXISTS`):** Finds `PHARMA`/`VACCINE` shipments with telemetry delayed `> 120 s` and no breach alert.
- **`Q6` (Latest Reading per Reefer):** A correlated `MAX(Recorded_At_UTC)` fetches each reefer's latest reading; `CASE` classifies it against the cargo's allowed range.

### 2.3 Views, Functions, Procedures & Triggers (`02_Relational_SQL\\03_views_procs_triggers.sql`)
Verified live with **PASS** and expected **FAIL** test cases (`part2_verification_output.txt`):
- **Views (3):** `vw_Hub_Dock_Availability`, `vw_ColdChain_Compliance_Summary` and `vw_HighValue_AtRisk_Shipments`. Part 3 adds two indexed views: `vw_Mat_Hub_Monthly_Telemetry` and `vw_Mat_HubCat_Shipment_Stats`.
- **Functions (2):** `fn_Calculate_ColdChain_RiskScore` (scalar score from cargo type, breaches and value) and `fn_Get_Compatible_Docks` (inline table-valued function listing free docks with a suitable temperature zone).
- **Stored Procedures (2):** `sp_Reserve_Dock_Slot` (locks the dock via `UPDLOCK, HOLDLOCK`; rejects a temperature zone mismatch with `50003` and an overlapping slot with `50004`); `sp_Dispatch_Shipment_And_Manifest` (atomic dispatch; rejects an unavailable reefer with `50012` and overweight cargo with `50014`).
- **Triggers (2):** `trg_Telemetry_Breach_Audit` (`AFTER INSERT` on `ColdChain_Telemetry_Logs`: inserts `Compliance_Breach_Alerts`, marks `VACCINE`/`PHARMA` breaches `CRITICAL`, sets the shipment to `BREACHED` and increments `Breach_Count`); `trg_Dock_Reservation_Guard_And_Audit` (`AFTER INSERT, UPDATE` on `Dock_Reservations`: blocks docks that are not operational with `50020` and writes `Dock_Audit_Log`).
"""

    part3_md = strip_top_header((ROOT / "04_Indexing_and_Optimization" / "Part3_Optimization_Report.md").read_text(encoding="utf-8"))
    part4_md = strip_top_header((ROOT / "05_Transactions_and_Recovery" / "Part4_Transactions_Report.md").read_text(encoding="utf-8"))
    part5_6_md = strip_top_header((ROOT / "06_Distributed_and_NoSQL" / "Part5_and_6_Distributed_NoSQL_Report.md").read_text(encoding="utf-8"))
    # Demote top-level `# Part 5` / `# Part 6` / `## 5.x` inside Part 5&6 cleanly
    part5_6_md = re.sub(r"^# Part 5:.*$", "", part5_6_md, flags=re.MULTILINE)
    part5_6_md = re.sub(r"^# Part 6:.*$", '<h2 class="part-hdr">Part 6: NoSQL Integration &amp; Modern Deployment</h2>', part5_6_md, flags=re.MULTILINE)
    part5_6_md = part5_6_md.replace("## 5.", "### 5.").replace("## 6.", "### 6.")

    part7_md = strip_top_header((ROOT / "07_Evidence_Appendix" / "Part7_Integration_and_WhatIf.md").read_text(encoding="utf-8"))
    decl_md = strip_top_header((ROOT / "SOURCES_DECLARATION.md").read_text(encoding="utf-8"))

    # Render each part cleanly
    p1_html = md_to_html(part1_md) + svg_architecture_diagram()
    p2_html = md_to_html(er_md, mermaid_replacements=[svg_er_diagram()]) + md_to_html(part2_sql_md)
    p3_html = md_to_html(part3_md)
    # In Part 4, first mermaid is Precedence Graph (4.2), second is Wait-For Graph (4.4).
    # We replace first with combined crisp Figure 4.1 (S_A, S_B + Wait-For), and omit duplicate second.
    p4_html = md_to_html(part4_md, mermaid_replacements=[svg_concurrency_graphs(), ""])
    p5_6_html = md_to_html(part5_6_md)
    # Replace the first `# Part 5` banner cleanly
    # (Already stripped `# Part 5` above; wrap cleanly below)
    p7_html = md_to_html(part7_md)
    # Inject Figure 7.1 right after Section 7.1 table
    p7_html = p7_html.replace("<h2>7.2 What-If Analysis", svg_e2e_pipeline() + "\n<h2>7.2 What-If Analysis")
    decl_html = md_to_html(decl_md)

    # Normalize heading hierarchy inside Parts 1, 3, 4, 7 (`##` -> `<h3>`, `###` -> `<h4>`)
    def demote_h2(fragment: str) -> str:
        fragment = fragment.replace("<h3>", "<h4>").replace("</h3>", "</h4>")
        fragment = fragment.replace("<h2>", "<h3>").replace("</h2>", "</h3>")
        return fragment

    p1_html = demote_h2(p1_html)
    p3_html = demote_h2(p3_html)
    p4_html = demote_h2(p4_html)
    p7_html = demote_h2(p7_html)
    decl_html = demote_h2(decl_html)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>CSC 470 Semester Project Final Report — ColdRoute Logistics Pakistan (Group 9)</title>
<style>
  @page {{
    size: A4 portrait;
    margin: 9mm 10.5mm 10.5mm 10.5mm;
    @bottom-left {{
      content: "CSC 470: Advanced Databases — ColdRoute Logistics Pakistan (CRLP) | Group 9 (Seed = 9)";
      font-family: "Segoe UI", Arial, sans-serif;
      font-size: 7.2pt;
      color: #64748B;
    }}
    @bottom-right {{
      content: "Page " counter(page) " of " counter(pages);
      font-family: "Segoe UI", Arial, sans-serif;
      font-size: 7.2pt;
      font-weight: 600;
      color: #334155;
    }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 7.9pt;
    line-height: 1.28;
    color: #0F172A;
    margin: 0;
  }}
  .cover-banner {{
    background: linear-gradient(135deg, #0B1F3A 0%, #1E3A8A 65%, #0369A1 100%);
    color: #FFFFFF;
    padding: 12px 15px;
    border-radius: 7px;
    margin-bottom: 8px;
  }}
  .cover-banner .course {{
    font-size: 7.6pt;
    text-transform: uppercase;
    letter-spacing: 0.7px;
    color: #BAE6FD;
    margin: 0 0 3px 0;
    font-weight: 600;
  }}
  .cover-banner h1 {{
    font-size: 14.5pt;
    margin: 0 0 4px 0;
    line-height: 1.15;
  }}
  .cover-banner .sub {{
    font-size: 8.3pt;
    color: #E2E8F0;
    margin: 0;
  }}
  .cover-banner strong {{ color: #FFFFFF; }}
  .cover-banner code {{
    background: rgba(255,255,255,0.16);
    color: #FFFFFF;
  }}
  .kpi-grid {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 6px;
    margin-bottom: 8px;
    break-inside: avoid;
  }}
  .kpi-card {{
    background: #F8FAFC;
    border: 1px solid #CBD5E1;
    border-top: 3px solid #1D4ED8;
    border-radius: 5px;
    padding: 5px 7px;
    text-align: center;
  }}
  .kpi-val {{
    font-size: 10.5pt;
    font-weight: 800;
    color: #0F2942;
    line-height: 1.15;
  }}
  .kpi-lbl {{
    font-size: 6.9pt;
    color: #475569;
    margin-top: 2px;
  }}
  h2.part-hdr {{
    background: #0F2942;
    color: #FFFFFF;
    font-size: 10.2pt;
    padding: 4px 9px;
    border-radius: 4px;
    margin: 8px 0 4px 0;
    break-after: avoid;
  }}
  h3 {{
    font-size: 8.9pt;
    color: #1E3A8A;
    border-bottom: 1px solid #CBD5E1;
    padding-bottom: 1.5px;
    margin: 6px 0 2.5px 0;
    break-after: avoid;
  }}
  h4 {{
    font-size: 8.2pt;
    color: #0F172A;
    margin: 4.5px 0 2px 0;
    break-after: avoid;
  }}
  p {{ margin: 2px 0 3.5px 0; }}
  ul, ol {{ margin: 2px 0 3.5px 0; padding-left: 16px; }}
  li {{ margin: 1px 0; }}
  hr {{
    border: none;
    border-top: 1px solid #E2E8F0;
    margin: 5px 0;
  }}
  code {{
    font-family: "Consolas", monospace;
    font-size: 7.2pt;
    background: #F1F5F9;
    padding: 0 2.5px;
    border-radius: 2.5px;
    color: #0F172A;
  }}
  .file-ref {{
    font-family: "Consolas", monospace;
    font-size: 7.2pt;
    color: #1D4ED8;
    font-weight: 600;
  }}
  pre.code-block {{
    background: #0F172A;
    color: #E2E8F0;
    padding: 6px 8px;
    border-radius: 4px;
    font-size: 7.0pt;
    line-height: 1.28;
    white-space: pre-wrap;
    word-break: break-word;
    margin: 4px 0;
    break-inside: avoid;
  }}
  pre.code-block code {{
    background: transparent;
    color: inherit;
    padding: 0;
  }}
  blockquote {{
    background: #FEF2F2;
    border-left: 3px solid #DC2626;
    margin: 4px 0;
    padding: 4px 8px;
    font-size: 7.4pt;
    color: #7F1D1D;
    break-inside: avoid;
  }}
  blockquote.sub-quote {{
    margin: 3px 0 1px 0;
    padding: 3px 7px;
    font-size: 7.3pt;
  }}
  th code {{
    background: rgba(255,255,255,0.18);
    color: #FFFFFF;
    padding: 0.5px 3px;
  }}
  .table-wrap {{
    margin: 4px 0 5px 0;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 7.15pt;
    line-height: 1.22;
  }}
  thead {{ display: table-header-group; }}
  tr {{ break-inside: avoid; }}
  th {{
    background: #1E293B;
    color: #FFFFFF;
    padding: 3px 4.5px;
    font-weight: 600;
    border: 1px solid #1E293B;
  }}
  td {{
    padding: 2.5px 4.5px;
    border: 1px solid #CBD5E1;
    vertical-align: top;
  }}
  tr:nth-child(even) td {{ background: #F8FAFC; }}
  .diagram-card {{
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    background: #FFFFFF;
    padding: 5px 6px 4px 6px;
    margin: 5px 0 6px 0;
    break-inside: avoid;
  }}
  .diagram-title {{
    font-size: 8.0pt;
    font-weight: 700;
    color: #0F2942;
    text-align: center;
    margin-bottom: 3px;
  }}
  .diagram-card svg {{
    width: 100%;
    height: auto;
    display: block;
  }}
  a {{ color: #1D4ED8; text-decoration: none; }}
</style>
</head>
<body>
  <div class="cover-banner">
    <p class="course">Department of Computer Science — Bahria University, Lahore Campus | CSC 470: Advanced Databases (BSCS 7th A, B)</p>
    <h1>ColdRoute Logistics Pakistan (CRLP) — Distributed Cold-Chain Architecture</h1>
    <p class="sub"><strong>Group 9 (Seed = 9)</strong> &bull; SQL Server 2025 Express (<code>CRLP_DB</code>) &bull; 3-Node Distributed PostgreSQL 17.5 (<code>KHI:5431</code>, <code>LHR:5432</code>, <code>ISB:5433</code>) &bull; MongoDB 8.0.10 &bull; Python 3.14</p>
  </div>

  <div class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-val">657,574 + 50k</div>
      <div class="kpi-lbl">SQL Rows + Mongo Docs (40.00% Skew, 6.52% Dirty)</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">321x / 13.0x</div>
      <div class="kpi-lbl">OLAP MatView Speedup / FDW Pushdown Join Speedup</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">73.65 tx/s</div>
      <div class="kpi-lbl">READ COMMITTED+UPDLOCK (0 Aborts vs 35% Deadlocks)</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-val">1.48s / 199.1ms</div>
      <div class="kpi-lbl">SQL PITR RTO (RPO=0s) / PostgreSQL Standby Failover</div>
    </div>
  </div>

  <h2 class="part-hdr">Part 1: Case Study, Requirements &amp; Polyglot Architecture</h2>
  {p1_html}

  <h2 class="part-hdr">Part 2: Relational Design, 3NF/BCNF Proof &amp; Database Programming</h2>
  {p2_html}

  <h2 class="part-hdr">Part 3: Data Generation, Query Processing &amp; Indexing Optimization</h2>
  {p3_html}

  <h2 class="part-hdr">Part 4: Transactions, Concurrency Control, Deadlocks &amp; Crash Recovery</h2>
  {p4_html}

  <h2 class="part-hdr">Part 5: Distributed Database Design, Replication &amp; Fault Tolerance</h2>
  {p5_6_html}

  <h2 class="part-hdr">Part 7: End-to-End Integration, What-If Analysis &amp; Viva Readiness</h2>
  {p7_html}

  <h2 class="part-hdr">Deliverable #5: AI &amp; Sources Declaration</h2>
  {decl_html}
</body>
</html>
"""


def html_to_pdf(html_path: Path, pdf_path: Path) -> None:
    browser = find_browser()

    uri = html_path.resolve().as_uri()
    attempts = [
        [str(browser), "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", uri],
        [str(browser), "--headless", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", uri],
    ]
    last_err = ""
    for cmd in attempts:
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 1024:
            return
        last_err = f"rc={res.returncode} stderr={res.stderr.strip()}"
    raise RuntimeError(f"Failed rendering {pdf_path.name}: {last_err}")


def render_previews(proposal_pdf: Path, final_pdf: Path) -> dict[str, int]:
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    if SCRATCH_PREVIEW_DIR.exists():
        for old_png in SCRATCH_PREVIEW_DIR.glob("*.png"):
            old_png.unlink(missing_ok=True)
    SCRATCH_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

    p_doc = pymupdf.open(proposal_pdf)
    f_doc = pymupdf.open(final_pdf)

    counts = {"proposal_pages": p_doc.page_count, "final_report_pages": f_doc.page_count}

    # Export proposal preview
    p_pix = p_doc[0].get_pixmap(dpi=160)
    prop_png = SCRATCH_PREVIEW_DIR / "week12_proposal_p1.png"
    p_pix.save(str(prop_png))
    shutil.copy2(prop_png, SCREENSHOTS_DIR / "week12_proposal_preview.png")

    # Export EVERY page of final report into scratch for complete inspection,
    # plus identify & copy diagram pages into 07_Evidence_Appendix\screenshots
    diag_targets = {
        "Figure 1.1": "report_architecture_diagram.png",
        "Figure 2.1": "report_er_diagram.png",
        "Figure 4.1": "report_concurrency_graphs.png",
        "Figure 7.1": "report_e2e_pipeline.png",
    }
    for idx in range(f_doc.page_count):
        page = f_doc[idx]
        pix = page.get_pixmap(dpi=150)
        out_png = SCRATCH_PREVIEW_DIR / f"final_report_p{idx + 1:02d}.png"
        pix.save(str(out_png))
        txt = page.get_text("text")
        for key, fname in diag_targets.items():
            if key in txt:
                shutil.copy2(out_png, SCREENSHOTS_DIR / fname)

    p_doc.close()
    f_doc.close()
    return counts


def main() -> int:
    prop_html_path = SCRATCH_PREVIEW_DIR / "_tmp_proposal.html"
    final_html_path = SCRATCH_PREVIEW_DIR / "_tmp_final_report.html"
    SCRATCH_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)

    prop_html_path.write_text(build_proposal_html(), encoding="utf-8")
    final_html_path.write_text(build_final_report_html(), encoding="utf-8")

    html_to_pdf(prop_html_path, PROPOSAL_PDF)
    html_to_pdf(final_html_path, FINAL_PDF)

    # Remove temporary HTMLs
    prop_html_path.unlink(missing_ok=True)
    final_html_path.unlink(missing_ok=True)

    counts = render_previews(PROPOSAL_PDF, FINAL_PDF)
    print(f"Week12_Proposal.pdf  -> {counts['proposal_pages']} page(s), {PROPOSAL_PDF.stat().st_size:,} bytes")
    print(f"CRLP_Group9_Final_Report.pdf -> {counts['final_report_pages']} page(s), {FINAL_PDF.stat().st_size:,} bytes")

    if counts["proposal_pages"] != 1:
        print(f"WARNING: Week12_Proposal.pdf is {counts['proposal_pages']} pages (must be 1)!", file=sys.stderr)
        return 2
    if counts["final_report_pages"] > 18:
        print(f"WARNING: CRLP_Group9_Final_Report.pdf is {counts['final_report_pages']} pages (must be <= 18)!", file=sys.stderr)
        return 3
    print("PASS: Both PDFs meet the project page limits.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

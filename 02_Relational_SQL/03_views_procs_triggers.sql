-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 2.3: Views (3), Functions (2), Stored Procedures (2), Triggers (2)
--           + Self-Contained PASS / FAIL Test Harness
-- ============================================================================

USE CRLP_DB;
GO
SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
GO


-- ============================================================================
-- 1. VIEWS (3 Views)
-- ============================================================================

CREATE OR ALTER VIEW dbo.vw_Hub_Dock_Availability
AS
SELECT
    h.Hub_ID,
    h.Hub_Code,
    h.City,
    ld.Dock_ID,
    ld.Dock_Code,
    ld.Temp_Zone_Min_C,
    ld.Temp_Zone_Max_C,
    ld.Max_Capacity_Kg,
    ld.Dock_Status,
    COUNT(CASE WHEN dr.Reservation_Status IN ('CONFIRMED', 'CHECKED_IN') THEN 1 END) AS Active_Reservations
FROM dbo.Hubs h
INNER JOIN dbo.Loading_Docks ld
    ON ld.Hub_ID = h.Hub_ID
LEFT JOIN dbo.Dock_Reservations dr
    ON dr.Dock_ID = ld.Dock_ID
   AND dr.Hub_ID = ld.Hub_ID
GROUP BY
    h.Hub_ID, h.Hub_Code, h.City,
    ld.Dock_ID, ld.Dock_Code, ld.Temp_Zone_Min_C, ld.Temp_Zone_Max_C,
    ld.Max_Capacity_Kg, ld.Dock_Status;
GO

CREATE OR ALTER VIEW dbo.vw_ColdChain_Compliance_Summary
AS
SELECT
    h.Hub_Code AS Origin_Hub_Code,
    s.Cargo_Category,
    COUNT(s.Shipment_ID) AS Total_Shipments,
    SUM(CASE WHEN s.Breach_Count = 0 THEN 1 ELSE 0 END) AS Compliant_Shipments,
    SUM(CASE WHEN s.Breach_Count > 0 THEN 1 ELSE 0 END) AS Breached_Shipments,
    CAST(
        CASE WHEN COUNT(s.Shipment_ID) = 0 THEN 100.00
             ELSE 100.0 * SUM(CASE WHEN s.Breach_Count = 0 THEN 1 ELSE 0 END) / COUNT(s.Shipment_ID)
        END AS DECIMAL(5,2)
    ) AS Compliance_Rate_Pct
FROM dbo.Shipments s
INNER JOIN dbo.Hubs h
    ON h.Hub_ID = s.Origin_Hub_ID
GROUP BY h.Hub_Code, s.Cargo_Category;
GO

CREATE OR ALTER VIEW dbo.vw_HighValue_AtRisk_Shipments
AS
SELECT
    s.Shipment_ID,
    s.Tracking_Number,
    c.Company_Name,
    c.Customer_Tier,
    s.Cargo_Category,
    s.Declared_Value_PKR,
    s.Shipment_Status,
    s.Breach_Count,
    s.SLA_Deadline_UTC
FROM dbo.Shipments s
INNER JOIN dbo.Customers c
    ON c.Customer_ID = s.Customer_ID
WHERE s.Breach_Count > 0
   OR s.Shipment_Status = 'BREACHED'
   OR (s.Cargo_Category = 'VACCINE' AND s.Declared_Value_PKR >= 1000000);
GO

-- ============================================================================
-- 2. FUNCTIONS (1 Scalar Function + 1 Inline Table-Valued Function)
-- ============================================================================

CREATE OR ALTER FUNCTION dbo.fn_Calculate_ColdChain_RiskScore (
    @ShipmentID BIGINT
)
RETURNS INT
AS
BEGIN
    DECLARE @Score INT = 0;

    SELECT @Score =
        CASE
            WHEN s.Cargo_Category = 'VACCINE' THEN 40
            WHEN s.Cargo_Category = 'PHARMA' THEN 30
            WHEN s.Cargo_Category = 'DAIRY_MEAT' THEN 20
            ELSE 10
        END
        + CASE WHEN s.Breach_Count * 20 > 40 THEN 40 ELSE s.Breach_Count * 20 END
        + CASE WHEN s.Declared_Value_PKR >= 2000000 THEN 20
               WHEN s.Declared_Value_PKR >= 500000 THEN 10
               ELSE 5
          END
    FROM dbo.Shipments s
    WHERE s.Shipment_ID = @ShipmentID;

    IF @Score IS NULL SET @Score = 0;
    IF @Score > 100 SET @Score = 100;
    RETURN @Score;
END;
GO

CREATE OR ALTER FUNCTION dbo.fn_Get_Compatible_Docks (
    @HubID     INT,
    @MinTemp   DECIMAL(5,2),
    @MaxTemp   DECIMAL(5,2),
    @SlotStart DATETIME2(3),
    @SlotEnd   DATETIME2(3)
)
RETURNS TABLE
AS
RETURN (
    SELECT
        ld.Dock_ID,
        ld.Hub_ID,
        ld.Dock_Code,
        ld.Temp_Zone_Min_C,
        ld.Temp_Zone_Max_C,
        ld.Max_Capacity_Kg
    FROM dbo.Loading_Docks ld
    WHERE ld.Hub_ID = @HubID
      AND ld.Dock_Status = 'OPERATIONAL'
      AND ld.Temp_Zone_Min_C <= @MinTemp
      AND ld.Temp_Zone_Max_C >= @MaxTemp
      AND NOT EXISTS (
          SELECT 1
          FROM dbo.Dock_Reservations dr
          WHERE dr.Dock_ID = ld.Dock_ID
            AND dr.Reservation_Status IN ('CONFIRMED', 'CHECKED_IN')
            AND dr.Slot_Start_UTC < @SlotEnd
            AND dr.Slot_End_UTC > @SlotStart
      )
);
GO

-- ============================================================================
-- 3. STORED PROCEDURES (2 Transactional Business Procedures)
-- ============================================================================

CREATE OR ALTER PROCEDURE dbo.sp_Reserve_Dock_Slot
    @DockID           INT,
    @ShipmentID       BIGINT,
    @SlotStartUTC     DATETIME2(3),
    @SlotEndUTC       DATETIME2(3),
    @NewReservationID BIGINT OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    IF @SlotEndUTC <= @SlotStartUTC
    BEGIN
        ;THROW 50001, 'Invalid slot window: SlotEndUTC must be strictly greater than SlotStartUTC.', 1;
    END

    BEGIN TRY
        BEGIN TRANSACTION;

        DECLARE @DockHubID INT;
        DECLARE @DockStatus VARCHAR(20);
        DECLARE @DockMinTemp DECIMAL(5,2);
        DECLARE @DockMaxTemp DECIMAL(5,2);
        DECLARE @DockCapKg DECIMAL(10,2);

        SELECT
            @DockHubID   = ld.Hub_ID,
            @DockStatus  = ld.Dock_Status,
            @DockMinTemp = ld.Temp_Zone_Min_C,
            @DockMaxTemp = ld.Temp_Zone_Max_C,
            @DockCapKg   = ld.Max_Capacity_Kg
        FROM dbo.Loading_Docks ld WITH (UPDLOCK, HOLDLOCK)
        WHERE ld.Dock_ID = @DockID;

        IF @DockHubID IS NULL
        BEGIN
            ;THROW 50002, 'Dock does not exist.', 1;
        END

        IF @DockStatus <> 'OPERATIONAL'
        BEGIN
            ;THROW 50002, 'Dock is not OPERATIONAL for booking.', 1;
        END

        DECLARE @ShipMinTemp DECIMAL(5,2);
        DECLARE @ShipMaxTemp DECIMAL(5,2);
        DECLARE @ShipWeightKg DECIMAL(10,2);
        DECLARE @ShipStatus VARCHAR(20);

        SELECT
            @ShipMinTemp  = s.Req_Min_Temp_C,
            @ShipMaxTemp  = s.Req_Max_Temp_C,
            @ShipWeightKg = s.Cargo_Weight_Kg,
            @ShipStatus   = s.Shipment_Status
        FROM dbo.Shipments s
        WHERE s.Shipment_ID = @ShipmentID;

        IF @ShipStatus IS NULL OR @ShipStatus IN ('CANCELLED', 'DELIVERED')
        BEGIN
            ;THROW 50003, 'Shipment is missing or already closed for dock reservation.', 1;
        END

        IF NOT (@DockMinTemp <= @ShipMinTemp AND @DockMaxTemp >= @ShipMaxTemp)
        BEGIN
            ;THROW 50003, 'Temperature zone mismatch between dock and shipment cargo requirements.', 1;
        END

        IF @ShipWeightKg > @DockCapKg
        BEGIN
            ;THROW 50003, 'Shipment cargo weight exceeds dock maximum capacity.', 1;
        END

        IF EXISTS (
            SELECT 1
            FROM dbo.Dock_Reservations dr WITH (UPDLOCK, HOLDLOCK)
            WHERE dr.Dock_ID = @DockID
              AND dr.Reservation_Status IN ('CONFIRMED', 'CHECKED_IN')
              AND dr.Slot_Start_UTC < @SlotEndUTC
              AND dr.Slot_End_UTC > @SlotStartUTC
        )
        BEGIN
            ;THROW 50004, 'Overlapping active dock reservation already exists for this time window.', 1;
        END

        INSERT INTO dbo.Dock_Reservations (
            Dock_ID, Hub_ID, Shipment_ID, Slot_Start_UTC, Slot_End_UTC, Reservation_Status
        )
        VALUES (
            @DockID, @DockHubID, @ShipmentID, @SlotStartUTC, @SlotEndUTC, 'CONFIRMED'
        );

        SET @NewReservationID = SCOPE_IDENTITY();
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
        ;THROW;
    END CATCH
END;
GO

CREATE OR ALTER PROCEDURE dbo.sp_Dispatch_Shipment_And_Manifest
    @ShipmentID    BIGINT,
    @ReeferID      INT,
    @CustomsCode   VARCHAR(30),
    @TotalPackages INT,
    @NewManifestID BIGINT OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET XACT_ABORT ON;

    BEGIN TRY
        BEGIN TRANSACTION;

        DECLARE @ShipStatus VARCHAR(20);
        DECLARE @ShipMinTemp DECIMAL(5,2);
        DECLARE @ShipMaxTemp DECIMAL(5,2);
        DECLARE @ShipWeight DECIMAL(10,2);
        DECLARE @FreightFee DECIMAL(12,2);

        SELECT
            @ShipStatus  = s.Shipment_Status,
            @ShipMinTemp = s.Req_Min_Temp_C,
            @ShipMaxTemp = s.Req_Max_Temp_C,
            @ShipWeight  = s.Cargo_Weight_Kg,
            @FreightFee  = s.Freight_Fee_PKR
        FROM dbo.Shipments s WITH (UPDLOCK)
        WHERE s.Shipment_ID = @ShipmentID;

        IF @ShipStatus IS NULL OR @ShipStatus <> 'BOOKED'
        BEGIN
            ;THROW 50011, 'Shipment does not exist or is not in BOOKED status.', 1;
        END

        DECLARE @ReeferHealth VARCHAR(20);
        DECLARE @ReeferMinTemp DECIMAL(5,2);
        DECLARE @ReeferMaxTemp DECIMAL(5,2);
        DECLARE @ReeferPayload DECIMAL(10,2);

        SELECT
            @ReeferHealth  = r.Health_Status,
            @ReeferMinTemp = r.Min_Temp_Capability_C,
            @ReeferMaxTemp = r.Max_Temp_Capability_C,
            @ReeferPayload = r.Payload_Capacity_Kg
        FROM dbo.Reefer_Units r WITH (UPDLOCK)
        WHERE r.Reefer_ID = @ReeferID;

        IF @ReeferHealth IS NULL OR @ReeferHealth <> 'AVAILABLE'
        BEGIN
            ;THROW 50012, 'Reefer unit is not AVAILABLE for dispatch.', 1;
        END

        IF NOT (@ReeferMinTemp <= @ShipMinTemp AND @ReeferMaxTemp >= @ShipMaxTemp)
        BEGIN
            ;THROW 50013, 'Reefer thermal capability cannot maintain shipment required temperature range.', 1;
        END

        IF @ShipWeight > @ReeferPayload
        BEGIN
            ;THROW 50014, 'Shipment cargo weight exceeds reefer payload capacity.', 1;
        END

        IF EXISTS (SELECT 1 FROM dbo.Cargo_Manifests WHERE Shipment_ID = @ShipmentID)
        BEGIN
            ;THROW 50015, 'Cargo manifest already exists for this shipment.', 1;
        END

        UPDATE dbo.Reefer_Units
        SET Health_Status = 'IN_TRANSIT'
        WHERE Reefer_ID = @ReeferID;

        UPDATE dbo.Shipments
        SET Reefer_ID       = @ReeferID,
            Shipment_Status = 'DISPATCHED',
            Dispatched_At   = SYSUTCDATETIME()
        WHERE Shipment_ID = @ShipmentID;

        INSERT INTO dbo.Cargo_Manifests (
            Shipment_ID, Customs_Code, Total_Packages, Gross_Weight_Kg, Billing_Amount_PKR, Payment_Status
        )
        VALUES (
            @ShipmentID, @CustomsCode, @TotalPackages, @ShipWeight, @FreightFee, 'AUTHORIZED'
        );

        SET @NewManifestID = SCOPE_IDENTITY();
        COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
        ;THROW;
    END CATCH
END;
GO

-- ============================================================================
-- 4. TRIGGERS (2 Set-Based Business Rule & Audit Triggers)
-- ============================================================================

CREATE OR ALTER TRIGGER dbo.trg_Telemetry_Breach_Audit
ON dbo.ColdChain_Telemetry_Logs
AFTER INSERT
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM inserted) RETURN;

    DECLARE @NewAlerts TABLE (
        Shipment_ID BIGINT NOT NULL,
        Severity    VARCHAR(16) NOT NULL
    );

    INSERT INTO dbo.Compliance_Breach_Alerts (
        Shipment_ID, Reefer_ID, Telemetry_ID, Hub_ID,
        Observed_Temp_C, Allowed_Min_Temp_C, Allowed_Max_Temp_C, Severity
    )
    OUTPUT inserted.Shipment_ID, inserted.Severity INTO @NewAlerts (Shipment_ID, Severity)
    SELECT
        s.Shipment_ID,
        i.Reefer_ID,
        i.Telemetry_ID,
        i.Hub_ID,
        i.Temp_C,
        s.Req_Min_Temp_C,
        s.Req_Max_Temp_C,
        CASE
            WHEN s.Cargo_Category IN ('VACCINE', 'PHARMA') THEN 'CRITICAL'
            WHEN i.Temp_C > s.Req_Max_Temp_C AND (i.Temp_C - s.Req_Max_Temp_C) > 2.0 THEN 'CRITICAL'
            WHEN i.Temp_C < s.Req_Min_Temp_C AND (s.Req_Min_Temp_C - i.Temp_C) > 2.0 THEN 'CRITICAL'
            ELSE 'WARNING'
        END
    FROM inserted i
    INNER JOIN dbo.Shipments s
        ON s.Shipment_ID = i.Shipment_ID
    WHERE i.Shipment_ID IS NOT NULL
      AND i.Is_Duplicate_Flag = 0
      AND (i.Temp_C < s.Req_Min_Temp_C OR i.Temp_C > s.Req_Max_Temp_C);

    IF EXISTS (SELECT 1 FROM @NewAlerts)
    BEGIN
        ;WITH AlertAgg AS (
            SELECT
                Shipment_ID,
                COUNT(*) AS Cnt,
                MAX(CASE WHEN Severity = 'CRITICAL' THEN 1 ELSE 0 END) AS HasCritical
            FROM @NewAlerts
            GROUP BY Shipment_ID
        )
        UPDATE s
        SET
            s.Breach_Count = s.Breach_Count + agg.Cnt,
            s.Shipment_Status = CASE
                WHEN agg.HasCritical = 1 AND s.Shipment_Status NOT IN ('DELIVERED', 'CANCELLED')
                    THEN 'BREACHED'
                ELSE s.Shipment_Status
            END
        FROM dbo.Shipments s
        INNER JOIN AlertAgg agg
            ON agg.Shipment_ID = s.Shipment_ID;
    END
END;
GO

CREATE OR ALTER TRIGGER dbo.trg_Dock_Reservation_Guard_And_Audit
ON dbo.Dock_Reservations
AFTER INSERT, UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    IF NOT EXISTS (SELECT 1 FROM inserted) RETURN;

    IF EXISTS (
        SELECT 1
        FROM inserted i
        INNER JOIN dbo.Loading_Docks ld
            ON ld.Dock_ID = i.Dock_ID
           AND ld.Hub_ID = i.Hub_ID
        WHERE i.Reservation_Status IN ('CONFIRMED', 'CHECKED_IN')
          AND ld.Dock_Status <> 'OPERATIONAL'
    )
    BEGIN
        ;THROW 50020, 'Trigger guard: Cannot reserve or activate a slot on a MAINTENANCE/OFFLINE dock.', 1;
    END

    IF EXISTS (
        SELECT 1
        FROM inserted i
        INNER JOIN dbo.Dock_Reservations dr
            ON dr.Dock_ID = i.Dock_ID
           AND dr.Reservation_ID <> i.Reservation_ID
        WHERE i.Reservation_Status IN ('CONFIRMED', 'CHECKED_IN')
          AND dr.Reservation_Status IN ('CONFIRMED', 'CHECKED_IN')
          AND dr.Slot_Start_UTC < i.Slot_End_UTC
          AND dr.Slot_End_UTC > i.Slot_Start_UTC
    )
    BEGIN
        ;THROW 50021, 'Trigger guard: Overlapping active dock reservation detected.', 1;
    END

    INSERT INTO dbo.Dock_Audit_Log (
        Reservation_ID, Dock_ID, Shipment_ID, Action_Type, Old_Status, New_Status
    )
    SELECT
        i.Reservation_ID,
        i.Dock_ID,
        i.Shipment_ID,
        CASE
            WHEN d.Reservation_ID IS NULL THEN 'INSERT'
            WHEN i.Reservation_Status = 'CANCELLED' THEN 'CANCELLED'
            ELSE 'STATUS_CHANGE'
        END,
        d.Reservation_Status,
        i.Reservation_Status
    FROM inserted i
    LEFT JOIN deleted d
        ON d.Reservation_ID = i.Reservation_ID
    WHERE d.Reservation_ID IS NULL
       OR ISNULL(d.Reservation_Status, '') <> i.Reservation_Status;
END;
GO

-- ============================================================================
-- 5. SELF-CONTAINED SMOKE FIXTURES & PASS / FAIL TEST CASES
-- ============================================================================
SET NOCOUNT ON;
PRINT '--- Seeding Part 2 Smoke Fixtures (if empty) ---';

IF NOT EXISTS (SELECT 1 FROM dbo.Hubs)
BEGIN
    INSERT INTO dbo.Hubs (Hub_ID, Hub_Code, Hub_Name, City, Province, Region_Zone)
    VALUES
        (1, 'KHI-HUB', N'Karachi Port Cold Hub',   N'Karachi',   N'Sindh',  'SOUTH'),
        (2, 'LHR-HUB', N'Lahore Dry Port M-2 Hub', N'Lahore',    N'Punjab', 'CENTRAL'),
        (3, 'ISB-HUB', N'Islamabad Northern Hub',  N'Islamabad', N'ICT',    'NORTH');

    INSERT INTO dbo.Loading_Docks (Hub_ID, Dock_Code, Temp_Zone_Min_C, Temp_Zone_Max_C, Max_Capacity_Kg, Dock_Status)
    VALUES
        (1, 'KHI-D01', -25.0,  8.0, 25000.0, 'OPERATIONAL'),
        (1, 'KHI-D02',   2.0, 15.0, 30000.0, 'OPERATIONAL'),
        (2, 'LHR-D01', -20.0, 10.0, 25000.0, 'OPERATIONAL'),
        (2, 'LHR-D02',   0.0, 12.0, 20000.0, 'OPERATIONAL'),
        (3, 'ISB-D01', -25.0,  8.0, 22000.0, 'OPERATIONAL'),
        (3, 'ISB-D02', -10.0, 10.0, 15000.0, 'OFFLINE');

    INSERT INTO dbo.Reefer_Units (Unit_Code, Unit_Type, Home_Hub_ID, Min_Temp_Capability_C, Max_Temp_Capability_C, Payload_Capacity_Kg, Health_Status, Last_Calibration_Date)
    VALUES
        ('RF-KHI-001', 'REEFER_CONTAINER', 1, -25.0, 10.0, 20000.0, 'AVAILABLE',   '2026-11-15'),
        ('RF-KHI-002', 'REEFER_TRUCK',     1,   0.0, 12.0,  8000.0, 'AVAILABLE',   '2026-11-20'),
        ('RF-LHR-001', 'REEFER_CONTAINER', 2, -20.0, 12.0, 22000.0, 'MAINTENANCE', '2026-10-01'),
        ('RF-ISB-001', 'REEFER_TRUCK',     3, -25.0, 10.0, 18000.0, 'IN_TRANSIT',  '2026-11-25');

    INSERT INTO dbo.Customers (Company_Name, Customer_Tier, Primary_Hub_ID, Tax_NTN, Credit_Limit_PKR, Contact_Email)
    VALUES
        (N'Indus BioPharma Ltd',     'PHARMA_CRITICAL', 1, 'NTN-900101', 15000000.00, N'coldchain@induspharma.pk'),
        (N'Sargodha Citrus Exports', 'AGRI_EXPORT',     2, 'NTN-900102',  8000000.00, N'logistics@sargodhacitrus.pk'),
        (N'Alpine Dairy & Meats',    'RETAIL_CHAIN',    3, 'NTN-900103',  5000000.00, N'supply@alpinedairy.pk');

    INSERT INTO dbo.Shipments (Tracking_Number, Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID, Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg, Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status)
    VALUES
        ('CRLP-2026-0001', 1, 1, 2, NULL, 'VACCINE',      -22.0, -15.0, 12000.0, 4500000.00, 320000.00, '2026-12-15T18:00:00', 'BOOKED'),
        ('CRLP-2026-0002', 2, 2, 3, NULL, 'CITRUS_MANGO',   4.0,   8.0, 14000.0, 1200000.00, 185000.00, '2026-12-16T12:00:00', 'BOOKED'),
        ('CRLP-2026-0003', 3, 1, 3, NULL, 'DAIRY_MEAT',     0.0,   4.0,  9500.0,  900000.00, 210000.00, '2026-12-16T20:00:00', 'BOOKED'),
        ('CRLP-2026-0004', 1, 2, 1, 4,    'PHARMA',         2.0,   8.0,  7000.0, 2800000.00, 260000.00, '2026-12-15T10:00:00', 'IN_TRANSIT');
END
GO

PRINT '=== TEST 1: sp_Reserve_Dock_Slot (PASS + 2 FAIL Cases) ===';
DECLARE @ResID BIGINT;
EXEC dbo.sp_Reserve_Dock_Slot
    @DockID = 1, @ShipmentID = 1,
    @SlotStartUTC = '2026-12-14T08:00:00', @SlotEndUTC = '2026-12-14T10:00:00',
    @NewReservationID = @ResID OUTPUT;
PRINT CONCAT('PASS - sp_Reserve_Dock_Slot created Reservation_ID = ', @ResID);

BEGIN TRY
    DECLARE @FailRes1 BIGINT;
    EXEC dbo.sp_Reserve_Dock_Slot
        @DockID = 2, @ShipmentID = 1,
        @SlotStartUTC = '2026-12-14T08:00:00', @SlotEndUTC = '2026-12-14T10:00:00',
        @NewReservationID = @FailRes1 OUTPUT;
    PRINT 'ERROR - Expected temperature mismatch failure did not occur!';
END TRY
BEGIN CATCH
    PRINT CONCAT('FAIL TEST 1A (Expected Temp Mismatch) -> Error ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
END CATCH;

BEGIN TRY
    DECLARE @FailRes2 BIGINT;
    EXEC dbo.sp_Reserve_Dock_Slot
        @DockID = 1, @ShipmentID = 3,
        @SlotStartUTC = '2026-12-14T09:00:00', @SlotEndUTC = '2026-12-14T11:00:00',
        @NewReservationID = @FailRes2 OUTPUT;
    PRINT 'ERROR - Expected overlap failure did not occur!';
END TRY
BEGIN CATCH
    PRINT CONCAT('FAIL TEST 1B (Expected Overlap Conflict) -> Error ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
END CATCH;
GO

PRINT '=== TEST 2: sp_Dispatch_Shipment_And_Manifest (PASS + 2 FAIL Cases) ===';
BEGIN TRY
    DECLARE @FailMan1 BIGINT;
    EXEC dbo.sp_Dispatch_Shipment_And_Manifest
        @ShipmentID = 1, @ReeferID = 3, @CustomsCode = 'PK-CUS-9001', @TotalPackages = 120,
        @NewManifestID = @FailMan1 OUTPUT;
    PRINT 'ERROR - Expected maintenance reefer failure did not occur!';
END TRY
BEGIN CATCH
    PRINT CONCAT('FAIL TEST 2A (Expected Maintenance Reefer) -> Error ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
END CATCH;

BEGIN TRY
    DECLARE @FailMan2 BIGINT;
    EXEC dbo.sp_Dispatch_Shipment_And_Manifest
        @ShipmentID = 3, @ReeferID = 2, @CustomsCode = 'PK-CUS-9002', @TotalPackages = 85,
        @NewManifestID = @FailMan2 OUTPUT;
    PRINT 'ERROR - Expected overweight cargo failure did not occur!';
END TRY
BEGIN CATCH
    PRINT CONCAT('FAIL TEST 2B (Expected Overweight Rollback) -> Error ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
END CATCH;

DECLARE @ManID BIGINT;
EXEC dbo.sp_Dispatch_Shipment_And_Manifest
    @ShipmentID = 1, @ReeferID = 1, @CustomsCode = 'PK-VAC-9001', @TotalPackages = 240,
    @NewManifestID = @ManID OUTPUT;
PRINT CONCAT('PASS - sp_Dispatch_Shipment_And_Manifest created Manifest_ID = ', @ManID);
GO

PRINT '=== TEST 3: trg_Telemetry_Breach_Audit (PASS In-Range + BREACH Out-of-Range) ===';
INSERT INTO dbo.ColdChain_Telemetry_Logs (
    Reefer_ID, Shipment_ID, Hub_ID, Recorded_At_UTC, Received_At_UTC,
    Temp_C, Humidity_Pct, Latitude, Longitude, Door_Open, Packet_Seq_No, Is_Duplicate_Flag, Sensor_Payload_JSON
)
VALUES (
    1, 1, 1, '2026-12-14T10:15:00', '2026-12-14T10:15:05',
    -18.5, 42.0, 24.860734, 67.001137, 0, 1, 0, N'{"battery_v":12.6,"compressor":"OK"}'
);

INSERT INTO dbo.ColdChain_Telemetry_Logs (
    Reefer_ID, Shipment_ID, Hub_ID, Recorded_At_UTC, Received_At_UTC,
    Temp_C, Humidity_Pct, Latitude, Longitude, Door_Open, Packet_Seq_No, Is_Duplicate_Flag, Sensor_Payload_JSON
)
VALUES (
    4, 4, 2, '2026-12-14T10:20:00', '2026-12-14T10:24:30',
    5.2, 48.0, 31.520370, 74.358749, 0, 10, 0, N'{"battery_v":12.4,"signal":"2G_DEADZONE"}'
);

INSERT INTO dbo.ColdChain_Telemetry_Logs (
    Reefer_ID, Shipment_ID, Hub_ID, Recorded_At_UTC, Received_At_UTC,
    Temp_C, Humidity_Pct, Latitude, Longitude, Door_Open, Packet_Seq_No, Is_Duplicate_Flag, Sensor_Payload_JSON
)
VALUES (
    1, 1, 2, '2026-12-14T11:00:00', '2026-12-14T11:00:04',
    -9.0, 55.0, 30.157458, 71.524915, 1, 2, 0, N'{"battery_v":12.1,"door_alarm":true}'
);

SELECT Shipment_ID, Tracking_Number, Shipment_Status, Breach_Count
FROM dbo.Shipments WHERE Shipment_ID IN (1, 4);

SELECT Alert_ID, Shipment_ID, Reefer_ID, Observed_Temp_C, Severity, Resolution_Status
FROM dbo.Compliance_Breach_Alerts;
GO

PRINT '=== TEST 4: trg_Dock_Reservation_Guard_And_Audit (PASS Status Update + FAIL Offline Dock) ===';
UPDATE dbo.Dock_Reservations
SET Reservation_Status = 'CHECKED_IN'
WHERE Reservation_ID = 1;

BEGIN TRY
    INSERT INTO dbo.Dock_Reservations (Dock_ID, Hub_ID, Shipment_ID, Slot_Start_UTC, Slot_End_UTC, Reservation_Status)
    VALUES (6, 3, 2, '2026-12-14T12:00:00', '2026-12-14T14:00:00', 'CONFIRMED');
    PRINT 'ERROR - Expected OFFLINE dock trigger failure did not occur!';
END TRY
BEGIN CATCH
    PRINT CONCAT('FAIL TEST 4A (Expected Offline Dock Block) -> Error ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
END CATCH;

SELECT Audit_ID, Reservation_ID, Dock_ID, Shipment_ID, Action_Type, Old_Status, New_Status
FROM dbo.Dock_Audit_Log;
GO

PRINT '=== TEST 5: Views & Functions Verification ===';
SELECT * FROM dbo.vw_Hub_Dock_Availability;
SELECT * FROM dbo.vw_ColdChain_Compliance_Summary;
SELECT * FROM dbo.vw_HighValue_AtRisk_Shipments;
SELECT
    Shipment_ID,
    Tracking_Number,
    dbo.fn_Calculate_ColdChain_RiskScore(Shipment_ID) AS Risk_Score_0_100
FROM dbo.Shipments;
SELECT * FROM dbo.fn_Get_Compatible_Docks(1, -22.0, -15.0, '2026-12-14T14:00:00', '2026-12-14T16:00:00');
GO
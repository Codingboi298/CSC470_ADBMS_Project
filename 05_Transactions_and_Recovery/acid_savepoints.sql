-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 4.1: ACID Properties (Atomicity, Consistency, Savepoints & Rollback)
-- ============================================================================

SET ANSI_NULLS ON;
SET QUOTED_IDENTIFIER ON;
SET ARITHABORT ON;
SET NUMERIC_ROUNDABORT OFF;
SET XACT_ABORT OFF;
SET NOCOUNT ON;
GO

USE CRLP_DB;
GO

-- Pre-clean any prior test artifacts
DELETE FROM dbo.Cargo_Manifests WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-%');
DELETE FROM dbo.Dock_Audit_Log WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-%');
DELETE FROM dbo.Dock_Reservations WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-%');
DELETE FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-%';
GO

DECLARE @TestReeferID INT;
SELECT TOP (1) @TestReeferID = Reefer_ID
FROM dbo.Reefer_Units
WHERE Health_Status = 'AVAILABLE'
  AND Min_Temp_Capability_C <= -22.0
  AND Max_Temp_Capability_C >= -15.0
  AND Payload_Capacity_Kg >= 15000.0
ORDER BY Reefer_ID;

PRINT CONCAT('Using Test Reefer_ID = ', @TestReeferID);

-- ============================================================================
-- SCENARIO A: Full Atomic Multi-Table Dispatch (COMMIT)
-- ============================================================================
PRINT '=== SCENARIO A: Atomic Multi-Table Dispatch (COMMIT) ===';
BEGIN TRY
    BEGIN TRANSACTION;

    INSERT INTO dbo.Shipments (
        Tracking_Number, Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID,
        Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg,
        Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status, Dispatched_At
    )
    VALUES (
        'CRLP-P4-ACID-OK', 1, 1, 2, @TestReeferID,
        'VACCINE', -22.0, -15.0, 10000.0,
        3500000.00, 275000.00, '2031-01-12T18:00:00', 'DISPATCHED', SYSUTCDATETIME()
    );
    DECLARE @ShipA BIGINT = SCOPE_IDENTITY();

    INSERT INTO dbo.Dock_Reservations (Dock_ID, Hub_ID, Shipment_ID, Slot_Start_UTC, Slot_End_UTC, Reservation_Status)
    VALUES (1, 1, @ShipA, '2031-01-10T08:00:00', '2031-01-10T10:00:00', 'CONFIRMED');

    UPDATE dbo.Reefer_Units SET Health_Status = 'IN_TRANSIT' WHERE Reefer_ID = @TestReeferID;

    INSERT INTO dbo.Cargo_Manifests (Shipment_ID, Customs_Code, Total_Packages, Gross_Weight_Kg, Billing_Amount_PKR, Payment_Status)
    VALUES (@ShipA, 'PK-P4-ACID-01', 180, 10000.0, 275000.00, 'AUTHORIZED');

    COMMIT TRANSACTION;
    PRINT CONCAT('PASS Scenario A: Committed Shipment_ID=', @ShipA, ' + DockReservation + Reefer + Manifest atomically.');
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    PRINT CONCAT('ERROR Scenario A: ', ERROR_MESSAGE());
END CATCH;

SELECT s.Tracking_Number, s.Shipment_Status, r.Health_Status AS Reefer_Health, dr.Reservation_Status, cm.Billing_Amount_PKR
FROM dbo.Shipments s
JOIN dbo.Reefer_Units r ON r.Reefer_ID = s.Reefer_ID
JOIN dbo.Dock_Reservations dr ON dr.Shipment_ID = s.Shipment_ID
JOIN dbo.Cargo_Manifests cm ON cm.Shipment_ID = s.Shipment_ID
WHERE s.Tracking_Number = 'CRLP-P4-ACID-OK';

-- ============================================================================
-- SCENARIO B: SAVEPOINT + Partial Rollback on Constraint Violation + COMMIT
-- ============================================================================
PRINT '=== SCENARIO B: SAVEPOINT + Partial Rollback + Corrected COMMIT ===';
BEGIN TRY
    BEGIN TRANSACTION;

    INSERT INTO dbo.Shipments (
        Tracking_Number, Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID,
        Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg,
        Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status
    )
    VALUES (
        'CRLP-P4-SAVEPOINT', 2, 1, 3, NULL,
        'PHARMA', 2.0, 8.0, 8500.0,
        1900000.00, 250000.00, '2031-01-12T20:00:00', 'BOOKED'
    );
    DECLARE @ShipB BIGINT = SCOPE_IDENTITY();

    INSERT INTO dbo.Dock_Reservations (Dock_ID, Hub_ID, Shipment_ID, Slot_Start_UTC, Slot_End_UTC, Reservation_Status)
    VALUES (1, 1, @ShipB, '2031-01-10T12:00:00', '2031-01-10T14:00:00', 'CONFIRMED');

    -- Savepoint after valid shipment + dock reservation
    SAVE TRANSACTION sp_AfterDockReserve;

    BEGIN TRY
        -- Deliberate CHECK violation: Billing_Amount_PKR = -500.00 (violates CK_CargoManifests_Amount)
        INSERT INTO dbo.Cargo_Manifests (Shipment_ID, Customs_Code, Total_Packages, Gross_Weight_Kg, Billing_Amount_PKR, Payment_Status)
        VALUES (@ShipB, 'PK-P4-SAVE-BAD', 90, 8500.0, -500.00, 'AUTHORIZED');
    END TRY
    BEGIN CATCH
        PRINT CONCAT('Caught expected manifest constraint error ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
        ROLLBACK TRANSACTION sp_AfterDockReserve;
        PRINT 'Rolled back ONLY to savepoint sp_AfterDockReserve; dock reservation preserved.';

        -- Corrected manifest insert
        INSERT INTO dbo.Cargo_Manifests (Shipment_ID, Customs_Code, Total_Packages, Gross_Weight_Kg, Billing_Amount_PKR, Payment_Status)
        VALUES (@ShipB, 'PK-P4-SAVE-OK', 90, 8500.0, 250000.00, 'AUTHORIZED');
    END CATCH;

    COMMIT TRANSACTION;
    PRINT CONCAT('PASS Scenario B: Committed Shipment_ID=', @ShipB, ' with preserved DockReservation & corrected Manifest.');
END TRY
BEGIN CATCH
    IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
    PRINT CONCAT('ERROR Scenario B: ', ERROR_MESSAGE());
END CATCH;

SELECT s.Tracking_Number, dr.Reservation_Status, cm.Customs_Code, cm.Billing_Amount_PKR
FROM dbo.Shipments s
JOIN dbo.Dock_Reservations dr ON dr.Shipment_ID = s.Shipment_ID
JOIN dbo.Cargo_Manifests cm ON cm.Shipment_ID = s.Shipment_ID
WHERE s.Tracking_Number = 'CRLP-P4-SAVEPOINT';

-- ============================================================================
-- SCENARIO C: Unrecoverable Constraint Violation -> Full Transaction ROLLBACK
-- ============================================================================
PRINT '=== SCENARIO C: Constraint Violation Forces Full ROLLBACK ===';
DECLARE @ShipC BIGINT = NULL;
BEGIN TRY
    BEGIN TRANSACTION;

    INSERT INTO dbo.Shipments (
        Tracking_Number, Customer_ID, Origin_Hub_ID, Dest_Hub_ID, Reefer_ID,
        Cargo_Category, Req_Min_Temp_C, Req_Max_Temp_C, Cargo_Weight_Kg,
        Declared_Value_PKR, Freight_Fee_PKR, SLA_Deadline_UTC, Shipment_Status
    )
    VALUES (
        'CRLP-P4-ROLLBACK', 3, 2, 3, NULL,
        'DAIRY_MEAT', 0.0, 4.0, 6000.0,
        750000.00, 145000.00, '2031-01-12T22:00:00', 'BOOKED'
    );
    SET @ShipC = SCOPE_IDENTITY();

    -- Deliberate CHECK violation: Slot_End_UTC < Slot_Start_UTC (violates CK_DockRes_SlotTime)
    INSERT INTO dbo.Dock_Reservations (Dock_ID, Hub_ID, Shipment_ID, Slot_Start_UTC, Slot_End_UTC, Reservation_Status)
    VALUES (1, 1, @ShipC, '2031-01-10T18:00:00', '2031-01-10T16:00:00', 'CONFIRMED');

    COMMIT TRANSACTION;
END TRY
BEGIN CATCH
    PRINT CONCAT('Caught expected slot-time constraint error ', ERROR_NUMBER(), ': ', ERROR_MESSAGE());
    IF @@TRANCOUNT > 0
    BEGIN
        ROLLBACK TRANSACTION;
        PRINT 'PASS Scenario C: Executed full ROLLBACK TRANSACTION.';
    END
END CATCH;

SELECT COUNT(*) AS RolledBack_Shipments_Remaining
FROM dbo.Shipments
WHERE Tracking_Number = 'CRLP-P4-ROLLBACK';

-- Cleanup Scenario A & B artifacts and restore test reefer status
DELETE FROM dbo.Cargo_Manifests WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-%');
DELETE FROM dbo.Dock_Audit_Log WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-%');
DELETE FROM dbo.Dock_Reservations WHERE Shipment_ID IN (SELECT Shipment_ID FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-%');
DELETE FROM dbo.Shipments WHERE Tracking_Number LIKE 'CRLP-P4-%';
UPDATE dbo.Reefer_Units SET Health_Status = 'AVAILABLE' WHERE Reefer_ID = @TestReeferID;
PRINT 'Part 4.1 ACID test cleanup complete.';
GO
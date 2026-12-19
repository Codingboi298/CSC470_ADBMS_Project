-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 4.3: Concurrency Anomalies & Isolation Levels (Session A / Session B)
-- Reference Script (automated live concurrent runs executed via
-- run_part4_live_tests.ps1 -> part4_concurrency_output.txt)
-- ============================================================================

USE CRLP_DB;
GO

/* ----------------------------------------------------------------------------
   DEMO 1: DIRTY READ (Reproduced under READ UNCOMMITTED, Prevented by READ COMMITTED)
   ----------------------------------------------------------------------------
   -- Session A (Writer):
   BEGIN TRANSACTION;
   UPDATE dbo.Shipments SET Freight_Fee_PKR = 999999.00 WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
   WAITFOR DELAY '00:00:03';
   ROLLBACK TRANSACTION;

   -- Session B (Reader - Reproduces Dirty Read):
   SET TRANSACTION ISOLATION LEVEL READ UNCOMMITTED;
   SELECT Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST'; -- Reads 999999.00!

   -- Session B (Reader - Prevents Dirty Read):
   SET TRANSACTION ISOLATION LEVEL READ COMMITTED;
   SELECT Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST'; -- Waits & reads committed value!
*/

/* ----------------------------------------------------------------------------
   DEMO 2: NON-REPEATABLE READ (Reproduced under READ COMMITTED, Prevented by REPEATABLE READ)
   ----------------------------------------------------------------------------
   -- Session A (Reader):
   SET TRANSACTION ISOLATION LEVEL REPEATABLE READ; -- vs READ COMMITTED
   BEGIN TRANSACTION;
   SELECT Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
   WAITFOR DELAY '00:00:03';
   SELECT Freight_Fee_PKR FROM dbo.Shipments WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
   COMMIT TRANSACTION;

   -- Session B (Concurrent Updater):
   UPDATE dbo.Shipments SET Freight_Fee_PKR = Freight_Fee_PKR + 25000.00 WHERE Tracking_Number = 'CRLP-P4-CONC-TEST';
*/

/* ----------------------------------------------------------------------------
   DEMO 3: PHANTOM READ (Reproduced under REPEATABLE READ, Prevented by SERIALIZABLE)
   ----------------------------------------------------------------------------
   -- Session A (Range Reader):
   SET TRANSACTION ISOLATION LEVEL SERIALIZABLE; -- vs REPEATABLE READ
   BEGIN TRANSACTION;
   SELECT COUNT(*) FROM dbo.Shipments WHERE Origin_Hub_ID = 1 AND Tracking_Number LIKE 'CRLP-P4-PHANTOM-%';
   WAITFOR DELAY '00:00:03';
   SELECT COUNT(*) FROM dbo.Shipments WHERE Origin_Hub_ID = 1 AND Tracking_Number LIKE 'CRLP-P4-PHANTOM-%';
   COMMIT TRANSACTION;

   -- Session B (Concurrent Range Inserter):
   INSERT INTO dbo.Shipments (...) VALUES ('CRLP-P4-PHANTOM-1', ...);
*/

/* ----------------------------------------------------------------------------
   DEMO 4: LOST UPDATE (Reproduced under READ COMMITTED, Prevented by UPDLOCK / SERIALIZABLE)
   ----------------------------------------------------------------------------
   -- Session A & Session B both read Freight_Fee_PKR into @Fee, wait 2s, and write @Fee + 10000:
   -- Under READ COMMITTED without UPDLOCK: both read 200,000 -> final value is 210,000 (10,000 update LOST).
   -- Under READ COMMITTED WITH (UPDLOCK) or SERIALIZABLE: Session B blocks on U-lock / serializes -> final value 220,000!
*/
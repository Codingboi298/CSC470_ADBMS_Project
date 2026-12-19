-- ============================================================================
-- CRLP (ColdRoute Logistics Pakistan) - Group 9 (Seed: 9)
-- Part 4.4: Deadlock Demonstration, XML Deadlock Graph & Lock-Ordering Prevention
-- Reference Script (live 2-session runs executed via run_part4_live_tests.ps1)
-- ============================================================================

USE CRLP_DB;
GO

/* ----------------------------------------------------------------------------
   PART A: Triggering a Real Deadlock (Opposite Lock Order on Hot Docks 1 & 2)
   ----------------------------------------------------------------------------
   -- Session A:
   SET NOCOUNT ON;
   BEGIN TRANSACTION;
   UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg + 1 WHERE Dock_ID = 1;
   WAITFOR DELAY '00:00:02';
   UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg + 1 WHERE Dock_ID = 2;
   COMMIT TRANSACTION;

   -- Session B (Launched simultaneously):
   SET NOCOUNT ON;
   BEGIN TRANSACTION;
   UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg + 1 WHERE Dock_ID = 2;
   WAITFOR DELAY '00:00:02';
   UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg + 1 WHERE Dock_ID = 1;
   COMMIT TRANSACTION;
   -- Result: SQL Server Wait-For Graph detector aborts one session with Msg 1205 (Deadlock victim).
*/

/* ----------------------------------------------------------------------------
   PART B: Prevention via Canonical Lock Ordering (Dock_ID 1 -> Dock_ID 2)
   ----------------------------------------------------------------------------
   -- Both Session A and Session B acquire locks in ascending Dock_ID order (1 then 2):
   BEGIN TRANSACTION;
   UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg + 1 WHERE Dock_ID = 1;
   WAITFOR DELAY '00:00:01';
   UPDATE dbo.Loading_Docks SET Max_Capacity_Kg = Max_Capacity_Kg + 1 WHERE Dock_ID = 2;
   COMMIT TRANSACTION;
*/

-- PART C: Query Latest XML Deadlock Graph from system_health Extended Events
SELECT TOP (1)
    xed.value('@timestamp', 'datetime2(3)') AS Deadlock_Timestamp_UTC,
    xed.query('(data/value/deadlock)[1]') AS Deadlock_XML_Graph
FROM (
    SELECT CAST(target_data AS XML) AS TargetData
    FROM sys.dm_xe_session_targets st
    INNER JOIN sys.dm_xe_sessions s
        ON s.address = st.event_session_address
    WHERE s.name = 'system_health'
      AND st.target_name = 'ring_buffer'
) AS rb
CROSS APPLY rb.TargetData.nodes('RingBufferTarget/event[@name="xml_deadlock_report"]') AS XEventData(xed)
ORDER BY Deadlock_Timestamp_UTC DESC;
GO
-- TiDB. Rebase the furniture account allocator without affecting the PC schema.
-- Keep the forward-only setting safe to reapply after more accounts are issued.
ALTER TABLE buildwise_interior.accounts AUTO_ID_CACHE = 2;
ALTER TABLE buildwise_interior.accounts AUTO_INCREMENT = 100002;

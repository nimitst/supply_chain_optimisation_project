-- 005: record whether stage 1 (weighted shortage) was proven minimal, so a time-limited
-- service result is never presented as the best achievable (CAP-F-025, CAP-M-006).

ALTER TABLE solve.run ADD COLUMN stage_1_status text;

DROP VIEW solve.run_status;
CREATE VIEW solve.run_status AS
SELECT r.*,
       CASE
         WHEN r.state <> 'SUCCEEDED' THEN NULL
         WHEN dv.withdrawn_at IS NOT NULL THEN 'STALE: dataset version withdrawn'
         WHEN pc.withdrawn_at IS NOT NULL THEN 'STALE: policy configuration withdrawn'
         WHEN EXISTS (SELECT 1 FROM master.published_version n
                      WHERE n.lineage_id = dv.lineage_id AND n.version_number > dv.version_number
                        AND n.withdrawn_at IS NULL)
              THEN 'STALE: newer dataset version published'
         WHEN EXISTS (SELECT 1 FROM governance.policy_configuration n
                      WHERE n.name = pc.name AND n.version_number > pc.version_number AND n.withdrawn_at IS NULL)
              THEN 'STALE: newer policy version'
         ELSE 'CURRENT'
       END AS freshness
FROM solve.run r
JOIN master.published_version dv USING (dataset_version_id)
JOIN governance.policy_configuration pc USING (policy_configuration_id);

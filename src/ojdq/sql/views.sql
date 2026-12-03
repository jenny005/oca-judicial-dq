-- Reporting views. Clearance rate = dispositions / filings (the standard NCSC CourTools
-- definition; confirm against OCA's published definition before relying on it).

CREATE VIEW v_court_fy AS
SELECT  f.court_id,
        c.county_id,
        c.court_type,
        p.fiscal_year,
        SUM(f.added)    AS filings,
        SUM(f.disposed) AS dispositions,
        ROUND(1.0 * SUM(f.disposed) / NULLIF(SUM(f.added), 0), 4) AS clearance_rate
FROM    fact_court_activity f
JOIN    dim_court  c USING (court_id)
JOIN    dim_period p USING (period)
GROUP BY f.court_id, c.county_id, c.court_type, p.fiscal_year;

CREATE VIEW v_quarter_type AS
SELECT  p.fiscal_year,
        p.fiscal_quarter,
        c.court_type,
        SUM(f.added)    AS filings,
        SUM(f.disposed) AS dispositions,
        ROUND(1.0 * SUM(f.disposed) / NULLIF(SUM(f.added), 0), 4) AS clearance_rate
FROM    fact_court_activity f
JOIN    dim_court  c USING (court_id)
JOIN    dim_period p USING (period)
GROUP BY p.fiscal_year, p.fiscal_quarter, c.court_type;

CREATE VIEW v_county_missing_reports AS
SELECT  d.county_id,
        k.county_name,
        k.region,
        COUNT(DISTINCT d.court_id || '|' || d.period) AS missing_court_months
FROM    dq_findings d
JOIN    dim_county  k USING (county_id)
WHERE   d.rule_id = 'DQ008'
GROUP BY d.county_id, k.county_name, k.region;

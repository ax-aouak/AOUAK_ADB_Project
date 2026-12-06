-- =====================================================================
-- SECTION 4: VIEW
-- One row per alert, with the measurement, sensor type and station
-- already joined. Used by Q3, Q5 and Q10.
-- =====================================================================
CREATE VIEW v_alert_detail AS
SELECT a.alert_id,
       a.status,
       a.closed_at,
       m.measured_at,
       m.value,
       st.code            AS type_code,
       st.unit,
       st.alert_threshold,
       st.alert_direction,
       s.sensor_id,
       sta.station_id,
       sta.name           AS station_name
FROM alert a
JOIN measurement m   ON m.measurement_id = a.measurement_id
JOIN sensor s        ON s.sensor_id      = m.sensor_id
JOIN sensor_type st  ON st.type_id       = s.type_id
JOIN station sta     ON sta.station_id   = s.station_id;

-- =====================================================================
-- SECTION 5: QUERIES
-- =====================================================================

-- Q1. How many readings does each station hold per sensor type,
--     and how many of them are missing?   (joins, GROUP BY)
SELECT sta.name                                           AS station,
       st.code                                            AS sensor_type,
       COUNT(*)                                           AS readings,
       COUNT(*) FILTER (WHERE m.quality_flag = 'missing') AS missing
FROM measurement m
JOIN sensor s       ON s.sensor_id  = m.sensor_id
JOIN sensor_type st ON st.type_id   = s.type_id
JOIN station sta    ON sta.station_id = s.station_id
GROUP BY sta.name, st.code
ORDER BY sta.name, st.code;

-- Q2. What is the average temperature of each station, month by month?
--     (date functions, GROUP BY)
SELECT sta.name                          AS station,
       TO_CHAR(m.measured_at, 'YYYY-MM') AS month,
       ROUND(AVG(m.value), 1)            AS avg_temp_c
FROM measurement m
JOIN sensor s       ON s.sensor_id  = m.sensor_id
JOIN sensor_type st ON st.type_id   = s.type_id
JOIN station sta    ON sta.station_id = s.station_id
WHERE st.code = 'TEMP' AND m.quality_flag = 'ok'
GROUP BY sta.name, TO_CHAR(m.measured_at, 'YYYY-MM')
ORDER BY sta.name, month;

-- Q3. Which stations raised more than 5 alerts, and for which sensor type?
--     (view, GROUP BY ... HAVING)
SELECT station_name, type_code, COUNT(*) AS alerts
FROM v_alert_detail
GROUP BY station_name, type_code
HAVING COUNT(*) > 5
ORDER BY alerts DESC, station_name;

-- Q4. Which sensors lose more readings than the network average?
--     (subquery inside HAVING)
SELECT s.serial_number,
       ROUND(100.0 * COUNT(*) FILTER (WHERE m.quality_flag = 'missing') / COUNT(*), 2) AS missing_pct
FROM measurement m
JOIN sensor s ON s.sensor_id = m.sensor_id
GROUP BY s.serial_number
HAVING 100.0 * COUNT(*) FILTER (WHERE m.quality_flag = 'missing') / COUNT(*) >
       (SELECT 100.0 * COUNT(*) FILTER (WHERE quality_flag = 'missing') / COUNT(*)
        FROM measurement)
ORDER BY missing_pct DESC;

-- Q5. How long does it take to close an alert, per sensor type?
--     (view, date arithmetic on closed alerts only)
SELECT type_code,
       COUNT(*) AS closed_alerts,
       ROUND(EXTRACT(EPOCH FROM AVG(closed_at - measured_at)) / 3600, 1) AS avg_hours_to_close
FROM v_alert_detail
WHERE status = 'closed'
GROUP BY type_code
ORDER BY avg_hours_to_close DESC;

-- Q6. Which sensors have never been maintained?
--     (subquery with NOT EXISTS)
SELECT s.serial_number, sta.name AS station, st.code AS sensor_type, s.installed_on
FROM sensor s
JOIN station sta    ON sta.station_id = s.station_id
JOIN sensor_type st ON st.type_id     = s.type_id
WHERE NOT EXISTS (SELECT 1 FROM maintenance mt WHERE mt.sensor_id = s.sensor_id)
ORDER BY sta.name, st.code;

-- Q7. How many interventions and how many hours did each technician work?
--     (junction table, date arithmetic)
SELECT t.full_name,
       COUNT(*)                                                    AS interventions,
       COUNT(*) FILTER (WHERE mt.role = 'lead')                    AS as_lead,
       ROUND(SUM(EXTRACT(EPOCH FROM (m.end_at - m.start_at))) / 3600, 1) AS hours_worked
FROM technician t
JOIN maintenance_technician mt ON mt.technician_id = t.technician_id
JOIN maintenance m             ON m.maintenance_id = mt.maintenance_id
GROUP BY t.full_name
ORDER BY hours_worked DESC;

-- Q8. How much warmer is the afternoon (12:00 UTC) than the night (00:00 UTC)
--     at each station?   (date functions, conditional aggregation)
SELECT sta.name AS station,
       ROUND(AVG(m.value) FILTER (WHERE EXTRACT(HOUR FROM m.measured_at) = 0),  1) AS avg_night_c,
       ROUND(AVG(m.value) FILTER (WHERE EXTRACT(HOUR FROM m.measured_at) = 12), 1) AS avg_noon_c,
       ROUND(AVG(m.value) FILTER (WHERE EXTRACT(HOUR FROM m.measured_at) = 12)
           - AVG(m.value) FILTER (WHERE EXTRACT(HOUR FROM m.measured_at) = 0),  1) AS difference_c
FROM measurement m
JOIN sensor s       ON s.sensor_id  = m.sensor_id
JOIN sensor_type st ON st.type_id   = s.type_id
JOIN station sta    ON sta.station_id = s.station_id
WHERE st.code = 'TEMP' AND m.quality_flag = 'ok'
GROUP BY sta.name
ORDER BY difference_c DESC;

-- Q9. What share of the readings comes from each data source?
--     (GROUP BY, window function)
SELECT ds.code AS source,
       COUNT(*) AS readings,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS share_pct
FROM measurement m
JOIN data_source ds ON ds.source_id = m.source_id
GROUP BY ds.code
ORDER BY readings DESC;

-- Q10. In which months were alerts raised, per sensor type?
--      (view, date functions, GROUP BY)
SELECT TO_CHAR(measured_at, 'YYYY-MM') AS month,
       type_code,
       COUNT(*) AS alerts
FROM v_alert_detail
GROUP BY TO_CHAR(measured_at, 'YYYY-MM'), type_code
ORDER BY month, type_code;

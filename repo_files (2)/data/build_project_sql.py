"""
Generator for project.sql (Advanced Database project, weather sensor network).

WHAT IT DOES
  Reads the real Meteostat hourly CSV files in this folder (one per station,
  named <WMO code>.csv) and data/stations.csv (station names and coordinates),
  then writes project.sql = data/sql_parts/01_schema.sql + generated data
  + data/sql_parts/03_views_queries.sql.

WHERE EACH TABLE'S DATA COMES FROM
  station, measurement, data_source : REAL, read from the Meteostat CSV files
  sensor_type                       : chosen by the student (units, ranges, thresholds)
  sensor, technician, maintenance,
  maintenance_technician            : GENERATED here (fixed random seed 2026)
  alert                             : created by the database trigger, then
                                      closed by an UPDATE at the end of the data section

USAGE (from the repository root):
  python data/build_project_sql.py
"""
import csv
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PARTS = DATA / "sql_parts"
OUT = ROOT / "project.sql"

SAMPLE_HOURS = {0, 6, 12, 18}   # keep 4 readings per day: smaller, readable file
CHUNK = 1000                    # rows per INSERT statement

# CSV column -> (type_id, code, name, unit, min_valid, max_valid, threshold, direction)
TYPES = [
    ("temp", 1, "TEMP", "Air temperature",       "degC",  -60,   60,   35, "above"),
    ("rhum", 2, "RHUM", "Relative humidity",     "%",       0,  100, None, None),
    ("prcp", 3, "PRCP", "Precipitation (hourly)", "mm",      0,  300,    2, "above"),
    ("wspd", 4, "WSPD", "Wind speed",            "km/h",    0,  250,   40, "above"),
    ("pres", 5, "PRES", "Sea-level pressure",    "hPa",   850, 1090, 1000, "below"),
]

SOURCE_TEXT = {
    "metno_forecast": "Value from the MET Norway forecast model, distributed by Meteostat. "
                      "It is model data, not a reading from a physical instrument.",
    "unavailable":    "No value and no source reported for this reading.",
}

TECHNICIANS = [  # fictional people
    ("Karim Haddad",   "k.haddad@meteo-network.example",   "2019-03-04"),
    ("Samira Boudiaf", "s.boudiaf@meteo-network.example",  "2020-09-14"),
    ("Yacine Merabet", "y.merabet@meteo-network.example",  "2018-01-22"),
    ("Lina Cherif",    "l.cherif@meteo-network.example",   "2021-06-01"),
    ("Omar Zidane",    "o.zidane@meteo-network.example",   "2022-02-10"),
    ("Nadia Ferhat",   "n.ferhat@meteo-network.example",   "2017-11-30"),
]
KINDS = [("inspection", 1, 4), ("calibration", 2, 6), ("repair", 6, 48), ("replacement", 4, 24)]
KIND_TEXT = {
    "inspection": "Routine visual and electrical inspection",
    "calibration": "Calibration against a reference instrument",
    "repair": "Corrective repair after a fault report",
    "replacement": "Replacement of the sensing element",
}


def q(text):
    """SQL string literal."""
    return "'" + str(text).replace("'", "''") + "'"


def num(x):
    return "NULL" if x is None else str(x)


def read_stations():
    with open(DATA / "stations.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def read_station_csv(wmo):
    with open(DATA / f"{wmo}.csv", newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    rng = random.Random(2026)
    stations = read_stations()
    out = [(PARTS / "01_schema.sql").read_text(encoding="utf-8")]
    w = out.append

    w("""
-- =====================================================================
-- SECTION 3: DATA
-- Real data: station, data_source, measurement (Meteostat hourly CSV, year 2024,
--            one reading every 6 hours: 00:00, 06:00, 12:00, 18:00 UTC).
-- Chosen by the student: sensor_type.
-- Generated (fixed seed, see data/build_project_sql.py): sensor, technician,
--            maintenance, maintenance_technician.
-- Created by the database: alert (trigger trg_raise_alert).
-- Explicit ids are inserted, so each identity sequence is moved forward
-- with setval() at the end of each block.
-- =====================================================================
""")

    # ---- station
    w("-- 3.1 Stations (real: Meteostat station list)\n")
    w("INSERT INTO station (station_id, wmo_code, name, latitude, longitude, elevation_m) VALUES")
    rows = []
    for i, s in enumerate(stations, start=1):
        s["station_id"] = i
        rows.append(f"  ({i}, {q(s['wmo_code'])}, {q(s['name'])}, {s['latitude']}, "
                    f"{s['longitude']}, {s['elevation_m'] or 'NULL'})")
    w(",\n".join(rows) + ";")
    w("SELECT setval(pg_get_serial_sequence('station','station_id'), (SELECT MAX(station_id) FROM station));\n")

    # ---- sensor_type
    w("-- 3.2 Sensor types (student's choice of units, valid ranges, alert thresholds)\n")
    w("INSERT INTO sensor_type (type_id, code, name, unit, min_valid, max_valid, alert_threshold, alert_direction) VALUES")
    rows = []
    for col, tid, code, name, unit, lo, hi, thr, direc in TYPES:
        rows.append(f"  ({tid}, {q(code)}, {q(name)}, {q(unit)}, {lo}, {hi}, {num(thr)}, "
                    f"{q(direc) if direc else 'NULL'})")
    w(",\n".join(rows) + ";")
    w("SELECT setval(pg_get_serial_sequence('sensor_type','type_id'), (SELECT MAX(type_id) FROM sensor_type));\n")

    # ---- read all CSVs, find the sources used
    data = {}
    sources = {"unavailable"}
    for s in stations:
        rec = read_station_csv(s["wmo_code"])
        rec = [r for r in rec if int(r["hour"]) in SAMPLE_HOURS]
        data[s["wmo_code"]] = rec
        for r in rec:
            for col, *_ in TYPES:
                if r[col + "_source"]:
                    sources.add(r[col + "_source"])
    source_ids = {}
    w("-- 3.3 Data sources (real: the _source columns of the Meteostat files)\n")
    w("INSERT INTO data_source (source_id, code, description) VALUES")
    rows = []
    for i, code in enumerate(sorted(sources), start=1):
        source_ids[code] = i
        desc = SOURCE_TEXT.get(code, f"Source code '{code}' as reported by Meteostat.")
        rows.append(f"  ({i}, {q(code)}, {q(desc)})")
    w(",\n".join(rows) + ";")
    w("SELECT setval(pg_get_serial_sequence('data_source','source_id'), (SELECT MAX(source_id) FROM data_source));\n")

    # ---- sensor (generated)
    w("-- 3.4 Sensors (generated: one sensor of each type per station)\n")
    w("INSERT INTO sensor (sensor_id, station_id, type_id, serial_number, installed_on, status) VALUES")
    rows, sensor_id = [], {}
    sid = 0
    for s in stations:
        for col, tid, code, *_ in TYPES:
            sid += 1
            sensor_id[(s["wmo_code"], col)] = sid
            inst = datetime(2022, 1, 1) + timedelta(days=rng.randint(0, 700))
            rows.append(f"  ({sid}, {s['station_id']}, {tid}, {q('WX-' + s['wmo_code'] + '-' + code)}, "
                        f"{q(inst.date())}, 'active')")
    w(",\n".join(rows) + ";")
    w("SELECT setval(pg_get_serial_sequence('sensor','sensor_id'), (SELECT MAX(sensor_id) FROM sensor));\n")

    # ---- technician (generated)
    w("-- 3.5 Technicians (generated, fictional people)\n")
    w("INSERT INTO technician (technician_id, full_name, email, hired_on) VALUES")
    w(",\n".join(f"  ({i}, {q(n)}, {q(e)}, {q(d)})" for i, (n, e, d) in enumerate(TECHNICIANS, 1)) + ";")
    w("SELECT setval(pg_get_serial_sequence('technician','technician_id'), (SELECT MAX(technician_id) FROM technician));\n")

    # ---- maintenance (generated, never overlapping on one sensor: BR10)
    maint, links = [], []
    mid = 0
    for sid in range(1, sid + 1):
        if rng.random() < 0.2:          # some sensors are never maintained (used by Q6)
            continue
        slots = sorted(rng.sample(range(0, 11), rng.randint(1, 3)))  # distinct months 2024-01..2024-11
        for m in slots:
            kind, lo, hi = rng.choice(KINDS)
            start = datetime(2024, m + 1, rng.randint(1, 25), rng.randint(7, 14), 0)
            end = start + timedelta(hours=rng.randint(lo, hi))
            mid += 1
            maint.append((mid, sid, start, end, kind))
            team = rng.sample(range(1, len(TECHNICIANS) + 1), rng.randint(1, 2))
            for j, t in enumerate(team):
                links.append((mid, t, "lead" if j == 0 else "assistant"))
    w("-- 3.6 Maintenance interventions (generated; one per slot, never overlapping on a sensor)\n")
    w("INSERT INTO maintenance (maintenance_id, sensor_id, start_at, end_at, kind, description) VALUES")
    w(",\n".join(f"  ({i}, {s}, {q(a)}, {q(b)}, {q(k)}, {q(KIND_TEXT[k])})" for i, s, a, b, k in maint) + ";")
    w("SELECT setval(pg_get_serial_sequence('maintenance','maintenance_id'), (SELECT MAX(maintenance_id) FROM maintenance));\n")
    w("-- 3.7 Technicians on each intervention (junction table, generated)\n")
    w("INSERT INTO maintenance_technician (maintenance_id, technician_id, role) VALUES")
    w(",\n".join(f"  ({m}, {t}, {q(r)})" for m, t, r in links) + ";\n")

    # ---- measurements (real)
    w("-- 3.8 Measurements (real: Meteostat hourly CSV, 6-hourly sample)")
    w("-- The trigger sets quality_flag and raises alerts while these rows are inserted.\n")
    count = 0
    batch = []

    def flush():
        nonlocal batch
        if batch:
            w("INSERT INTO measurement (sensor_id, measured_at, value, source_id) VALUES")
            w(",\n".join(batch) + ";")
            batch = []

    for s in stations:
        w(f"-- station {s['wmo_code']} ({s['name']})")
        for r in data[s["wmo_code"]]:
            ts = datetime(int(r["year"]), int(r["month"]), int(r["day"]), int(r["hour"]))
            for col, tid, *_ in TYPES:
                val = r[col].strip()
                src = r[col + "_source"].strip() or "unavailable"
                batch.append(f"  ({sensor_id[(s['wmo_code'], col)]}, '{ts:%Y-%m-%d %H:%M}', "
                             f"{val if val else 'NULL'}, {source_ids[src]})")
                count += 1
                if len(batch) >= CHUNK:
                    flush()
        flush()

    # ---- close alerts
    w("""
-- 3.9 Alert follow-up: alerts older than 1 December 2024 are closed after 1 to
-- 36 hours (deterministic, from the alert id); 1 in 4 of the others is
-- acknowledged; the rest stay open.
UPDATE alert a
SET status    = 'closed',
    closed_at = m.measured_at + ((1 + (a.alert_id * 7) % 36) * INTERVAL '1 hour')
FROM measurement m
WHERE m.measurement_id = a.measurement_id
  AND m.measured_at < TIMESTAMP '2024-12-01';

UPDATE alert
SET status = 'acknowledged'
WHERE status = 'open' AND alert_id % 4 = 0;
""")

    w((PARTS / "03_views_queries.sql").read_text(encoding="utf-8"))
    OUT.write_text("\n".join(out), encoding="utf-8")
    print(f"Wrote {OUT} - {count} measurement rows, {len(maint)} maintenance interventions")


if __name__ == "__main__":
    main()

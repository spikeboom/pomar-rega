BEGIN IMMEDIATE;
ALTER TABLE events RENAME TO events_v3;
DROP INDEX IF EXISTS events_date;
DROP INDEX IF EXISTS one_rain_per_day;
CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('water', 'rain')),
    plant_id INTEGER REFERENCES plants(id),
    amount REAL,
    basis TEXT NOT NULL DEFAULT 'quantity' CHECK(basis IN ('quantity', 'cycle_reference', 'rain_observation', 'rain_cycle_reference')),
    time_min REAL,
    time_max REAL,
    flow_lpm REAL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK((kind = 'rain' AND plant_id IS NULL) OR (kind = 'water' AND plant_id IS NOT NULL)),
    CHECK((basis = 'quantity' AND amount > 0 AND amount IS NOT NULL) OR
          (basis = 'cycle_reference' AND kind = 'water' AND amount IS NULL) OR
          (basis IN ('rain_observation', 'rain_cycle_reference') AND kind = 'rain' AND amount IS NULL)),
    CHECK((time_min IS NULL AND time_max IS NULL) OR
          (time_min > 0 AND time_max >= time_min AND time_min IS NOT NULL AND time_max IS NOT NULL))
);
INSERT INTO events(id,date,kind,plant_id,amount,basis,time_min,time_max,flow_lpm,notes,created_at)
    SELECT id,date,kind,plant_id,amount,basis,time_min,time_max,flow_lpm,notes,created_at FROM events_v3;
DROP TABLE events_v3;
CREATE INDEX events_date ON events(date);
CREATE UNIQUE INDEX one_rain_per_day ON events(date) WHERE kind = 'rain';
COMMIT;

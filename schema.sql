PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    flow_lpm REAL CHECK(flow_lpm > 0 AND flow_lpm <= 200),
    rain_efficiency REAL NOT NULL DEFAULT 0.8 CHECK(rain_efficiency BETWEEN 0 AND 1),
    calibrated INTEGER NOT NULL DEFAULT 0 CHECK(calibrated IN (0, 1))
);
INSERT OR IGNORE INTO settings(id) VALUES (1);
CREATE TABLE IF NOT EXISTS plants (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    volume_l REAL NOT NULL CHECK(volume_l > 0 AND volume_l <= 5000),
    interval_days REAL NOT NULL CHECK(interval_days >= 1 AND interval_days <= 60),
    area_m2 REAL NOT NULL CHECK(area_m2 > 0 AND area_m2 <= 500),
    original_time TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);
INSERT OR IGNORE INTO plants VALUES
 (1, 'Bananeira', 60, 2, 4, '6–10 min', 'Adulta. Distribua a água ao redor da touceira. Não deixe o solo encharcado.'),
 (2, 'Goiabeira', 100, 3, 6, '8–12 min', 'Adulta. Observe umidade em diferentes pontos sob a copa.'),
 (3, 'Limoeiro', 100, 3, 6, '8–12 min', 'Adulto. Molhe uma faixa ampla sob a copa, afastada do tronco.'),
 (4, 'Abacateiro', 250, 4, 16, '20–30 min', 'Adulto de grande porte. Área de 16 m² é apenas exemplo, não a copa medida. Alterne vários pontos sob a copa e evite encharcamento.');
CREATE TABLE IF NOT EXISTS events (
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
CREATE INDEX IF NOT EXISTS events_date ON events(date);
CREATE UNIQUE INDEX IF NOT EXISTS one_rain_per_day ON events(date) WHERE kind = 'rain';

CREATE TABLE IF NOT EXISTS unwatered_days (
    date TEXT PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS project_documents (
    key TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sprinkler_runs (
 id TEXT PRIMARY KEY, date TEXT NOT NULL, content TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS sprinkler_runs_date ON sprinkler_runs(date);
CREATE TABLE IF NOT EXISTS sprinkler_done (
 id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES sprinkler_runs(id),
 point_id TEXT NOT NULL, date TEXT NOT NULL, content TEXT NOT NULL,
 UNIQUE(run_id, point_id)
);
CREATE TABLE IF NOT EXISTS sprinkler_corrections (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 date TEXT NOT NULL,
 content TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 undone_at TEXT
);
CREATE INDEX IF NOT EXISTS sprinkler_corrections_date ON sprinkler_corrections(date, id);

CREATE TABLE IF NOT EXISTS route_day_limits (
    date TEXT PRIMARY KEY,
    max_stops INTEGER NOT NULL CHECK(max_stops BETWEEN 1 AND 50)
);

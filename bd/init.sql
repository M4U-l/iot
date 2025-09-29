-- init.sql: ejecutado al iniciar Postgres por primera vez
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS stations (
  id SERIAL PRIMARY KEY,
  station_code TEXT UNIQUE,
  name TEXT,
  lat DOUBLE PRECISION,
  lon DOUBLE PRECISION,
  geom geometry(Point, 4326)
);

CREATE TABLE IF NOT EXISTS measurements (
  id SERIAL PRIMARY KEY,
  station_id INTEGER REFERENCES stations(id),
  measured_at TIMESTAMP WITH TIME ZONE,
  variable TEXT, -- 'AQI','rain','height'
  value DOUBLE PRECISION,
  unit TEXT,
  category TEXT,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_measurements_measured_at ON measurements (measured_at);
CREATE INDEX IF NOT EXISTS idx_measurements_variable ON measurements (variable);
CREATE INDEX IF NOT EXISTS stations_geom_gist ON stations USING GIST (geom);

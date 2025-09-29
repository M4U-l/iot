#!/usr/bin/env python3
import os
import time
import json
import requests
from io import StringIO
import pandas as pd
import geopandas as gpd
from shapely.geometry import Point
from sqlalchemy import create_engine, text
from datetime import datetime
from dateutil import parser
import numpy as np

# Config desde env
DB_HOST = os.getenv("DB_HOST", "db")
DB_PORT = os.getenv("DB_PORT", "5432")
DB_NAME = os.getenv("DB_NAME", "siata")
DB_USER = os.getenv("DB_USER", "siata_user")
DB_PASS = os.getenv("DB_PASS", "siata_pass")
SIATA_AIR_URL = os.getenv("SIATA_AIR_URL", "")
SIATA_RAIN_URL = os.getenv("SIATA_RAIN_URL", "")

ENGINE_URL = f"postgresql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}"
engine = create_engine(ENGINE_URL, pool_pre_ping=True)

def fetch_json(url):
    try:
        r = requests.get(url, timeout=20)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"Error fetching {url}: {e}")
        return None

def upsert_station(row, conn):
    # inserta o actualiza estación por station_code
    q = text("""
    INSERT INTO stations (station_code, name, lat, lon, geom)
    VALUES (:code, :name, :lat, :lon, ST_SetSRID(ST_MakePoint(:lon, :lat),4326))
    ON CONFLICT (station_code) DO UPDATE SET
      name = EXCLUDED.name,
      lat = EXCLUDED.lat,
      lon = EXCLUDED.lon,
      geom = EXCLUDED.geom
    RETURNING id
    """)
    res = conn.execute(q, {"code": row['station_code'], "name": row.get('name', None),
                           "lat": float(row['lat']), "lon": float(row['lon'])})
    return res.fetchone()[0]

def detect_outliers_iqr(series):
    q1 = series.quantile(0.25)
    q3 = series.quantile(0.75)
    iqr = q3 - q1
    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr
    return series.apply(lambda v: (v < lower) or (v > upper))

def categorize_aqi(value):
    # clasificación sencilla para AQI (ajustar según norma local)
    if value is None:
        return "unknown"
    try:
        v = float(value)
    except:
        return "unknown"
    if v <= 50:
        return "Good"
    if v <= 100:
        return "Moderate"
    if v <= 150:
        return "Unhealthy for Sensitive Groups"
    if v <= 200:
        return "Unhealthy"
    if v <= 300:
        return "Very Unhealthy"
    return "Hazardous"

def categorize_rain(value):
    try:
        v = float(value)
    except:
        return "unknown"
    if v <= 2:
        return "Light"
    if v <= 10:
        return "Moderate"
    if v <= 50:
        return "Heavy"
    return "Extreme"

def process_air(json_data):
    """
    Estructura esperada (adaptar según JSON real de SIATA):
    Lista de entradas con campos: estacionCodigo, estacionNombre, lat, lon, fecha, pm25 (u otra variable)
    Si la estructura difiere, adaptar el mapeo abajo.
    """
    rows = []
    if not json_data:
        return pd.DataFrame(rows)
    # Detect common SIATA structure
    # Intentamos varios mapeos
    for item in json_data:
        # varios endpoints usan diferentes keys; probamos
        code = item.get("stationCode") or item.get("codigo_estacion") or item.get("estacionCodigo") or item.get("station") or item.get("CODIGO")
        name = item.get("stationName") or item.get("nombre") or item.get("estacionNombre")
        lat = item.get("lat") or item.get("latitude") or item.get("LAT") or item.get("Y")
        lon = item.get("lon") or item.get("longitude") or item.get("LON") or item.get("X")
        # valor de PM2.5
        value = item.get("pm25") or item.get("PM2_5") or item.get("value") or item.get("valor")
        # fecha
        fecha = item.get("date") or item.get("fecha") or item.get("timestamp") or item.get("time")
        if not code or lat is None or lon is None:
            # intenta dentro de nested keys
            # ejemplo de SIATA: maybe 'features' GeoJSON style - no hacemos parsing completo aquí
            continue
        rows.append({"station_code": str(code), "name": name or code, "lat": float(lat), "lon": float(lon),
                     "measured_at": fecha, "value": value})
    if len(rows) == 0:
        return pd.DataFrame(rows)
    df = pd.DataFrame(rows)
    # Normalizar fechas
    def parse_maybe(d):
        try:
            return parser.parse(d)
        except:
            try:
                # SIATA sometimes uses epoch millis
                if isinstance(d, (int, float)):
                    return datetime.utcfromtimestamp(d/1000.0)
            except:
                return None
    df['measured_at'] = df['measured_at'].apply(parse_maybe)
    # Filtrar nulos críticos
    df = df.dropna(subset=['lat','lon','value'])
    # convertir value numeric
    df['value'] = pd.to_numeric(df['value'], errors='coerce')
    # eliminar nulos
    df = df.dropna(subset=['value'])
    # detectar outliers por estación
    df['is_outlier'] = df.groupby('station_code')['value'].transform(lambda x: detect_outliers_iqr(x))
    # por simplicidad marcamos outliers pero los conservamos; podrías imputar o descartar
    df['category'] = df['value'].apply(categorize_aqi)
    return df

def process_rain(json_data):
    # mapeo similar a process_air
    rows = []
    if not json_data:
        return pd.DataFrame(rows)
    for item in json_data:
        code = item.get("codigo") or item.get("stationCode") or item.get("estacionCodigo")
        name = item.get("nombre") or item.get("stationName") or item.get("estacionNombre")
        lat = item.get("lat") or item.get("LAT")
        lon = item.get("lon") or item.get("LON")
        value = item.get("valor") or item.get("rain") or item.get("precipitacion")
        fecha = item.get("fecha") or item.get("time") or item.get("timestamp")
        if not code or lat is None or lon is None:
            continue
        rows.append({"station_code": str(code), "name": name or code, "lat": float(lat), "lon": float(lon),
                     "measured_at": fecha, "value": value})
    if len(rows) == 0:
        return pd.DataFrame(rows)
    df = pd.DataFrame(rows)
    df['measured_at'] = df['measured_at'].apply(lambda d: parser.parse(d) if isinstance(d,str) else (datetime.utcfromtimestamp(d/1000.0) if isinstance(d,(int,float)) else None))
    df = df.dropna(subset=['lat','lon','value'])
    df['value'] = pd.to_numeric(df['value'], errors='coerce')
    df = df.dropna(subset=['value'])
    df['is_outlier'] = df.groupby('station_code')['value'].transform(lambda x: detect_outliers_iqr(x))
    df['category'] = df['value'].apply(categorize_rain)
    return df

def load_measurements(df, variable, conn):
    if df.empty:
        return
    for _, row in df.iterrows():
        sid = upsert_station(row, conn)
        q = text("""
        INSERT INTO measurements (station_id, measured_at, variable, value, unit, category)
        VALUES (:sid, :measured_at, :variable, :value, :unit, :category)
        """)
        conn.execute(q, {"sid": sid, "measured_at": row['measured_at'], "variable": variable,
                         "value": float(row['value']), "unit": "unknown", "category": row.get('category', None)})

def main_once():
    print("ETL START", datetime.utcnow())
    with engine.begin() as conn:
        # AIR
        if SIATA_AIR_URL:
            js = fetch_json(SIATA_AIR_URL)
            if js:
                # si js es dict con 'data' o 'features' adaptamos
                # intentamos tomar directamente lista si así está estructurado
                air_list = None
                if isinstance(js, dict):
                    # SIATA might return dict with nested structure
                    for k in ('data','features','items','results'):
                        if k in js and isinstance(js[k], list):
                            air_list = js[k]
                            break
                    if not air_list:
                        # if top-level is list disguised as dict?
                        try:
                            # try to find array-like values
                            for v in js.values():
                                if isinstance(v, list):
                                    air_list = v
                                    break
                        except:
                            air_list = None
                elif isinstance(js, list):
                    air_list = js
                air_df = process_air(air_list or js)
                if not air_df.empty:
                    load_measurements(air_df, "AQI", conn)
                else:
                    print("No air data parsed")
        # RAIN
        if SIATA_RAIN_URL:
            js = fetch_json(SIATA_RAIN_URL)
            rain_list = None
            if isinstance(js, dict):
                for k in ('data','features','items','results'):
                    if k in js and isinstance(js[k], list):
                        rain_list = js[k]
                        break
                if not rain_list:
                    for v in js.values():
                        if isinstance(v, list):
                            rain_list = v
                            break
            elif isinstance(js, list):
                rain_list = js
            rain_df = process_rain(rain_list or js)
            if not rain_df.empty:
                load_measurements(rain_df, "rain", conn)
            else:
                print("No rain data parsed")

    print("ETL END", datetime.utcnow())

if __name__ == "__main__":
    # Ejecuta una vez (si quieres periódicamente, usa cron o cambia loop)
    main_once()
    print("ETL finished")

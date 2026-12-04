"""
maps_utils.py
--------------
Google Maps API ile veri toplama fonksiyonlari:
  1) geocode_locations      -> adresten enlem/boylam (Geocoding API - legacy, hala acik)
  2) get_distance_duration_matrices -> noktalar arasi mesafe (m) ve sure (sn) matrisleri
                                        (Routes API "Compute Route Matrix", batching + cache)
  3) get_route_geometry     -> bulunan rotanin gercek yol geometrisi (Routes API "Compute Routes")

ONEMLI MIMARI NOT: Google, 2025 basindan itibaren YENI olusturulan Cloud
projelerinde eski (legacy) Distance Matrix API ve Directions API'yi kapatip
bunlarin yerine tek, birlesik bir "Routes API" sunuyor. googlemaps kutuphanesi
bu yeni API'yi desteklemedigi icin (henuz legacy uclara sarili), mesafe/sure
matrisi ve rota geometrisi için dogrudan HTTP istegi (requests) ile Routes
API'ye baglaniyoruz; sadece Geocoding API icin googlemaps kutuphanesi kullanilir.

ONEMLI GUVENLIK NOTU: API anahtari bu dosyada ASLA yazili degildir. Once ortam
degiskeni (.env -> GOOGLE_MAPS_API_KEY), o da yoksa Streamlit secrets
(.streamlit/secrets.toml) okunur. Her ikisi de bos ise acikca hata firlatilir.
"""

import os
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import googlemaps
import requests
from dotenv import load_dotenv

# Proje kokunden calistirilmasa da .env dosyasini bulup yukler.
load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
GEOCODE_CACHE_PATH = DATA_DIR / "geocode_cache.json"
DISTANCE_CACHE_PATH = DATA_DIR / "distance_matrix.csv"
DURATION_CACHE_PATH = DATA_DIR / "duration_matrix.csv"
MATRIX_ADDRESSES_PATH = DATA_DIR / "matrix_addresses.json"

# Usak il merkezinin yaklasik enlem/boylam siniri. Geocoding sonucu bu kutunun
# disina cikarsa muhtemelen yanlis/belirsiz bir adres eslesmesi olmustur.
USAK_LAT_RANGE = (38.6, 38.75)
USAK_LON_RANGE = (29.3, 29.5)

# Routes API "Compute Route Matrix" tek istekte en fazla origin*destination <= 625
# eleman kabul eder (ayrica origin/destination sayisi ayri ayri en fazla 50'dir).
# 16x16 = 256 eleman zaten bu sinirin altinda kaldigi icin tek istek yeterli olur;
# yine de nokta sayisi ileride artarsa diye origin listesini parcalara (batch)
# bolme mantigini koruyoruz.
MAX_ELEMENTS_PER_REQUEST = 625

ROUTES_MATRIX_URL = "https://routes.googleapis.com/distanceMatrix/v2:computeRouteMatrix"
ROUTES_DIRECTIONS_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"


def _get_api_key():
    """API anahtarini once .env (ortam degiskeni), sonra Streamlit secrets'tan okur."""
    key = os.getenv("GOOGLE_MAPS_API_KEY")
    if key:
        return key
    try:
        import streamlit as st
        key = st.secrets.get("GOOGLE_MAPS_API_KEY")
    except Exception:
        key = None
    if not key:
        raise RuntimeError(
            "GOOGLE_MAPS_API_KEY bulunamadi. Kendi API anahtarinizi "
            ".env dosyasina (GOOGLE_MAPS_API_KEY=...) ya da "
            ".streamlit/secrets.toml dosyasina ekleyin."
        )
    return key


def _get_client():
    """googlemaps istemcisini API anahtari ile olusturur."""
    return googlemaps.Client(key=_get_api_key())


def _load_json(path):
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def geocode_locations(df, client=None):
    """
    df: en az 'ad' ve 'adres' sutunlari olan bir DataFrame (locations.csv).
    Her adres icin Geocoding API cagrilir; sonuc data/geocode_cache.json
    icinde adres -> {lat, lon} olarak saklanir, ayni adres tekrar cagrilmaz.

    Donus: (df_with_latlon, uyarilar)
      - df_with_latlon : 'lat' ve 'lon' sutunlari eklenmis kopya DataFrame
      - uyarilar       : bulunamayan ya da Usak sinirlari disinda cikan
                         adresler icin okunabilir uyari metinleri (liste)
    """
    cache = _load_json(GEOCODE_CACHE_PATH)
    warnings = []
    lats, lons = [], []

    for _, row in df.iterrows():
        address = row["adres"]

        if address in cache:
            result = cache[address]
        else:
            if client is None:
                client = _get_client()
            # region="tr" sonuclari Turkiye'ye hafifce onyargilar (sert bir
            # filtre degildir); ayni isimli mahallelerin baska bir ilde
            # eslesme ihtimalini azaltir.
            geocode_result = client.geocode(address, region="tr")
            if not geocode_result:
                result = None
            else:
                loc = geocode_result[0]["geometry"]["location"]
                result = {"lat": loc["lat"], "lon": loc["lng"]}
            cache[address] = result
            time.sleep(0.05)  # API'yi cok hizli art arda cagirmamak icin kucuk bekleme

        if result is None:
            warnings.append(f"'{row['ad']}' icin koordinat BULUNAMADI -> adres: {address}")
            lats.append(None)
            lons.append(None)
            continue

        lat, lon = result["lat"], result["lon"]
        disinda = not (USAK_LAT_RANGE[0] <= lat <= USAK_LAT_RANGE[1] and
                        USAK_LON_RANGE[0] <= lon <= USAK_LON_RANGE[1])
        if disinda:
            warnings.append(
                f"'{row['ad']}' Usak sinirlari DISINDA cikti (lat={lat:.4f}, lon={lon:.4f}). "
                f"Adresi kontrol edin: {address}"
            )
        lats.append(lat)
        lons.append(lon)

    _save_json(GEOCODE_CACHE_PATH, cache)

    result_df = df.copy()
    result_df["lat"] = lats
    result_df["lon"] = lons
    return result_df, warnings


def _chunked(seq, size):
    """Bir listeyi 'size' uzunlugunda parcalara boler (API batching icin)."""
    for i in range(0, len(seq), size):
        yield seq[i:i + size]


def _latlng_waypoints(coords):
    """[(lat, lon), ...] listesini Routes API'nin bekledigi waypoint sozlugu listesine cevirir."""
    return [
        {"waypoint": {"location": {"latLng": {"latitude": lat, "longitude": lon}}}}
        for lat, lon in coords
    ]


def _compute_route_matrix(origin_coords, destination_coords, api_key):
    """
    Routes API'nin "Compute Route Matrix" ucuna tek bir HTTP istegi atar.
    Donus: her biri {originIndex, destinationIndex, distanceMeters, duration,
    condition} iceren bir eleman listesi (originIndex/destinationIndex bu
    istege ozel, yani origin_coords/destination_coords listelerindeki yerel
    indekslerdir).
    """
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        # Sadece ihtiyacimiz olan alanlari istiyoruz (Routes API'de fieldmask zorunludur).
        "X-Goog-FieldMask": "originIndex,destinationIndex,distanceMeters,duration,condition",
    }
    body = {
        "origins": _latlng_waypoints(origin_coords),
        "destinations": _latlng_waypoints(destination_coords),
        "travelMode": "DRIVE",
    }
    response = requests.post(ROUTES_MATRIX_URL, headers=headers, json=body, timeout=30)
    response.raise_for_status()
    return response.json()


def get_distance_duration_matrices(df, api_key=None, force_refresh=False):
    """
    df: 'lat' ve 'lon' sutunlari olan, geocode edilmis DataFrame (sira onemli;
        matrisin satir/sutun indeksleri df'in sirasiyla eslesir).

    Routes API'nin "Compute Route Matrix" ucu ile tum nokta ciftleri arasindaki
    surus mesafesini (metre) ve suresini (saniye) alir, NxN iki numpy array
    olarak doner.

    Eleman limiti nedeniyle origin listesi parcalara bolunur (batching):
    her istekte en fazla MAX_ELEMENTS_PER_REQUEST // n origin kullanilir
    (16x16 icin zaten tek istek yeterlidir).

    Sonuc data/distance_matrix.csv + data/duration_matrix.csv dosyalarina
    cache'lenir. Ayni adres listesiyle tekrar cagrilirsa (force_refresh=False)
    API'ye gitmeden direkt cache'ten okunur; adres listesi degisirse
    (matrix_addresses.json ile karsilastirilarak) cache otomatik gecersiz sayilir.
    """
    n = len(df)
    addresses = df["adres"].tolist()

    if not force_refresh and DISTANCE_CACHE_PATH.exists() and DURATION_CACHE_PATH.exists():
        cached_addresses = _load_json(MATRIX_ADDRESSES_PATH)
        if cached_addresses == addresses:
            distance_matrix = pd.read_csv(DISTANCE_CACHE_PATH, header=None).values
            duration_matrix = pd.read_csv(DURATION_CACHE_PATH, header=None).values
            if distance_matrix.shape == (n, n):
                return distance_matrix, duration_matrix

    if api_key is None:
        api_key = _get_api_key()

    coords = list(zip(df["lat"], df["lon"]))
    # Once her kenari "ulasilamaz" (inf) kabul ediyoruz; API'den gelen her
    # basarili eleman bu degeri gercek mesafe/sure ile ezer.
    distance_matrix = np.full((n, n), np.inf)
    duration_matrix = np.full((n, n), np.inf)

    origins_per_batch = max(1, MAX_ELEMENTS_PER_REQUEST // n)

    for batch in _chunked(list(range(n)), origins_per_batch):
        origin_coords = [coords[i] for i in batch]
        elements = _compute_route_matrix(origin_coords, coords, api_key)
        for element in elements:
            if element.get("condition") != "ROUTE_EXISTS":
                continue  # rota bulunamadi -> inf olarak kalsin, ACO bu kenari secmesin
            local_i = element.get("originIndex", 0)
            j = element.get("destinationIndex", 0)
            global_i = batch[local_i]
            # distanceMeters/duration degeri 0 oldugunda (orn. ayni nokta)
            # Google bu alanlari JSON'dan tamamen cikarabiliyor (proto3
            # varsayilan deger davranisi), bu yuzden .get ile varsayilan veriyoruz.
            distance_matrix[global_i, j] = element.get("distanceMeters", 0)
            duration_matrix[global_i, j] = float(element.get("duration", "0s").rstrip("s"))
        time.sleep(0.1)

    np.fill_diagonal(distance_matrix, 0)
    np.fill_diagonal(duration_matrix, 0)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(distance_matrix).to_csv(DISTANCE_CACHE_PATH, header=False, index=False)
    pd.DataFrame(duration_matrix).to_csv(DURATION_CACHE_PATH, header=False, index=False)
    _save_json(MATRIX_ADDRESSES_PATH, addresses)

    return distance_matrix, duration_matrix


def get_route_geometry(ordered_coords, api_key=None):
    """
    ordered_coords: ACO'nun buldugu ziyaret sirasina gore [(lat, lon), ...]
    listesi (depo -> mahalleler -> depo).

    Routes API'nin "Compute Routes" ucu ile gercek yol geometrisini (encoded
    polyline) almayi dener. Basarisiz olursa (API anahtari yok, kota asimi,
    rota bulunamadi vb.) None doner; bu durumda app.py noktalari duz cizgiyle
    birlestirir.

    Not: Compute Routes'ta ara nokta (intermediate) siniri 25'tir; 15 mahalle
    bu sinirin altinda oldugu icin tek istek yeterlidir.
    """
    if len(ordered_coords) < 2:
        return None

    if api_key is None:
        try:
            api_key = _get_api_key()
        except RuntimeError:
            return None

    origin = ordered_coords[0]
    destination = ordered_coords[-1]
    intermediates = ordered_coords[1:-1]

    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": "routes.polyline.encodedPolyline",
    }
    body = {
        "origin": {"location": {"latLng": {"latitude": origin[0], "longitude": origin[1]}}},
        "destination": {"location": {"latLng": {"latitude": destination[0], "longitude": destination[1]}}},
        "intermediates": [
            {"location": {"latLng": {"latitude": lat, "longitude": lon}}}
            for lat, lon in intermediates
        ],
        "travelMode": "DRIVE",
    }

    try:
        response = requests.post(ROUTES_DIRECTIONS_URL, headers=headers, json=body, timeout=30)
        response.raise_for_status()
        data = response.json()
    except Exception:
        return None

    routes = data.get("routes")
    if not routes:
        return None

    encoded = routes[0]["polyline"]["encodedPolyline"]
    points = googlemaps.convert.decode_polyline(encoded)
    return [(p["lat"], p["lng"]) for p in points]

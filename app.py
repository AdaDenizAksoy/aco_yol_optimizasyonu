"""
app.py
-------
Usak elektrik arizasi mudahale ekibi icin ACO tabanli rota optimizasyonu
arayuzu (Streamlit).

Akis:
  1) data/locations.csv okunur (depo + 15 mahalle)
  2) Google Maps Geocoding API ile adresler koordinata cevrilir (disk cache'li)
  3) Google Maps Distance Matrix API ile noktalar arasi mesafe/sure alinir (disk cache'li)
  4) Kullanicinin sectigi parametrelerle aco.py'deki ACO sinifi calistirilir
  5) Sonuc: harita + yakinsama grafigi + ozet metrikler + ziyaret sirasi gosterilir
"""

from pathlib import Path

import pandas as pd
import streamlit as st
import folium
from streamlit_folium import st_folium

from aco import AntColonyOptimizer
from maps_utils import geocode_locations, get_distance_duration_matrices, get_route_geometry

# Script'in bulundugu klasore gore mutlak yol kullanilir; boylece uygulama
# hangi dizinden calistirilirsa calistirilsin data/locations.csv dogru bulunur.
BASE_DIR = Path(__file__).resolve().parent

st.set_page_config(page_title="ACO ile Ariza Mudahale Rotasi - Usak", layout="wide")

st.title("⚡ Uşak Elektrik Arızası — Karınca Kolonisi ile Rota Optimizasyonu")
st.caption(
    "Senaryo 2: Uşak'ta 15 mahallede aynı anda arıza bildirimi var. Tek teknik ekip, "
    "depodan çıkıp tüm mahalleleri gezip depoya dönmeli. Amaç: toplam süreyi "
    "(veya mesafeyi) minimize eden rotayı bulmak."
)

# ---------------------------------------------------------------------------
# 1) Veri hazirligi: CSV -> geocoding -> mesafe/sure matrisleri
#    (maps_utils icindeki fonksiyonlar kendi disk cache'ini kullanir; ilk
#    calistirmada API'ye gidilir, sonrasinda cache'ten okunur.)
# ---------------------------------------------------------------------------
locations_raw = pd.read_csv(BASE_DIR / "data" / "locations.csv")

with st.spinner("Konumlar ve mesafe verileri hazırlanıyor (ilk çalıştırmada biraz sürebilir)..."):
    try:
        locations_df, geocode_warnings = geocode_locations(locations_raw)
    except RuntimeError as e:
        st.error(str(e))
        st.stop()

    for warning_msg in geocode_warnings:
        st.warning(warning_msg)

    if locations_df["lat"].isna().any():
        st.error(
            "Bazı adresler için koordinat bulunamadı. data/locations.csv dosyasındaki "
            "ilgili adresi düzeltip sayfayı yenileyin."
        )
        st.stop()

    try:
        distance_matrix, duration_matrix = get_distance_duration_matrices(locations_df)
    except RuntimeError as e:
        st.error(str(e))
        st.stop()

# ---------------------------------------------------------------------------
# 2) Sidebar: kullanicidan alinan ACO parametreleri
# ---------------------------------------------------------------------------
st.sidebar.header("Optimizasyon Ayarları")

hedef = st.sidebar.radio("Optimizasyon hedefi", ["Süreye göre", "Mesafeye göre"], index=0)

n_ants = st.sidebar.slider("Karınca sayısı", min_value=5, max_value=100, value=20, step=5)
n_iterations = st.sidebar.slider("İterasyon sayısı", min_value=10, max_value=500, value=100, step=10)
alpha = st.sidebar.slider("α — feromon ağırlığı", min_value=0.0, max_value=5.0, value=1.0, step=0.1)
beta = st.sidebar.slider("β — sezgisel (mesafe/süre) ağırlığı", min_value=0.0, max_value=5.0, value=3.0, step=0.1)
rho = st.sidebar.slider("ρ — buharlaşma oranı", min_value=0.0, max_value=1.0, value=0.3, step=0.05)
Q = st.sidebar.number_input("Q — feromon biriktirme katsayısı", min_value=1.0, value=100.0, step=10.0)
seed = st.sidebar.number_input("Rastgelelik tohumu (seed)", min_value=0, value=42, step=1)

st.sidebar.caption(
    "β arttıkça karıncalar daha 'aç gözlü' davranır (en yakın/hızlı noktaya yönelir). "
    "α arttıkça önceki iyi rotaları taklit etme eğilimi artar. ρ arttıkça eski izler "
    "daha çabuk silinir."
)

# ---------------------------------------------------------------------------
# 3) Depo ve mahalle tablosu
# ---------------------------------------------------------------------------
depot_row = locations_df.iloc[0]
st.subheader("Depo ve Arıza Bildirimi Alınan Mahalleler")
st.info(f"📍 **Depo (başlangıç/bitiş noktası):** {depot_row['ad']} — {depot_row['adres']}")
st.dataframe(
    locations_df[locations_df["tip"] == "arıza"][["id", "ad", "adres", "lat", "lon"]],
    width="stretch",
    hide_index=True,
)

# ---------------------------------------------------------------------------
# 4) "Algoritmayı Başlat" butonu -> ACO calistirma
# ---------------------------------------------------------------------------
if st.button("🐜 Algoritmayı Başlat", type="primary"):
    cost_matrix = duration_matrix if hedef == "Süreye göre" else distance_matrix

    with st.spinner("Karınca kolonisi algoritması çalışıyor..."):
        optimizer = AntColonyOptimizer(
            cost_matrix=cost_matrix,
            depot_index=0,
            n_ants=n_ants,
            n_iterations=n_iterations,
            alpha=alpha,
            beta=beta,
            rho=rho,
            Q=Q,
            seed=int(seed),
        )
        best_tour, best_cost, history = optimizer.run()

    st.session_state["result"] = {"tour": best_tour, "history": history, "hedef": hedef}

# ---------------------------------------------------------------------------
# 5) Sonuclarin gosterimi
# ---------------------------------------------------------------------------
if "result" in st.session_state:
    result = st.session_state["result"]
    tour = result["tour"]
    history = result["history"]

    total_distance_m = sum(distance_matrix[tour[i], tour[i + 1]] for i in range(len(tour) - 1))
    total_duration_s = sum(duration_matrix[tour[i], tour[i + 1]] for i in range(len(tour) - 1))

    st.subheader("Sonuç")
    col1, col2, col3 = st.columns(3)
    col1.metric("Toplam Süre", f"{total_duration_s / 60:.1f} dk")
    col2.metric("Toplam Mesafe", f"{total_distance_m / 1000:.2f} km")
    col3.metric("Optimizasyon Hedefi", result["hedef"])

    visit_names = [locations_df.iloc[i]["ad"] for i in tour]
    st.write("**Ziyaret sırası:** " + " → ".join(visit_names))

    # ---- Harita ----
    st.subheader("Rota Haritası")
    depot_lat, depot_lon = locations_df.iloc[0][["lat", "lon"]]
    route_map = folium.Map(location=[depot_lat, depot_lon], zoom_start=13)

    # Depo farkli renk/ikon ile isaretlenir.
    folium.Marker(
        location=[depot_lat, depot_lon],
        popup=f"Depo: {depot_row['ad']}",
        icon=folium.Icon(color="red", icon="home"),
    ).add_to(route_map)

    # Mahalleler, ziyaret sirasina gore numaralandirilmis isaretcilerle gosterilir.
    visit_order = 1
    for idx in tour[1:-1]:
        row = locations_df.iloc[idx]
        folium.Marker(
            location=[row["lat"], row["lon"]],
            popup=f"{visit_order}. {row['ad']}",
            icon=folium.DivIcon(html=f"""
                <div style="background-color:#2a6cd6;color:white;border-radius:50%;
                            width:26px;height:26px;display:flex;align-items:center;
                            justify-content:center;font-weight:bold;font-size:13px;">
                    {visit_order}
                </div>
            """),
        ).add_to(route_map)
        visit_order += 1

    # Rota cizgisi: once Directions API'den gercek yol geometrisini dene,
    # basarisiz olursa noktalari duz cizgiyle birlestir.
    ordered_coords = [(locations_df.iloc[i]["lat"], locations_df.iloc[i]["lon"]) for i in tour]
    route_path = get_route_geometry(ordered_coords)
    if route_path:
        folium.PolyLine(route_path, color="#2a6cd6", weight=4, opacity=0.8).add_to(route_map)
    else:
        folium.PolyLine(ordered_coords, color="#2a6cd6", weight=3, opacity=0.6, dash_array="6").add_to(route_map)
        st.caption("Gerçek yol geometrisi alınamadı, noktalar düz çizgiyle birleştirildi.")

    st_folium(route_map, width=1100, height=520)

    # ---- Yakinsama grafigi ----
    st.subheader("İterasyonlara Göre En İyi Maliyet")
    chart_df = pd.DataFrame({"iterasyon": range(1, len(history) + 1), "en_iyi_maliyet": history})
    st.line_chart(chart_df, x="iterasyon", y="en_iyi_maliyet")

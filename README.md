# ACO ile Rota Optimizasyonu — Uşak Elektrik Arızası Müdahale Senaryosu

## Proje Amacı

Bu proje, **Karınca Kolonisi Algoritması (Ant Colony Optimization - ACO)** kullanarak bir rota optimizasyonu
problemini çözer. Problem, klasik Gezgin Satıcı Problemi'nin (TSP) gerçek dünya verisiyle (Google Maps API)
desteklenmiş bir uygulamasıdır: bir ekip, tek bir depodan çıkıp belirli sayıda noktayı tam olarak bir kez
ziyaret edip tekrar depoya dönmek zorundadır; amaç bu turun toplam maliyetini (süre ya da mesafe) en aza
indirmektir.

## Senaryo 2 — Uşak Elektrik Arızası

> Elektrik firması, Uşak ilinde 15 farklı mahallede aynı anda arıza bildirimi almıştır. Tek bir teknik ekip,
> tüm lokasyonları **minimum sürede** gezerek müdahale etmelidir.

- **Depo (başlangıç/bitiş noktası):** OEDAŞ Uşak İl Müdürlüğü / Uşak Arıza ve Bakım İşletme Merkezi
- **Lokasyon sayısı:** 15 mahalle + 1 depo = 16 nokta
- **Mahalleler:** Kemalöz, Fevzi Çakmak, Kurtuluş, İslice, Ünalan, Cumhuriyet, Elmalıdere, Atatürk, Dikilitaş,
  Esentepe, Kalfa, Karaağaç, Aybey, Sarayaltı, Durak

Problem **asimetrik**tir: A mahallesinden B mahallesine gitme süresi, B'den A'ya gitme süresinden farklı
olabilir (tek yönlü yollar, trafik yoğunluğu farkı vb.). Bu yüzden mesafe/süre matrisi simetrik olmak zorunda
değildir — kod bunu destekler.

## Karınca Kolonisi Algoritması (ACO) — Kısa Anlatım

ACO, karınca kolonilerinin yiyecek ararken feromon izi bırakarak birbirlerine "kısa yolu" iletmesinden esinlenen
bir sezgisel (meta-heuristic) optimizasyon yöntemidir. Bu projede:

1. Her kenar (iki nokta arası) için bir **feromon izi (τ)** ve bir **sezgisel değer (η = 1/maliyet)** tutulur.
2. Her karınca depodan başlayıp, `P_ij ∝ τ_ij^α · η_ij^β` olasılıksal kuralına göre bir sonraki noktayı seçerek
   tüm noktaları bir kez gezer ve depoya döner.
3. Kısa/hızlı tur atan karıncalar geçtikleri kenarlara daha fazla feromon bırakır (**biriktirme**,
   `Δτ = Q / tur_maliyeti`); tüm feromonlar zamanla biraz azalır (**buharlaşma**, `τ ← (1-ρ)·τ`).
4. Bu döngü belirli sayıda iterasyon tekrarlanır; feromon haritası giderek iyi rotaları ön plana çıkarır.

Algoritma `aco.py` içinde **hazır bir kütüphane kullanılmadan, sadece NumPy ile sıfırdan** yazılmıştır.

## Neden Süreye Göre Optimizasyon?

Senaryo açıkça "minimum sürede" müdahale etmeyi istiyor — elektrik arızası söz konusu olduğunda vatandaşın
elektriksiz kaldığı **süre** doğrudan hizmet kalitesini belirler, fiziksel mesafe tek başına bunu yansıtmaz
(trafik, yol durumu, hız sınırı mesafeyi anlamsızlaştırabilir). Bu yüzden projede **ana hedef süre (saniye)**
olarak alınmıştır; ancak arayüzden "Mesafeye göre" optimizasyon da seçilebilir ve sonuç ekranında her zaman
hem toplam süre hem toplam mesafe birlikte gösterilir — böylece iki hedefin bazen neden farklı rota verdiği
karşılaştırılabilir.

## Proje Yapısı

```
aco_yol_optimizasyonu/
├── app.py                          # Streamlit arayüzü
├── aco.py                          # ACO algoritması (NumPy, sıfırdan)
├── maps_utils.py                   # Google Maps API fonksiyonları (geocoding, distance matrix, directions)
├── data/
│   └── locations.csv               # Depo + 15 mahalle listesi
├── notebook.ipynb                  # Adım adım açıklamalı analiz
├── requirements.txt
├── .gitignore
├── .env.example
├── .streamlit/secrets.toml.example
└── README.md
```

## Kurulum

1. **Bağımlılıkları kurun:**

   ```bash
   pip install -r requirements.txt
   ```

2. **Google Maps API anahtarınızı alın:**
   - [Google Cloud Console](https://console.cloud.google.com/)'da bir proje oluşturun ve faturalandırmayı etkinleştirin
     (aylık $200 ücretsiz kota var; bu projenin kullanımı bunun çok altındadır).
   - **Geocoding API** ve **Routes API**'yi etkinleştirin.
     > Not: Google, 2025 başından itibaren yeni projelerde eski (legacy) **Distance Matrix API** ve
     > **Directions API**'yi kapatıp bunların yerine birleşik **Routes API**'yi sunuyor. Bu proje de
     > mesafe/süre matrisi ve rota geometrisi için Routes API'yi kullanır (`maps_utils.py`).
   - Bir API anahtarı oluşturun (ücretsiz kullanım kotası yeterlidir).

3. **API anahtarını ekleyin** (iki yoldan biri):
   - `.env.example` dosyasını `.env` olarak kopyalayıp içine kendi anahtarınızı yazın:
     ```
     GOOGLE_MAPS_API_KEY=gercek_api_anahtariniz
     ```
   - ya da `.streamlit/secrets.toml.example` dosyasını `.streamlit/secrets.toml` olarak kopyalayıp:
     ```toml
     GOOGLE_MAPS_API_KEY = "gercek_api_anahtariniz"
     ```
   - **Önemli:** Bu dosyalar `.gitignore` içinde olduğu için repoya yüklenmez. Gerçek anahtarınızı asla
     koda ya da `.example` dosyalarına yazmayın.

4. **Depo adresini teyit edin:** `data/locations.csv` içindeki depo satırının adresini Google Maps'ten
   teyit ederek güncelleyin.

## Çalıştırma

```bash
streamlit run app.py
```

İlk çalıştırmada Google Maps API'ye gerçek istekler gidecek (geocoding + distance matrix) ve sonuçlar
`data/` klasörüne cache'lenecektir; sonraki çalıştırmalarda bu cache kullanılır, API tekrar çağrılmaz.

Adım adım analiz ve açıklamalar için:

```bash
jupyter notebook notebook.ipynb
```

## Parametrelerin Sonuca Etkisi

| Parametre                    | Artarsa ne olur?                                                                                                                    | Azalırsa ne olur?                                                             |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------- |
| **α (feromon ağırlığı)**     | Karıncalar geçmişte iyi bulunan rotaları daha çok taklit eder; yakınsama hızlanır ama erken bir yerel optimumda sıkışma riski artar | Feromonun etkisi azalır, seçim daha çok rastgeleleşir                         |
| **β (sezgisel ağırlık)**     | Karıncalar daha "açgözlü" davranır, en yakın/hızlı noktaya yönelir; keşif azalır                                                    | Karıncalar daha rastgele gezer, keşif artar ama yakınsama yavaşlar            |
| **ρ (buharlaşma oranı)**     | Eski feromon izleri çabuk silinir, algoritma daha çok keşif yapar ama öğrenilen bilgi çabuk unutulur                                | Feromon izleri uzun süre kalır, algoritma erken bulunan rotalarda sıkışabilir |
| **Q (biriktirme katsayısı)** | Kısa turların bıraktığı feromon farkı büyür, iyi rotalar daha hızlı öne çıkar                                                       | Feromon farkları küçülür, etkisi α/β'ya göre azalır                           |
| **Karınca sayısı**           | Her iterasyonda daha çok rota denenir, daha iyi çözüm bulma şansı artar ama hesaplama süresi uzar                                   | Daha az rota denenir, sonuç daha kararsız olabilir                            |
| **İterasyon sayısı**         | Algoritmanın yakınsaması için daha fazla şans; genelde daha iyi (ya da aynı) sonuç                                                  | Algoritma erken durur, yakınsama tamamlanmamış olabilir                       |

## Ekran Görüntüleri

**Ana ekran** — depo/mahalle tablosu ve sidebar'daki parametreler:

![Ana ekran](screenshots/01_ana_ekran.png)

**Süreye göre optimizasyon sonucu** (varsayılan parametreler: 20 karınca, 100 iterasyon, α=1.00, β=3.00, ρ=0.30):

![Süreye göre sonuç](screenshots/02_sonuc_sureye_gore.png)

**Süreye göre: rota haritası (detay) ve yakınsama grafiği:**

![Süreye göre harita ve grafik](screenshots/03_harita_grafik_sureye_gore.png)

**Mesafeye göre optimizasyon sonucu** (aynı varsayılan parametrelerle) — dikkat: toplam süre süreye-göre
sonuçtan daha yüksek çıkıyor çünkü algoritma artık süreyi değil mesafeyi minimize ediyor:

![Mesafeye göre sonuç](screenshots/04_sonuc_mesafeye_gore.png)

**Farklı parametrelerle sonuç** (55 karınca, 320 iterasyon, α=2.10, β=3.80, ρ=0.45, mesafeye göre):

![Farklı parametrelerle sonuç](screenshots/05_sonuc_farkli_parametre.png)

**Farklı parametrelerle rota haritası ve yakınsama grafiği:**

![Farklı parametrelerle harita ve grafik](screenshots/06_harita_grafik_farkli_parametre.png)

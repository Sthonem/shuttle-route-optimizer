"""
Parametreler ve varsayımlar.

╔══════════════════════════════════════════════════════════════════════════╗
║  DİKKAT — BU DOSYADAKİ SAYILAR VARSAYIMDIR                               ║
║                                                                          ║
║  Hiçbiri gerçek bir işletmeden alınmış veri değildir. Prototipin         ║
║  çalıştığını göstermek için makul değerler seçilmiştir.                  ║
║                                                                          ║
║  Sahadan gerçek veri geldiğinde DEĞİŞTİRİLMESİ ZORUNLU olanlar:          ║
║    • FILO           → gerçek araç tipleri ve kapasiteleri                ║
║    • MALIYET        → sözleşme modeli (araç başı mı, km başı mı)         ║
║    • TRAFIK_KATSAYI → gözlemden çıkacak kalibrasyon                      ║
║    • SERBEST_HIZ    → gerçek ortalama hızlar                             ║
║    • FILO_ADET      → 20 aracın gerçek tip dağılımı (EN KRİTİK)          ║
╚══════════════════════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

from dataclasses import dataclass

# ──────────────────────────────────────────────────────────────────────────
# Tesis
# ──────────────────────────────────────────────────────────────────────────
TESIS_ADI = "Örnek Fabrika — Beylikdüzü (temsilî konum)"
TESIS_KONUM = (41.0015, 28.6415)  # VARSAYIM: yaklaşık Beylikdüzü koordinatı


# ──────────────────────────────────────────────────────────────────────────
# Vardiyalar
# ──────────────────────────────────────────────────────────────────────────
#
# 🔴 ÖRNEK SENARYONUN YAPISI (temsilî — gerçek bir işletmenin verisi değildir)
#
#   ~500 çalışan, ~20 servis aracı (çoğu 16 kişilik, birkaçı 27).
#   Fabrika 24 saat, İKİ VARDİYA.
#
#   ⭐ SAYILAR TUTARLI: gündüz vardiyası ~300 kişi ÷ 16 kişilik minibüs
#      ≈ 19-20 araç. Senaryodaki 20 araç tam da bu dalgayı taşımak için.
#      Yani filo, GÜNDÜZ GELİŞ dalgasına göre boyutlandırılmış.
#
#   GÜNDÜZ VARDİYASI          GECE VARDİYASI
#   ─────────────────         ──────────────
#   Geliş  06:45 (mesai 06:55)   Geliş  18:45 (mesai 18:55)
#   Çıkış  15:00 yöneticiler     Çıkış  05:00 çok az
#          17:00 beyaz yaka       "     07:00 büyük çoğunluk
#          19:00 mesaiciler
#                 (17:00'den çok daha fazla)
#
# ╔══════════════════════════════════════════════════════════════════════╗
# ║  ⭐ İKİ VARDİYA DEĞİŞİM ANI — PROJENİN EN BÜYÜK BULGUSU              ║
# ║                                                                      ║
# ║  06:45  gündüz GELİYOR   ┐                                          ║
# ║  07:00  gece ÇIKIYOR     ┘  15 dakika arayla, AYNI YERDE            ║
# ║                                                                      ║
# ║  18:45  gece GELİYOR     ┐                                          ║
# ║  19:00  gündüz ÇIKIYOR   ┘  15 dakika arayla, AYNI YERDE            ║
# ║                                                                      ║
# ║  Her iki anda da hem EN BÜYÜK geliş hem EN BÜYÜK çıkış çakışıyor.   ║
# ║  Gündüzü getiren araç 15 dk sonra geceyi eve götürebilir.            ║
# ║                                                                      ║
# ║  Bu zincir kuruluysa  → filo = max(geliş, çıkış)                     ║
# ║  Kurulu değilse       → filo = geliş + çıkış  ≈ İKİ KATI            ║
# ║                                                                      ║
# ║  🔴 SAHADA SORULACAK: 06:45'te gündüzü getiren araçlar 07:00'de     ║
# ║     geceyi eve mi götürüyor, yoksa bunlar ayrı araçlar mı?          ║
# ╚══════════════════════════════════════════════════════════════════════╝
#
@dataclass(frozen=True)
class Vardiya:
    kod: str
    ad: str
    yon: str  # "gelis" | "donus"
    saat: str  # gelis = tesiste olunacak saat; donus = kalkış saati
    vardiya_grubu: str  # "gunduz" | "gece"
    segment: str = "hepsi"

    @property
    def saat_dk(self) -> int:
        s, d = self.saat.split(":")
        return int(s) * 60 + int(d)


VARDIYALAR: list[Vardiya] = [
    # gündüz vardiyası
    Vardiya("GG", "Gündüz geliş — 06:45 tesiste (mesai 06:55)", "gelis", "06:45", "gunduz"),
    Vardiya("C15", "Gündüz çıkış 15:00 — yöneticiler", "donus", "15:00", "gunduz", "yonetici"),
    Vardiya(
        "C17", "Gündüz çıkış 17:00 — beyaz yaka + mesaisiz", "donus", "17:00", "gunduz", "erken"
    ),
    Vardiya(
        "C19", "Gündüz çıkış 19:00 — mesaiciler (en kalabalık)", "donus", "19:00", "gunduz", "mesai"
    ),
    # gece vardiyası
    Vardiya("NG", "Gece geliş — 18:45 tesiste (mesai 18:55)", "gelis", "18:45", "gece"),
    Vardiya("C05", "Gece çıkış 05:00 — çok az", "donus", "05:00", "gece", "erken"),
    Vardiya("C07", "Gece çıkış 07:00 — büyük çoğunluk", "donus", "07:00", "gece", "normal"),
]

# ⭐ Vardiya değişim anları — devir çiftleri
#
# 🟡 MODELLEME NOTU — "bırak-sonra-al" mı, "al-sonra-bırak" mı?
#
#    Araç çıkanları semtlere bırakırken zaten oradadır; dönüşte gelenleri
#    toplayabilir. Bu düzende araç BOŞ gidip dolu dönmez. Operasyonel olarak
#    çok verimli bir düzen — ve model bunu hesaba katmalı.
#
#    Ama saatlerle çelişebilir: 06:45 geliş, 07:00 çıkış. Yani geliş ÖNCE.
#    Olasılıklar:
#      (a) Gece çıkışının bir kısmı 06:45'ten ÖNCE olur (05:00 dalgası),
#          araç onları bırakıp dönüşte gündüzü toplar
#      (b) Saatler yaklaşıktır; fiilen çıkış önce olur
#      (c) Bazı araçlar bırak-sonra-al, bazıları al-sonra-bırak yapar
#
#    Fark önemli: "bırak-sonra-al" düzeninde araç boş km yapmaz; "al-sonra-bırak"
#    düzeninde tesise boş gitmesi gerekir. İkisi arasında ciddi km farkı var.
CAKISMA_CIFTLERI: list[tuple[str, str]] = [
    ("GG", "C07"),  # sabah: gündüzü getiren araç, geceyi eve götürür
    ("NG", "C19"),  # akşam: geceyi getiren araç, gündüzü eve götürür
]

# "Bırak-sonra-al" zinciri: araç çıkanları semte bırakır, dönüşte gelenleri toplar
BIRAK_SONRA_AL: list[tuple[str, str]] = [
    ("C05", "GG"),  # 05:00 geceyi bırak → dönüşte gündüzü topla (06:45)
]

# Aynı vardiya içinde art arda yapılabilecek çıkışlar (2'şer saat arayla)
ZINCIR_SIRASI: list[str] = ["C15", "C17", "C19"]


# ──────────────────────────────────────────────────────────────────────────
# Filo — heterojen
# ──────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class AracTipi:
    kod: str
    ad: str
    kapasite: int
    gunluk_sabit_tl: float  # araç başına sabit günlük ücret (sözleşme)
    km_basi_tl: float  # kilometre başına değişken maliyet
    sefer_basi_tl: float = 0.0  # sefer başına ücret (paylaşımlı filoda yaygın)

    def maliyet(self, km: float, model: str) -> float:
        if model == "arac_basi":
            return self.gunluk_sabit_tl
        if model == "km_basi":
            return self.km_basi_tl * km
        if model == "sefer_basi":
            return self.sefer_basi_tl
        if model == "karma":
            return self.gunluk_sabit_tl * 0.6 + self.km_basi_tl * km
        raise ValueError(f"bilinmeyen maliyet modeli: {model}")


FILO: list[AracTipi] = [
    AracTipi("MIN", "Minibüs", 16, gunluk_sabit_tl=2800, km_basi_tl=28),
    AracTipi("MID", "Midibüs", 27, gunluk_sabit_tl=3600, km_basi_tl=34),
    AracTipi("OTO", "Otobüs", 46, gunluk_sabit_tl=4700, km_basi_tl=42),
]

# Örnek senaryonun filosu: çoğu 16 kişilik minibüs, birkaçı 27 kişilik midibüs.
# 17 × minibüs (16) + 3 × midibüs (27) = 20 araç, 353 koltuk.
# Otobüs (46) tip kataloğunda var ama bu filoda yok.
FILO_ADET: dict[str, int] = {"MIN": 17, "MID": 3}

# Bugün kullanılan filo büyüklüğü (senaryo varsayımı; karşılaştırma için)
SAHA_FILO_ADEDI = 20

# ⚠️ SÖZLEŞME MODELİ — projenin en kritik parametresi
#    "arac_basi" | "km_basi" | "karma"
MALIYET_MODELI = "arac_basi"


# ──────────────────────────────────────────────────────────────────────────
# Kısıtlar
# ──────────────────────────────────────────────────────────────────────────
@dataclass
class Kisitlar:
    maks_yolculuk_dk: int = 75  # bir çalışanın serviste geçirebileceği azami süre
    maks_yurume_m: int = 300  # duraga azami yürüme mesafesi (kuş uçuşu)
    maks_ek_yurume_m: int = 250  # mevcut noktaya göre azami EK yürüme (değişim yönetimi)
    tesise_varis_tamponu_dk: int = 0  # 06:50 zaten SON AN; ek tampon yok
    durak_sabit_sn: int = 30  # her duruşta sabit kayıp (yanaşma/kalkış)
    yolcu_basina_sn: int = 6  # yolcu başına biniş süresi


KISITLAR = Kisitlar()


# ──────────────────────────────────────────────────────────────────────────
# Trafik ve hız modeli   ⚠️ TAMAMEN VARSAYIM — kalibre edilmeli
# ──────────────────────────────────────────────────────────────────────────
SERBEST_HIZ_KMH = 45.0  # tıkanıklık yokken ortalama yol hızı
DOLAMBAÇ_KATSAYISI = 1.35  # kuş uçuşu → gerçek yol mesafesi çarpanı

# Saat dilimine göre yavaşlama katsayısı (1.0 = serbest akış)
TRAFIK_KATSAYI: dict[int, float] = {
    0: 1.00,
    1: 1.00,
    2: 1.00,
    3: 1.00,
    4: 1.00,
    5: 1.05,
    6: 1.20,
    7: 1.45,
    8: 1.60,
    9: 1.40,
    10: 1.25,
    11: 1.25,
    12: 1.30,
    13: 1.25,
    14: 1.25,
    15: 1.35,
    16: 1.50,
    17: 1.70,
    18: 1.65,
    19: 1.40,
    20: 1.20,
    21: 1.10,
    22: 1.05,
    23: 1.00,
}


# ──────────────────────────────────────────────────────────────────────────
# Sentetik veri üretimi
# ──────────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Bolge:
    ad: str
    merkez: tuple[float, float]
    yayilim_km: float
    agirlik: float  # bu bölgeden gelen çalışan oranı


BOLGELER: list[Bolge] = [
    Bolge("Beylikdüzü Merkez", (41.0025, 28.6410), 1.6, 0.16),
    Bolge("Gürpınar", (40.9880, 28.6300), 1.4, 0.11),
    Bolge("Yakuplu", (40.9950, 28.6700), 1.3, 0.13),
    Bolge("Esenyurt", (41.0290, 28.6750), 2.4, 0.22),
    Bolge("Büyükçekmece", (41.0200, 28.5850), 2.0, 0.09),
    Bolge("Avcılar", (40.9800, 28.7200), 1.8, 0.12),
    Bolge("Küçükçekmece", (41.0000, 28.7800), 2.2, 0.10),
    Bolge("Bahçeşehir", (41.0770, 28.6660), 2.0, 0.07),
]

# ── Çalışan segmentleri  ⚠️ oranlar VARSAYIM, İK'dan doğrulanmalı
#
# Dalga büyüklükleri şu varsayımla seçildi:
#   17:00 ≈ beyaz yaka + üretimin mesaiye kalmayan kısmı ≈ ~120 kişi
#   19:00 ≈ üretimin geri kalanı → en kalabalık dalga
# Çalışanların çoğu vardiyalı işçi kabul edildi → üretim ağırlığı yüksek
SEGMENTLER: dict[str, float] = {
    "yonetici": 0.05,  # yalnız gündüz, 15:00 çıkışı
    "beyaz_yaka": 0.15,  # yalnız gündüz, 17:00 çıkışı
    "uretim": 0.80,  # vardiyalı işçi — gündüz/gece bölünür
}

# Üretim çalışanlarının kaçta kaçı GECE vardiyasında  ⚠️ VARSAYIM — İK'dan doğrulanmalı
URETIM_GECE_ORANI = 0.50

# Gündüz üretim çalışanlarının mesaiye KALMAYAN oranı (17:00'de çıkanlar).
# Çoğunluğun mesaiye kaldığı varsayıldı → bu oran düşük.
# Gerçekte her gün değişebilir — asıl operasyonel zorluk burada olabilir.
URETIM_ERKEN_CIKIS_ORANI = 0.06

# Gece vardiyasının 05:00'te çıkan (çok az) kısmı
GECE_ERKEN_CIKIS_ORANI = 0.10

# Sentetik yolcu üretiminde segment → çıkış seferi eşlemesi.
# Senaryo dosyasından geçersiz kılınabilir (notlar.sentetik.cikis_haritasi).
SENTETIK_CIKIS_HARITASI: dict[str, str] = {
    "yonetici": "C15",
    "beyaz_yaka": "C17",
    "uretim_gunduz_erken": "C17",
    "uretim_gunduz_mesai": "C19",
    "uretim_gece_erken": "C05",
    "uretim_gece_normal": "C07",
}

# Mevcut (gayriresmî) sistemde çalışanın evinden buluşma noktasına yürüdüğü mesafe
MEVCUT_YURUME_ARALIGI_M = (40, 220)

RASTGELE_TOHUM = 42

# Sentetik veride kaç çalışan üretilecek. None → filonun taşıyabileceğinin
# %85'i (bkz. veri.varsayilan_calisan). Senaryo dosyasından gelir
# (notlar.sentetik.calisan); böylece örnek veri senaryodan YENİDEN ÜRETİLEBİLİR.
SENTETIK_CALISAN: int | None = None

# Şoförün yerel bilgisi — senaryodan yüklenir (bkz. saha_kisitlari.py)
SAHA_KISITLARI: list = []


# ──────────────────────────────────────────────────────────────────────────
# Araç sahipliği  ⭐ cevabı iki katına çıkarabilen parametre
# ──────────────────────────────────────────────────────────────────────────
#   "ozel"       — araç gün boyu bize ayrılmış; sabah seferini yapan araç
#                  akşam seferini de yapabilir
#   "paylasimli" — araç taşeronun, gün içinde başka müşterilere de gidiyor;
#                  uzun boşluklarda araç bizde DEĞİL
ARAC_SAHIPLIGI = "ozel"
AZAMI_BOSLUK_DK = 24 * 60

AKTIF_SENARYO: str | None = None  # senaryonun görünen adı
AKTIF_SENARYO_KOD: str | None = None  # dosya adı (uzantısız) — veri ve yol kaydı anahtarı

# Senaryonun BELİRTMEDİĞİ alanlar için dönülecek değerler — modül ilk
# yüklendiğindeki hâli. Bkz. senaryo_uygula.
_VARSAYILAN = {
    "SEGMENTLER": dict(SEGMENTLER),
    "URETIM_GECE_ORANI": URETIM_GECE_ORANI,
    "URETIM_ERKEN_CIKIS_ORANI": URETIM_ERKEN_CIKIS_ORANI,
    "GECE_ERKEN_CIKIS_ORANI": GECE_ERKEN_CIKIS_ORANI,
    "SENTETIK_CIKIS_HARITASI": dict(SENTETIK_CIKIS_HARITASI),
    "TRAFIK_KATSAYI": dict(TRAFIK_KATSAYI),
    "SERBEST_HIZ_KMH": SERBEST_HIZ_KMH,
    "DOLAMBAÇ_KATSAYISI": DOLAMBAÇ_KATSAYISI,
}


def senaryo_uygula(s) -> list[str]:
    """Bir Senaryo nesnesini çalışma zamanı yapılandırmasına uygular.

    Bütün modüller `config` alanlarını ÇAĞRI ANINDA okuduğu için (import
    anında değil), burada global'leri değiştirmek yeterli oluyor.

    ⚠️ Senaryonun belirtmediği alanlar ÖNCEKİ SENARYODAN MİRAS KALMAZ; modül
    varsayılanına döner. Eskiden trafik profili, serbest hız ve sentetik
    üretim oranları yalnızca senaryo verdiğinde yazılıyordu: A senaryosundan
    sonra B uygulanınca B, A'nın trafiğiyle çözülüyordu ve sonuç senaryoların
    hangi sırayla açıldığına bağlıydı.

    ⚠️ Bu fonksiyon SÜREÇ GENELİ durumu değiştirir. Web katmanı onu yalnızca
    motor kilidi altında, işin içinde çağırır (bkz. web/cekirdek.motor);
    sayfa görüntülemek için `senaryo.yukle` yeterlidir ve hiçbir şeyi değiştirmez.

    Dönüş: doğrulama uyarıları.
    """
    global TESIS_ADI, TESIS_KONUM, VARDIYALAR, FILO, FILO_ADET
    global MALIYET_MODELI, CAKISMA_CIFTLERI, ZINCIR_SIRASI
    global SAHA_FILO_ADEDI, ARAC_SAHIPLIGI, AZAMI_BOSLUK_DK, AKTIF_SENARYO
    global SEGMENTLER, URETIM_GECE_ORANI, URETIM_ERKEN_CIKIS_ORANI
    global GECE_ERKEN_CIKIS_ORANI, SENTETIK_CIKIS_HARITASI
    global BOLGELER, TRAFIK_KATSAYI, SERBEST_HIZ_KMH, DOLAMBAÇ_KATSAYISI
    global SAHA_KISITLARI, SENTETIK_CALISAN, AKTIF_SENARYO_KOD

    from .senaryo import dogrula, etkin_cakismalar, varsayilan_bolgeler

    TESIS_ADI = s.tesis_adi
    TESIS_KONUM = tuple(s.tesis_konum)

    VARDIYALAR = [Vardiya(x.kod, x.ad, x.yon, x.saat, x.grup, x.segment) for x in s.seferler]
    FILO = [
        AracTipi(a.kod, a.ad, a.kapasite, a.gunluk_sabit_tl, a.km_basi_tl, a.sefer_basi_tl)
        for a in s.filo
    ]
    FILO_ADET = {a.kod: a.adet for a in s.filo}

    MALIYET_MODELI = s.maliyet_modeli
    # Çakışma çiftleri elle verilmemişse SAATLERDEN TÜRETİLİR — böylece
    # yeni bir sahaya uyarlarken hangi seferlerin zincirlendiğini elle
    # bulmak gerekmiyor (bkz. senaryo.cakismalari_turet).
    CAKISMA_CIFTLERI = etkin_cakismalar(s)
    _devralanlar = {d for _, d in CAKISMA_CIFTLERI}
    ZINCIR_SIRASI = [x.kod for x in s.seferler if x.yon == "donus" and x.kod not in _devralanlar]
    SAHA_FILO_ADEDI = s.saha_filo_adedi or sum(a.adet for a in s.filo)
    ARAC_SAHIPLIGI = s.arac_sahipligi
    AZAMI_BOSLUK_DK = s.etkin_azami_bosluk

    KISITLAR.maks_yolculuk_dk = s.maks_yolculuk_dk
    KISITLAR.maks_yurume_m = s.maks_yurume_m
    KISITLAR.maks_ek_yurume_m = s.maks_ek_yurume_m
    KISITLAR.durak_sabit_sn = s.durak_sabit_sn
    KISITLAR.yolcu_basina_sn = s.yolcu_basina_sn

    # sentetik veri üretimi parametreleri (yalnız prototip için)
    snt = s.notlar.get("sentetik") if isinstance(s.notlar, dict) else None
    if not isinstance(snt, dict):
        snt = {}
    v = _VARSAYILAN
    SEGMENTLER = dict(snt.get("segmentler", v["SEGMENTLER"]))
    URETIM_GECE_ORANI = snt.get("uretim_gece_orani", v["URETIM_GECE_ORANI"])
    URETIM_ERKEN_CIKIS_ORANI = snt.get("uretim_erken_cikis_orani", v["URETIM_ERKEN_CIKIS_ORANI"])
    GECE_ERKEN_CIKIS_ORANI = snt.get("gece_erken_cikis_orani", v["GECE_ERKEN_CIKIS_ORANI"])
    SENTETIK_CIKIS_HARITASI = dict(snt.get("cikis_haritasi", v["SENTETIK_CIKIS_HARITASI"]))
    try:
        SENTETIK_CALISAN = int(snt["calisan"]) if snt.get("calisan") else None
    except (TypeError, ValueError):
        SENTETIK_CALISAN = None

    # ── coğrafya (sentetik üretim için) ve trafik profili
    #    Bölge verilmezse tesis etrafında üretilir — aksi hâlde önceki
    #    senaryonun (İstanbul) ilçeleri kullanılmaya devam eder ve yolcular
    #    tesisten yüzlerce km uzakta doğar.
    _blg = s.bolgeler or varsayilan_bolgeler(tuple(s.tesis_konum))
    if _blg:
        BOLGELER = [
            Bolge(
                ad=b["ad"],
                merkez=tuple(b["merkez"]),
                yayilim_km=float(b.get("yayilim_km", 2.0)),
                agirlik=float(b.get("agirlik", 1.0)),
            )
            for b in _blg
        ]
    TRAFIK_KATSAYI = (
        {int(k): float(x) for k, x in s.trafik_katsayi.items()}
        if s.trafik_katsayi
        else dict(v["TRAFIK_KATSAYI"])
    )
    SERBEST_HIZ_KMH = float(s.serbest_hiz_kmh) if s.serbest_hiz_kmh else v["SERBEST_HIZ_KMH"]
    DOLAMBAÇ_KATSAYISI = (
        float(s.dolambac_katsayisi) if s.dolambac_katsayisi else v["DOLAMBAÇ_KATSAYISI"]
    )

    from .saha_kisitlari import yukle as _kisit_yukle

    SAHA_KISITLARI = _kisit_yukle(s.saha_kisitlari)

    AKTIF_SENARYO = s.ad
    AKTIF_SENARYO_KOD = getattr(s, "kod", None) or None
    return dogrula(s)

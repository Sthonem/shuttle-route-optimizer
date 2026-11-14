"""Veri modelleri ve sentetik veri üretimi.

Sentetik üretim, mevcut sistemin GERÇEK yapısını taklit eder:
her yolcunun kendine ait, şoförle ikili anlaşmayla belirlenmiş
bir buluşma noktası vardır. Ortak durak YOKTUR.

Optimizasyonun görevi bu dağınık noktaları birleştirmektir.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import config as C


# ──────────────────────────────────────────────────────────────────────────
@dataclass
class Yolcu:
    kod: str
    bolge: str
    ev: tuple[float, float]
    # mevcut sistemde şoförle anlaşılan buluşma noktası
    mevcut_nokta: tuple[float, float]
    segment: str = "uretim"  # yonetici | beyaz_yaka | uretim
    vardiya: str = "gunduz"  # gunduz | gece
    cikis: str = "C19"  # hangi çıkış dalgasını kullanıyor
    aktif: bool = True

    @property
    def mevcut_yurume_m(self) -> float:
        return mesafe_m(self.ev, self.mevcut_nokta)


@dataclass
class Durak:
    kod: str
    konum: tuple[float, float]
    yolcular: list[str] = field(default_factory=list)

    @property
    def yolcu_sayisi(self) -> int:
        return len(self.yolcular)


@dataclass
class Sefer:
    """Bir aracın tek bir seferi."""

    arac_kod: str
    arac_tipi: str
    kapasite: int
    durak_kodlari: list[str]
    yolcu_sayisi: int
    sure_dk: float
    mesafe_km: float
    # sabah: tesise varış için gereken kalkış saati; akşam: bitiş saati
    kalkis_dk: int = 0
    varis_dk: int = 0


@dataclass
class Cozum:
    vardiya: str
    yon: str
    seferler: list[Sefer]
    duraklar: dict[str, Durak]
    # yolcu kodu -> (durak kodu, yürüme mesafesi m, araçta geçen dk)
    yolcu_atama: dict[str, tuple[str, float, float]] = field(default_factory=dict)
    # multistop: parça durak kodu -> ana durak kodu (bölünmeyenlerde kendisi)
    ana_durak: dict[str, str] = field(default_factory=dict)
    etiket: str = ""

    def ana(self, durak_kodu: str) -> str:
        """Parça durak kodunu ana durak koduna çevirir."""
        return self.ana_durak.get(durak_kodu, durak_kodu)

    @property
    def gercek_durak_sayisi(self) -> int:
        """Fiziksel durak sayısı — multistop parçaları tek durak sayılır."""
        return len({self.ana(k) for s in self.seferler for k in s.durak_kodlari})

    @property
    def arac_sayisi(self) -> int:
        return len(self.seferler)


# ──────────────────────────────────────────────────────────────────────────
DUNYA_YARICAP_M = 6_371_000.0


def mesafe_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Haversine — iki koordinat arası kuş uçuşu metre."""
    lat1, lon1 = math.radians(a[0]), math.radians(a[1])
    lat2, lon2 = math.radians(b[0]), math.radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * DUNYA_YARICAP_M * math.asin(math.sqrt(h))


def _kaydir(konum: tuple[float, float], mesafe_metre: float, aci_rad: float) -> tuple[float, float]:
    """Bir koordinatı verilen yön ve mesafede kaydırır."""
    dlat = (mesafe_metre * math.cos(aci_rad)) / 111_320.0
    dlon = (mesafe_metre * math.sin(aci_rad)) / (111_320.0 * math.cos(math.radians(konum[0])))
    return (konum[0] + dlat, konum[1] + dlon)


# ──────────────────────────────────────────────────────────────────────────
def _cikis_gruplari() -> tuple[list[str], dict[str, list[str]]]:
    """(vardiya grupları, grup → saate göre sıralı çıkış kodları).

    ⚠️ Gruplar ALFABETİK değil, KRONOLOJİK sıralanır — grubun GELİŞ saatine
    göre. Alfabetik sıralama iki vardiyalı senaryoda "gece" < "gunduz" verdiği için
    gece vardiyası "ilk vardiya" sayılıyor, yönetici ve beyaz yaka gece
    çıkışlarına atanıyordu. Sonuç: C17 (kıyas için kullanılan referans
    sefer) SIFIR kişi alıyor, gece vardiyası gündüzden kalabalık çıkıyordu.
    """
    cikislar = [v for v in C.VARDIYALAR if v.yon == "donus"]
    if not cikislar:
        raise ValueError("senaryoda hiç çıkış seferi yok")

    # grubun sırası = o grubun GELİŞ saati (yoksa ilk çıkış saati)
    def _sira(g: str) -> int:
        gel = [v.saat_dk for v in C.VARDIYALAR if v.yon == "gelis" and v.vardiya_grubu == g]
        if gel:
            return min(gel)
        return min(v.saat_dk for v in cikislar if v.vardiya_grubu == g)

    gruplar = sorted({v.vardiya_grubu for v in cikislar}, key=_sira)
    harita = {
        g: [
            v.kod
            for v in sorted((x for x in cikislar if x.vardiya_grubu == g), key=lambda x: x.saat_dk)
        ]
        for g in gruplar
    }
    return gruplar, harita


def _cikis_sec(seg: str, rng) -> str:
    """Segmente göre çıkış seferi seçer — KAÇ VARDİYA OLURSA OLSUN.

    Neden yeniden yazıldı (30.07.2026, Bursa testi):
        Önceki sürüm yalnızca İKİ grup (gündüz/gece) tanıyordu. Üç vardiyalı
        bir senaryoda 3. vardiya SIFIR kişi alıyordu — yani araç genelleşmiş
        görünüyordu ama üç vardiyalı bir tesiste demo üretilemiyordu.
        Bursa OSB senaryosu bunu açığa çıkardı: V3G/V3C = 0 kişi.

    Kural (herhangi bir grup sayısı için):
        • yönetici    → İLK grubun en erken çıkışı (yöneticiler gündüz, erken)
        • beyaz yaka  → İLK grubun ortadaki çıkışı
        • üretim      → gruplara EŞİT dağıtılır; grup içinde erken/geç ayrımı
    """
    gruplar, harita = _cikis_gruplari()
    ilk = gruplar[0]  # kronolojik olarak ilk vardiya

    def _erken_indeks(kodlar: list[str]) -> int:
        """Üretim/beyaz yakanın 'erken çıkış' dalgası.

        3+ çıkışlı bir grupta ilk dalga YÖNETİCİLERE aittir (iki vardiyalı fabrika
        senaryosunda 15:00). Üretimi oraya koymak yanlış olur; erken çıkış ikinci dalgadır
        (17:00). 2 çıkışlı grupta ise erken = ilk dalga.
        """
        return 1 if len(kodlar) >= 3 else 0

    if seg == "yonetici":
        return harita[ilk][0]
    if seg == "beyaz_yaka":
        return harita[ilk][_erken_indeks(harita[ilk])]

    # üretim: vardiya gruplarına eşit dağıt
    grup = rng.choice(gruplar)
    kodlar = harita[grup]
    if len(kodlar) == 1:
        return kodlar[0]
    erken = C.URETIM_ERKEN_CIKIS_ORANI if grup == ilk else C.GECE_ERKEN_CIKIS_ORANI
    return kodlar[_erken_indeks(kodlar)] if rng.random() < erken else kodlar[-1]


def yolcu_uret(adet: int = 120, tohum: int | None = None) -> list[Yolcu]:
    """Bölge ağırlıklarına göre sentetik yolcu üretir."""
    rng = random.Random(C.RASTGELE_TOHUM if tohum is None else tohum)

    agirliklar = [b.agirlik for b in C.BOLGELER]
    toplam = sum(agirliklar)
    agirliklar = [a / toplam for a in agirliklar]

    yolcular: list[Yolcu] = []
    for i in range(adet):
        bolge = rng.choices(C.BOLGELER, weights=agirliklar, k=1)[0]

        # ev konumu: bölge merkezi etrafında normal dağılım
        r = abs(rng.gauss(0, bolge.yayilim_km * 1000 / 2))
        ev = _kaydir(bolge.merkez, r, rng.uniform(0, 2 * math.pi))

        # mevcut buluşma noktası: evin yakınında, ikili anlaşmayla belirlenmiş
        yurume = rng.uniform(*C.MEVCUT_YURUME_ARALIGI_M)
        nokta = _kaydir(ev, yurume, rng.uniform(0, 2 * math.pi))

        # segment → çıkış dalgası (kaç vardiya olursa olsun çalışır)
        seg = rng.choices(list(C.SEGMENTLER), weights=list(C.SEGMENTLER.values()), k=1)[0]
        cikis = _cikis_sec(seg, rng)
        # Vardiya grubu, kullanılan ÇIKIŞ seferinden türer — böylece
        # tek vardiyalı senaryolarda da doğru çalışır (grup adı ne olursa olsun).
        vardiya = next(v.vardiya_grubu for v in C.VARDIYALAR if v.kod == cikis)

        yolcular.append(
            Yolcu(
                kod=f"P{i + 1:03d}",
                bolge=bolge.ad,
                ev=(round(ev[0], 6), round(ev[1], 6)),
                mevcut_nokta=(round(nokta[0], 6), round(nokta[1], 6)),
                segment=seg,
                vardiya=vardiya,
                cikis=cikis,
            )
        )
    return yolcular


# ──────────────────────────────────────────────────────────────────────────
def kaydet(yolcular: list[Yolcu], yol: Path) -> None:
    yol.parent.mkdir(parents=True, exist_ok=True)
    veri = [asdict(y) for y in yolcular]
    yol.write_text(json.dumps(veri, ensure_ascii=False, indent=2), encoding="utf-8")


def yukle(yol: Path) -> list[Yolcu]:
    veri = json.loads(yol.read_text(encoding="utf-8"))
    out = []
    for d in veri:
        d["ev"] = tuple(d["ev"])
        d["mevcut_nokta"] = tuple(d["mevcut_nokta"])
        out.append(Yolcu(**d))
    return out


def aktif_yolcular(yolcular: list[Yolcu], vardiya: str, hafta: int = 1) -> list[Yolcu]:
    """Bir seferi kullanan yolcular.

    Geliş TEK DALGA: herkes kullanır (mesai 06:55, servis 06:45'te tesiste).
    Çıkışlar role göre ayrışır: 15:00 yönetici, 17:00 beyaz yaka + mesaiye
    kalmayanlar, 19:00 mesaiye kalanlar.
    """
    v = next(x for x in C.VARDIYALAR if x.kod == vardiya)
    if v.yon == "gelis":
        # geliş tek dalga: o vardiyanın TAMAMI aynı anda geliyor
        return [y for y in yolcular if y.aktif and y.vardiya == v.vardiya_grubu]
    return [y for y in yolcular if y.aktif and y.cikis == vardiya]

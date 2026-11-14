"""Senaryo tanımı — aracı şirkete özel olmaktan çıkarır.

Neden bu modül var:
    İlk sürümde tesis konumu, vardiya saatleri, filo ve maliyet modeli
    `config.py` içine gömülüydü. Her yeni saha bilgisi geldiğinde
    (çalışan sayısı 300→500, filo tipi, araç sahipliği…) kodu değiştirmek
    gerekti ve önceki sonuçlar geçersizleşti.

    Artık bunların tamamı bir JSON senaryo dosyasında. Araç, başka bir
    şirkette de aynı kodla çalışıyor — yalnızca senaryo dosyası değişiyor.

⭐ EN KRİTİK PARAMETRE: `arac_sahipligi`

    "ozel"    — araçlar gün boyu yalnızca bize ait (öz filo veya
                tam gün kiralama). Sabah seferini yapan araç akşam
                seferini de yapabilir; aradaki 10 saat bizim.

    "paylasimli" — araçlar taşeronun; gün içinde başka müşterilere de
                gidiyor. Uzun boşluklarda araç bizde DEĞİL. Zincir ancak
                `azami_bosluk_dk` kadar boşlukla kurulabilir.

    Bu ayrım filo hesabını kökten değiştirir. Ölçtük: tipik bir iki
    vardiyalı fabrikada araçlar günde ~50 saat iş yapıp ~179 saat
    bekliyor (araç başına 10,5 saat). Hiçbir taşeron aracı o kadar
    bekletmez — dolayısıyla "özel" varsayımıyla kurulan zincirler
    gerçek dışıdır.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class SeferTanimi:
    kod: str
    ad: str
    yon: str  # "gelis" | "donus"
    saat: str  # gelis = tesiste olunacak saat; donus = kalkış
    grup: str = "tek"  # vardiya grubu (gunduz/gece/tek…)
    segment: str = "hepsi"  # bu seferi kimler kullanıyor

    @property
    def saat_dk(self) -> int:
        s, d = self.saat.split(":")
        return int(s) * 60 + int(d)


@dataclass
class AracTanimi:
    kod: str
    ad: str
    kapasite: int
    adet: int
    gunluk_sabit_tl: float = 0.0
    km_basi_tl: float = 0.0
    sefer_basi_tl: float = 0.0  # sefer bazlı sözleşmeler için


@dataclass
class Senaryo:
    ad: str
    tesis_adi: str
    tesis_konum: tuple[float, float]

    seferler: list[SeferTanimi]
    filo: list[AracTanimi]

    # ── sözleşme ve sahiplik
    maliyet_modeli: str = "arac_basi"  # arac_basi | km_basi | sefer_basi | karma
    arac_sahipligi: str = "paylasimli"  # ozel | paylasimli
    azami_bosluk_dk: int = 120  # paylaşımlıda araç bizi ne kadar bekler
    saha_filo_adedi: int | None = None  # karşılaştırma için gözlenen filo

    # ── kısıtlar
    maks_yolculuk_dk: int = 75
    maks_yurume_m: int = 300
    maks_ek_yurume_m: int = 250
    gecis_payi_dk: int = 10
    bos_donus_dk: int = 20
    durak_sabit_sn: int = 30
    yolcu_basina_sn: int = 6

    # ── zincirleme
    #    BOŞ BIRAKILABİLİR: saatlerden otomatik türetilir (cakismalari_turet).
    #    Elle verilirse saha bilgisi kazanır.
    cakisma_ciftleri: list[tuple[str, str]] = field(default_factory=list)

    # ── coğrafya ve trafik — şehre/sahaya özgü olan son parçalar
    #    bolgeler: yalnızca SENTETİK yolcu üretimi için. Gerçek sahada
    #    durak listesi `saha.py` ile GPS izinden gelir; bu alan boş kalır.
    #      [{"ad": "...", "merkez": [lat, lon], "yayilim_km": 2.0, "agirlik": 0.2}]
    bolgeler: list[dict] = field(default_factory=list)
    #    trafik_katsayi: saat (str) -> yavaşlama çarpanı. İstanbul profili
    #    başka şehirde geçerli değil. Kalibrasyon `kalibrasyon.py` ile yapılır.
    trafik_katsayi: dict[str, float] = field(default_factory=dict)
    serbest_hiz_kmh: float | None = None
    dolambac_katsayisi: float | None = None

    # ── şoförün yerel bilgisi (bkz. saha_kisitlari.py)
    #    Faz 0'da şoförle konuşurken doldurulur. Boşken model, sahada
    #    yürümeyen rota üretebilir.
    saha_kisitlari: list[dict] = field(default_factory=list)

    # ── serbest notlar (varsayım kaydı)
    notlar: dict = field(default_factory=dict)

    # ── türetilenler ───────────────────────────────────────────────
    @property
    def etkin_azami_bosluk(self) -> int:
        """Zincirde iki görev arasında kabul edilebilir azami boşluk."""
        return 24 * 60 if self.arac_sahipligi == "ozel" else self.azami_bosluk_dk

    def sefer(self, kod: str) -> SeferTanimi:
        return next(s for s in self.seferler if s.kod == kod)

    def kapasiteler(self) -> list[int]:
        return [t.kapasite for t in self.filo for _ in range(t.adet)]

    def toplam_koltuk(self) -> int:
        return sum(t.kapasite * t.adet for t in self.filo)

    def toplam_arac(self) -> int:
        return sum(t.adet for t in self.filo)

    # ── kalıcılık ──────────────────────────────────────────────────
    def kaydet(self, yol: Path) -> None:
        yol.parent.mkdir(parents=True, exist_ok=True)
        d = asdict(self)
        d["tesis_konum"] = list(self.tesis_konum)
        d["cakisma_ciftleri"] = [list(x) for x in self.cakisma_ciftleri]
        yol.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


class SenaryoHatasi(ValueError):
    """Senaryo dosyası okunamıyor ya da tutarsız — mesajı kullanıcıya gösterilebilir."""


SAAT_KALIBI = re.compile(r"([01]?\d|2[0-3]):[0-5]\d")


def yukle(yol: Path) -> Senaryo:
    """Senaryo dosyasını okur ve yapısını DOĞRULAR.

    Bozuk bir dosya eskiden çok sonra, çözümün ortasında ham bir `KeyError`
    ya da `StopIteration` olarak ortaya çıkıyordu. Yeni bir sahaya uyarlayan
    kişi neyi yanlış yazdığını buradan, dosya adıyla birlikte öğrenmeli.
    """
    yol = Path(yol)
    try:
        d = json.loads(yol.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SenaryoHatasi(f"{yol.name}: okunamadı ({e})") from e
    if not isinstance(d, dict):
        raise SenaryoHatasi(f"{yol.name}: en üstte bir nesne bekleniyor")
    try:
        d["tesis_konum"] = tuple(float(x) for x in d["tesis_konum"])
        d["seferler"] = [SeferTanimi(**s) for s in d["seferler"]]
        d["filo"] = [AracTanimi(**a) for a in d["filo"]]
        d["cakisma_ciftleri"] = [tuple(x) for x in d.get("cakisma_ciftleri", [])]
        s = Senaryo(**d)
    except (KeyError, TypeError, ValueError) as e:
        raise SenaryoHatasi(f"{yol.name}: eksik ya da hatalı alan ({e})") from e

    sorunlar = _yapi_sorunlari(s)
    if sorunlar:
        raise SenaryoHatasi(f"{yol.name}: " + "; ".join(sorunlar))
    s.kod = yol.stem  # dosya adı — veri ve yol kaydı bununla bulunur
    return s


def _yapi_sorunlari(s: Senaryo) -> list[str]:
    """Çözümü İMKÂNSIZ kılan yapı hataları (uyarı değil, hata)."""
    out: list[str] = []
    if len(s.tesis_konum) != 2 or not (
        -90 <= s.tesis_konum[0] <= 90 and -180 <= s.tesis_konum[1] <= 180
    ):
        out.append("tesis_konum [enlem, boylam] olmalı")
    if not s.seferler:
        out.append("hiç sefer tanımlanmamış")
    if not s.filo:
        out.append("filo boş")
    kodlar = [x.kod for x in s.seferler]
    if len(kodlar) != len(set(kodlar)):
        out.append("sefer kodları tekil olmalı")
    for x in s.seferler:
        if x.yon not in ("gelis", "donus"):
            out.append(f"{x.kod}: yon 'gelis' ya da 'donus' olmalı")
        if not SAAT_KALIBI.fullmatch(str(x.saat)):
            out.append(f"{x.kod}: saat SS:DD biçiminde olmalı")
    tipler = [a.kod for a in s.filo]
    if len(tipler) != len(set(tipler)):
        out.append("araç tipi kodları tekil olmalı")
    for a in s.filo:
        if a.kapasite <= 0 or a.adet < 0:
            out.append(f"{a.kod}: kapasite pozitif, adet negatif olmayan sayı olmalı")
    if s.filo and sum(a.adet for a in s.filo) <= 0:
        out.append("filoda hiç araç yok")
    if s.maks_yolculuk_dk <= 0:
        out.append("maks_yolculuk_dk pozitif olmalı")
    return out


def varsayilan_bolgeler(
    tesis: tuple[float, float], adet: int = 7, yaricap_km: float = 11.0
) -> list[dict]:
    """Tesis etrafına halka biçiminde varsayılan yerleşim bölgeleri üretir.

    Neden gerekli — genelleştirmenin son tuzağı:
        `bolgeler` boş bırakılınca kod, config'teki İSTANBUL ilçelerini
        kullanmaya devam ediyordu. Tesis Gebze'de olsa bile yolcular
        Beylikdüzü'nde üretiliyor, aradaki 110 km yüzünden hiçbir rota
        süre kısıtına sığmıyor ve model sessizce ÇÖZÜMSÜZ kalıyordu.

    Artık bölge tanımı zorunlu değil: verilmezse tesisin çevresine makul
    bir dağılım kuruluyor. Gerçek sahada bu alan yine de doldurulmalı —
    ama demo her senaryoda çalışıyor.
    """
    import math

    out: list[dict] = []
    for i in range(adet):
        aci = 2 * math.pi * i / adet
        # merkeze yakın bir bölge + çevrede halka
        r_km = 1.5 if i == 0 else yaricap_km * (0.45 + 0.55 * ((i % 3) + 1) / 3)
        dlat = (r_km / 111.32) * math.cos(aci)
        dlon = (r_km / (111.32 * math.cos(math.radians(tesis[0])))) * math.sin(aci)
        out.append(
            {
                "ad": "Merkez" if i == 0 else f"Bölge-{i}",
                "merkez": [round(tesis[0] + dlat, 6), round(tesis[1] + dlon, 6)],
                "yayilim_km": 1.4 if i == 0 else 2.0,
                "agirlik": 0.24 if i == 0 else round(0.76 / max(adet - 1, 1), 3),
            }
        )
    return out


def cakismalari_turet(s: Senaryo) -> list[tuple[str, str, int]]:
    """Devir çiftlerini SAATLERDEN otomatik çıkarır.

    Neden gerekli — genelleştirmenin asıl engeli buydu:
        `cakisma_ciftleri` elle yazılıyordu. İki vardiyalı fabrika için ("GG"→"C07",
        "NG"→"C19") biz bulduk; ama aracı başka bir sahaya uyarlayan kişinin
        hangi seferlerin zincirlenebileceğini kendi çıkarması gerekiyordu.
        Üç vardiyalı bir tesiste bu altı çift demek ve elle yazmak hataya
        açık. Artık saatlerden türetiliyor: senaryo dosyasına yalnızca
        seferleri yazmak yeterli.

    Kural: bir araç bir GELİŞ seferini tesiste bitirdikten sonra, aradan
    en az `gecis_payi_dk` geçmişse ve boşluk `etkin_azami_bosluk` içindeyse
    bir ÇIKIŞ seferini devralabilir. Her gelişe EN YAKIN uygun çıkış
    eşlenir — en verimli devir odur.

    Gece yarısını aşan saatler için 24 saat sarması uygulanır (05:00 çıkışı,
    önceki günün 18:45 gelişinin devamı olabilir).

    Dönüş: (getiren_gelis, devralan_cikis, boşluk_dk) listesi.

    ⚠️ Bu yalnızca RAPORLAMA için "öne çıkan" çiftleri verir. Günlük filonun
    KESİN cevabı `cizelge.py`'dan gelir (minimum yol örtmesi) — o, elle
    verilmiş hiçbir çifte ihtiyaç duymaz.
    """
    gelisler = [x for x in s.seferler if x.yon == "gelis"]
    cikislar = [x for x in s.seferler if x.yon == "donus"]
    tavan = s.etkin_azami_bosluk

    ciftler: list[tuple[str, str, int]] = []
    kullanilan: set[str] = set()
    # gelişleri saate göre gez; her birine en yakın serbest çıkışı ver
    for g in sorted(gelisler, key=lambda x: x.saat_dk):
        adaylar = []
        for c in cikislar:
            if c.kod in kullanilan:
                continue
            bosluk = c.saat_dk - g.saat_dk
            if bosluk < 0:
                bosluk += 24 * 60  # gece yarısı sarması
            if s.gecis_payi_dk <= bosluk <= tavan:
                adaylar.append((bosluk, c.kod))
        if adaylar:
            bosluk, kod = min(adaylar)
            ciftler.append((g.kod, kod, bosluk))
            kullanilan.add(kod)
    return ciftler


def etkin_cakismalar(s: Senaryo) -> list[tuple[str, str]]:
    """Senaryoda elle verilmişse onu, yoksa türetileni kullanır.

    Elle verilen çiftler her zaman kazanır — saha bilgisi modelden üstündür.
    """
    if s.cakisma_ciftleri:
        return list(s.cakisma_ciftleri)
    return [(a, b) for a, b, _ in cakismalari_turet(s)]


def dogrula(s: Senaryo) -> list[str]:
    """Senaryoyu tutarlılık açısından kontrol eder; uyarı listesi döner."""
    uyarilar: list[str] = []

    if s.maliyet_modeli not in ("arac_basi", "km_basi", "sefer_basi", "karma"):
        uyarilar.append(f"bilinmeyen maliyet modeli: {s.maliyet_modeli}")
    if s.arac_sahipligi not in ("ozel", "paylasimli"):
        uyarilar.append(f"bilinmeyen araç sahipliği: {s.arac_sahipligi}")

    kodlar = {x.kod for x in s.seferler}
    for a, b in s.cakisma_ciftleri:
        if a not in kodlar or b not in kodlar:
            uyarilar.append(f"çakışma çiftinde tanımsız sefer: {a}→{b}")

    if not any(x.yon == "gelis" for x in s.seferler):
        uyarilar.append("hiç geliş seferi yok")

    if s.arac_sahipligi == "paylasimli" and s.maliyet_modeli == "arac_basi":
        uyarilar.append(
            "araçlar PAYLAŞIMLI ama maliyet ARAÇ BAŞI. Taşeron aracı gün boyu "
            "size ayırmıyorsa araç-gün üzerinden fiyatlaması beklenmez — "
            "sözleşme muhtemelen sefer veya km bazlıdır. Doğrulayın."
        )
    if s.arac_sahipligi == "ozel" and s.maliyet_modeli == "sefer_basi":
        uyarilar.append(
            "araçlar ÖZEL ama maliyet SEFER BAŞI. Aracı gün boyu tutuyorsanız "
            "sefer başı ödeme alışılmadıktır. Doğrulayın."
        )

    # Seçilen sözleşme modelinin ücreti 0 ise maliyet satırları sessizce 0 TL
    # görünür (çözücü ise araç-gün ücretine düşer). İlk sürüm bunu söylemiyordu.
    ucret_alanlari = {
        "arac_basi": ("gunluk_sabit_tl",),
        "km_basi": ("km_basi_tl",),
        "sefer_basi": ("sefer_basi_tl",),
        "karma": ("gunluk_sabit_tl", "km_basi_tl"),
    }.get(s.maliyet_modeli, ())
    for t in s.filo:
        if t.adet <= 0:
            continue
        sifir = [a for a in ucret_alanlari if (getattr(t, a, 0) or 0) <= 0]
        if sifir:
            uyarilar.append(
                f"{t.kod}: maliyet modeli {s.maliyet_modeli} ama {', '.join(sifir)} = 0 — "
                "günlük ve yıllık maliyet 0 TL görünür"
            )

    if s.saha_filo_adedi and s.toplam_arac() != s.saha_filo_adedi:
        uyarilar.append(
            f"senaryodaki filo {s.toplam_arac()} araç, mevcut filo olarak "
            f"belirtilen {s.saha_filo_adedi}"
        )
    return uyarilar

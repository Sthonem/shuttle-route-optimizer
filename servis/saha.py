"""Faz 0 — saha verisini modele akıtma.

Bu tür operasyonlarda çoğu zaman yazılı güzergâh yoktur; veri TALEP EDİLEMEZ, ÜRETİLMELİDİR:
servise binilip telefonla GPS izi kaydedilir.

Bu modül o izi alıp modele girecek hale getiriyor:

    GPX/CSV izi  →  duraklama tespiti  →  durak listesi + gerçek süreler
                                          ↓
                                    kalibrasyon.py

Neden GPS izi:
  • Gerçek durak koordinatları (tahmin değil, ölçüm)
  • Trafikli gerçek süreler — kalibrasyonun tek dayanağı
  • Kişisel veri yok: kaydedilen aracın rotası, kimsenin kimliği değil
  • Maliyet sıfır: ek yazılım, API veya cihaz gerekmiyor

⚠️ Gözlem öncesi İdari İşler ve şoför bilgilendirilmeli. Habersiz kayıt
   yapılmaz. Çalışanların yüzü/sesi kaydedilmez.
"""

from __future__ import annotations

import csv
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .model import mesafe_m


@dataclass
class IzNoktasi:
    lat: float
    lon: float
    zaman: datetime

    @property
    def dk(self) -> int:
        return self.zaman.hour * 60 + self.zaman.minute


@dataclass
class DurakGozlem:
    sira: int
    lat: float
    lon: float
    varis: datetime
    ayrilis: datetime
    binen: int | None = None  # sahada elle doldurulur
    not_: str = ""

    @property
    def bekleme_sn(self) -> float:
        return (self.ayrilis - self.varis).total_seconds()


@dataclass
class SeferGozlem:
    """Bir aracın tek seferinin saha kaydı."""

    etiket: str
    duraklar: list[DurakGozlem] = field(default_factory=list)
    baslangic: datetime | None = None
    bitis: datetime | None = None
    toplam_km: float = 0.0
    nokta_sayisi: int = 0

    @property
    def sure_dk(self) -> float:
        if not (self.baslangic and self.bitis):
            return 0.0
        return (self.bitis - self.baslangic).total_seconds() / 60.0

    @property
    def hareket_dk(self) -> float:
        """Duraklama süreleri hariç, fiilen yolda geçen süre."""
        return self.sure_dk - sum(d.bekleme_sn for d in self.duraklar) / 60.0

    @property
    def ort_hiz_kmh(self) -> float:
        h = self.hareket_dk / 60.0
        return self.toplam_km / h if h > 0 else 0.0


# ──────────────────────────────────────────────────────────────────────────
# Okuma
# ──────────────────────────────────────────────────────────────────────────
def gpx_oku(yol: Path) -> list[IzNoktasi]:
    """GPX dosyasından iz noktalarını okur (stdlib, ek bağımlılık yok)."""
    kok = ET.parse(yol).getroot()
    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    noktalar: list[IzNoktasi] = []
    for trkpt in kok.iterfind(".//g:trkpt", ns):
        t = trkpt.find("g:time", ns)
        if t is None or t.text is None:
            continue
        zaman = datetime.fromisoformat(t.text.replace("Z", "+00:00")).replace(tzinfo=None)
        noktalar.append(IzNoktasi(float(trkpt.get("lat")), float(trkpt.get("lon")), zaman))
    return sorted(noktalar, key=lambda p: p.zaman)


def csv_oku(yol: Path) -> list[IzNoktasi]:
    """Basit CSV: lat,lon,zaman (ISO 8601). Telefon uygulamaları çoğu kez üretir."""
    noktalar: list[IzNoktasi] = []
    with open(yol, encoding="utf-8") as f:
        for satir in csv.DictReader(f):
            zaman = datetime.fromisoformat(satir["zaman"].replace("Z", "+00:00"))
            noktalar.append(
                IzNoktasi(float(satir["lat"]), float(satir["lon"]), zaman.replace(tzinfo=None))
            )
    return sorted(noktalar, key=lambda p: p.zaman)


def iz_oku(yol: Path) -> list[IzNoktasi]:
    return gpx_oku(yol) if yol.suffix.lower() == ".gpx" else csv_oku(yol)


# ──────────────────────────────────────────────────────────────────────────
# Duraklama tespiti
# ──────────────────────────────────────────────────────────────────────────
def duraklari_cikar(
    iz: list[IzNoktasi],
    asgari_bekleme_sn: int = 20,
    yaricap_m: float = 35.0,
) -> list[DurakGozlem]:
    """İzden duraklamaları çıkarır.

    Yöntem: araç `yaricap_m` içinde `asgari_bekleme_sn` süreyle kalıyorsa
    orada durmuştur. Kırmızı ışık ve trafik duraklamalarını elemek için
    varsayılan eşik 20 saniye — sahada gözlem notuyla ayıklanır.

    ⚠️ Bu OTOMATİK bir tespit. Çıkan liste sahadaki nota göre gözden
    geçirilmeli: ışıkta bekleme durak sayılmamalı, yolcu binmeyen
    duraklama silinmelidir.
    """
    if not iz:
        return []

    duraklar: list[DurakGozlem] = []
    i, n = 0, len(iz)
    while i < n:
        j = i + 1
        while j < n and mesafe_m((iz[i].lat, iz[i].lon), (iz[j].lat, iz[j].lon)) <= yaricap_m:
            j += 1
        sure = (iz[j - 1].zaman - iz[i].zaman).total_seconds()
        if sure >= asgari_bekleme_sn and j - i > 1:
            grup = iz[i:j]
            duraklar.append(
                DurakGozlem(
                    sira=len(duraklar) + 1,
                    lat=sum(p.lat for p in grup) / len(grup),
                    lon=sum(p.lon for p in grup) / len(grup),
                    varis=grup[0].zaman,
                    ayrilis=grup[-1].zaman,
                )
            )
            i = j
        else:
            i += 1
    return duraklar


def iz_uzunlugu_km(iz: list[IzNoktasi]) -> float:
    return (
        sum(mesafe_m((a.lat, a.lon), (b.lat, b.lon)) for a, b in zip(iz, iz[1:], strict=False))
        / 1000.0
    )


def sefer_cozumle(yol: Path, etiket: str = "", **kw) -> SeferGozlem:
    """Bir iz dosyasını okuyup sefer gözlemine çevirir."""
    iz = iz_oku(yol)
    if not iz:
        raise ValueError(f"iz boş: {yol}")
    return SeferGozlem(
        etiket=etiket or yol.stem,
        duraklar=duraklari_cikar(iz, **kw),
        baslangic=iz[0].zaman,
        bitis=iz[-1].zaman,
        toplam_km=iz_uzunlugu_km(iz),
        nokta_sayisi=len(iz),
    )


# ──────────────────────────────────────────────────────────────────────────
# Dışa aktarma — modele girecek biçim
# ──────────────────────────────────────────────────────────────────────────
def duraklari_csv_yaz(gozlem: SeferGozlem, yol: Path) -> Path:
    """Sahada elle tamamlanacak durak listesi.

    'binen' sütunu boş bırakılır — GPS kaç kişi bindiğini bilemez,
    bunu gözlemci sayar.
    """
    yol.parent.mkdir(parents=True, exist_ok=True)
    with open(yol, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["sira", "lat", "lon", "varis", "ayrilis", "bekleme_sn", "binen", "not"])
        for d in gozlem.duraklar:
            w.writerow(
                [
                    d.sira,
                    f"{d.lat:.6f}",
                    f"{d.lon:.6f}",
                    d.varis.strftime("%H:%M:%S"),
                    d.ayrilis.strftime("%H:%M:%S"),
                    int(d.bekleme_sn),
                    d.binen if d.binen is not None else "",
                    d.not_,
                ]
            )
    return yol


# ──────────────────────────────────────────────────────────────────────────
# Sentetik iz üretimi — boru hattını sahaya gitmeden test etmek için
# ──────────────────────────────────────────────────────────────────────────
def ornek_iz_uret(
    duraklar: list[tuple[float, float]],
    baslangic: datetime,
    yol: Path,
    duraklama_sn: int = 45,
    hiz_kmh: float = 28.0,
    ornekleme_sn: int = 5,
) -> Path:
    """Verilen durak dizisinden gerçekçi bir GPX izi üretir.

    Amaç: saha verisi gelmeden ÖNCE boru hattının çalıştığını görmek.
    Gerçek izin yerini tutmaz — yalnızca aktarım ve kalibrasyon
    kodunu sınamak içindir.
    """
    noktalar: list[IzNoktasi] = []
    t = baslangic
    for k, (lat, lon) in enumerate(duraklar):
        if k > 0:
            onceki = duraklar[k - 1]
            d_km = mesafe_m(onceki, (lat, lon)) / 1000.0
            sure_sn = max(int(d_km / hiz_kmh * 3600), ornekleme_sn)
            adim = max(sure_sn // ornekleme_sn, 1)
            for i in range(1, adim + 1):
                o = i / adim
                noktalar.append(
                    IzNoktasi(
                        onceki[0] + (lat - onceki[0]) * o,
                        onceki[1] + (lon - onceki[1]) * o,
                        t + timedelta(seconds=int(sure_sn * o)),
                    )
                )
            t += timedelta(seconds=sure_sn)
        # durakta bekleme
        for i in range(0, duraklama_sn + 1, ornekleme_sn):
            noktalar.append(IzNoktasi(lat, lon, t + timedelta(seconds=i)))
        t += timedelta(seconds=duraklama_sn)

    gpx = ET.Element("gpx", version="1.1", xmlns="http://www.topografix.com/GPX/1/1")
    trk = ET.SubElement(gpx, "trk")
    ET.SubElement(trk, "name").text = yol.stem
    seg = ET.SubElement(trk, "trkseg")
    for p in noktalar:
        pt = ET.SubElement(seg, "trkpt", lat=f"{p.lat:.6f}", lon=f"{p.lon:.6f}")
        ET.SubElement(pt, "time").text = p.zaman.strftime("%Y-%m-%dT%H:%M:%SZ")

    yol.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(gpx).write(yol, encoding="utf-8", xml_declaration=True)
    return yol

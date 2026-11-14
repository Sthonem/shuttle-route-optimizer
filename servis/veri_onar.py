"""Denize düşen noktaları onarır.

╔══════════════════════════════════════════════════════════════════════════╗
║  NEDEN BU MODÜL VAR                                                      ║
║                                                                          ║
║  Sentetik üretici, çalışan konumlarını ilçe merkezleri etrafına Gauss     ║
║  dağılımıyla serpiyor. Beylikdüzü, Avcılar, Büyükçekmece ve              ║
║  Küçükçekmece kıyı ilçeleri olduğu için noktaların bir kısmı DENİZE      ║
║  veya GÖLE düşüyor.                                                      ║
║                                                                          ║
║  Sonuç haritada doğrudan görünüyor: rota suyun ortasındaki bir durağa    ║
║  uğruyor. Üstelik OSRM böyle bir noktayı sessizce kıyıdaki rastgele bir  ║
║  yola çekiyor, dolayısıyla mesafe ve süre de bozuluyor.                  ║
║                                                                          ║
║  ⚠️ ÇÖZÜM "en yakın yola yapıştırmak" DEĞİLDİR. 1 km açıktaki bir nokta  ║
║     kıyıya çekilirse ilçe dağılımı bozulur ve bütün duraklar sahil       ║
║     şeridinde toplanır. Doğru çözüm noktayı KENDİ İLÇESİNDE yeniden      ║
║     örneklemektir.                                                       ║
╚══════════════════════════════════════════════════════════════════════════╝

Kullanım:
    python cli.py veri-onar --senaryo iki_vardiya_fabrika
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from . import config as C
from .model import Yolcu, _kaydir

# Bir noktanın "karada" sayılması için yola azami uzaklığı.
# 150 m: şehir içinde her bina bu mesafede bir yola sahiptir; daha büyük
# değerler denizdeki noktaları kabul etmeye başlar.
KARA_ESIGI_M = 150.0
AZAMI_DENEME = 40


@dataclass
class OnarimSonucu:
    toplam: int = 0
    onarilan: int = 0
    oturtulan: int = 0
    basarisiz: int = 0
    en_kotu_once_m: float = 0.0
    en_kotu_sonra_m: float = 0.0

    def ozet(self) -> str:
        return (
            f"{self.toplam} yolcu · {self.onarilan} yeniden konumlandırıldı · "
            f"{self.oturtulan} yola oturtuldu · {self.basarisiz} onarılamadı · "
            f"en uzak {self.en_kotu_once_m:.0f} m → {self.en_kotu_sonra_m:.0f} m"
        )


def _bolge(ad: str):
    for b in C.BOLGELER:
        if b.ad == ad:
            return b
    return None


def _uzaklik(model, nokta) -> float:
    """Noktanın en yakın yola uzaklığı; ölçülemezse 0 (kara varsayılır)."""
    try:
        _, uz = model.yakin_yol(nokta)
        return uz
    except Exception:
        return 0.0


def _toplu_uzaklik(model, noktalar) -> list[float] | None:
    """Birçok noktanın yola uzaklığını TEK sorguyla öğrenir (model destekliyorsa).

    Canlı bir sunucuda aday başına bir istek, onarılacak her nokta için 40
    isteğe kadar çıkıyordu; toplu sorgu bunu bire indirir. Desteklemeyen
    modellerde None döner ve adaylar tek tek sorulur — seçilen aday aynıdır.
    """
    toplu = getattr(model, "yakin_yol_toplu", None)
    if toplu is None:
        return None
    try:
        return [uz for _, uz in toplu(noktalar)]
    except Exception:
        return None


def onar(
    yolcular: list[Yolcu], model, esik_m: float = KARA_ESIGI_M, tohum: int = 11
) -> OnarimSonucu:
    """Denize düşen noktaları kendi ilçesinde yeniden örnekler.

    Sıra:
      1. Nokta yola `esik_m`'den yakınsa dokunulmaz.
      2. Değilse ilçe merkezinin etrafında yeni bir nokta denenir; karada
         olan ilk aday kabul edilir.
      3. Hiçbir aday tutmazsa nokta en yakın yola OTURTULUR (son çare).

    `ev` ve `mevcut_nokta` birlikte taşınır: ikisi arasındaki bağıl konum
    korunur, böylece çalışanın "bugünkü yürüme mesafesi" bozulmaz.
    """
    if not hasattr(model, "yakin_yol"):
        return OnarimSonucu(toplam=len(yolcular))

    rng = random.Random(tohum)
    s = OnarimSonucu(toplam=len(yolcular))

    for y in yolcular:
        uz = _uzaklik(model, y.mevcut_nokta)
        s.en_kotu_once_m = max(s.en_kotu_once_m, uz)
        if uz <= esik_m:
            s.en_kotu_sonra_m = max(s.en_kotu_sonra_m, uz)
            continue

        b = _bolge(y.bolge)
        # çalışanın evi ile buluşma noktası arasındaki bağıl konumu koru
        d_lat = y.mevcut_nokta[0] - y.ev[0]
        d_lon = y.mevcut_nokta[1] - y.ev[1]

        yerlesti = False
        if b is not None:
            # Adayların hepsi ÖNCE üretilir (rastgele sayı tüketimi sabit
            # kalsın: sonuç, modelin toplu sorguyu destekleyip desteklemediğine
            # bağlı olmasın), sonra sırayla denenir; ilk karada olan kabul edilir.
            adaylar = []
            for _ in range(AZAMI_DENEME):
                aday_ev = _kaydir(
                    b.merkez, abs(rng.gauss(0, b.yayilim_km * 450)), rng.uniform(0, 2 * math.pi)
                )
                adaylar.append((aday_ev, (aday_ev[0] + d_lat, aday_ev[1] + d_lon)))
            uzakliklar = _toplu_uzaklik(model, [n for _, n in adaylar])
            for i, (aday_ev, aday_nokta) in enumerate(adaylar):
                u2 = uzakliklar[i] if uzakliklar is not None else _uzaklik(model, aday_nokta)
                if u2 <= esik_m:
                    y.ev = (round(aday_ev[0], 6), round(aday_ev[1], 6))
                    y.mevcut_nokta = (round(aday_nokta[0], 6), round(aday_nokta[1], 6))
                    s.onarilan += 1
                    s.en_kotu_sonra_m = max(s.en_kotu_sonra_m, u2)
                    yerlesti = True
                    break

        if not yerlesti:
            # son çare: yola oturt (ilçe dağılımı hafif bozulur ama nokta
            # en azından suda kalmaz)
            try:
                nokta, u2 = model.yakin_yol(y.mevcut_nokta)
                kay = (nokta[0] - y.mevcut_nokta[0], nokta[1] - y.mevcut_nokta[1])
                y.mevcut_nokta = (round(nokta[0], 6), round(nokta[1], 6))
                y.ev = (round(y.ev[0] + kay[0], 6), round(y.ev[1] + kay[1], 6))
                s.oturtulan += 1
                s.en_kotu_sonra_m = max(s.en_kotu_sonra_m, _uzaklik(model, y.mevcut_nokta))
            except Exception:
                s.basarisiz += 1
    return s


def denetle(yolcular: list[Yolcu], model, esik_m: float = KARA_ESIGI_M) -> list[tuple[str, float]]:
    """Eşiği aşan noktaları (kod, uzaklık) olarak listeler — onarmadan."""
    if not hasattr(model, "yakin_yol"):
        return []
    out = []
    for y in yolcular:
        uz = _uzaklik(model, y.mevcut_nokta)
        if uz > esik_m:
            out.append((y.kod, uz))
    return sorted(out, key=lambda x: -x[1])

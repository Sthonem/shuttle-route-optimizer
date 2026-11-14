"""Algoritma zincirinin 1. halkası — coğrafi kümeleme (sweep).

Neden gerekli:
    OR-Tools'u ham haliyle bırakınca, kısa sürede bulduğu çözümde farklı
    ilçelerin durakları aynı araca karışabiliyor ve rota haritada "saçma"
    görünüyor. Bu bir görsel kusur değil; birbirini kesen rotalar genelde
    gerçekten daha pahalıdır.

Zincir:
    1) SWEEP        — tesis etrafında kutup açısına göre sırala, kapasiteye
                      göre bitişik dilimlere böl (Gillett & Miller, 1974)
    2) TSP          — her dilim içinde sıralamayı çöz            [solver.py]
    3) OR-TOOLS GLS — bu çözümü BAŞLANGIÇ alıp global iyileştir  [solver.py]

Sweep'in ürettiği rotalar "pasta dilimi" gibi olur: kesişmez, ilçeler
karışmaz, sürücüye ve İdari İşler'e anlatılabilir. GLS bunu bozmadan
iyileştirir, çünkü iyi bir başlangıçtan başlar.
"""

from __future__ import annotations

import math

from .model import Durak


def _aci(tesis: tuple[float, float], nokta: tuple[float, float]) -> float:
    """Tesise göre kutup açısı (radyan)."""
    dlat = nokta[0] - tesis[0]
    dlon = (nokta[1] - tesis[1]) * math.cos(math.radians(tesis[0]))
    return math.atan2(dlat, dlon) % (2 * math.pi)


def _uzaklik(tesis: tuple[float, float], nokta: tuple[float, float]) -> float:
    dlat = nokta[0] - tesis[0]
    dlon = (nokta[1] - tesis[1]) * math.cos(math.radians(tesis[0]))
    return math.hypot(dlat, dlon)


def sweep_k(
    duraklar: list[Durak],
    k: int,
    tesis: tuple[float, float],
    baslangic_acisi: float = 0.0,
) -> list[list[int]]:
    """Durakları açı sırasına göre k adet DENGELİ bitişik dilime böler.

    İlk sürümde dilimler "en büyük aracı doldur" mantığıyla kesiliyordu;
    bu, 46 kişilik tek bir küme üretip azami yolculuk süresi kısıtını
    ihlal ediyor ve başlangıç çözümünün reddedilmesine yol açıyordu.
    Doğrusu, kaç araç kullanılacağına önce karar verip yükü dengeli
    dağıtmaktır.
    """
    if not duraklar or k < 1:
        return []

    sirali = sorted(
        range(len(duraklar)),
        key=lambda i: (
            (_aci(tesis, duraklar[i].konum) - baslangic_acisi) % (2 * math.pi),
            _uzaklik(tesis, duraklar[i].konum),
        ),
    )
    toplam = sum(d.yolcu_sayisi for d in duraklar)
    hedef = toplam / k

    gruplar: list[list[int]] = [[]]
    yuk = 0
    for i in sirali:
        d = duraklar[i].yolcu_sayisi
        # hedefi aşacaksa ve daha açılacak dilim varsa yeni dilime geç
        if gruplar[-1] and len(gruplar) < k and yuk + d / 2 > hedef:
            gruplar.append([])
            yuk = 0
        gruplar[-1].append(i)
        yuk += d
    return [g for g in gruplar if g]


def sweep_adaylari(
    duraklar: list[Durak],
    kapasiteler: list[int],
    tesis: tuple[float, float],
    ek_arac: int = 3,
    aci_deneme: int = 6,
) -> list[list[list[int]]]:
    """Farklı araç sayısı ve başlangıç açısı için aday kümelemeler üretir.

    Kaç aracın gerektiğini baştan bilemeyiz: kapasite alt sınır verir ama
    azami yolculuk süresi genelde daha fazla araç gerektirir. Bu yüzden
    birkaç k değeri denenir; solver hangisinin geçerli başlangıç çözümü
    ürettiğini deneyerek bulur.

    Dönüş: aday listesi, umut verici olandan başlayarak.
    """
    if not duraklar or not kapasiteler:
        return []

    toplam = sum(d.yolcu_sayisi for d in duraklar)
    en_buyuk = max(kapasiteler)
    k_min = max(1, -(-toplam // en_buyuk))  # kapasite alt sınırı
    k_maks = min(len(kapasiteler), k_min + ek_arac)

    adaylar: list[list[list[int]]] = []
    gorulen: set[tuple] = set()
    for k in range(k_min, k_maks + 1):
        for a in range(aci_deneme):
            kumeler = sweep_k(duraklar, k, tesis, 2 * math.pi * a / aci_deneme)
            if len(kumeler) != k:
                continue
            # kapasiteye sığmayan dilim varsa bu aday elenir
            yukler = sorted(
                (sum(duraklar[i].yolcu_sayisi for i in g) for g in kumeler), reverse=True
            )
            if any(y > c for y, c in zip(yukler, sorted(kapasiteler, reverse=True), strict=False)):
                continue
            imza = tuple(tuple(sorted(g)) for g in kumeler)
            if imza in gorulen:
                continue
            gorulen.add(imza)
            adaylar.append(kumeler)
    return adaylar


def araca_ata(
    kumeler: list[list[int]],
    duraklar: list[Durak],
    kapasiteler: list[int],
) -> list[list[int]] | None:
    """Kümeleri araç indekslerine yerleştirir.

    Her kümeye, yükünü taşıyabilen EN UCUZ (en küçük) araç verilir —
    araç başı sözleşmede küçük araç daha ucuzdur. Dönüş, `kapasiteler`
    ile aynı uzunlukta; kullanılmayan araçlar boş liste alır.
    """
    yukler = sorted(
        ((sum(duraklar[i].yolcu_sayisi for i in g), gi) for gi, g in enumerate(kumeler)),
        reverse=True,
    )
    musait = sorted(range(len(kapasiteler)), key=lambda v: kapasiteler[v])
    rotalar: list[list[int]] = [[] for _ in kapasiteler]

    for yuk, gi in yukler:
        secilen = None
        for v in musait:
            if kapasiteler[v] >= yuk:
                secilen = v
                break
        if secilen is None:
            return None
        musait.remove(secilen)
        rotalar[secilen] = list(kumeler[gi])
    return rotalar

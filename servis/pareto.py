"""Senaryo üretimi ve ortak seçim — BiRD yaklaşımı.

Kaynak: Bertsimas, Delarue & Martin (2019), PNAS.
Boston Public Schools'da 650 → 530 otobüs (%18) sağlayan algoritmanın
(BiRD — Bi-objective Routing Decomposition) iki temel fikri:

  FİKİR 1 — Her sefer için TEK çözüm değil, SENARYO üret.
      Pareto cephesinde birkaç nokta: az araç ↔ kısa yolculuk.

  FİKİR 2 — Senaryoları SİSTEM GENELİNDE ortaklaşa seç.
      "Bir okul için en iyi olan, bütün sistem için en iyi olmayabilir."
      Bu adım tek başına performansı %20 iyileştiriyor.

Bizim yapımızda bu neye karşılık geliyor?

    Günlük filo ihtiyacı, iki vardiya değişim anındaki en büyük
    gereksinimle belirleniyor:

        filo = max( max(GG, C07), max(NG, C19) )

    Yani filoyu belirleyen SADECE BİR sefer var (bağlayıcı sefer).
    Diğer seferlerde araç sayısını en aza indirmek HİÇBİR ŞEY kazandırmaz
    — çünkü filo zaten daha büyük bir sefer tarafından belirlenmiş.

    ⭐ Kritik sonuç: bağlayıcı olmayan seferler, boştaki araçlarını
       YOLCULUK SÜRESİNİ KISALTMAK için kullanmalı. Bu, filoyu
       artırmadan elde edilen BEDAVA konfor iyileştirmesidir.

    Şimdiye kadar her seferi ayrı ayrı "en az araç" diye çözüyorduk.
    Bu, tam olarak BiRD'in uyardığı hata.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import config as C
from . import stops as S
from .geo import SeyahatModeli
from .kpi import hesapla
from .model import Cozum, Yolcu
from .solver import Arac, coz, filo_olustur


@dataclass
class Senaryo:
    sefer: str
    etiket: str
    arac: int
    ort_yolculuk_dk: float
    maks_yolculuk_dk: float
    toplam_km: float
    cozum: Cozum

    def __repr__(self) -> str:
        return f"{self.sefer}/{self.etiket}: {self.arac} araç, ort {self.ort_yolculuk_dk:.0f} dk"


def senaryolar_uret(
    yolcular: list[Yolcu],
    vardiya_kod: str,
    seyahat: SeyahatModeli | None = None,
    filo: list[Arac] | None = None,
    maks_yurume_m: float | None = None,
    maks_ek_yurume_m: float | None = None,
    sure_limiti_sn: int = 20,
    arac_agirliklari: tuple[float, ...] = (1.0, 0.25, 0.05),
) -> list[Senaryo]:
    """Bir sefer için Pareto cephesinde senaryolar üretir.

    Araç sabit maliyetinin ağırlığı değiştirilerek cephe taranıyor:
      yüksek ağırlık → az araç, uzun yolculuk
      düşük ağırlık  → çok araç, kısa yolculuk

    Aynı (araç sayısı) değerini veren senaryolardan yalnızca en iyisi tutulur.
    """
    filo = filo or filo_olustur()
    duraklar = S.birlestir(yolcular, maks_yurume_m, maks_ek_yurume_m)

    bulunan: dict[int, Senaryo] = {}
    for w in arac_agirliklari:
        # araç ağırlığını "karma" modelin katsayısı üzerinden ayarlamak yerine
        # doğrudan sabit maliyeti ölçekleyerek cepheyi tarıyoruz
        # Ölçeklenen, aracın sözleşmedeki KULLANIM bedelidir (sefer bazlıda
        # sefer ücreti): günlük ücreti 0 olan bir senaryoda araç-gün ücretini
        # ölçeklemek taramayı etkisiz bırakıyordu.
        olcekli_filo = [
            Arac(
                a.kod,
                a.tipi,
                a.kapasite,
                a.kullanim_bedeli(C.MALIYET_MODELI) * w,
                a.km_tl,
            )
            for a in filo
        ]
        c = coz(
            yolcular,
            duraklar,
            vardiya_kod,
            seyahat=seyahat,
            filo=olcekli_filo,
            maliyet_modeli="karma",
            sure_limiti_sn=sure_limiti_sn,
            etiket=f"w={w}",
        )
        if c is None:
            continue
        k = hesapla(c, yolcular, C.MALIYET_MODELI)
        sureler = [v[2] for v in c.yolcu_atama.values()] or [0.0]
        s = Senaryo(
            sefer=vardiya_kod,
            etiket=f"w={w}",
            arac=k.arac_sayisi,
            ort_yolculuk_dk=sum(sureler) / len(sureler),
            maks_yolculuk_dk=max(sureler),
            toplam_km=k.toplam_km,
            cozum=c,
        )
        # aynı araç sayısında daha kısa yolculuk veren senaryoyu tut
        eski = bulunan.get(s.arac)
        if eski is None or s.ort_yolculuk_dk < eski.ort_yolculuk_dk:
            bulunan[s.arac] = s

    return sorted(bulunan.values(), key=lambda x: x.arac)


def filo_ihtiyaci(secim: dict[str, Senaryo]) -> int:
    """Vardiya değişim anlarına göre günlük filo ihtiyacı.

    filo = max over çakışma çiftleri of max(getiren araç, devralan araç)
    Çakışmaya girmeyen seferler bu tavanın altında kalır ve absorbe edilir.
    """
    tavan = 0
    for getiren, devralan in C.CAKISMA_CIFTLERI:
        a = secim[getiren].arac if getiren in secim else 0
        b = secim[devralan].arac if devralan in secim else 0
        tavan = max(tavan, a, b)
    # çakışmaya girmeyen seferler de filoyu aşamaz
    for s in secim.values():
        tavan = max(tavan, s.arac)
    return tavan


def ortak_sec(
    senaryolar: dict[str, list[Senaryo]],
) -> tuple[dict[str, Senaryo], dict[str, Senaryo], dict]:
    """BiRD'in 2. fikri: senaryoları sistem genelinde ortaklaşa seç.

    Dönüş: (bagimsiz_secim, ortak_secim, karsilastirma)

    `bagimsiz_secim` — her sefer kendi en az aracını seçer (bizim eski yöntem)
    `ortak_secim`    — filo tavanını aşmadan toplam yolculuk süresini en aza indir
    """
    # A) bağımsız: her sefer en az aracı seçer
    bagimsiz = {
        k: min(v, key=lambda s: (s.arac, s.ort_yolculuk_dk)) for k, v in senaryolar.items() if v
    }
    tavan = filo_ihtiyaci(bagimsiz)

    # B) ortak: filo tavanını korumak kaydıyla en kısa yolculuk
    #    Tavanı belirleyen sefer(ler) az araçlı kalmak zorunda; diğerleri
    #    boştaki araçları yolculuk süresini kısaltmak için kullanabilir.
    ortak: dict[str, Senaryo] = {}
    for kod, liste in senaryolar.items():
        if not liste:
            continue
        uygun = [s for s in liste if s.arac <= tavan]
        ortak[kod] = min(uygun or liste, key=lambda s: (s.ort_yolculuk_dk, s.arac))

    yeni_tavan = filo_ihtiyaci(ortak)
    # güvenlik: tavan artmışsa geri çek
    if yeni_tavan > tavan:
        ortak = bagimsiz
        yeni_tavan = tavan

    def _ozet(sec: dict[str, Senaryo]) -> dict:
        n = max(len(sec), 1)
        return {
            "filo": filo_ihtiyaci(sec),
            "toplam_arac": sum(s.arac for s in sec.values()),
            "ort_yolculuk_dk": sum(s.ort_yolculuk_dk for s in sec.values()) / n,
            "maks_yolculuk_dk": max((s.maks_yolculuk_dk for s in sec.values()), default=0),
            "toplam_km": sum(s.toplam_km for s in sec.values()),
        }

    return bagimsiz, ortak, {"bagimsiz": _ozet(bagimsiz), "ortak": _ozet(ortak)}

"""Durak seçimi ↔ rotalama döngüsü.

Bu, prototipin en önemli algoritmik eksiğini kapatıyor.

ÖNCE (tek geçiş):
    durak kümesi seç  →  rotala  →  bitti
    Durak seçimi, rotalamanın sonucunu hiç görmüyordu.

ŞİMDİ (döngü — Sciortino, Lewis & Thompson 2021):
    durak kümesi seç
    tekrarla:
        rotala (kısa bütçeyle — tarama)
        daha iyiyse sakla
        kümeyi BOZ (ortalama 3 durak çıkar), kapsamayı ONAR
    en iyi kümeyi uzun bütçeyle yeniden çöz (cila)

Neden kısa tarama + uzun cila:
    Her döngü adımı bir rotalama demek. Hepsini 40 saniyeyle çalıştırmak
    10 adımda 400 saniye eder. Tarama adımlarında kısa bütçe yeterli —
    kümeleri birbirine göre sıralamak için. Kazanan küme sonda uzun
    bütçeyle cilalanır.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from . import config as C
from . import stops as S
from .geo import SeyahatModeli
from .kpi import hesapla
from .model import Cozum, Yolcu
from .solver import Arac, coz


@dataclass
class DonguKaydi:
    adim: int
    durak_sayisi: int
    arac_sayisi: int
    toplam_dk: float
    maliyet_tl: float
    iyilesme: bool


def _skor(cozum: Cozum, yolcular: list[Yolcu], maliyet_modeli: str) -> tuple[float, float]:
    """Karşılaştırma anahtarı: önce maliyet, sonra toplam süre.

    Maliyet modeli sözleşmeden geldiği için (araç başı / km başı), bu skor
    doğrudan şirketin ödediği şeyi yansıtır.
    """
    k = hesapla(cozum, yolcular, maliyet_modeli)
    return (k.gunluk_maliyet_tl, k.toplam_arac_dk)


def iteratif_coz(
    yolcular: list[Yolcu],
    vardiya_kod: str,
    seyahat: SeyahatModeli | None = None,
    filo: list[Arac] | None = None,
    maliyet_modeli: str | None = None,
    maks_yurume_m: float | None = None,
    maks_ek_yurume_m: float | None = None,
    dongu: int = 8,
    tarama_sn: int = 8,
    son_sn: int = 40,
    tohum: int | None = None,
    ilerleme=None,
) -> tuple[Cozum, list[DonguKaydi]]:
    """Durak kümesini boz-onar döngüsüyle iyileştirir.

    Dönüş: (en iyi çözüm, döngü kaydı)
    """
    maliyet_modeli = maliyet_modeli or C.MALIYET_MODELI
    rng = random.Random(tohum)

    u = S.uygunluk_matrisi(yolcular, maks_yurume_m, maks_ek_yurume_m)

    def rotala(kume: list[str], sn: int) -> Cozum | None:
        return coz(
            yolcular,
            S.duraklara_cevir(u, kume, azami_durak_yolcu=S.azami_arac_kapasitesi()),
            vardiya_kod,
            seyahat=seyahat,
            filo=filo,
            maliyet_modeli=maliyet_modeli,
            sure_limiti_sn=sn,
            etiket=f"{len(kume)} durak",
        )

    mevcut = S.kume_sec(u)
    c = rotala(mevcut, tarama_sn)
    if c is None:
        raise RuntimeError("başlangıç çözümü bulunamadı")

    en_iyi_kume, en_iyi_skor = list(mevcut), _skor(c, yolcular, maliyet_modeli)
    kayit = [
        DonguKaydi(
            0,
            len(mevcut),
            len(c.seferler),
            sum(s.sure_dk for s in c.seferler),
            en_iyi_skor[0],
            True,
        )
    ]
    if ilerleme:
        ilerleme(0, dongu, kayit[-1])

    for adim in range(1, dongu + 1):
        # Sciortino vd. Varyant IV: %50 en iyiden, %50 sonuncudan devam et.
        # Sadece en iyiden gidersek çeşitlilik kaybolur; sadece sonuncudan
        # gidersek iyi çözümden uzaklaşırız.
        taban = en_iyi_kume if rng.random() < 0.5 else mevcut
        yeni = S.boz_ve_onar(u, taban, rng)

        c2 = rotala(yeni, tarama_sn)
        if c2 is None:
            continue
        skor = _skor(c2, yolcular, maliyet_modeli)
        iyi = skor < en_iyi_skor
        if iyi:
            en_iyi_kume, en_iyi_skor = list(yeni), skor
        mevcut = yeni

        kayit.append(
            DonguKaydi(
                adim, len(yeni), len(c2.seferler), sum(s.sure_dk for s in c2.seferler), skor[0], iyi
            )
        )
        if ilerleme:
            ilerleme(adim, dongu, kayit[-1])

    # kazanan kümeyi uzun bütçeyle cilala
    son = rotala(en_iyi_kume, son_sn)
    if son is None:  # olmamalı, ama güvenli tarafta kal
        son = rotala(en_iyi_kume, tarama_sn)
    son.etiket = f"Döngülü optimize ({len(en_iyi_kume)} durak, {dongu} adım)"
    return son, kayit

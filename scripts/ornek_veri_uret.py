#!/usr/bin/env python3
"""Depodaki örnek veriyi YENİDEN ÜRETİR: sentetik yolcular + kayıtlı yol matrisi.

    python scripts/ornek_veri_uret.py                       # bütün senaryolar
    python scripts/ornek_veri_uret.py --senaryo ofis_plaza  # tek senaryo
    python scripts/ornek_veri_uret.py --yolsuz              # ağ kullanmadan, yalnız yolcular

Ne üretir (senaryo başına, `data/` altına):
    yolcular_<senaryo>.json   sentetik çalışanlar (sabit tohum → her seferinde aynı)
    yol_<senaryo>.yolm        bütün aday noktalar arası gerçek yol süresi/mesafesi

Adımlar:
    1. Senaryoyu uygula, çalışanları üret (sayı senaryodan: notlar.sentetik.calisan,
       yoksa koltukların %85'i).
    2. Suya düşen noktaları kendi bölgesinde yeniden örnekle (servis/veri_onar).
       Hangi noktanın yoldan uzak olduğu TOPLU sorulur: nokta başına bir istek
       yerine 45 noktada bir istek.
    3. Tesis + bütün buluşma noktaları için tam süre/mesafe matrisini al ve yaz.

⚠️ 2. ve 3. adım bir OSRM sunucusu ister. Varsayılan sunucu herkese açık demo
sunucusudur; kullanım koşuluna uymak için istekler arasında 1 sn beklenir
(500 noktalık bir senaryo ~4 dakika sürer). Yalnızca SENTETİK veri için
kullanın. Kendi sunucunuz varsa: OSRM_URL=http://localhost:5000

Yol verisi © OpenStreetMap katkıcıları (ODbL); rotalama OSRM.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

from servis import ayarlar as AY  # noqa: E402
from servis import config as C  # noqa: E402
from servis import geo as G  # noqa: E402
from servis import senaryo as SEN  # noqa: E402
from servis import veri as VR  # noqa: E402
from servis import veri_onar as VO  # noqa: E402
from servis.model import yolcu_uret, yukle  # noqa: E402


class TopluYakinlik:
    """`yakin_yol` sorularını toplu cevaplayan sarmalayıcı.

    OSRM'in /table cevabı her kaynağın yola oturtulduğu yeri ve uzaklığını
    da verir; 45 noktanın yola uzaklığı tek istekle öğrenilir. Listede
    olmayan bir nokta (onarım sırasında denenen yeni aday) için tek tek sorulur.
    """

    def __init__(self, osrm: G.OSRMTrafik, noktalar: list) -> None:
        self.osrm = osrm
        self.bilinen: dict[tuple, tuple] = {}
        for p, cevap in zip(noktalar, self.yakin_yol_toplu(noktalar), strict=True):
            self.bilinen[self._a(p)] = cevap

    def yakin_yol_toplu(self, noktalar: list) -> list[tuple]:
        """Her nokta için (yoldaki nokta, uzaklık m) — 89 noktada bir istek."""
        out: list[tuple] = []
        blok = self.osrm.BLOK * 2 - 1
        for i in range(0, len(noktalar), blok):
            parca = list(noktalar[i : i + blok])
            n = len(parca)
            if n == 1:
                parca = parca + parca
            url = (
                f"{self.osrm.temel_url}/table/v1/driving/{self.osrm._koord(parca)}"
                f"?sources={';'.join(map(str, range(len(parca))))}&destinations=0"
            )
            d = self.osrm._istek(url)
            if d.get("code") != "Ok":
                raise RuntimeError(f"OSRM table hatası: {d.get('code')}")
            for kaynak in d["sources"][:n]:
                ln, lt = kaynak["location"]
                out.append(((lt, ln), float(kaynak.get("distance", 0.0))))
        return out

    @staticmethod
    def _a(p) -> tuple:
        return (round(p[0], 6), round(p[1], 6))

    def yakin_yol(self, nokta):
        hazir = self.bilinen.get(self._a(nokta))
        return hazir if hazir is not None else self.osrm.yakin_yol(nokta)


def uret(kod: str, yol_da: bool, yeniden: bool) -> None:
    sn = SEN.yukle(AY.senaryo_dizini() / f"{kod}.json")
    for u in C.senaryo_uygula(sn):
        print(f"   ⚠️  {u}")
    dosya = VR.yolcu_dosyasi(kod)
    t0 = time.time()

    if dosya.exists() and not yeniden:
        yolcular = yukle(dosya)
        print(f"   yolcular: {len(yolcular)} (mevcut dosya)")
    else:
        yolcular = yolcu_uret(adet=VR.varsayilan_calisan())
        print(f"   yolcular: {len(yolcular)} üretildi")

    if not yol_da:
        VR.yaz(yolcular, dosya)
        return

    osrm = G.OSRMTrafik()
    print(f"   yola uzaklıklar soruluyor ({osrm.temel_url}, bekleme {osrm.bekleme_sn:g} sn)…")
    toplu = TopluYakinlik(osrm, [y.mevcut_nokta for y in yolcular])
    sonuc = VO.onar(yolcular, toplu)
    print(f"   onarım  : {sonuc.ozet()}")
    VR.yaz(yolcular, dosya)

    noktalar = [tuple(C.TESIS_KONUM)]
    gorulen = {G.YolKaydi._anahtar(noktalar[0])}
    for y in yolcular:
        a = G.YolKaydi._anahtar(y.mevcut_nokta)
        if a not in gorulen:
            gorulen.add(a)
            noktalar.append(a)

    def ilerleme(yapilan: int, toplam: int) -> None:
        if yapilan % 20 == 0 or yapilan == toplam:
            print(f"   matris  : {yapilan}/{toplam} istek", flush=True)

    ham = osrm.ham_matris(noktalar, bildir=ilerleme)
    ulasilmaz = sum(1 for satir in ham["sure"] for s in satir if s >= G.ULASILMAZ_SN)
    kayit = G.YolKaydi.kur(
        noktalar,
        ham["sure"],
        ham["mesafe"],
        {
            "senaryo": kod,
            "uretim": date.today().isoformat(),
            "kaynak": "OSRM (serbest akış süresi, yol mesafesi)",
            "veri": "© OpenStreetMap katkıcıları (ODbL)",
        },
    )
    hedef = VR.yol_dosyasi(kod)
    kayit.yaz(hedef)
    print(
        f"   yol     : {len(noktalar)} nokta → {hedef.name} "
        f"({hedef.stat().st_size / 1024:.0f} KB), ulaşılmaz çift: {ulasilmaz}, "
        f"{time.time() - t0:.0f} sn"
    )


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--senaryo", action="append", help="yalnız bu senaryo (birden çok kez verilebilir)"
    )
    p.add_argument(
        "--yolsuz",
        action="store_true",
        help="ağ kullanma: yalnız yolcuları üret, yol matrisi üretme",
    )
    p.add_argument("--yeniden", action="store_true", help="yolcu dosyası varsa da baştan üret")
    a = p.parse_args()

    kodlar = a.senaryo or sorted(x.stem for x in AY.senaryo_dizini().glob("*.json"))
    for kod in kodlar:
        print(f"▸ {kod}")
        uret(kod, yol_da=not a.yolsuz, yeniden=a.yeniden)


if __name__ == "__main__":
    main()

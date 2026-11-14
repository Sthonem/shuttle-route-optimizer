#!/usr/bin/env python3
"""Giriş sayfasının ÖRNEK SONUÇLARINI üretir (web/vitrin/*.json).

    python scripts/vitrin_uret.py                 # hepsi, 40 sn çözücü bütçesi
    python scripts/vitrin_uret.py --sure 10       # hızlı deneme
    python scripts/vitrin_uret.py --yalniz cizelge filo
    python scripts/vitrin_uret.py --readme        # yalnız README tablosunu yenile

Her örnek, arayüzde aynı ekranın VARSAYILAN formu gönderilince koşacak
hesabın aynısıdır: aynı fonksiyon, aynı parametreler. Sonuç dosyaya yazılır;
uygulama açılışta onu bitmiş iş olarak yükler (bkz. web/vitrin.py), böylece

  • giriş sayfasındaki sayılar elle yazılmaz, gerçek bir çözümden gelir,
  • ilk kez gelen biri dakikalarca beklemeden tam sonucu açar.

Dosya, üretildiği senaryo + veri + yol kaydının içerik özetini taşır; veri
değişince uygulama eski örneği yüklemez — bu betik yeniden koşulmalıdır.

Ağ gerekmez: yol süreleri depodaki kayıtlı matristen gelir. Yalnızca harita
örneğinin yol geometrisi için canlı OSRM kullanılır (SERVIS_OSRM=kapali ise
harita düz çizgilerle üretilir).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

from web import analizler as AN  # noqa: E402
from web import cekirdek as CK  # noqa: E402
from web import vitrin as VT  # noqa: E402

SENARYO = "iki_vardiya_fabrika"
SEFER = "GG"

# (kod, analiz, giriş sayfasındaki sıra)
ORNEKLER = [
    ("ornek-cizelge", "cizelge", 1),
    ("ornek-filo", "filo", 2),
    ("ornek-karar", "karar", 3),
    ("ornek-dayaniklilik", "dayaniklilik", 4),
    ("ornek-sefer", "sefer", 5),
    ("ornek-harita", "harita", 6),
]


class Ilerleme:
    iptal_edildi = False

    def __init__(self) -> None:
        self.son = ""

    def bildir(self, oran: float, adim: str = "") -> None:
        if adim and adim != self.son:
            self.son = adim
            print(f"      {oran * 100:3.0f}%  {adim}", flush=True)

    def dur(self) -> bool:
        return False


def uret(kod: str, analiz_kod: str, sira: int, sure: int, hedef: Path) -> None:
    analiz = AN.al(analiz_kod)
    sn, _ = CK.senaryo_oku(SENARYO)
    form = {
        "senaryo": SENARYO,
        "ek_yurume": "300",
        "maliyet": "",
        "sure": str(sure),
        "gercek_yol": "on",
    }
    if analiz.sefer_gerekir:
        form["sefer"] = SEFER
    for alan in analiz.alanlar:
        form[alan.ad] = str(alan.baslangic(sn))

    istek = CK.istek_olustur(form, analiz.sefer_gerekir)
    ekstra = AN.alanlari_coz(analiz, form, sn)
    print(f"▸ {kod}: {analiz.ad}")
    t0 = time.time()
    sonuc = analiz.fn(istek, Ilerleme(), **ekstra)
    gecen = time.time() - t0
    if not sonuc.get("gercek_yol"):
        raise SystemExit(
            f"{kod}: gerçek yol ağı kullanılamadı — örnek üretilmedi ({sonuc.get('yol_uyarisi')})"
        )

    baslik = f"{analiz.ad} · {sn.ad}" + (f" · {istek.sefer}" if istek.sefer else "")
    kayit = {
        "kod": kod,
        "bicim": VT.BICIM,
        "analiz": analiz_kod,
        "sira": sira,
        "baslik": baslik,
        "form": form,
        "veri_ozeti": VT.veri_ozeti(SENARYO),
        "uretim": datetime.now().isoformat(timespec="seconds"),
        "hesap_sn": round(gecen, 1),
        "sonuc": sonuc,
    }
    yol = hedef / f"{kod}.json"
    yol.write_text(json.dumps(kayit, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    ozet = VT.kart(analiz_kod, sonuc)  # giriş sayfasında görünecek kart
    print(
        f"   {gecen:.0f} sn · {yol.stat().st_size / 1024:.0f} KB · {ozet['deger']} {ozet['birim']}"
    )


def readme_guncelle(dizin: Path, readme: Path = KOK / "README.md") -> bool:
    """README'deki örnek sonuç tablosunu yüklü sonuçlardan yeniden yazar."""
    from web import api as API
    from web import isler as IS

    if not readme.exists():
        return False
    metin = readme.read_text(encoding="utf-8")
    if VT.README_BAS not in metin or VT.README_SON not in metin:
        print(f"   {readme.name}: tablo işaretleri yok, dokunulmadı")
        return False
    VT.yukle(IS.Kuyruk(), dizin)
    tablo = VT.readme_tablosu({k: v["en"] for k, v in API.EKRANLAR_EN.items()})
    bas, _, kalan = metin.partition(VT.README_BAS)
    _, _, son = kalan.partition(VT.README_SON)
    yeni = f"{bas}{VT.README_BAS}\n{tablo}\n{VT.README_SON}{son}"
    if yeni != metin:
        readme.write_text(yeni, encoding="utf-8")
    print(
        f"   {readme.name}: örnek sonuç tablosu {'güncellendi' if yeni != metin else 'zaten güncel'}"
    )
    return True


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--sure", type=int, default=40, help="çözüm başına bütçe (sn)")
    p.add_argument("--yalniz", nargs="*", help="yalnız bu analizler")
    p.add_argument("--hedef", type=Path, default=VT.DIZIN)
    p.add_argument("--readme", action="store_true", help="çözmeden yalnız README tablosunu yenile")
    a = p.parse_args()

    a.hedef.mkdir(parents=True, exist_ok=True)
    if not a.readme:
        for kod, analiz_kod, sira in ORNEKLER:
            if a.yalniz and analiz_kod not in a.yalniz:
                continue
            uret(kod, analiz_kod, sira, a.sure, a.hedef)
    # README'deki tablo sonuçlarla birlikte yenilenir (yalnız depodaki vitrin için).
    if a.hedef.resolve() == VT.DIZIN.resolve():
        readme_guncelle(a.hedef)


if __name__ == "__main__":
    main()

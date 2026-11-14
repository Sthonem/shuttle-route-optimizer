#!/usr/bin/env python3
"""Duman testi — üç katmanı da tek komutta koşar ve rapor basar.

    python scripts/duman_testi.py            # web + CLI (sentetik)
    python scripts/duman_testi.py --hizli    # yalnız web katmanı
    python scripts/duman_testi.py --senaryo iki_vardiya_fabrika

Katmanlar:
  1. Web    — 11 analiz × seçilen senaryo, uçtan uca (iş kuyruğu dahil)
  2. CLI    — 14 komut × 7 senaryo + senaryo listesi (ağ ya da veri yazımı
              gerektirmeyen bütün komutlar)
  3. Birim  — pytest (ayrı koşulur: python -m pytest)

Neden ayrı bir betik: pytest birim davranışı kilitliyor, bu betik ise
"her ekran her senaryoda gerçekten sonuç üretiyor mu" sorusunu cevaplıyor.
İkisi farklı sorular; ikincisi yavaş olduğu için isteğe bağlı tutuldu.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

PY = sys.executable

CLI_KOMUTLARI = [
    "coz",
    "senaryo --esikler 150",
    "sure --sureler 75",
    "kademeli --kademeler 60",
    "ortak",
    "cizelge",
    "rotasyon",
    "surucu",
    "dayaniklilik --gun 200",
    "kisit",
    "yolcu listele --limit 2",
    "harita",
    "saha ornek",
    "plan",
]
# Kapsam dışı kalan iki komut bilerek dışarıda: `uret` depodaki örnek veriyi
# yeniden yazar, `veri-onar` bir yönlendirme sunucusu ister.


def _yaz(metin: str = "") -> None:
    print(metin, flush=True)


def _baslik(metin: str) -> None:
    _yaz(f"\n{'═' * 74}\n  {metin}\n{'═' * 74}")


# ── 1) web katmanı ────────────────────────────────────────────────────────
def web_testi(senaryo: str, sure: int, gercek_yol: bool) -> tuple[int, int]:
    from fastapi.testclient import TestClient

    from web import analizler as AN
    from web.api import uygulama

    istemci = TestClient(uygulama)
    _baslik(
        f"1) WEB — 11 analiz × {senaryo}"
        f"  ({'gerçek yol' if gercek_yol else 'sentetik'}, {sure} sn bütçe)"
    )

    seferler = istemci.get(f"/api/senaryo/{senaryo}/seferler").json()
    gelis = next((v["kod"] for v in seferler if v["yon"] == "gelis"), seferler[0]["kod"])

    gecen = basarisiz = 0
    for a in AN.ANALIZLER:
        veri = {"senaryo": senaryo, "ek_yurume": "300", "sure": str(sure), "maliyet": ""}
        if gercek_yol:
            veri["gercek_yol"] = "on"
        if a.sefer_gerekir:
            veri["sefer"] = gelis
        # Ek alanlar gönderilmez: boş bırakılan alan varsayılanını alır.

        t0 = time.time()
        y = istemci.post(f"/analiz/{a.kod}", data=veri)
        if y.status_code != 200:
            _yaz(f"  {a.ikon} {a.ad:<20} ✗ HTTP {y.status_code}")
            basarisiz += 1
            continue

        import re

        # Çalışan iş kart olarak, hazır (önceden hesaplanmış) sonuç doğrudan gelir.
        m = re.search(r"/is/([0-9a-f]{12})", y.text) or re.search(r'data-sonuc="([^"]+)"', y.text)
        if not m:
            _yaz(f"  {a.ikon} {a.ad:<20} ✗ iş başlatılamadı")
            basarisiz += 1
            continue

        kod = m.group(1)
        d = {}
        for _ in range(1800):  # en çok ~6 dk
            d = istemci.get(f"/api/is/{kod}").json()
            if d["durum"] in ("bitti", "hata", "iptal"):
                break
            time.sleep(0.2)

        gecen_sn = time.time() - t0
        if d.get("durum") != "bitti":
            _yaz(f"  {a.ikon} {a.ad:<20} ✗ {d.get('durum')} — {(d.get('hata') or '')[:70]}")
            basarisiz += 1
            continue

        s = istemci.get(f"/is/{kod}/sonuc")
        if s.status_code != 200 or "kutu--hata" in s.text:
            _yaz(f"  {a.ikon} {a.ad:<20} ✗ sonuç çizilemedi")
            basarisiz += 1
            continue

        _yaz(f"  {a.ikon} {a.ad:<20} ✓ {gecen_sn:5.1f} sn · {len(s.text):>6} bayt HTML")
        gecen += 1

    return gecen, basarisiz


# ── 2) CLI katmanı ────────────────────────────────────────────────────────
def cli_testi(sure: int, yalniz: list[str] | None = None) -> tuple[int, int]:
    senaryolar = sorted(p.stem for p in (KOK / "senaryolar").glob("*.json"))
    if yalniz:
        bilinmeyen = sorted(set(yalniz) - set(senaryolar))
        if bilinmeyen:
            raise SystemExit(f"bilinmeyen senaryo: {', '.join(bilinmeyen)}")
        senaryolar = [s for s in senaryolar if s in yalniz]
    _baslik(
        f"2) CLI — {len(CLI_KOMUTLARI)} komut × {len(senaryolar)} senaryo "
        f"({len(CLI_KOMUTLARI) * len(senaryolar)} bileşim, sentetik)"
    )

    gecen = basarisiz = 0
    # Komutların yazdığı her şey (plan, harita, iz) geçici bir dizine gider;
    # duman testi depoda iz bırakmaz.
    with tempfile.TemporaryDirectory(prefix="servis-duman-") as gecici:
        ortam = {
            **os.environ,
            "SERVIS_PLAN_DIZINI": str(Path(gecici) / "planlar"),
            "SERVIS_CIKTI_DIZINI": str(Path(gecici) / "cikti"),
        }

        def kos(komut: str) -> bool:
            r = subprocess.run(
                komut, shell=True, cwd=KOK, capture_output=True, text=True, env=ortam
            )
            return r.returncode == 0

        # senaryodan bağımsız tek komut
        if kos(f"{PY} cli.py senaryolar"):
            gecen += 1
            _yaz(f"  {'(senaryolar)':<28} ✓")
        else:
            basarisiz += 1
            _yaz(f"  {'(senaryolar)':<28} ✗")

        for sn in senaryolar:
            hatalar = []
            for k in CLI_KOMUTLARI:
                if kos(f"{PY} cli.py {k} --senaryo {sn} --sentetik --sure {sure}"):
                    gecen += 1
                else:
                    hatalar.append(k.split()[0])
                    basarisiz += 1
            if hatalar:
                _yaz(f"  {sn:<28} ✗ {', '.join(hatalar)}")
            else:
                _yaz(f"  {sn:<28} ✓ {len(CLI_KOMUTLARI)}/{len(CLI_KOMUTLARI)}")
    return gecen, basarisiz


# ── ana ───────────────────────────────────────────────────────────────────
def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--senaryo",
        default="tek_vardiya_atolye",
        help="web katmanı için senaryo (varsayılan: küçük ve hızlı)",
    )
    p.add_argument("--sure", type=int, default=3, help="çözücü bütçesi (sn)")
    p.add_argument(
        "--gercek-yol",
        dest="gercek_yol",
        action="store_true",
        help="gerçek yol ağını kullan: kayıtlı matris ya da OSRM (kısıtları GÖSTERİR)",
    )
    p.add_argument("--hizli", action="store_true", help="CLI katmanını atla")
    p.add_argument(
        "--yalniz-cli", dest="yalniz_cli", action="store_true", help="web katmanını atla"
    )
    p.add_argument(
        "--cli-senaryo",
        dest="cli_senaryo",
        action="append",
        help="CLI katmanını yalnız bu senaryoda koş (tekrarlanabilir; CI senaryo başına "
        "ayrı işte koşar)",
    )
    a = p.parse_args()

    t0 = time.time()
    wg = wb = 0
    if not a.yalniz_cli:
        wg, wb = web_testi(a.senaryo, a.sure, a.gercek_yol)
    cg = cb = 0
    if not a.hizli:
        cg, cb = cli_testi(a.sure, a.cli_senaryo)

    _baslik("SONUÇ")
    if not a.yalniz_cli:
        _yaz(f"  Web  : {wg} geçti · {wb} başarısız")
    if not a.hizli:
        _yaz(f"  CLI  : {cg} geçti · {cb} başarısız")
    _yaz(f"  Süre : {time.time() - t0:.0f} sn")
    _yaz()
    if wb + cb:
        _yaz("  ✗ BAŞARISIZ — yukarıdaki satırlara bakın.")
        return 1
    _yaz("  ✓ HEPSİ GEÇTİ")
    _yaz("\n  Not: birim testler ayrı koşulur:")
    _yaz("       python -m pytest")
    if not a.gercek_yol and not a.yalniz_cli:
        _yaz("\n  ⚠️  Sentetik seyahat modeliyle koşuldu. Sentetik süreler")
        _yaz("      kısıtları GİZLER (çözümsüzlük ve süre riski görünmez).")
        _yaz("      Gerçek doğrulama için: --gercek-yol")
    return 0


if __name__ == "__main__":
    sys.exit(main())

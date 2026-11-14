#!/usr/bin/env python3
"""README için ekran görüntülerini üretir — çalışan uygulamadan, elle değil.

    python web_calistir.py &                 # uygulama ayakta olmalı
    python scripts/ekran_goruntuleri.py      # docs/img/*.png

Neden betik: görüntüler elle alınırsa belge ile uygulama zamanla ayrışır.
Burada her görüntü o anki koddan ve önceden hesaplanmış örnek sonuçlardan
(web/vitrin) üretilir; kod ya da veri değişince yeniden koşulur.

Başsız (headless) Chrome/Chromium gerekir; yolu `--chrome` ile ya da CHROME
ortam değişkeniyle verilebilir.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
CIKTI = KOK / "docs" / "img"
SUNUCU = os.environ.get("SUNUCU", "http://127.0.0.1:8600")
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
SENARYO = "iki_vardiya_fabrika"

# (dosya adı, adres, pencere yüksekliği) — README'de kullanılanlar
GORUNTULER = [
    ("giris-en", "/en", 1180),
    ("kesin-cizelge", f"/analiz/cizelge?senaryo={SENARYO}&is=ornek-cizelge&yalin=1", 1500),
    ("gunluk-filo", f"/analiz/filo?senaryo={SENARYO}&is=ornek-filo&yalin=1", 1650),
    ("karar-tablosu", f"/analiz/karar?senaryo={SENARYO}&is=ornek-karar&yalin=1", 1050),
    ("harita", f"/analiz/harita?senaryo={SENARYO}&is=ornek-harita&yalin=1", 1150),
]


def cek(adres: str, hedef: Path, yukseklik: int) -> None:
    hedef.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            CHROME,
            "--headless",
            "--disable-gpu",
            "--hide-scrollbars",
            f"--screenshot={hedef}",
            f"--window-size=1280,{yukseklik}",
            "--virtual-time-budget=8000",
            SUNUCU + adres,
        ],
        capture_output=True,
        timeout=180,
        check=False,
    )


def main() -> int:
    global SUNUCU, CHROME
    # Seçenek ayrıştırıcı bilerek var: betik eskiden `--help` verilince de
    # çalışıyor ve docs/img'yi yeniden yazıyordu.
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--sunucu", default=SUNUCU, help="çalışan uygulamanın adresi")
    p.add_argument("--chrome", default=CHROME, help="Chrome/Chromium çalıştırılabilir dosyası")
    a = p.parse_args()
    SUNUCU, CHROME = a.sunucu.rstrip("/"), a.chrome

    try:
        urllib.request.urlopen(f"{SUNUCU}/saglik", timeout=5)
    except Exception:
        print(f"Sunucu ayakta değil: {SUNUCU}\nÖnce: python web_calistir.py", file=sys.stderr)
        return 1
    if not Path(CHROME).exists():
        print(f"Chrome bulunamadı: {CHROME} (--chrome ile verin)", file=sys.stderr)
        return 1

    for ad, adres, yukseklik in GORUNTULER:
        hedef = CIKTI / f"{ad}.png"
        cek(adres, hedef, yukseklik)
        print(
            f"  ✓ {hedef.name}  ({hedef.stat().st_size // 1024} KB)"
            if hedef.exists()
            else f"  ✗ {ad}"
        )
    print(f"\nGörüntüler: {CIKTI.relative_to(KOK)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

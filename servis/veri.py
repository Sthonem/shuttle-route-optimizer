"""Senaryonun yolcu verisine TEK erişim noktası.

Neden bu modül var:
    Aynı işi iki yer, iki farklı kuralla yapıyordu. Komut satırı, veri
    dosyası yoksa filoya göre boyutlandırıp üretiyordu (koltukların %85'i);
    web katmanı ise senaryo ne olursa olsun 500 kişi üretiyordu. Sonuç:
    temiz bir kurulumda 80 koltuklu atölye senaryosuna 500 yolcu yazılıyor,
    "filo kapasitesi yetersiz" hatası alınıyor ve bozuk dosya diskte kalıyordu.
    Hangi senaryonun çalışacağı, hangi arayüzün önce açıldığına bağlıydı.

    Artık kural tek: senaryo çalışan sayısını söylüyorsa
    (`notlar.sentetik.calisan`) o, söylemiyorsa koltukların %85'i. Üretim
    sabit tohumla yapılır; aynı senaryo her yerde aynı veriyi verir.

Depodaki `data/yolcular_<senaryo>.json` dosyaları bu kuralla üretilmiş
sentetik örnek veridir; gerçek kişi içermez.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from . import ayarlar
from . import config as C
from .model import Yolcu, kaydet, yolcu_uret, yukle

_URETIM_KILIDI = threading.Lock()


def yolcu_dosyasi(senaryo_ad: str) -> Path:
    return ayarlar.veri_dizini() / f"yolcular_{senaryo_ad}.json"


def yol_dosyasi(senaryo_ad: str) -> Path:
    """Senaryonun kayıtlı gerçek yol matrisi (bkz. geo.YolKaydi)."""
    return ayarlar.veri_dizini() / f"yol_{senaryo_ad}.yolm"


def varsayilan_calisan() -> int:
    """UYGULANMIŞ senaryo için üretilecek çalışan sayısı."""
    if C.SENTETIK_CALISAN:
        return int(C.SENTETIK_CALISAN)
    koltuk = sum(t.kapasite * C.FILO_ADET.get(t.kod, 0) for t in C.FILO)
    return max(20, int(round(koltuk * 0.85)))


def yolculari_al(senaryo_ad: str, bildir=None, yol: Path | None = None) -> list[Yolcu]:
    """Senaryonun yolcu verisini okur; yoksa ÜRETİR ve kaydeder.

    ⚠️ Çağıran, senaryoyu önceden `config.senaryo_uygula` ile uygulamış
    olmalıdır: üretim bölgeleri, segment oranlarını ve filoyu oradan okur.

    `bildir` verilirse üretim yapıldığında bir satırlık bilgiyle çağrılır
    (komut satırı bunu ekrana yazar; sessiz kalmamak için). `yol` verilirse
    veri o dosyadan okunur/oraya yazılır (varsayılan: veri dizinindeki
    senaryo dosyası).
    """
    yol = yol or yolcu_dosyasi(senaryo_ad)
    if yol.exists():
        return yukle(yol)

    with _URETIM_KILIDI:
        if yol.exists():  # biz beklerken başkası üretti
            return yukle(yol)
        adet = varsayilan_calisan()
        yolcular = yolcu_uret(adet=adet)
        yaz(yolcular, yol)
        if bildir:
            bildir(
                f"{yol.name} yoktu — {adet} kişilik SENTETİK veri üretildi "
                "(gerçek çalışan verisi değildir)."
            )
        return yolcular


def yaz(yolcular: list[Yolcu], yol: Path) -> None:
    """Yarım yazılmış dosya bırakmadan kaydeder (geçici dosya + yer değiştirme)."""
    yol.parent.mkdir(parents=True, exist_ok=True)
    gecici = yol.with_name(f".{yol.name}.{os.getpid()}.tmp")
    try:
        kaydet(yolcular, gecici)
        os.replace(gecici, yol)
    finally:
        gecici.unlink(missing_ok=True)

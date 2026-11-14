"""Çalışma zamanı ayarları — tamamı ortam değişkenlerinden okunur.

Neden bu modül var:
    Dizinler, OSRM adresi ve çözücü sınırları koda gömülüydü. Tek kullanıcılı
    bir masaüstü kurulumunda sorun değildi; bir kapsayıcıda (salt okunur kod,
    geçici disk) ya da herkese açık bir demoda öyle değil. Burada toplandı ki
    kurulum, kodu değiştirmeden yapılandırılabilsin.

Değerler ÇAĞRI ANINDA okunur (import anında değil): testler ortam değişkenini
değiştirip farklı bir dizinle çalışabilsin.

| Değişken               | Varsayılan                        | Ne işe yarar                         |
|------------------------|-----------------------------------|--------------------------------------|
| SERVIS_VERI_DIZINI     | <depo>/data                       | örnek yolcu verisi + kayıtlı yol     |
| SERVIS_CIKTI_DIZINI    | <depo>/cikti                      | OSRM önbelleği, harita çıktıları     |
| SERVIS_PLAN_DIZINI     | <depo>/planlar                    | kaydedilen planlar                   |
| SERVIS_OSRM            | acik                              | `kapali` → dışarıya HİÇ istek atılmaz|
| OSRM_URL               | https://router.project-osrm.org   | kendi OSRM sunucunuz                 |
| OSRM_BEKLEME_SN        | 1.0 (yerel sunucuda 0)            | istekler arası bekleme               |
| SERVIS_AZAMI_SURE      | 60                                | tek çözüm için azami bütçe (sn)      |
| SERVIS_VARSAYILAN_SURE | 40                                | formdaki varsayılan bütçe (sn)       |
| SERVIS_IS_TAVANI_SN    | 600                               | bir işin tahmini azami süresi        |
| SERVIS_ISCI            | 1                                 | aynı anda koşan iş sayısı            |
| SERVIS_KUYRUK_BOYU     | 8                                 | sırada bekleyebilecek iş sayısı      |
| SERVIS_PLAN_AZAMI      | 50                                | saklanan plan sayısı (eskiler silinir)|
| SERVIS_DEMO            | 0                                 | 1 → herkese açık demo kipi           |
"""

from __future__ import annotations

import os
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent

OSRM_GENEL = "https://router.project-osrm.org"


def _dizin(degisken: str, varsayilan: Path) -> Path:
    ham = os.environ.get(degisken, "").strip()
    return Path(ham).expanduser() if ham else varsayilan


def _tam(degisken: str, varsayilan: int, en_az: int, en_cok: int) -> int:
    try:
        deger = int(os.environ.get(degisken, "").strip() or varsayilan)
    except ValueError:
        deger = varsayilan
    return max(en_az, min(en_cok, deger))


def _acik_mi(degisken: str, varsayilan: bool) -> bool:
    ham = os.environ.get(degisken, "").strip().lower()
    if not ham:
        return varsayilan
    return ham not in ("0", "kapali", "hayir", "off", "false", "no")


# ── dizinler ──────────────────────────────────────────────────────────────
def senaryo_dizini() -> Path:
    return _dizin("SERVIS_SENARYO_DIZINI", KOK / "senaryolar")


def veri_dizini() -> Path:
    return _dizin("SERVIS_VERI_DIZINI", KOK / "data")


def cikti_dizini() -> Path:
    return _dizin("SERVIS_CIKTI_DIZINI", KOK / "cikti")


def plan_dizini() -> Path:
    return _dizin("SERVIS_PLAN_DIZINI", KOK / "planlar")


# ── yol ağı ───────────────────────────────────────────────────────────────
def osrm_acik() -> bool:
    """Dışarıdaki bir OSRM sunucusuna istek atılabilir mi?

    `kapali` iken uygulama yalnızca depodaki KAYITLI yol matrisini ve yerel
    önbelleği kullanır; ağ erişimi olmayan bir kurulum böyle çalışır.
    """
    return _acik_mi("SERVIS_OSRM", True)


def osrm_url() -> str:
    return (os.environ.get("OSRM_URL", "").strip() or OSRM_GENEL).rstrip("/")


def osrm_bekleme_sn() -> float:
    """İstekler arası bekleme. Herkese açık sunucunun kullanım koşulu
    saniyede en fazla bir istektir; yerel sunucuda beklemeye gerek yok."""
    ham = os.environ.get("OSRM_BEKLEME_SN", "").strip()
    if ham:
        try:
            return max(0.0, float(ham))
        except ValueError:
            pass
    url = osrm_url()
    return 0.0 if ("localhost" in url or "127.0.0.1" in url) else 1.0


# ── çözücü ve kuyruk sınırları ────────────────────────────────────────────
def azami_sure_sn() -> int:
    return _tam("SERVIS_AZAMI_SURE", 60, 1, 600)


def varsayilan_sure_sn() -> int:
    return min(_tam("SERVIS_VARSAYILAN_SURE", 40, 1, 600), azami_sure_sn())


def is_tavani_sn() -> int:
    return _tam("SERVIS_IS_TAVANI_SN", 600, 10, 7200)


def isci_sayisi() -> int:
    return _tam("SERVIS_ISCI", 1, 1, 4)


def kuyruk_boyu() -> int:
    return _tam("SERVIS_KUYRUK_BOYU", 8, 1, 200)


def plan_azami() -> int:
    return _tam("SERVIS_PLAN_AZAMI", 50, 1, 10000)


def demo_kipi() -> bool:
    """Herkese açık demo: çalışan-durak eşleşmesi indirilemez, uyarı görünür."""
    return _acik_mi("SERVIS_DEMO", False)

"""KPI hesabı ve önce/sonra karşılaştırması.

Kural: Yıllık TL karşılığı olmayan sonuç yönetime sunulmaz.
Kural: "Yürümesi artan çalışan sayısı" tablodan çıkarılmaz.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from . import config as C
from .model import Cozum, Yolcu

ISGUNU_YIL = 250  # VARSAYIM: yıllık iş günü sayısı


@dataclass
class KPI:
    etiket: str
    vardiya: str
    yolcu_sayisi: int
    arac_sayisi: int
    durak_sayisi: int
    toplam_km: float
    toplam_arac_dk: float
    ort_yolculuk_dk: float
    maks_yolculuk_dk: float
    ort_doluluk_yuzde: float
    ort_yurume_m: float
    maks_yurume_m: float
    gunluk_maliyet_tl: float
    yillik_maliyet_tl: float
    en_erken_kalkis: str
    maliyet_modeli: str

    def sozluk(self) -> dict:
        return asdict(self)


def _saat(dk: int) -> str:
    dk = int(dk) % (24 * 60)
    return f"{dk // 60:02d}:{dk % 60:02d}"


def hesapla(cozum: Cozum, yolcular: list[Yolcu], maliyet_modeli: str | None = None) -> KPI:
    maliyet_modeli = maliyet_modeli or C.MALIYET_MODELI
    tipler = {t.kod: t for t in C.FILO}

    toplam_km = sum(s.mesafe_km for s in cozum.seferler)
    toplam_dk = sum(s.sure_dk for s in cozum.seferler)
    yolcu_sayisi = sum(s.yolcu_sayisi for s in cozum.seferler)

    gunluk = sum(tipler[s.arac_tipi].maliyet(s.mesafe_km, maliyet_modeli) for s in cozum.seferler)

    süreler = [v[2] for v in cozum.yolcu_atama.values()] or [0.0]
    yurumeler = [v[1] for v in cozum.yolcu_atama.values()] or [0.0]

    doluluklar = [100 * s.yolcu_sayisi / s.kapasite for s in cozum.seferler] or [0.0]
    kalkislar = [s.kalkis_dk for s in cozum.seferler] or [0]

    return KPI(
        etiket=cozum.etiket,
        vardiya=cozum.vardiya,
        yolcu_sayisi=yolcu_sayisi,
        arac_sayisi=len(cozum.seferler),
        durak_sayisi=cozum.gercek_durak_sayisi,
        toplam_km=round(toplam_km, 1),
        toplam_arac_dk=round(toplam_dk, 1),
        ort_yolculuk_dk=round(sum(süreler) / len(süreler), 1),
        maks_yolculuk_dk=round(max(süreler), 1),
        ort_doluluk_yuzde=round(sum(doluluklar) / len(doluluklar), 1),
        ort_yurume_m=round(sum(yurumeler) / len(yurumeler), 1),
        maks_yurume_m=round(max(yurumeler), 1),
        gunluk_maliyet_tl=round(gunluk, 0),
        yillik_maliyet_tl=round(gunluk * ISGUNU_YIL, 0),
        en_erken_kalkis=_saat(min(kalkislar)),
        maliyet_modeli=maliyet_modeli,
    )


def karsilastir(once: KPI, sonra: KPI) -> list[dict]:
    """Önce/sonra tablosu. Yönetim sunumunun ana çıktısı."""

    def satir(ad, a, b, birim="", tersi_iyi=True, ondalik=1):
        fark = b - a
        yuzde = (100 * fark / a) if a else 0.0
        return {
            "Ölçüt": ad,
            "Mevcut": f"{a:,.{ondalik}f}{birim}".replace(",", "."),
            "Optimize": f"{b:,.{ondalik}f}{birim}".replace(",", "."),
            "Fark": f"{fark:+,.{ondalik}f}{birim}".replace(",", "."),
            "%": f"{yuzde:+.1f}%",
            "iyilesme": (fark < 0) if tersi_iyi else (fark > 0),
        }

    return [
        satir("Araç sayısı", once.arac_sayisi, sonra.arac_sayisi, " araç", ondalik=0),
        satir("Durak sayısı", once.durak_sayisi, sonra.durak_sayisi, " durak", ondalik=0),
        satir("Toplam mesafe", once.toplam_km, sonra.toplam_km, " km"),
        satir("Toplam araç-dakika", once.toplam_arac_dk, sonra.toplam_arac_dk, " dk"),
        satir("Ort. yolculuk süresi", once.ort_yolculuk_dk, sonra.ort_yolculuk_dk, " dk"),
        satir("Maks. yolculuk süresi", once.maks_yolculuk_dk, sonra.maks_yolculuk_dk, " dk"),
        satir(
            "Ort. doluluk", once.ort_doluluk_yuzde, sonra.ort_doluluk_yuzde, "%", tersi_iyi=False
        ),
        satir("Ort. yürüme mesafesi", once.ort_yurume_m, sonra.ort_yurume_m, " m", ondalik=0),
        satir("Günlük maliyet", once.gunluk_maliyet_tl, sonra.gunluk_maliyet_tl, " TL", ondalik=0),
        satir("Yıllık maliyet", once.yillik_maliyet_tl, sonra.yillik_maliyet_tl, " TL", ondalik=0),
    ]


def yurume_etkisi(cozum_once: Cozum | None, cozum_sonra: Cozum, yolcular: list[Yolcu]) -> dict:
    """Kaç çalışanın yürümesi arttı — literatürdeki %21 metriğinin karşılığı.

    Kıyas tabanı çalışanın BUGÜNKÜ buluşma noktasıdır; bu bir veri, bir çözüm
    değil. `cozum_once` verilmezse (bugünkü düzen süre sınırıyla çözümsüzse)
    taban doğrudan yolcu kaydından okunur. Eskiden çözümsüz tabanda "kimin
    yürümesi arttı" sütunu boş kalıyordu — oysa bedelin en çok sorulduğu durum
    tam da buydu.
    """
    bugun = {y.kod: round(y.mevcut_yurume_m, 1) for y in yolcular}
    once = cozum_once.yolcu_atama if cozum_once is not None else {}
    arttı = azaldı = ayni = 0
    farklar = []

    for yk, (_, yeni, _) in cozum_sonra.yolcu_atama.items():
        eski = once[yk][1] if yk in once else bugun.get(yk, 0.0)
        fark = yeni - eski
        farklar.append(fark)
        if fark > 20:
            arttı += 1
        elif fark < -20:
            azaldı += 1
        else:
            ayni += 1

    n = max(len(farklar), 1)
    return {
        "toplam": n,
        "artan": arttı,
        "azalan": azaldı,
        "ayni": ayni,
        "artan_yuzde": round(100 * arttı / n, 1),
        "azalan_yuzde": round(100 * azaldı / n, 1),
        "ayni_yuzde": round(100 * ayni / n, 1),
        "maks_ek_m": round(max(farklar) if farklar else 0, 0),
        "ort_ek_m": round(sum(farklar) / n, 1),
    }


def sure_hukmu(sonuclar: list[tuple[int, int | None, bool]], alt_sinir: int) -> dict:
    """Süre sınırı ↔ araç tablosundan ÇIKARILABİLECEK hüküm — fazlası değil.

    `sonuclar`: (sınır dk, araç sayısı ya da çözüm yoksa None, kanıtlı mı).

    İlk sürüm çözülen satırların araç sayıları farklı değilse "süre bağlayıcı
    değil, bağlayıcı olan kapasite" diyordu. Bu üç durumda yanlıştı: tek bir
    sınır denendiğinde (tek veri noktası), denenen sınır çözümsüz çıktığında
    (hiç veri yok) ve sayılar eşit ama kapasite alt sınırının ÜSTÜNDE
    olduğunda (fark süre kısıtından da sezgisel aramadan da gelebilir).

        yetersiz    ikiden az sınır çözüldü; kıyas yapılamaz
        baglayici   çözülen sınırlar farklı araç sayısı veriyor
        kapasite    çözülenlerin hepsi kapasite alt sınırında: o aralıkta
                    araç sayısını süre değil kapasite belirliyor (kanıtlı —
                    alt sınırın altına hiçbir sınır inemez)
        degismiyor  çözülenler eşit ama alt sınırın üstünde
    """
    cozulen = sorted((s, a) for s, a, _ in sonuclar if a is not None)
    kanitli = sorted(s for s, a, k in sonuclar if a is None and k)
    bulunamayan = sorted(s for s, a, k in sonuclar if a is None and not k)
    araclar = {a for _, a in cozulen}
    if len(cozulen) < 2:
        durum = "yetersiz"
    elif len(araclar) > 1:
        durum = "baglayici"
    elif min(araclar) <= alt_sinir:
        durum = "kapasite"
    else:
        durum = "degismiyor"
    return {
        "durum": durum,
        "aralik": (cozulen[0][0], cozulen[-1][0]) if cozulen else None,
        "arac": cozulen[0][1] if len(araclar) == 1 else None,
        "fark": (max(araclar) - min(araclar)) if araclar else 0,
        "kanitli": kanitli,
        "bulunamayan": bulunamayan,
    }

"""Trafik kalibrasyonu — modelin en zayıf varsayımını sahayla düzeltir.

Bugüne kadar bütün süre hesapları şu zincire dayanıyordu:

    OSRM serbest akış süresi  ×  TRAFIK_KATSAYI[saat]

`TRAFIK_KATSAYI` tamamen VARSAYIM. Projenin kendi kuralı gereği
kalibre edilmemiş bir matris üzerinden "%X iyileşme"
iddiası yapılamaz.

Bu modül, saha gözlemiyle (GPS izi) modeli karşılaştırıp katsayıyı
düzeltir:

    gerçek_süre / model_serbest_akış_süresi  =  gerçek katsayı

Tek bir sefer bile ölçülse, o saat dilimi için varsayım yerine ölçüm
geçer. Kaç sefer ölçülürse o kadar saat dilimi kalibre olur.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import config as C
from .geo import SeyahatModeli
from .saha import SeferGozlem


@dataclass
class KalibrasyonSonucu:
    etiket: str
    saat: int
    gozlenen_dk: float
    model_dk: float
    mevcut_katsayi: float
    gercek_katsayi: float
    sapma_yuzde: float
    durak_sayisi: int
    km_gozlenen: float
    km_model: float

    @property
    def duzeltme(self) -> float:
        """Mevcut katsayının kaç katına çıkarılması gerekiyor."""
        return self.gercek_katsayi / self.mevcut_katsayi if self.mevcut_katsayi else 1.0


def sefer_kalibre_et(
    gozlem: SeferGozlem,
    seyahat: SeyahatModeli,
    duraklama_dahil: bool = False,
) -> KalibrasyonSonucu:
    """Bir saha gözlemini modelle karşılaştırır.

    `duraklama_dahil=False` — yalnızca yolda geçen süre karşılaştırılır.
    Duraklama süresi ayrı modellendiği için (durak_sabit_sn + yolcu_basina_sn)
    onu trafik katsayısına karıştırmak yanlış olur.
    """
    if len(gozlem.duraklar) < 2:
        raise ValueError("kalibrasyon için en az 2 duraklama gerekiyor")

    noktalar = [(d.lat, d.lon) for d in gozlem.duraklar]
    saat = gozlem.duraklar[0].varis.hour
    temsili_dk = saat * 60

    # modelin bu güzergâh için verdiği süre (mevcut katsayıyla)
    sure_m, mesafe_m_ = seyahat.matris(noktalar, temsili_dk)
    model_sn = sum(sure_m[i][i + 1] for i in range(len(noktalar) - 1))
    model_km = sum(mesafe_m_[i][i + 1] for i in range(len(noktalar) - 1))

    gozlenen_dk = gozlem.sure_dk if duraklama_dahil else gozlem.hareket_dk
    model_dk = model_sn / 60.0

    mevcut = C.TRAFIK_KATSAYI.get(saat, 1.0)
    # model_dk zaten mevcut katsayıyla çarpılmış; serbest akışa geri dön
    serbest_dk = model_dk / mevcut if mevcut else model_dk
    gercek = gozlenen_dk / serbest_dk if serbest_dk > 0 else mevcut

    return KalibrasyonSonucu(
        etiket=gozlem.etiket,
        saat=saat,
        gozlenen_dk=gozlenen_dk,
        model_dk=model_dk,
        mevcut_katsayi=mevcut,
        gercek_katsayi=gercek,
        sapma_yuzde=100 * (gozlenen_dk - model_dk) / model_dk if model_dk else 0.0,
        durak_sayisi=len(gozlem.duraklar),
        km_gozlenen=gozlem.toplam_km,
        km_model=model_km,
    )


def katsayi_tablosu_uret(
    sonuclar: list[KalibrasyonSonucu],
    mevcut: dict[int, float] | None = None,
) -> tuple[dict[int, float], list[str]]:
    """Ölçümlerden yeni TRAFIK_KATSAYI tablosu üretir.

    Ölçülmemiş saatler DEĞİŞTİRİLMEZ — varsayım olarak kalır ve
    uyarı listesinde belirtilir. Uydurma interpolasyon yapılmaz:
    ölçülmeyen saat için "biliyoruz" demek yanlış olur.
    """
    yeni = dict(mevcut or C.TRAFIK_KATSAYI)
    uyarilar: list[str] = []

    saate_gore: dict[int, list[float]] = {}
    for s in sonuclar:
        saate_gore.setdefault(s.saat, []).append(s.gercek_katsayi)

    for saat, degerler in sorted(saate_gore.items()):
        ort = sum(degerler) / len(degerler)
        eski = yeni.get(saat, 1.0)
        yeni[saat] = round(ort, 3)
        if len(degerler) == 1:
            uyarilar.append(
                f"{saat:02d}:00 — tek ölçüme dayanıyor ({eski} → {ort:.2f}). "
                "En az 2-3 gözlem daha alın."
            )
        if abs(ort - eski) / max(eski, 0.01) > 0.30:
            uyarilar.append(
                f"{saat:02d}:00 — varsayımdan %{100 * abs(ort - eski) / eski:.0f} "
                f"sapıyor ({eski} → {ort:.2f}). Gözlemi teyit edin."
            )

    olculmeyen = sorted(set(range(4, 22)) - set(saate_gore))
    if olculmeyen:
        uyarilar.append(
            "Ölçülmemiş saatler VARSAYIM olarak kaldı: " + ", ".join(f"{h:02d}" for h in olculmeyen)
        )
    return yeni, uyarilar


def rapor(sonuclar: list[KalibrasyonSonucu]) -> str:
    """Konsol için özet."""
    if not sonuclar:
        return "kalibrasyon ölçümü yok"
    satirlar = [
        "",
        f"{'Sefer':<22} {'Saat':>5} {'Gözlenen':>9} {'Model':>8} {'Sapma':>8} {'Katsayı':>16}",
        "─" * 76,
    ]
    for s in sonuclar:
        satirlar.append(
            f"{s.etiket[:22]:<22} {s.saat:>3}:00 {s.gozlenen_dk:>7.1f}dk "
            f"{s.model_dk:>6.1f}dk {s.sapma_yuzde:>+7.1f}% "
            f"{s.mevcut_katsayi:>6.2f} → {s.gercek_katsayi:>5.2f}"
        )
    ort_sapma = sum(abs(s.sapma_yuzde) for s in sonuclar) / len(sonuclar)
    satirlar += ["", f"Ortalama mutlak sapma: %{ort_sapma:.1f}"]
    if ort_sapma < 10:
        satirlar.append("✅ Model saha ile %10'un altında uyumlu — doğrulama kapısı geçildi.")
    else:
        satirlar.append(
            "⚠️ Sapma %10'un üzerinde. Katsayılar düzeltilmeden üretilen süre farkları savunulamaz."
        )
    return "\n".join(satirlar)

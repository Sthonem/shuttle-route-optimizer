"""Şoförün yerel bilgisi — modelin bilmediği gerçek kısıtlar.

╔══════════════════════════════════════════════════════════════════════════╗
║  NEDEN BU MODÜL VAR                                                      ║
║                                                                          ║
║  Sahada üretilen bir rotanın çalışmamasının BİR NUMARALI sebebi,         ║
║  modelin bilmediği yerel kısıtlardır:                                    ║
║                                                                          ║
║    • Otobüsün giremediği dar sokak                                       ║
║    • Dönülemeyen çıkmaz                                                  ║
║    • Belirli saatlerde kapalı olan yol (pazar kurulan sokak, okul çıkışı)║
║    • Aracın yanaşamayacağı / duramayacağı nokta                          ║
║    • Sabah köprü/kavşak yönü nedeniyle pratikte kullanılmayan bağlantı   ║
║                                                                          ║
║  Bu bilgi HİÇBİR haritada yoktur. Yalnızca şoförün kafasındadır.         ║
║  Saha gözleminde şoförle konuşurken toplanır.                            ║
║                                                                          ║
║  Model bunu bilmezse: "kâğıt üzerinde mükemmel, sahada yürümeyen"        ║
║  rota üretir ve proje ilk denemede güvenilirliğini kaybeder.             ║
╚══════════════════════════════════════════════════════════════════════════╝

Tasarım kararı — neden "yasak bölge", "yasak yol kenarı" değil:
    Yol kenarı (edge) bazlı yasak, OSRM'e özel `exclude` profili derlemeyi
    gerektirir; şirket içi kurulum yapılmadan denenemez. Nokta+yarıçap
    yaklaşımı hem şoförün anlatımına daha yakın ("şu market önüne
    giremiyoruz"), hem de bugün çalışıyor.

Üç kısıt tipi:
    YASAK      — araç oraya hiç giremez; o nokta durak olarak seçilemez
    SAATLI     — yalnız belirli saat aralığında yasak (pazar, okul çıkışı)
    ZOR        — girilebilir ama zaman kaybettirir; ek duraklama süresi
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import Durak, mesafe_m


@dataclass(frozen=True)
class SahaKisiti:
    """Şoförden alınan tek bir yerel kısıt."""

    ad: str
    konum: tuple[float, float]
    yaricap_m: float
    tip: str = "yasak"  # yasak | saatli | zor
    baslangic: str | None = None  # saatli için "HH:MM"
    bitis: str | None = None
    ek_duraklama_sn: int = 0  # "zor" için
    kaynak: str = ""  # kimden alındı — izlenebilirlik
    not_: str = ""

    def _dk(self, s: str | None) -> int | None:
        if not s:
            return None
        a, b = s.split(":")
        return int(a) * 60 + int(b)

    def aktif_mi(self, saat_dk: int | None) -> bool:
        """Bu kısıt verilen saatte geçerli mi?"""
        if self.tip != "saatli" or saat_dk is None:
            return True
        bas, bit = self._dk(self.baslangic), self._dk(self.bitis)
        if bas is None or bit is None:
            return True
        if bas <= bit:
            return bas <= saat_dk <= bit
        return saat_dk >= bas or saat_dk <= bit  # gece yarısını aşan aralık

    def kapsiyor_mu(self, nokta: tuple[float, float], saat_dk: int | None = None) -> bool:
        return self.aktif_mi(saat_dk) and mesafe_m(nokta, self.konum) <= self.yaricap_m


def yukle(ham: list[dict] | None) -> list[SahaKisiti]:
    """Senaryo dosyasındaki ham sözlükleri kısıt nesnelerine çevirir."""
    out: list[SahaKisiti] = []
    for d in ham or []:
        out.append(
            SahaKisiti(
                ad=d["ad"],
                konum=tuple(d["konum"]),
                yaricap_m=float(d["yaricap_m"]),
                tip=d.get("tip", "yasak"),
                baslangic=d.get("baslangic"),
                bitis=d.get("bitis"),
                ek_duraklama_sn=int(d.get("ek_duraklama_sn", 0)),
                kaynak=d.get("kaynak", ""),
                not_=d.get("not", ""),
            )
        )
    return out


def yasak_mi(
    nokta: tuple[float, float], kisitlar: list[SahaKisiti], saat_dk: int | None = None
) -> SahaKisiti | None:
    """Nokta bir YASAK/SAATLİ kısıt içinde mi? İhlal edilen kısıtı döner."""
    for k in kisitlar:
        if k.tip in ("yasak", "saatli") and k.kapsiyor_mu(nokta, saat_dk):
            return k
    return None


def ek_duraklama_sn(
    nokta: tuple[float, float], kisitlar: list[SahaKisiti], saat_dk: int | None = None
) -> int:
    """'Zor' bölgelerdeki ek duraklama süresi (saniye)."""
    return sum(
        k.ek_duraklama_sn for k in kisitlar if k.tip == "zor" and k.kapsiyor_mu(nokta, saat_dk)
    )


def adaylari_ele(
    adaylar: list[str],
    konum: dict[str, tuple[float, float]],
    kisitlar: list[SahaKisiti],
    saat_dk: int | None = None,
) -> tuple[list[str], dict[str, str]]:
    """Yasak bölgeye düşen aday durakları eler.

    Dönüş: (kalan adaylar, elenen aday → sebep)

    ⚠️ Eleme YALNIZCA aday duraklara uygulanır, yolculara değil. Bir çalışan
    yasak bölgede oturuyor olabilir; o zaman en yakın UYGUN durağa yürür.
    Kimse taşımadan bırakılmaz.
    """
    kalan, elenen = [], {}
    for a in adaylar:
        k = yasak_mi(konum[a], kisitlar, saat_dk)
        if k is None:
            kalan.append(a)
        else:
            elenen[a] = k.ad
    return kalan, elenen


def cozumu_denetle(
    duraklar: dict[str, Durak], kisitlar: list[SahaKisiti], saat_dk: int | None = None
) -> list[tuple[str, str]]:
    """Üretilmiş bir çözümde ihlal var mı — (durak kodu, kısıt adı) listesi.

    Güvenlik ağı: eleme atlanmış olsa bile ihlal sessizce geçmesin.
    """
    return [
        (d.kod, k.ad)
        for d in duraklar.values()
        if (k := yasak_mi(d.konum, kisitlar, saat_dk)) is not None
    ]

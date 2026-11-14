"""Kademeli varış analizi — yapısal kaldıraç.

Neden bu modül var:

Şimdiye kadar SABİT bir yapının içinde rota optimize ettik: herkes 06:45'te
tesiste. Kazançlar marjinal kaldı (%1,6). Boston Public Schools vakası
(Bertsimas, Delarue & Martin, PNAS 2019) asıl kazancın YAPIYI değiştirmekten
geldiğini gösteriyor: **650 → 530 otobüs (%18 azalma), yılda ~5 milyon dolar,
ortalama yolculuk süresi sabit kalarak.**

Yöntemin özü "tiered routing" / kademeli başlangıç saatleri:
    Herkes aynı anda gelirse, o anda kaç kişi varsa hepsini taşıyacak
    kadar araç gerekir. Varışlar kademelendirilirse AYNI araç birden
    fazla sefer yapar ve filo ihtiyacı düşer.

Bu modül şunu ölçer: varışları kademelendirsek filo kaça iner?

⚠️ Bu bir ALGORİTMA değil, bir YÖNETİM KARARI analizi. Model yalnızca
   "şu kadar kademelendirirsen şu kadar araç" der; kademelendirmenin
   üretim akışına etkisini üretim planlama değerlendirir.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field

from . import config as C
from . import stops as S
from .geo import SeyahatModeli, varsayilan_model
from .kpi import hesapla
from .model import Cozum, Yolcu
from .solver import Arac, Tani, coz, filo_olustur, sefer_tanimi


@dataclass
class Kademe:
    ad: str
    varis_dk: int  # geliş seferinde tesise varış, çıkış seferinde tesisten kalkış
    yolcular: list[Yolcu]
    arac: int = 0
    maks_sure_dk: float = 0.0
    kalkis_dk: int = 0
    # Her rota için aracın TESİSTE olması gereken an ve tesiste yeniden boşaldığı
    # an (dk). Gelişte: tesisten ilk durağa boş gidiş + rota; çıkışta: rota +
    # son duraktan tesise boş dönüş. Devir bunlardan hesaplanır.
    rotalar: list[tuple[float, float]] = field(default_factory=list)
    cozulemedi: str = ""  # çözüm dönmediyse nedeni


@dataclass
class KademeliSonuc:
    senaryo: str
    kademeler: list[Kademe]
    filo_zincirli: int | None  # bir kademe çözülemediyse None
    filo_zincirsiz: int | None
    zincir_kurulabilir: bool
    gerekce: str
    eksik: list[str] = field(default_factory=list)  # çözülemeyen kademeler
    devralinan: int = 0  # bir önceki kademeden devralınan araç-sefer sayısı


def _saat(dk: int) -> str:
    dk = int(dk) % (24 * 60)
    return f"{dk // 60:02d}:{dk % 60:02d}"


def _rota_araliklari(c: Cozum, seyahat: SeyahatModeli, gelis: bool) -> list[tuple[float, float]]:
    """Her rota için (tesiste olması gereken an, tesiste boşaldığı an), dakika.

    Geliş: araç tesisten ilk durağa BOŞ gider, rotayı yapar, tesise varır.
    Çıkış: araç tesisten dolu kalkar, son durakta boşalır, tesise BOŞ döner.
    İlk sürüm boş gidişi hiç saymıyordu ("varış + geçiş + rota süresi"):
    devir olduğundan kolay görünüyordu.
    """
    if not c.seferler:
        return []
    uclar = [c.duraklar[s.durak_kodlari[0 if gelis else -1]].konum for s in c.seferler]
    saat = min(s.kalkis_dk for s in c.seferler)
    sure, _ = seyahat.matris([C.TESIS_KONUM, *uclar], int(saat) % (24 * 60))
    araliklar = []
    for i, s in enumerate(c.seferler, start=1):
        if gelis:  # tesis → ilk durak
            araliklar.append((s.kalkis_dk - sure[0][i] / 60.0, float(s.varis_dk)))
        else:  # son durak → tesis
            araliklar.append((float(s.kalkis_dk), s.varis_dk + sure[i][0] / 60.0))
    return araliklar


def _araliga_arac(araliklar: list[tuple[float, float]], gecis_dk: float) -> int:
    """Aralıkları en az araçla karşılar (aralık bölme — açgözlü ve KESİN).

    Bir araç bir rotayı bitirip tesiste boşaldıktan `gecis_dk` sonra, tesiste
    olması gereken anı gelmemiş başka bir rotayı alabilir. Rotalar başlangıca
    göre sıralanıp boşalan herhangi bir araca verildiğinde kullanılan araç
    sayısı en azdır (klasik aralık bölme sonucu).
    """
    serbest: list[float] = []  # araçların yeniden kullanılabileceği an (min-yığın)
    arac = 0
    for bas, bit in sorted(araliklar):
        if serbest and serbest[0] <= bas:
            heapq.heapreplace(serbest, bit + gecis_dk)
        else:
            heapq.heappush(serbest, bit + gecis_dk)
            arac += 1
    return arac


def coz_kademeli(
    kademeler: list[Kademe],
    vardiya_kod: str,
    senaryo_adi: str,
    seyahat: SeyahatModeli | None = None,
    filo: list[Arac] | None = None,
    maliyet_modeli: str | None = None,
    maks_yurume_m: float | None = None,
    maks_ek_yurume_m: float | None = None,
    sure_limiti_sn: int = 25,
    gecis_payi_dk: int = 10,
) -> KademeliSonuc:
    """Her kademeyi ayrı çözer, sonra aynı araçların kademeler arasında
    devredilmesiyle gereken en az aracı hesaplar.

    Devir hesabı verilen rotalar için KESİNDİR (`_araliga_arac`); rotaların
    kendisi sezgiseldir. Bir kademe çözülemezse filo sayısı verilmez: eksik
    bir kademeyle hesaplanan filo, o kademenin yolcularını taşımaz. (İlk sürüm
    çözülemeyen kademeyi sessizce atlayıp daha küçük bir filo bildiriyordu.)
    """
    filo = filo or filo_olustur()
    maliyet_modeli = maliyet_modeli or C.MALIYET_MODELI
    seyahat = seyahat or varsayilan_model()
    gelis = sefer_tanimi(vardiya_kod).yon == "gelis"

    for k in kademeler:
        if not k.yolcular:
            continue
        d = S.birlestir(k.yolcular, maks_yurume_m, maks_ek_yurume_m)
        tani = Tani()
        c = coz(
            k.yolcular,
            d,
            vardiya_kod,
            seyahat=seyahat,
            filo=filo,
            maliyet_modeli=maliyet_modeli,
            sure_limiti_sn=sure_limiti_sn,
            saat_override=k.varis_dk,
            etiket=k.ad,
            tani=tani,
        )
        if c is None:
            k.cozulemedi = (
                f"çözümsüz ({tani.neden})"
                if tani.durum == "kanit"
                else f"bu bütçede bulunamadı ({tani.neden})"
            )
            continue
        kpi = hesapla(c, k.yolcular, maliyet_modeli)
        k.arac = kpi.arac_sayisi
        k.maks_sure_dk = max(s.sure_dk for s in c.seferler)
        k.kalkis_dk = min(s.kalkis_dk for s in c.seferler)
        k.rotalar = _rota_araliklari(c, seyahat, gelis)

    eksik = [k.ad for k in kademeler if k.cozulemedi]
    if eksik:
        neden = " · ".join(f"{k.ad}: {k.cozulemedi}" for k in kademeler if k.cozulemedi)
        return KademeliSonuc(senaryo_adi, kademeler, None, None, False, neden, eksik)
    dolu = sorted((k for k in kademeler if k.arac > 0), key=lambda k: k.varis_dk)
    if not dolu:
        return KademeliSonuc(senaryo_adi, kademeler, 0, 0, False, "taşınacak yolcu yok")

    zincirsiz = sum(k.arac for k in dolu)
    zincirli = _araliga_arac([a for k in dolu for a in k.rotalar], gecis_payi_dk)

    # Gerekçe: ardışık iki kademe arasında kaç araç devredilebiliyor? (İki
    # kademe için aynı kesin hesap.) Hiçbiri devredilemiyorsa en elverişli
    # rotaya bile kaç dakika yetmediği söylenir.
    gerekceler = []
    for onceki, sonraki in zip(dolu, dolu[1:], strict=False):
        cift = onceki.arac + sonraki.arac
        devir = cift - _araliga_arac(onceki.rotalar + sonraki.rotalar, gecis_payi_dk)
        aralik = f"{_saat(onceki.varis_dk)}→{_saat(sonraki.varis_dk)}"
        if devir:
            gerekceler.append(f"{aralik}: {devir}/{sonraki.arac} rota devralınabilir")
        else:
            bos = min(bit for _, bit in onceki.rotalar) + gecis_payi_dk
            en_gec = max(bas for bas, _ in sonraki.rotalar)
            gerekceler.append(f"{aralik}: {bos - en_gec:.0f} dk yetmiyor")

    return KademeliSonuc(
        senaryo_adi,
        kademeler,
        zincirli,
        zincirsiz,
        zincirli < zincirsiz,
        " · ".join(gerekceler),
        devralinan=zincirsiz - zincirli,
    )


def bol_segmente_gore(yolcular: list[Yolcu], erken_segmentler: set[str]) -> tuple[list, list]:
    """Segmente göre iki gruba ayır (üretim erken, ofis geç gibi)."""
    erken = [y for y in yolcular if y.segment in erken_segmentler]
    gec = [y for y in yolcular if y.segment not in erken_segmentler]
    return erken, gec

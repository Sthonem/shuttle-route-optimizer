"""Sürücü çalışma saati ve mola kısıtı.

╔══════════════════════════════════════════════════════════════════════════╗
║  NEDEN BU MODÜL VAR — ANA TAVSİYEMİZİ TEHDİT EDİYORDU                    ║
║                                                                          ║
║  `cizelge` araçları sahiplik penceresi içinde SERBESTÇE zincirliyordu ve ║
║  sürücü mevzuatını hiç kontrol etmiyordu. Ama projenin ana tavsiyesi     ║
║  zaten "zincir kurun" — yani tam da denetlenmeyen şeyi öneriyorduk.      ║
║                                                                          ║
║  Somut örnek (iki vardiyalı fabrika, özel filo senaryosu):               ║
║      "17 araç yeter" derken bir aracın 05:30'da başlayıp 20:15'te        ║
║      bitmesini varsayıyoruz — 15 saatlik bir çizelge. Tek sürücüyle      ║
║      yasal değildir.                                                     ║
║                                                                          ║
║  Yani "17 araç" doğru olsa bile EKSİK bir cevaptı: kaç SÜRÜCÜ gerektiği  ║
║  söylenmiyordu. Maliyet modeli araç başıysa bu bilgi ayrıca kritik,      ║
║  çünkü sürücü maliyeti araç ücretinin içinde mi dışında mı sorusu        ║
║  sözleşmeye bakmayı gerektirir.                                          ║
║                                                                          ║
║  Bu modül araç zincirlerini SÜRÜCÜ VARDİYALARINA böler.                  ║
╚══════════════════════════════════════════════════════════════════════════╝

⚠️ Buradaki sınırlar VARSAYIMDIR, hukuki görüş değildir. Karayolu Taşıma
   Yönetmeliği ve İş Kanunu'ndaki süreler işin niteliğine, sözleşmeye ve
   taşıma türüne göre değişir. Şirketin İSG/hukuk sorumlusu doğrulamalıdır.
   Varsayılanlar temkinli tarafta seçildi.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SurucuKurallari:
    """⚠️ VARSAYIM — hukuk/İSG tarafından doğrulanmalı."""

    azami_gunluk_calisma_dk: int = 9 * 60  # bir sürücünün günlük azami çalışması
    azami_kesintisiz_surus_dk: int = 4 * 60 + 30  # molasız azami sürüş
    zorunlu_mola_dk: int = 45  # kesintisiz sürüş sonrası mola
    vardiya_baslangic_payi_dk: int = 15  # araç teslim/kontrol
    vardiya_bitis_payi_dk: int = 15

    @property
    def azami_vardiya_yayilimi_dk(self) -> int:
        """Sürücünün ilk görev başlangıcı ile son görev bitişi arası tavan."""
        return (
            self.azami_gunluk_calisma_dk
            + self.vardiya_baslangic_payi_dk
            + self.vardiya_bitis_payi_dk
        )


@dataclass
class SurucuVardiyasi:
    """Tek bir sürücünün bir günkü görevleri."""

    gorevler: list  # Gorev nesneleri
    calisma_dk: int = 0  # fiilî sürüş + duraklama
    yayilim_dk: int = 0  # ilk başlangıç → son bitiş
    mola_sayisi: int = 0
    ihlaller: list[str] = field(default_factory=list)

    @property
    def bas_dk(self) -> int:
        return self.gorevler[0].bas_dk

    @property
    def bit_dk(self) -> int:
        return self.gorevler[-1].bit_dk


def _sure(g) -> int:
    return max(0, g.bit_dk - g.bas_dk)


def _bos_surus(onceki, sonraki, bos_donus_dk: int) -> int:
    """İki görev arasındaki BOŞ sürüş (tesis ↔ semt yer değiştirme).

    Çizelgenin kullandığı kuralın aynısı (bkz. cizelge._uyumlu): biri
    tesiste bitip öbürü semtte başlıyorsa (ya da tersi) araç boş gider.
    """
    return bos_donus_dk if onceki.biter_tesiste != sonraki.baslar_tesiste else 0


def zinciri_bol(zincir: list, k: SurucuKurallari, bos_donus_dk: int = 20) -> list[SurucuVardiyasi]:
    """Bir ARAÇ zincirini SÜRÜCÜ vardiyalarına böler.

    Araç gün boyu çalışabilir; sürücü çalışamaz. Aynı araç birden fazla
    sürücüyle kullanılabilir (vardiya devri) — bu, gerçek operasyonda da
    böyledir ve maliyet tarafında ayrı bir kalemdir.

    Kural: sürüş süresi veya yayılım tavanı aşılırsa YENİ SÜRÜCÜ başlar.
    Kesintisiz sürüş tavanı aşılırsa zorunlu mola sayılır (aynı sürücü
    devam edebilir, ama mola için yeterli boşluk olmalı).

    ⚠️ İki görev arasındaki boş sürüş (`bos_donus_dk`, çizelgedeki değerin
    aynısı) ÇALIŞMADIR ve kesintisiz sürüşe eklenir; mola ancak boşluktan
    bu süre düştükten sonra kalan zamanla verilebilir. İlk sürüm bütün
    boşluğu mola sayıyordu: boş sürüş içeren 46 dakikalık bir boşluk zorunlu
    mola diye geçiyor, kesintisiz sürüş sınırını aşan vardiyalar uyumlu
    görünüyordu ve sürücü sayısı kuralların gerektirdiğinin altına
    düşebiliyordu. Yeni sürücüye geçilen yerde boş sürüşü yeni sürücü yapar.
    """
    if not zincir:
        return []

    vardiyalar: list[SurucuVardiyasi] = []
    mevcut: list = []
    calisma = 0
    molasiz = 0
    en_uzun = 0  # bu vardiyadaki en uzun kesintisiz sürüş
    bas_an = 0  # vardiyanın gerçek başlangıcı (boş gidişle başlıyorsa onun başı)

    for g in zincir:
        sure = _sure(g)
        if mevcut:
            dh = _bos_surus(mevcut[-1], g, bos_donus_dk)
            bosluk = g.bas_dk - mevcut[-1].bit_dk - dh  # gerçekten dinlenilebilen süre
            yeni_yayilim = g.bit_dk - bas_an
            yeni_calisma = calisma + dh + sure

            mola_yeterli = bosluk >= k.zorunlu_mola_dk
            # mola verildiyse kesintisiz sürüş sayacı sıfırlanır; boş sürüş
            # moladan sonra yapılmış sayılır (temkinli taraf)
            yeni_molasiz = (dh + sure) if mola_yeterli else molasiz + dh + sure

            if (
                yeni_calisma > k.azami_gunluk_calisma_dk
                or yeni_yayilim > k.azami_vardiya_yayilimi_dk
                or yeni_molasiz > k.azami_kesintisiz_surus_dk
            ):
                vardiyalar.append(_kapat(mevcut, calisma, en_uzun, bas_an, k))
                # Yeni sürücü boş gidişle başlıyor: vardiyası onun başında açılır.
                mevcut, calisma, molasiz = [g], dh + sure, dh + sure
                en_uzun, bas_an = molasiz, g.bas_dk - dh
                continue

            molasiz = yeni_molasiz
            en_uzun = max(en_uzun, molasiz)
            calisma = yeni_calisma
            mevcut.append(g)
        else:
            mevcut, calisma, molasiz = [g], sure, sure
            en_uzun, bas_an = molasiz, g.bas_dk

    if mevcut:
        vardiyalar.append(_kapat(mevcut, calisma, en_uzun, bas_an, k))
    return vardiyalar


def _kapat(
    gorevler: list, calisma: int, en_uzun: int, bas_an: int, k: SurucuKurallari
) -> SurucuVardiyasi:
    # Yayılım vardiyanın gerçek başından ölçülür: boş gidişle başlayan bir
    # vardiyada ilk görevin başından ölçmek, yayılım tavanını boş gidiş kadar
    # gevşetiyordu (çalışma süresi yayılımdan uzun çıkabiliyordu).
    yayilim = gorevler[-1].bit_dk - bas_an
    v = SurucuVardiyasi(gorevler=list(gorevler), calisma_dk=calisma, yayilim_dk=yayilim)
    v.mola_sayisi = max(0, len(gorevler) - 1)
    if calisma > k.azami_gunluk_calisma_dk:
        v.ihlaller.append(f"günlük çalışma {calisma} dk > {k.azami_gunluk_calisma_dk}")
    if yayilim > k.azami_vardiya_yayilimi_dk:
        v.ihlaller.append(f"vardiya yayılımı {yayilim} dk > {k.azami_vardiya_yayilimi_dk}")
    # Tek bir görev (boş sürüşüyle birlikte) sınırdan uzunsa bölmek çare
    # değildir; bu durum ihlal olarak raporlanır, gizlenmez.
    if en_uzun > k.azami_kesintisiz_surus_dk:
        v.ihlaller.append(f"kesintisiz sürüş {en_uzun} dk > {k.azami_kesintisiz_surus_dk}")
    return v


def surucu_ihtiyaci(
    zincirler: list[list], k: SurucuKurallari | None = None, bos_donus_dk: int = 20
) -> tuple[int, list[SurucuVardiyasi]]:
    """Araç zincirlerinden SÜRÜCÜ sayısını hesaplar.

    `bos_donus_dk` zincirleri kuran çizelgeyle aynı değer olmalıdır.
    Dönüş: (sürücü sayısı, vardiya listesi)
    """
    k = k or SurucuKurallari()
    hepsi: list[SurucuVardiyasi] = []
    for z in zincirler:
        hepsi.extend(zinciri_bol(z, k, bos_donus_dk))
    return len(hepsi), hepsi


def ozet(
    vardiyalar: list[SurucuVardiyasi], arac_sayisi: int, k: SurucuKurallari | None = None
) -> dict:
    k = k or SurucuKurallari()
    if not vardiyalar:
        return {"surucu": 0, "arac": arac_sayisi, "oran": 0.0}
    calismalar = [v.calisma_dk for v in vardiyalar]
    yayilimlar = [v.yayilim_dk for v in vardiyalar]
    return {
        "surucu": len(vardiyalar),
        "arac": arac_sayisi,
        "oran": round(len(vardiyalar) / max(arac_sayisi, 1), 2),
        "ort_calisma_dk": round(sum(calismalar) / len(calismalar)),
        "maks_calisma_dk": max(calismalar),
        "ort_yayilim_dk": round(sum(yayilimlar) / len(yayilimlar)),
        "maks_yayilim_dk": max(yayilimlar),
        "ihlalli_vardiya": sum(1 for v in vardiyalar if v.ihlaller),
        "kural": {
            "azami_gunluk_calisma_dk": k.azami_gunluk_calisma_dk,
            "azami_kesintisiz_surus_dk": k.azami_kesintisiz_surus_dk,
            "zorunlu_mola_dk": k.zorunlu_mola_dk,
        },
    }

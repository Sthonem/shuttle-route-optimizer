"""Stokastik dayanıklılık — "17 araç" değil, "kaç araçla kaç gün yeter".

╔══════════════════════════════════════════════════════════════════════════╗
║  NEDEN BU MODÜL VAR                                                      ║
║                                                                          ║
║  Model bugüne kadar herkesin geldiğini ve trafiğin tam tahmin edildiğini ║
║  varsayıp %100 doluluğa sıkıştırdı. Sonra raporda "gerçek operasyon      ║
║  %100 doluluk sürdüremez" diye YAZDIK — yani modelin en önemli sınırını  ║
║  dipnota koyduk.                                                         ║
║                                                                          ║
║  Bu, mevcut 20 araç ile modelin 17'si arasındaki farkı açıklamak için    ║
║  kullandığımız cümlenin ta kendisi. Cümle metinde değil, HESAPTA olmalı. ║
║                                                                          ║
║  Çıktı değişimi:                                                         ║
║      ÖNCE : "17 araç"                                                    ║
║      SONRA: "17 araç günlerin %X'inde yeter · %95 hizmet düzeyi için     ║
║              N araç · mevcut 20 araç %Y hizmet düzeyine karşılık gelir"  ║
╚══════════════════════════════════════════════════════════════════════════╝

Modellenen iki belirsizlik:

  TALEP   Kaç kişi gerçekten binecek?
          • devamsızlık (izin, rapor, yıllık)  → talebi DÜŞÜRÜR
          • plansız katılım (normalde arabayla gelen, yeni işe giren,
            servisi o gün kullanmaya karar veren) → talebi ARTIRIR
          Filo, düşük günlere göre değil YÜKSEK günlere göre boyutlanır.

  TRAFİK  Süre tahmini ne kadar tutar?
          Kalibrasyon yapılsa bile gün içi değişkenlik kalır (kaza, yağmur,
          okul dönemi). Süre kısıtı aşılırsa vardiyaya geç kalınır.

⚠️ Buradaki oranlar VARSAYIMDIR. Devamsızlık oranı İK'dan, trafik
   değişkenliği Faz 0 GPS izlerinden gelmeli. Şu an temkinli değerler.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field


@dataclass(frozen=True)
class BelirsizlikModeli:
    """⚠️ VARSAYIM — İK ve saha verisiyle değiştirilecek."""

    devamsizlik_orani: float = 0.06  # ortalama gün başına gelmeyen oranı
    devamsizlik_sapma: float = 0.03  # günden güne oynaklık
    plansiz_katilim_orani: float = 0.02  # servisi beklenmedik kullanan oranı
    trafik_sapma: float = 0.12  # süre çarpanının standart sapması
    trafik_kuyruk: float = 0.05  # kötü gün olasılığı (kaza/yağmur)
    trafik_kuyruk_carpani: float = 1.35  # kötü günde süre çarpanı

    def talep_carpani(self, rng: random.Random) -> float:
        """Bir günün talep çarpanı (1.0 = beklenen)."""
        yok = max(0.0, rng.gauss(self.devamsizlik_orani, self.devamsizlik_sapma))
        ek = max(0.0, rng.gauss(self.plansiz_katilim_orani, self.plansiz_katilim_orani / 2))
        return max(0.0, 1.0 - yok + ek)

    def trafik_carpani(self, rng: random.Random) -> float:
        if rng.random() < self.trafik_kuyruk:
            return self.trafik_kuyruk_carpani * max(0.8, rng.gauss(1.0, 0.10))
        return max(0.6, rng.gauss(1.0, self.trafik_sapma))


@dataclass
class GunSonucu:
    talep: int
    kapasite_yetti: bool
    sure_yetti: bool

    @property
    def basarili(self) -> bool:
        return self.kapasite_yetti and self.sure_yetti


@dataclass
class DayaniklilikSonucu:
    arac_sayisi: int
    gun_sayisi: int
    basarili_gun: int
    kapasite_yetmedi: int
    sure_asildi: int
    talep_p50: int
    talep_p95: int
    detay: list[GunSonucu] = field(default_factory=list)

    @property
    def hizmet_duzeyi(self) -> float:
        return self.basarili_gun / max(self.gun_sayisi, 1)


def simule_et(
    beklenen_talep: int,
    kapasite: int,
    baz_maks_sure_dk: float,
    sure_siniri_dk: float,
    arac_sayisi: int,
    model: BelirsizlikModeli | None = None,
    gun: int = 2000,
    tohum: int = 7,
) -> DayaniklilikSonucu:
    """Bir seferi `gun` kez simüle eder.

    Bir gün BAŞARILI sayılır ancak:
      • o günkü talep filo kapasitesine sığıyorsa, VE
      • o günkü trafikle en uzun rota süre sınırını aşmıyorsa.

    `baz_maks_sure_dk` — optimize çözümdeki en uzun rota süresi. Trafik
    çarpanı bunun üzerine uygulanır; sınır aşılırsa vardiyaya geç kalınır.
    """
    model = model or BelirsizlikModeli()
    rng = random.Random(tohum)
    detay: list[GunSonucu] = []

    for _ in range(gun):
        talep = round(beklenen_talep * model.talep_carpani(rng))
        kap_ok = talep <= kapasite
        sure_ok = baz_maks_sure_dk * model.trafik_carpani(rng) <= sure_siniri_dk
        detay.append(GunSonucu(talep, kap_ok, sure_ok))

    talepler = sorted(d.talep for d in detay)
    return DayaniklilikSonucu(
        arac_sayisi=arac_sayisi,
        gun_sayisi=gun,
        basarili_gun=sum(1 for d in detay if d.basarili),
        kapasite_yetmedi=sum(1 for d in detay if not d.kapasite_yetti),
        sure_asildi=sum(1 for d in detay if not d.sure_yetti),
        talep_p50=talepler[len(talepler) // 2],
        talep_p95=talepler[int(len(talepler) * 0.95)],
        detay=detay,
    )


def gereken_arac(
    beklenen_talep: int,
    kapasiteler: list[int],
    hedef_hizmet: float = 0.95,
    model: BelirsizlikModeli | None = None,
    gun: int = 2000,
    tohum: int = 7,
) -> tuple[int, int]:
    """Hedef hizmet düzeyi için gereken araç sayısı (yalnız KAPASİTE yönünden).

    Dönüş: (araç sayısı, o hizmet düzeyini karşılayan talep eşiği)

    Not: süre kısıtı ayrı bir risk; araç eklemek onu doğrudan çözmez
    (rota kısalır ama trafik yine de sapabilir). Bu yüzden iki risk
    `simule_et` içinde ayrı raporlanıyor.
    """
    model = model or BelirsizlikModeli()
    rng = random.Random(tohum)
    talepler = sorted(round(beklenen_talep * model.talep_carpani(rng)) for _ in range(gun))
    esik = talepler[min(int(len(talepler) * hedef_hizmet), len(talepler) - 1)]

    # kapasiteleri büyükten küçüğe topla
    toplam, adet = 0, 0
    for kap in sorted(kapasiteler, reverse=True):
        toplam += kap
        adet += 1
        if toplam >= esik:
            return adet, esik
    return len(kapasiteler), esik


def hizmet_tablosu(
    beklenen_talep: int,
    kapasiteler: list[int],
    baz_maks_sure_dk: float,
    sure_siniri_dk: float,
    model: BelirsizlikModeli | None = None,
    araclar: list[int] | None = None,
    gun: int = 2000,
) -> list[dict]:
    """Araç sayısı → hizmet düzeyi tablosu. Yönetim kararının ana çıktısı."""
    model = model or BelirsizlikModeli()
    kap_sirali = sorted(kapasiteler, reverse=True)
    if araclar is None:
        taban, _ = gereken_arac(beklenen_talep, kapasiteler, 0.50, model, gun)
        araclar = list(range(taban, min(taban + 6, len(kap_sirali)) + 1))

    satirlar = []
    for n in araclar:
        if n > len(kap_sirali):
            continue
        kap = sum(kap_sirali[:n])
        s = simule_et(beklenen_talep, kap, baz_maks_sure_dk, sure_siniri_dk, n, model, gun)
        satirlar.append(
            {
                "arac": n,
                "koltuk": kap,
                "hizmet_duzeyi": round(100 * s.hizmet_duzeyi, 1),
                "kapasite_yetmedigi_gun": round(100 * s.kapasite_yetmedi / s.gun_sayisi, 1),
                "sure_asildigi_gun": round(100 * s.sure_asildi / s.gun_sayisi, 1),
                "talep_p50": s.talep_p50,
                "talep_p95": s.talep_p95,
            }
        )
    return satirlar

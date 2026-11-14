#!/usr/bin/env python3
"""Servis rota optimizasyonu — komut satırı arayüzü.

Kullanım:
    python cli.py uret --adet 120
    python cli.py coz --vardiya GG --kart
    python cli.py senaryo --vardiya GG
    python cli.py rotasyon
    python cli.py yolcu ekle --bolge Esenyurt
    python cli.py harita

Seferler (varsayılan örnek senaryo — iki vardiya):
    GG   Gündüz geliş 06:45 (mesai 06:55)
    C15  Gündüz çıkış 15:00 — yöneticiler
    C17  Gündüz çıkış 17:00 — beyaz yaka + mesaisiz
    C19  Gündüz çıkış 19:00 — mesaiciler (en kalabalık)
    NG   Gece geliş 18:45 (mesai 18:55)
    C05  Gece çıkış 05:00 — çok az
    C07  Gece çıkış 07:00 — büyük çoğunluk

  ⭐ Vardiya değişim anları: 06:45 geliş ↔ 07:00 çıkış · 18:45 geliş ↔ 19:00 çıkış
"""

from __future__ import annotations

import argparse
import math
import random
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parent
sys.path.insert(0, str(KOK))

from servis import ayarlar as AY  # noqa: E402
from servis import cizelge as CZ  # noqa: E402
from servis import config as C  # noqa: E402
from servis import dayaniklilik as DY  # noqa: E402
from servis import geo as G  # noqa: E402
from servis import kademeli as KD  # noqa: E402
from servis import kalibrasyon as KB  # noqa: E402
from servis import kpi as K  # noqa: E402
from servis import optimize as OPT  # noqa: E402
from servis import pareto as PR  # noqa: E402
from servis import plan as PL  # noqa: E402
from servis import report as R  # noqa: E402
from servis import saha as SH  # noqa: E402
from servis import senaryo as SEN  # noqa: E402
from servis import solver as SOL  # noqa: E402
from servis import stops as S  # noqa: E402
from servis import surucu as SU  # noqa: E402
from servis import veri as VR  # noqa: E402
from servis import veri_onar as VO  # noqa: E402
from servis.model import (  # noqa: E402
    Yolcu,
    _kaydir,
    aktif_yolcular,
    mesafe_m,
    yolcu_uret,
)

VARSAYILAN_SENARYO = "iki_vardiya_fabrika"
VERI = VR.yolcu_dosyasi(VARSAYILAN_SENARYO)
CIKTI = AY.cikti_dizini()
_MODEL: G.SeyahatModeli | None = None


def _veri() -> list[Yolcu]:
    """Senaryonun sentetik yolcu verisini yükler; yoksa üretir.

    ⚠️ 17.08.2026 — eskiden yalnızca "Veri yok. Önce: python cli.py uret"
    deyip çıkıyordu. İki sorun vardı:

    1. Önerilen komut EKSİKTİ. Veri dosyası senaryo başına ayrı
       (`data/yolcular_<senaryo>.json`); `--senaryo` olmadan `uret`
       çalıştırmak YANLIŞ dosyayı yazıyor ve hata aynen sürüyordu.
    2. Web arayüzü aynı durumda veriyi kendisi üretiyordu. Yani aynı
       senaryo arayüzde çalışıyor, CLI'da çalışmıyordu. Yedi senaryonun
       üçü (ofis_plaza, tek_vardiya_atolye, uc_vardiya_surekli) CLI'ın
       HİÇBİR komutuyla çalışmıyordu — genelleştirmenin kanıtı diye
       gösterilen senaryolar bunlar.

    Bu prototipte veri zaten sentetik ve tek komutla yeniden üretilebilir;
    üretmemek için bir sebep yok. Yine de sessiz kalmıyor: ne ürettiğini
    ve neden ürettiğini yazıyor.
    """
    # Kural tek ve ortak: `servis/veri.py`. Web katmanı da aynı fonksiyonu
    # çağırır; eskiden o 500 kişi üretiyor, burası filoya göre boyutlandırıyordu.
    kod = VERI.stem.replace("yolcular_", "")
    return VR.yolculari_al(
        kod,
        yol=VERI,
        bildir=lambda m: print(
            f"ℹ️  {m}\n    (yeniden üretmek için: python cli.py uret --senaryo {kod})",
            file=sys.stderr,
        ),
    )


def _model(a) -> G.SeyahatModeli:
    """Seyahat modeli — bir kez kurulur, tekrar kullanılır."""
    global _MODEL
    if _MODEL is None:
        if getattr(a, "sentetik", False):
            _MODEL = G.SentetikTrafik()
        else:
            _MODEL, uyari = G.model_kur(gercek_yol=True)
            if uyari:
                print(f"  ⚠️  {uyari}", file=sys.stderr)
    return _MODEL


def _vardiya_dogrula(a) -> None:
    """`--vardiya` değerini SENARYO UYGULANDIKTAN SONRA doğrular.

    argparse `choices=` kullanılamıyor: seçenekler import anında, varsayılan
    senaryo yüklüyken hesaplanıyor. Başka senaryoda ("V1G", "C18"…) geçerli
    kodlar reddediliyordu.

    ⚠️ 17.08.2026 — `main()` içinde MERKEZÎ olarak çağrılıyor. Eskiden her
    komut kendi çağırırdı ve çoğu unutmuştu: `kademeli` ile `saha`,
    `--vardiya` verilmeden çalıştırılınca ham `StopIteration` ile çöküyordu
    (`next(x for x in C.VARDIYALAR if x.kod == None)` boş kalıyor).
    Kullanıcı mesaj değil traceback görüyordu.
    """
    kodlar = [v.kod for v in C.VARDIYALAR]
    if getattr(a, "vardiya", None) is None:
        gelisler = [v.kod for v in C.VARDIYALAR if v.yon == "gelis"]
        a.vardiya = gelisler[0] if gelisler else kodlar[0]
        return
    if a.vardiya not in kodlar:
        print(f"Geçersiz sefer kodu: {a.vardiya}", file=sys.stderr)
        print(f"Bu senaryodaki seferler: {', '.join(kodlar)}", file=sys.stderr)
        sys.exit(2)


def _baslik(metin: str) -> None:
    print(f"\n{'═' * 78}\n  {metin}\n{'═' * 78}")


def _uyari(a, mm: str) -> None:
    m = _model(a)
    print("\n⚠️  SENTETİK VERİ — gerçek çalışan verisi değildir.")
    print(f"⚠️  Seyahat modeli: {m.ad}")
    if getattr(m, "osrm", None) is not None and not m.yerel:
        print("⚠️  Kayıtlı matriste olmayan noktalar için HERKESE AÇIK OSRM demo")
        print("    sunucusu kullanılır. Gerçek çalışan noktaları oraya GÖNDERİLEMEZ —")
        print("    şirket içi OSRM kurulmalı (OSRM_URL) ya da SERVIS_OSRM=kapali.")
    print("⚠️  Trafik katsayıları kalibre EDİLMEMİŞ varsayımdır.")
    print(f"⚠️  Maliyet modeli: {mm}  (sözleşmeden doğrulanmalı)")
    print(
        f"⚠️  Çözücü süresi: {getattr(a, 'sure', '?')} sn — kısa bütçede araç\n    sayısı olduğundan yüksek çıkabilir (bkz. README).\n"
    )


# Son `_coz` çağrısının tanısı: çözüm dönmediyse NEDEN (bkz. solver.Tani).
_SON_TANI = SOL.Tani()


def _coz(a, yv, vardiya, duraklar, mm, etiket):
    global _SON_TANI
    _SON_TANI = SOL.Tani()
    return SOL.coz(
        yv,
        duraklar,
        vardiya,
        seyahat=_model(a),
        sure_limiti_sn=a.sure,
        maliyet_modeli=mm,
        etiket=etiket,
        tani=_SON_TANI,
    )


def _neden_yok() -> str:
    """Son çözüm dönmeyen çağrı için tek satırlık açıklama.

    "Çözümsüz" yalnız KANIT varken denir; kanıt yoksa söylenen "bu bütçede
    bulunamadı"dır — ilk çözüm sezgiselinin boş dönmesi kanıt değildir.
    """
    t = _SON_TANI
    if t.durum == "kanit":
        return f"bu kısıtlarla ÇÖZÜMSÜZ — kanıt: {t.neden}"
    return (
        f"bu bütçede uygun çözüm BULUNAMADI ({t.neden}); çözümsüzlük kanıtı değil, "
        "--sure ile bütçeyi artırıp yeniden deneyin"
    )


def _kiyas_tabani(a, yv, mm):
    """Bugünkü düzen (herkes kendi noktasında) — ÇÖZÜLEMEYEBİLİR.

    ⚠️ 17.08.2026 — çözüm dönmemesi burada bir HATA DEĞİLDİR; ama kod onu
    mümkün saymıyordu ve `K.hesapla(None, …)` ile çöküyordu
    (`AttributeError: 'NoneType' object has no attribute 'seferler'`).
    7×13 duman testinde `ofis_plaza` + `senaryo` bileşiminde çıktı.

    Kıyas tabanında her çalışan ayrı bir duraktır (N kişi = N durak) ve her
    duruşun sabit bir süresi vardır; süre sınırı ile araç sayısı bunu birlikte
    sağlayamayabilir. Ama çözüm dönmemesi tek başına "çözümsüz" demek
    DEĞİLDİR: eskiden öyle sunuluyordu ve iki vardiyalı fabrikanın GG seferi
    için söylenen "çözücü bunu 0 saniyede kanıtlıyor" cümlesi yanlıştı — o
    düzen 17 araçla uygun. Neden artık `_neden_yok()`dan okunur.
    """
    c = _coz(a, yv, a.vardiya, S.mevcut_duraklar(yv), mm, "Mevcut (birleştirmesiz)")
    if c is None:
        print(
            f"\n⛔ BUGÜNKÜ DÜZEN ÇÖZÜLEMEDİ — {len(yv)} kişi, {len(yv)} ayrı nokta, "
            f"{C.KISITLAR.maks_yolculuk_dk} dk sınırı: {_neden_yok()}."
        )
        print("   Kıyas satırı atlanıyor; optimize sonuçlar geçerli.\n")
    return c


# ──────────────────────────────────────────────────────────────────────────
def _yola_oturt(yolcular: list[Yolcu], model, esik_m: float = 250.0) -> tuple[int, int]:
    """Buluşma noktalarını gerçek yola çeker; yola oturmayanları eler.

    Sentetik üretim bölge merkezleri etrafına Gauss dağılımı koyuyor.
    Beylikdüzü / Avcılar / Büyükçekmece kıyı ilçeleri olduğu için noktaların
    bir kısmı DENİZE düşüyor. Denizdeki nokta rotalanınca OSRM onu kıyıdaki
    rastgele bir yola çekiyor ve rota saçmalıyor.

    Ayrıca gerçekte de zorunlu: bir servis durağı aracın yanaşabileceği
    bir yolun üzerinde olmalı.

    Dönüş: (oturtulan, elenen)
    """
    if not hasattr(model, "yakin_yol"):
        return 0, 0

    oturtulan = 0
    elenecek: list[Yolcu] = []
    for y in yolcular:
        try:
            nokta, uz = model.yakin_yol(y.mevcut_nokta)
        except Exception:
            continue
        if uz > esik_m:
            elenecek.append(y)  # denizde / yoldan çok uzak
            continue
        if uz > 1.0:
            y.mevcut_nokta = (round(nokta[0], 6), round(nokta[1], 6))
            oturtulan += 1

    for y in elenecek:
        yolcular.remove(y)
    return oturtulan, len(elenecek)


def komut_uret(a) -> None:
    if a.adet is None:
        a.adet = VR.varsayilan_calisan()
    # elenenleri telafi etmek için fazladan üret
    yolcular = yolcu_uret(adet=int(a.adet * 1.15) + 5, tohum=a.tohum)

    if not a.sentetik:
        print("Noktalar gerçek yola oturtuluyor (OSRM /nearest)…", file=sys.stderr)
        oturtulan, elenen = _yola_oturt(yolcular, _model(a))
        print(
            f"  {oturtulan} nokta yola çekildi, {elenen} nokta elendi (denizde/yoldan uzak)",
            file=sys.stderr,
        )

    yolcular = yolcular[: a.adet]
    for i, y in enumerate(yolcular, start=1):
        y.kod = f"P{i:03d}"

    VR.yaz(yolcular, VERI)
    _baslik(f"{len(yolcular)} sentetik yolcu üretildi")
    print(f"Dosya: {VERI}")

    sayim: dict[str, int] = {}
    for y in yolcular:
        sayim[y.bolge] = sayim.get(y.bolge, 0) + 1
    print(
        "\n"
        + R.tablo(
            ["Bölge", "Kişi"], [[b, str(n)] for b, n in sorted(sayim.items(), key=lambda x: -x[1])]
        )
    )

    print("\nSefer dağılımı:")
    for v in C.VARDIYALAR:
        n = len(aktif_yolcular(yolcular, v.kod))
        print(f"  {v.kod}: {n:>3} kişi — {v.ad}")
    if C.CAKISMA_CIFTLERI:
        print("\n⭐ VARDİYA DEĞİŞİM ANLARI filo ihtiyacını belirliyor:")
        for getiren, devralan in C.CAKISMA_CIFTLERI:
            vg = next(x for x in C.VARDIYALAR if x.kod == getiren)
            vd = next(x for x in C.VARDIYALAR if x.kod == devralan)
            # ⚠️ Gece yarısını aşan çiftte ham çıkarma NEGATİF verir
            # (23:50 → 00:10 = -1420). Türetme doğru hesaplıyordu; ekranda
            # sarma unutulmuştu. Üç vardiyalı senaryoda ortaya çıktı.
            _b = (vd.saat_dk - vg.saat_dk) % (24 * 60)
            print(
                f"     {vg.saat} {vg.vardiya_grubu} GELİR  ↔  "
                f"{vd.saat} {vd.vardiya_grubu} ÇIKAR   "
                f"({_b} dk, aynı yer)"
            )
        print("   Devir kuruluysa filo = max(geliş, çıkış); değilse ≈ toplamı.")
        print("   'rotasyon' ve 'cizelge' komutları bunu hesaplıyor.")
    print(
        f"\n   Araç sahipliği: {C.ARAC_SAHIPLIGI} "
        f"(araç bizi en fazla {C.AZAMI_BOSLUK_DK} dk bekler)"
    )

    ort = sum(y.mevcut_yurume_m for y in yolcular) / len(yolcular)
    print(f"\nMevcut sistemde ortalama yürüme: {ort:.0f} m")
    print(f"Mevcut durak sayısı (her anlaşma ayrı): {len(yolcular)}")


# ──────────────────────────────────────────────────────────────────────────
def komut_coz(a) -> None:
    yolcular = _veri()
    yv = aktif_yolcular(yolcular, a.vardiya)
    v = next(x for x in C.VARDIYALAR if x.kod == a.vardiya)
    mm = a.maliyet or C.MALIYET_MODELI

    _baslik(f"{v.ad} — {len(yv)} yolcu")
    _uyari(a, mm)

    c_mevcut = _kiyas_tabani(a, yv, mm)

    if a.dongu > 0:
        # durak seçimi ↔ rotalama döngüsü
        print(
            f"Durak seçimi döngüsü: {a.dongu} adım "
            f"(tarama {max(a.sure // 4, 6)} sn, cila {a.sure} sn)…",
            file=sys.stderr,
        )

        def _yaz(adim, n, r):
            im = "  ⬅ İYİLEŞME" if r.iyilesme and adim > 0 else ""
            print(
                f"   adım {adim:>2}/{n}: {r.durak_sayisi} durak → {r.arac_sayisi} araç, "
                f"{r.toplam_dk:.0f} dk{im}",
                file=sys.stderr,
            )

        c_opt, kayit = OPT.iteratif_coz(
            yv,
            a.vardiya,
            seyahat=_model(a),
            maliyet_modeli=mm,
            maks_yurume_m=a.yurume,
            maks_ek_yurume_m=a.ek_yurume,
            dongu=a.dongu,
            tarama_sn=max(a.sure // 4, 6),
            son_sn=a.sure,
            tohum=a.tohum_dongu,
            ilerleme=_yaz,
        )
        iyilesme_sayisi = sum(1 for r in kayit if r.iyilesme) - 1
    else:
        d_opt = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
        c_opt = _coz(a, yv, a.vardiya, d_opt, mm, f"Optimize (ek ≤{a.ek_yurume:.0f} m)")
        iyilesme_sayisi = None

    if c_opt is None:
        if a.dongu > 0:
            print("Optimize çözüm bulunamadı: bütçe yetmedi ya da kısıtlar çok sıkı (--sure).")
        else:
            print(f"Optimize çözüm yok: bu sefer {_neden_yok()}.")
        return

    # Bugünkü düzen çözülemese de (nedeni yukarıda yazıldı) optimize sonuç
    # geçerlidir. Eskiden bu durumda "çözüm bulunamadı" denip çıkılıyor,
    # bulunmuş olan çözüm de gösterilmiyordu.
    k_opt = K.hesapla(c_opt, yv, mm)
    k_mevcut = K.hesapla(c_mevcut, yv, mm) if c_mevcut is not None else None
    if k_mevcut is None:
        print(R.kpi_tablosu(k_opt))
    else:
        print(R.karsilastirma_tablosu(k_mevcut, k_opt))
    print("\n" + R.yurume_tablosu(K.yurume_etkisi(c_mevcut, c_opt, yv)))

    if k_mevcut is not None:
        fark = k_mevcut.yillik_maliyet_tl - k_opt.yillik_maliyet_tl
        print(f"\n💰 Yıllık fark (yalnız bu sefer): {fark:,.0f} TL".replace(",", "."))
        if mm == "arac_basi" and k_mevcut.arac_sayisi == k_opt.arac_sayisi:
            print("   ⚠️  Araç sayısı değişmedi → araç başı sözleşmede tasarruf SIFIR.")
            print("       (Ankara vakasında da böyle olmuştu — Peker ve Türsel Eliiyi, 2023)")

    kap = [x.kapasite for x in SOL.filo_olustur()]
    alt = SOL.arac_alt_siniri(k_opt.yolcu_sayisi, kap)
    if k_opt.arac_sayisi == alt:
        print(f"\n✅ Araç sayısı teorik ALT SINIRDA ({alt}) — bu bakımdan optimum.")
    else:
        # Alt sınır yalnız kapasiteyi sayar. Aradaki fark süre kısıtından da
        # gelebilir, sezgisel aramanın bulamadığı daha iyi bir çözümden de;
        # hangisi olduğunu bu sayı tek başına söylemez.
        print(
            f"\nℹ️  Araç sayısı {k_opt.arac_sayisi}, kapasite alt sınırı {alt}. "
            f"Aradaki {k_opt.arac_sayisi - alt} araç"
        )
        print(
            f"    {C.KISITLAR.maks_yolculuk_dk} dk süre kısıtından ya da sezgisel aramanın "
            "sınırından gelir; 'sure' komutu kısıtın payını gösterir."
        )
    if iyilesme_sayisi is not None:
        print(f"   Döngü {a.dongu} adımda {iyilesme_sayisi} iyileşme buldu.")

    if a.kart:
        print("\n" + R.rota_kartlari(c_opt))


# ──────────────────────────────────────────────────────────────────────────
def komut_senaryo(a) -> None:
    yolcular = _veri()
    yv = aktif_yolcular(yolcular, a.vardiya)
    v = next(x for x in C.VARDIYALAR if x.kod == a.vardiya)
    mm = a.maliyet or C.MALIYET_MODELI

    _baslik(f"KARAR TABLOSU — {v.ad} ({len(yv)} yolcu)")
    _uyari(a, mm)

    c0 = _kiyas_tabani(a, yv, mm)
    k0 = K.hesapla(c0, yv, mm) if c0 else None
    satirlar = []
    if k0:
        satirlar.append(
            [
                "Bugünkü (birleştirmesiz)",
                f"{k0.arac_sayisi}",
                f"{k0.durak_sayisi}",
                f"{k0.toplam_km:.0f}",
                f"{k0.ort_yolculuk_dk:.0f}",
                f"{k0.maks_yolculuk_dk:.0f}",
                f"{k0.ort_yurume_m:.0f}",
                "0",
                "—",
                f"{k0.yillik_maliyet_tl:,.0f}".replace(",", "."),
            ]
        )

    for esik in a.esikler:
        d = S.birlestir(yv, maks_yurume_m=1000, maks_ek_yurume_m=esik)
        c = _coz(a, yv, a.vardiya, d, mm, f"ek ≤{esik} m")
        if c is None:
            continue
        k = K.hesapla(c, yv, mm)
        # Kıyas tabanı çalışanın bugünkü buluşma noktasıdır; bugünkü düzen
        # çözümsüz olsa da ölçülür.
        e = K.yurume_etkisi(c0, c, yv)
        satirlar.append(
            [
                f"Ek yürüme ≤ {esik} m",
                f"{k.arac_sayisi}",
                f"{k.durak_sayisi}",
                f"{k.toplam_km:.0f}",
                f"{k.ort_yolculuk_dk:.0f}",
                f"{k.maks_yolculuk_dk:.0f}",
                f"{k.ort_yurume_m:.0f}",
                f"{e['artan']} (%{e['artan_yuzde']:.0f})" if e else "—",
                f"{e['maks_ek_m']:.0f}" if e else "—",
                f"{k.yillik_maliyet_tl:,.0f}".replace(",", "."),
            ]
        )

    print(
        R.tablo(
            [
                "Senaryo (ek yürüme eşiği)",
                "Araç",
                "Durak",
                "km",
                "Ort dk",
                "Maks dk",
                "Ort yürüme",
                "Yürümesi artan",
                "Maks ek m",
                "Yıllık TL",
            ],
            satirlar,
        )
    )
    print("\nHangi satırın seçileceği YÖNETİM kararıdır. Modelin işi tabloyu doldurmaktı.")
    if not c0:
        print(
            "Not: bugünkü düzen çözülemedi, o satır tabloda yok; 'yürümesi artan' sütunu "
            "çalışanların bugünkü buluşma noktasına göre ölçülmüştür."
        )


# ──────────────────────────────────────────────────────────────────────────
def komut_rotasyon(a) -> None:
    """Filo ihtiyacı — iki vardiya değişim anı belirleyici."""
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI
    _baslik("FİLO İHTİYACI — VARDİYA DEĞİŞİM ANLARI")
    _uyari(a, mm)

    kpiler, cozumler = {}, {}
    for v in C.VARDIYALAR:
        yv = aktif_yolcular(yolcular, v.kod)
        if not yv:
            continue
        d = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
        c = _coz(a, yv, v.kod, d, mm, v.kod)
        if c:
            cozumler[v.kod], kpiler[v.kod] = c, K.hesapla(c, yv, mm)

    kapasiteler = [x.kapasite for x in SOL.filo_olustur()]
    satirlar = []
    for v in C.VARDIYALAR:
        if v.kod not in kpiler:
            continue
        k = kpiler[v.kod]
        alt = SOL.arac_alt_siniri(k.yolcu_sayisi, kapasiteler)
        satirlar.append(
            [
                v.kod,
                v.saat,
                "geliş" if v.yon == "gelis" else "çıkış",
                f"{k.yolcu_sayisi}",
                f"{k.arac_sayisi}",
                f"{alt}",
                "✅ OPTİMUM" if k.arac_sayisi == alt else f"+{k.arac_sayisi - alt}",
                f"%{k.ort_doluluk_yuzde:.0f}",
                f"{max(x.sure_dk for x in cozumler[v.kod].seferler):.0f} dk",
            ]
        )
    print(
        R.tablo(
            ["Sefer", "Saat", "Yön", "Kişi", "Araç", "Alt sınır", "Fark", "Doluluk", "En uzun"],
            satirlar,
        )
    )
    print("\n  'Alt sınır' = bu kadar kişiyi taşımak için matematiksel olarak gereken")
    print("  en az araç (kapasiteler büyükten küçüğe toplanarak). Model bu sayıya")
    print("  eşitse araç sayısı bakımından OPTİMUM bulunmuştur — daha iyi bir")
    print("  algoritma bunu düşüremez.")

    # ── vardiya değişim anları
    print(
        f"\n{'═' * 78}\n⭐ VARDİYA DEĞİŞİM ANLARI — filo ihtiyacını bunlar belirliyor\n{'═' * 78}"
    )
    anlar = []
    for getiren, devralan in C.CAKISMA_CIFTLERI:
        if getiren not in kpiler or devralan not in kpiler:
            continue
        vg = next(x for x in C.VARDIYALAR if x.kod == getiren)
        vd = next(x for x in C.VARDIYALAR if x.kod == devralan)
        ng, nd = kpiler[getiren].arac_sayisi, kpiler[devralan].arac_sayisi
        bosluk = (vd.saat_dk - vg.saat_dk) % (24 * 60)  # gece yarısı sarması
        anlar.append((vg, vd, ng, nd, bosluk))

        print(f"\n{vg.saat}  {vg.ad.split(' —')[0]} tesise VARIYOR   → {ng} araç")
        print(f"{vd.saat}  {vd.ad.split(' —')[0]} tesisten ÇIKIYOR → {nd} araç")
        print(f"      aradaki süre: {bosluk} dakika, aynı yerde")
        print(f"      ├─ devir VARSA  : max({ng}, {nd}) = {max(ng, nd)} araç")
        print(f"      └─ devir YOKSA  : {ng} + {nd} = {ng + nd} araç")

    if not anlar:
        return

    zincirli = max(max(ng, nd) for _, _, ng, nd, _ in anlar)
    zincirsiz = max(ng + nd for _, _, ng, nd, _ in anlar)
    saha = C.SAHA_FILO_ADEDI  # senaryonun mevcut filosu (yoksa None)

    print(f"\n{'═' * 78}\nGÜNLÜK FİLO İHTİYACI\n{'═' * 78}")
    print(
        R.tablo(
            ["Senaryo", "Araç"],
            [
                ["Değişim anlarında devir VAR", f"{zincirli}"],
                ["Değişim anlarında devir YOK", f"{zincirsiz}"],
                ["Mevcut filo (senaryo)", f"{saha}" if saha else "—"],
            ],
        )
    )

    print(f"\n📌 İki senaryo arasındaki fark: {zincirsiz - zincirli} araç.")
    if saha:
        if zincirli <= saha <= zincirsiz:
            print(f"   Mevcut {saha} araç, iki sayının arasında.")
            print("   → Muhtemelen devir KISMEN kurulu. Tam kurulursa fark kapanabilir.")
        elif saha < zincirli:
            print(f"   → {saha} araç modelin dediğinden AZ. Varsayımlar fazla iyimser olabilir.")
        else:
            print(f"   → Mevcut {saha} araç, devirsiz ihtiyacın da üstünde.")

    # Soru metni SENARYODAN türetilir — saatler koda gömülü değil.
    print("\n🔴 SAHADA SORULACAK — projenin en yüksek getirili tek sorusu:")
    for vg, vd, _, _, _ in anlar:
        print(f"   \"{vg.saat}'de {vg.vardiya_grubu} vardiyasını getiren araçlar, {vd.saat}'de")
        print(f'    {vd.vardiya_grubu} vardiyasını eve götürüyor mu — yoksa ayrı araçlar mı?"')
    print("\n   Cevap 'aynı araçlar' ise: mevcut düzen zaten doğru, bunu yazılı")
    print("   teyit etmek de bir değer. Cevap 'ayrı araçlar' ise: en büyük kalem bu.")

    # ── BOŞ KM (deadhead)
    #
    # Sahadan: "araçlar evden 4-5 arası çıkıp yolcuları almaya başlıyor,
    # ama bazıları da direkt şubeye geliyor."
    #
    # İkinci kısım modelde olmayan bir maliyet: bir çıkış seferi yapacak araç,
    # zincire bağlı DEĞİLSE tesise BOŞ gelmek zorunda. Zincire bağlıysa
    # gelenleri toplayarak geliyor — boş km yok.
    print(f"\n{'─' * 78}\nBOŞ KM — zincire bağlı olmayan çıkış seferlerinin bedeli\n{'─' * 78}")
    seyahat = _model(a)
    satirlar, toplam_bos = [], 0.0
    for v in C.VARDIYALAR:
        if v.yon != "donus" or v.kod not in cozumler:
            continue
        # aracın son bıraktığı noktadan tesise dönüş = boş km
        bos = 0.0
        for sf in cozumler[v.kod].seferler:
            son = cozumler[v.kod].duraklar[sf.durak_kodlari[-1]].konum
            try:
                _, mes = seyahat.matris([son, C.TESIS_KONUM], v.saat_dk + 60)
                bos += mes[0][1]
            except Exception:
                bos += sf.mesafe_km * 0.4
        toplam_bos += bos
        satirlar.append(
            [
                v.kod,
                v.saat,
                f"{len(cozumler[v.kod].seferler)}",
                f"{bos:.0f} km",
                f"{bos / max(len(cozumler[v.kod].seferler), 1):.0f} km",
            ]
        )
    if satirlar:
        print(R.tablo(["Sefer", "Saat", "Araç", "Toplam boş km", "Araç başına"], satirlar))
        ort_km_tl = sum(t.km_basi_tl for t in C.FILO) / len(C.FILO)
        print(f"\n  Günlük toplam boş km (tüm çıkışlar zincirsizse): {toplam_bos:.0f} km")
        print(
            f"  Km başına ~{ort_km_tl:.0f} TL ile kaba yıllık karşılık: "
            f"{toplam_bos * ort_km_tl * K.ISGUNU_YIL:,.0f} TL".replace(",", ".")
        )
        # önlenebilir / yapısal ayrımı
        zincirlenebilir = {d for _, d in C.CAKISMA_CIFTLERI} | {g for g, _ in C.BIRAK_SONRA_AL}
        onlenebilir = sum(float(r[3].split()[0]) for r in satirlar if r[0] in zincirlenebilir)
        yapisal = toplam_bos - onlenebilir
        print(
            "\n"
            + R.tablo(
                ["Boş km türü", "km/gün", "Not"],
                [
                    [
                        "Zincirle ÖNLENEBİLİR",
                        f"{onlenebilir:.0f}",
                        " + ".join(sorted(zincirlenebilir & {r[0] for r in satirlar})),
                    ],
                    [
                        "Yapısal (zincirlenemez)",
                        f"{max(yapisal, 0):.0f}",
                        " + ".join(sorted({r[0] for r in satirlar} - zincirlenebilir)),
                    ],
                ],
            )
        )
        print("\n  ⚠️  Bu, araç sayısından BAĞIMSIZ bir kalem. Filo doğru boyutlanmış")
        print("      olsa bile boş km ödeniyor olabilir — özellikle sözleşme km bazlıysa.")
        print("  ✅ Zincir kurulduğunda önlenebilir kısım sıfırlanır: araç bırakıp")
        print("      dönerken gelenleri topluyor ('bırak-sonra-al' düzeni).")
        _yapisal_kod = sorted({r[0] for r in satirlar} - zincirlenebilir)
        if _yapisal_kod:
            print(f"  📌 Yapısal kısım ({', '.join(_yapisal_kod)}) zincirlenemez çünkü o")
            print("      saatlerden sonra toplanacak bir geliş dalgası yok. Kaçınılmaz.")
        else:
            print("  📌 Bu senaryoda yapısal boş km yok — her çıkışın ardından")
            print("      toplanacak bir geliş dalgası var. Tamamı önlenebilir.")

    # ── gündüz çıkışları arasında ardışık devir
    ard = [k for k in C.ZINCIR_SIRASI if k in kpiler]
    if len(ard) > 1:
        print(f"\n{'─' * 78}\nGündüz çıkışları arasında ardışık devir (2'şer saat ara)\n{'─' * 78}")
        toplam = sum(kpiler[k].arac_sayisi for k in ard)
        enb = max(kpiler[k].arac_sayisi for k in ard)
        print(
            f"  {' + '.join(f'{k}={kpiler[k].arac_sayisi}' for k in ard)} = {toplam} araç"
            f"  →  devirle {enb} araç"
        )
        print("  Aralarında 2'şer saat var; araçlar rahatça dönüyor.")

    print("\n⚠️  Ön koşullar: 15 dakikalık devir süresi indirme+bindirme için yeterli mi;")
    print("    sürücü çalışma saati ve mola mevzuatı (12 saatlik döngüde kritik);")
    print("    servis firması sözleşmesinde araç paylaşımına izin.")
    print("\n⚠️  Filo tip dağılımı senaryodaki VARSAYIMDIR. Araç sayılarının hepsi buna")
    print("    bağlı — gerçek bir tesiste hangi kapasiteden kaç araç olduğu sözleşmeden alınmalı.")


# ──────────────────────────────────────────────────────────────────────────
def komut_sure(a) -> None:
    """Azami yolculuk süresi ↔ araç sayısı karar tablosu.

    Yürüme mesafesi tablosunun (komut_senaryo) eşi. Alt sınır analizi
    bir soru bırakıyor: C17'de 6 araç kullanılıyor, kapasite alt sınırı 3 —
    aradaki 3 aracın ne kadarı 75 dakika kısıtından geliyor?

    Bu tablo sınırı değiştirerek o payı ölçer.
    """
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI
    v = next(x for x in C.VARDIYALAR if x.kod == a.vardiya)
    yv = aktif_yolcular(yolcular, a.vardiya)
    filo = SOL.filo_olustur()
    kapasiteler = [x.kapasite for x in filo]
    alt = SOL.arac_alt_siniri(len(yv), kapasiteler)

    _baslik(f"AZAMİ YOLCULUK SÜRESİ KARAR TABLOSU — {v.ad}")
    _uyari(a, mm)
    print(
        f"{len(yv)} yolcu · teorik alt sınır {alt} araç "
        f"(yalnız kapasiteden; süre ve coğrafya hesaba katılmadan)\n"
    )

    d = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
    satirlar = []
    sonuclar = []  # (sınır, araç ya da None, kanıtlı mı) — hüküm bunlardan çıkar
    for sinir in a.sureler:
        tani = SOL.Tani()
        c = SOL.coz(
            yv,
            d,
            a.vardiya,
            seyahat=_model(a),
            filo=filo,
            sure_limiti_sn=a.sure,
            maliyet_modeli=mm,
            maks_yolculuk_dk=sinir,
            etiket=f"{sinir} dk",
            tani=tani,
        )
        if c is None:
            ne = "ÇÖZÜMSÜZ (kanıt)" if tani.durum == "kanit" else "BULUNAMADI"
            satirlar.append([f"{sinir} dk", ne, "—", "—", "—", "—", "—"])
            sonuclar.append((sinir, None, tani.durum == "kanit"))
            continue
        k = K.hesapla(c, yv, mm)
        sonuclar.append((sinir, k.arac_sayisi, False))
        isaret = " ← politika" if sinir == C.KISITLAR.maks_yolculuk_dk else ""
        # İnsani sütun yöne göre değişir:
        #   GELİŞ  → en erken kalkış  ("evden saat kaçta çıkıyor")
        #   ÇIKIŞ  → en son varış     ("evine saat kaçta varıyor")
        # Çıkış seferlerinde kalkış saati sabittir (vardiya saati), o yüzden
        # kalkışı göstermek anlamsız olur.
        if v.yon == "gelis":
            insani = k.en_erken_kalkis
        else:
            insani = R._saat(max(s.varis_dk for s in c.seferler))
        satirlar.append(
            [
                f"{sinir} dk{isaret}",
                f"{k.arac_sayisi}",
                "✅" if k.arac_sayisi == alt else f"+{k.arac_sayisi - alt}",
                f"%{k.ort_doluluk_yuzde:.0f}",
                f"{k.ort_yolculuk_dk:.0f}",
                f"{k.maks_yolculuk_dk:.0f}",
                insani,
            ]
        )

    insani_baslik = "En erken kalkış" if v.yon == "gelis" else "En son varış"
    print(
        R.tablo(
            [
                "Azami süre",
                "Araç",
                "Alt sınıra",
                "Doluluk",
                "Ort yolculuk",
                "Maks yolculuk",
                insani_baslik,
            ],
            satirlar,
        )
    )

    # ── otomatik hüküm: tablodan çıkarılabilecek kadarı (bkz. kpi.sure_hukmu)
    h = K.sure_hukmu(sonuclar, alt)
    print()
    if h["kanitli"]:
        print(f"⛔ {', '.join(map(str, h['kanitli']))} dk sınırında çözüm yok (kanıtlı).")
    if h["bulunamayan"]:
        print(
            f"⚠️  {', '.join(map(str, h['bulunamayan']))} dk sınırında bu bütçede çözüm "
            "bulunamadı (kanıt değil; --sure ile bütçeyi artırın)."
        )
    if h["durum"] == "yetersiz":
        print("ℹ️  HÜKÜM YOK: kıyas için en az iki sınırın çözülmesi gerekir.")
    elif h["durum"] == "kapasite":
        lo, hi = h["aralik"]
        print(f"🔵 HÜKÜM: {lo}–{hi} dk aralığında süre kısıtı BAĞLAYICI DEĞİL.")
        print(f"   Araç sayısı her sınırda kapasite alt sınırında ({alt}); bu aralıkta")
        print("   sınırı gevşetmek araç kazandırmaz, çalışana bedel yaratır.")
    elif h["durum"] == "degismiyor":
        lo, hi = h["aralik"]
        print(f"🔵 {lo}–{hi} dk aralığında araç sayısı değişmiyor ({h['arac']}), ama alt")
        print(f"   sınırın ({alt}) üstünde: fark süre kısıtından da sezgisel aramadan")
        print("   da gelebilir. Daha geniş bir aralık ya da daha uzun bütçe deneyin.")
    else:
        print(f"🟡 HÜKÜM: Süre kısıtı bu seferde bağlayıcı — {h['fark']} araçlık fark var.")
        print("   Ama bu farkın günlük filoya yansıyıp yansımadığı ayrıca")
        print("   kontrol edilmeli: bu sefer zirve dalga değilse ve araçları")
        print("   zincirle başka seferlerden geliyorsa günlük filo değişmez.")
        print("   → 'cizelge' komutuyla günlük filoya etkisini doğrulayın.")

    print("\n📌 Okunuş: süre sınırı gevşedikçe araç sayısı düşer — ama bedeli")
    print("   çalışanın serviste geçirdiği süre ve evden çıkma / eve varma saatidir.")
    print(f"\n🔴 '{insani_baslik}' sütunu yönetime gösterilecek asıl sayıdır.")
    if v.yon == "gelis":
        print("   '90 dakika' soyut; 'en uzaktaki çalışan evden 05:10'da çıkıyor' değil.")
    else:
        print("   '90 dakika' soyut; 'en son inen çalışan evine 18:35'te varıyor' değil.")
    print("\n⚠️  Bu bir hizmet seviyesi kararıdır, teknik karar değil. Modelin işi")
    print("   tabloyu doldurmaktı; hangi satırın seçileceğine İK ve yönetim karar verir.")
    print(
        f"\n❓ İK'ya sorulacak: {C.KISITLAR.maks_yolculuk_dk} dakika sınırı nereden "
        "geliyor — yazılı"
    )
    print("   politika mı, alışkanlık mı? Değiştirilebilir mi?")


def komut_kademeli(a) -> None:
    """Kademeli varış — en büyük yapısal kaldıraç."""
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI
    v = next(x for x in C.VARDIYALAR if x.kod == a.vardiya)
    yv = aktif_yolcular(yolcular, a.vardiya)
    filo = SOL.filo_olustur()

    _baslik(f"KADEMELİ VARIŞ ANALİZİ — {v.ad}")
    _uyari(a, mm)
    print("Boston Public Schools vakası (PNAS 2019): başlangıç saatleri")
    print("kademelendirilerek 650 → 530 otobüs (%18), ortalama yolculuk süresi")
    print("DEĞİŞMEDEN. Kaldıraç: aynı araç birden fazla sefer yapar.\n")

    uretim, ofis = KD.bol_segmente_gore(yv, {"uretim"})
    print(f"{len(yv)} kişi · üretim {len(uretim)} · ofis+yönetici {len(ofis)}\n")

    t0 = v.saat_dk
    senaryolar = [("BUGÜN — tek dalga", [KD.Kademe("hepsi", t0, yv)])]
    for gecikme in a.kademeler:
        senaryolar.append(
            (
                f"2 kademe · +{gecikme} dk (ofis {R._saat(t0 + gecikme)})",
                [KD.Kademe("üretim", t0, uretim), KD.Kademe("ofis", t0 + gecikme, ofis)],
            )
        )

    satirlar, taban, sonuclar = [], None, []
    for ad, kdm in senaryolar:
        r = KD.coz_kademeli(
            kdm,
            a.vardiya,
            ad,
            seyahat=_model(a),
            filo=filo,
            maliyet_modeli=mm,
            maks_yurume_m=a.yurume,
            maks_ek_yurume_m=a.ek_yurume,
            sure_limiti_sn=a.sure,
            gecis_payi_dk=a.gecis,
        )
        sonuclar.append(r)
        if taban is None and r.filo_zincirli is not None and len(kdm) == 1:
            taban = r.filo_zincirli
        if r.filo_zincirli is None:
            satirlar.append([ad, "—", "çözülemedi", "—", "—", r.gerekce])
            continue
        dolu = [k for k in r.kademeler if k.arac > 0]
        fark = r.filo_zincirli - taban if taban is not None else 0
        satirlar.append(
            [
                ad,
                "+".join(str(k.arac) for k in dolu),
                f"{r.filo_zincirli}",
                f"{fark:+d}" if fark else "—",
                f"{r.devralinan}" if len(dolu) > 1 else "—",
                r.gerekce,
            ]
        )

    print(R.tablo(["Senaryo", "Kademeler", "Filo", "Fark", "Devir", "Gerekçe"], satirlar))

    ort = sum(t.gunluk_sabit_tl for t in C.FILO) / len(C.FILO)
    tamam = [r.filo_zincirli for r in sonuclar[1:] if r.filo_zincirli is not None]
    if taban is None:
        print("\n⚠️  Tek dalga (kademesiz) düzen çözülemedi; kıyas yapılamıyor.")
    elif tamam:
        kazanc = taban - min(tamam)
        if kazanc > 0:
            print(f"\n💰 En iyi senaryo {kazanc} araç kazandırıyor (%{100 * kazanc / taban:.0f}).")
            print(
                f"   Kaba yıllık karşılık: {kazanc * ort * K.ISGUNU_YIL:,.0f} TL".replace(",", ".")
            )
        else:
            print("\nℹ️  Denenen kaydırmalar filoyu düşürmüyor.")

    # Eşik SONUÇTAN söylenir: devrin kurulduğu ve kurulamadığı kaydırmalar.
    # Tek bir kaydırmanın rotalarından eşik tahmin edilmez — rotalar her
    # kaydırmada yeniden çözülür (trafik ve araç sayısı değişir). Eskiden
    # burada başka bir veri setinden kalmış sabit bir sayı yazıyordu.
    denenen = [
        (gecikme, r.devralinan)
        for gecikme, r in zip(a.kademeler, sonuclar[1:], strict=True)
        if r.filo_zincirli is not None
    ]
    kurulan = sorted(g for g, d in denenen if d > 0)
    kurulamayan = sorted(g for g, d in denenen if d == 0)
    if denenen:
        print("\n📌 ZAMANLAMA EŞİĞİ — küçük kaydırmalar işe yaramaz.")
        print("   Araç birinci kademeyi bıraktıktan sonra ikinci kademenin ilk durağına")
        print("   boş gidip rotayı tamamlayacak kadar zamana ihtiyaç duyar.")
        if kurulan and kurulamayan and min(kurulamayan) < min(kurulan):
            alt = max(g for g in kurulamayan if g < min(kurulan))
            print(f"   Devir +{alt} dk'da kurulamıyor, +{min(kurulan)} dk'da kuruluyor:")
            print("   eşik bu ikisinin arasında.")
        elif kurulan:
            print(f"   Denenen en küçük kaydırmada (+{min(kurulan)} dk) bile devir kuruluyor.")
        else:
            print(
                f"   Denenen hiçbir kaydırmada devir kurulamıyor (en büyüğü +{max(kurulamayan)} dk);"
            )
            print("   daha büyük bir kaydırma gerekir.")

    print("\n🔴 BU BİR ALGORİTMA SONUCU DEĞİL, YÖNETİM KARARIDIR.")
    print("   Doğrulanması gerekenler:")
    print("     • İkinci kademe (ofis/yönetici) daha geç başlayabilir mi?")
    print("     • Birinci kademenin başlangıç saati bir vardiya devrine bağlı mı?")
    print("     • Bu seferin araçları günün başka seferlerini de yapıyor mu? ('cizelge')")


# ──────────────────────────────────────────────────────────────────────────
def komut_ortak(a) -> None:
    """BiRD: senaryo üretimi + sistem geneli ortak seçim."""
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI
    filo = SOL.filo_olustur()

    _baslik("SENARYO ÜRETİMİ + ORTAK SEÇİM (BiRD)")
    _uyari(a, mm)
    print("Boston'da (PNAS 2019) bu adım tek başına %20 iyileştirme sağlamış.")
    print("Fikir: her sefer için TEK çözüm değil SENARYO üret; sonra sistem")
    print("genelinde ORTAKLAŞA seç. Bir sefer için en iyi olan, bütün sistem")
    print("için en iyi olmayabilir.\n")

    senaryolar = {}
    for v in C.VARDIYALAR:
        yv = aktif_yolcular(yolcular, v.kod)
        if not yv:
            continue
        print(f"  {v.kod} senaryoları üretiliyor…", file=sys.stderr)
        senaryolar[v.kod] = PR.senaryolar_uret(
            yv,
            v.kod,
            seyahat=_model(a),
            filo=filo,
            maks_yurume_m=a.yurume,
            maks_ek_yurume_m=a.ek_yurume,
            sure_limiti_sn=max(a.sure // 2, 12),
        )

    print(
        R.tablo(
            ["Sefer", "Üretilen senaryolar (araç / ort. yolculuk)"],
            [
                [k, " | ".join(f"{s.arac} araç / {s.ort_yolculuk_dk:.0f} dk" for s in v)]
                for k, v in senaryolar.items()
                if v
            ],
        )
    )

    bagimsiz, ortak, ozet = PR.ortak_sec(senaryolar)

    print(f"\n{'─' * 78}\nSEÇİM KARŞILAŞTIRMASI\n{'─' * 78}")
    satirlar = []
    for kod in senaryolar:
        if kod not in bagimsiz:
            continue
        b, o = bagimsiz[kod], ortak[kod]
        degisti = (o.arac != b.arac) or abs(o.ort_yolculuk_dk - b.ort_yolculuk_dk) > 0.05
        satirlar.append(
            [
                kod,
                f"{b.arac} / {b.ort_yolculuk_dk:.1f} dk",
                f"{o.arac} / {o.ort_yolculuk_dk:.1f} dk",
                f"{o.ort_yolculuk_dk - b.ort_yolculuk_dk:+.1f} dk" if degisti else "—",
            ]
        )
    print(R.tablo(["Sefer", "Bağımsız seçim", "Ortak seçim", "Yolculuk farkı"], satirlar))

    b, o = ozet["bagimsiz"], ozet["ortak"]
    print(
        "\n"
        + R.tablo(
            ["Ölçüt", "Bağımsız", "Ortak", "Fark"],
            [
                [
                    "Günlük filo (araç)",
                    f"{b['filo']}",
                    f"{o['filo']}",
                    f"{o['filo'] - b['filo']:+d}",
                ],
                [
                    "Toplam araç-sefer",
                    f"{b['toplam_arac']}",
                    f"{o['toplam_arac']}",
                    f"{o['toplam_arac'] - b['toplam_arac']:+d}",
                ],
                [
                    "Ort. yolculuk (dk)",
                    f"{b['ort_yolculuk_dk']:.1f}",
                    f"{o['ort_yolculuk_dk']:.1f}",
                    f"{o['ort_yolculuk_dk'] - b['ort_yolculuk_dk']:+.1f}",
                ],
                [
                    "Toplam km",
                    f"{b['toplam_km']:.0f}",
                    f"{o['toplam_km']:.0f}",
                    f"{o['toplam_km'] - b['toplam_km']:+.0f}",
                ],
            ],
        )
    )

    dk_kazanc = b["ort_yolculuk_dk"] - o["ort_yolculuk_dk"]
    if dk_kazanc > 0.05 and o["filo"] == b["filo"]:
        n = sum(len(aktif_yolcular(yolcular, k)) for k in senaryolar)
        print(
            f"\n✅ Günlük filo DEĞİŞMEDEN ortalama yolculuk {dk_kazanc:.1f} dk kısaldı "
            f"(%{100 * dk_kazanc / b['ort_yolculuk_dk']:.0f})."
        )
        print(
            f"   Yıllık kişi-saat karşılığı ≈ "
            f"{dk_kazanc * n * K.ISGUNU_YIL / 60:,.0f} saat".replace(",", ".")
        )
        print("\n   Neden bedava: günlük filoyu TEK bir sefer belirliyor (bağlayıcı sefer).")
        print("   Diğer seferlerde araç sayısını en aza indirmek hiçbir şey kazandırmaz —")
        print("   o araçlar zaten kirada. Boştaki araçları yolculuk süresini kısaltmak")
        print("   için kullanmak, filoyu artırmadan konfor kazandırır.")
        print("\n⚠️  Kayıt: 'toplam araç-sefer' artıyor. Araç-GÜN bazlı sözleşmede bu")
        print("    bedavadır (araç zaten kirada). Sefer bazlı sözleşmede maliyet doğurur.")


# ──────────────────────────────────────────────────────────────────────────
def komut_cizelge(a) -> None:
    """KESİN minimum filo — bütün günü tek seferde çözer."""
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI

    _baslik("GÜNLÜK ARAÇ ÇİZELGESİ — KESİN MİNİMUM FİLO")
    _uyari(a, mm)
    print("Yöntem: minimum yol örtmesi (König). Her araç-seferi bir görev;")
    print("birbirine yetişen görevler arasına ok çizilir; bütün görevleri")
    print("kapsayan en az yol sayısı = en az araç; her zincir en kalabalık")
    print("seferini taşıyan bir araçla yapılır. Bu sayıyla en az kaç büyük araç")
    print("gerektiği ayrıca hesaplanır. Kesin olan zincirleme adımıdır; seferlerin")
    print("rotaları sezgiseldir.\n")

    cozumler = {}
    for v in C.VARDIYALAR:
        yv = aktif_yolcular(yolcular, v.kod)
        if not yv:
            continue
        print(f"  {v.kod} çözülüyor…", file=sys.stderr)
        d = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
        c = _coz(a, yv, v.kod, d, mm, v.kod)
        if c:
            cozumler[v.kod] = c

    gorevler = CZ.gorevleri_cikar(cozumler)
    print(
        R.tablo(
            ["Sefer", "Görev", "Zaman aralığı"],
            [
                [
                    k,
                    str(sum(1 for g in gorevler if g.sefer == k)),
                    f"{R._saat(min(g.bas_dk for g in gorevler if g.sefer == k))}–"
                    f"{R._saat(max(g.bit_dk for g in gorevler if g.sefer == k))}",
                ]
                for k in cozumler
            ],
        )
    )

    # eşzamanlılık profili — operasyon günü ekseninde (gece seferleri dahil)
    esz = CZ.eszamanlilik(gorevler)
    tepe, tepe_an = esz["tepe"], esz["tepe_an"]

    # ⭐ ARAÇ SAHİPLİĞİ — cevabı iki katına çıkarabilen tek parametre
    print("\n" + "─" * 78)
    print("ARAÇ SAHİPLİĞİNİN ETKİSİ — bu tek varsayım cevabı ikiye katlayabilir")
    print("─" * 78)
    satirlar = []
    for ad_, bos_ in [
        ("ÖZEL — araç gün boyu bizim", 24 * 60),
        ("Paylaşımlı · 4 saat bekler", 240),
        ("Paylaşımlı · 2 saat bekler", 120),
        ("Paylaşımlı · 1 saat bekler", 60),
        ("Paylaşımlı · 30 dk bekler", 30),
    ]:
        rr = CZ.min_arac_cizelgesi(
            gorevler, gecis_dk=a.gecis, bos_donus_dk=a.bos_donus, azami_bosluk_dk=bos_
        )
        satirlar.append(
            [ad_, f"{rr.min_arac}", f"{len(rr.zincirler)}", f"{rr.toplam_bekleme_dk / 60:.0f} sa"]
        )
    print(R.tablo(["Senaryo", "Filo", "Zincir", "Bekleme"], satirlar))
    print("\n  🔴 Araçlar taşeronun ve gün içinde başka müşterilere gidiyorsa,")
    print("     'sabah seferini yapan araç akşam seferini de yapar' varsayımı")
    print("     GEÇERSİZDİR. Sorulacak: araç gün boyu bize mi ayrılıyor, yoksa")
    print("     seferler arasında başka işlere mi gidiyor?")

    azami = a.azami_bosluk if a.azami_bosluk is not None else C.AZAMI_BOSLUK_DK
    r = CZ.min_arac_cizelgesi(
        gorevler, gecis_dk=a.gecis, bos_donus_dk=a.bos_donus, azami_bosluk_dk=azami
    )

    print(
        "\n"
        + R.tablo(
            ["Ölçüt", "Araç"],
            [
                ["Eşzamanlılık tepesi (alt sınır)", f"{tepe}  @ {R._saat(tepe_an)}"],
                [
                    f"KESİN minimum filo (sahiplik={C.ARAC_SAHIPLIGI}, boşluk {azami} dk)",
                    f"{r.min_arac}",
                ],
                ["Mevcut filo (senaryo)", f"{C.SAHA_FILO_ADEDI}"],
            ],
        )
    )
    print(f"\n  {r.aciklama}")
    if r.tip_dagilimi:
        print(
            f"  Gereken araç tipleri{' (en az sayıda büyük araçla)' if r.tip_kesin else ''}: "
            + " · ".join(f"{n} × {k} kişilik" for k, n in r.tip_dagilimi.items())
        )
    if r.bilesim_uyarisi:
        print(f"  ⚠️  {r.bilesim_uyarisi}")
    if r.min_arac > tepe:
        print(f"  ⚠️  Filo ({r.min_arac}) eşzamanlılık tepesinden ({tepe}) yüksek.")
        print("      Fark, ZİNCİRLENEMEYEN görevlerden geliyor: araç bir görevi")
        print("      bitirip diğerine zamanında/doğru yerde yetişemiyor.")

    print(f"\n  Tepe anında çalışan seferler ({R._saat(tepe_an)}):")
    aktif = [g for g in gorevler if g.bas_dk <= tepe_an < g.bit_dk]
    for kod in sorted({g.sefer for g in aktif}):
        print(f"     {kod:4s} {sum(1 for g in aktif if g.sefer == kod):>2} araç")

    print(
        f"\n  En uzun araç zincirleri ({len(r.zincirler)} zincir, "
        f"{r.bos_donus_sayisi} boş dönüşlü geçiş):"
    )
    for z in sorted(r.zincirler, key=len, reverse=True)[:5]:
        print("     " + " → ".join(f"{g.sefer}@{R._saat(g.bas_dk)}" for g in z))

    print("\n📌 Bu komut, yaklaşık yöntemlerin (rotasyon, kademeli) sonucunu")
    print("   DOĞRULAMAK için var. Aynı rotalar için ikisi uyuşmuyorsa geçerli olan bu.")


# ──────────────────────────────────────────────────────────────────────────
def komut_surucu(a) -> None:
    """Araç zincirlerini SÜRÜCÜ vardiyalarına böler.

    '17 araç yeter' cevabı eksikti: bir aracın 05:30–20:15 arası çalışması
    tek sürücüyle mümkün değil. Bu komut asıl soruyu cevaplıyor: kaç sürücü?
    """
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI

    _baslik("SÜRÜCÜ İHTİYACI — araç zinciri ≠ sürücü vardiyası")
    _uyari(a, mm)
    print("🔴 Buradaki süre sınırları VARSAYIMDIR, hukuki görüş değildir.")
    print("   İSG/hukuk sorumlusu doğrulamalı (bkz. servis/surucu.py başlığı).\n")

    cozumler = {}
    for v in C.VARDIYALAR:
        yv = aktif_yolcular(yolcular, v.kod)
        if not yv:
            continue
        print(f"  {v.kod} çözülüyor…", file=sys.stderr)
        d = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
        c = _coz(a, yv, v.kod, d, mm, v.kod)
        if c:
            cozumler[v.kod] = c

    gorevler = CZ.gorevleri_cikar(cozumler)
    azami = a.azami_bosluk if a.azami_bosluk is not None else C.AZAMI_BOSLUK_DK
    r = CZ.min_arac_cizelgesi(
        gorevler, gecis_dk=a.gecis, bos_donus_dk=a.bos_donus, azami_bosluk_dk=azami
    )

    k = SU.SurucuKurallari(
        azami_gunluk_calisma_dk=a.gunluk,
        azami_kesintisiz_surus_dk=a.kesintisiz,
        zorunlu_mola_dk=a.mola,
    )
    n, vardiyalar = SU.surucu_ihtiyaci(r.zincirler, k, a.bos_donus)
    o = SU.ozet(vardiyalar, r.min_arac, k)

    print(
        R.tablo(
            ["Kural (varsayım)", "Değer"],
            [
                ["Azami günlük çalışma", f"{k.azami_gunluk_calisma_dk} dk"],
                ["Azami kesintisiz sürüş", f"{k.azami_kesintisiz_surus_dk} dk"],
                ["Zorunlu mola", f"{k.zorunlu_mola_dk} dk"],
                ["Azami vardiya yayılımı", f"{k.azami_vardiya_yayilimi_dk} dk"],
            ],
        )
    )

    print(
        "\n"
        + R.tablo(
            ["Ölçüt", "Değer"],
            [
                ["Minimum ARAÇ", f"{r.min_arac}"],
                ["Minimum SÜRÜCÜ", f"{n}"],
                ["Sürücü / araç", f"{o['oran']}"],
                ["Ortalama çalışma", f"{o['ort_calisma_dk']} dk"],
                ["En uzun çalışma", f"{o['maks_calisma_dk']} dk"],
                ["En uzun vardiya yayılımı", f"{o['maks_yayilim_dk']} dk"],
                ["İhlalli vardiya", f"{o['ihlalli_vardiya']}"],
            ],
        )
    )

    bolunen = [z for z in r.zincirler if len(SU.zinciri_bol(z, k, a.bos_donus)) > 1]
    print(
        f"\n  {len(bolunen)} araç zinciri tek sürücüye SIĞMIYOR (toplam {len(r.zincirler)} zincir):"
    )
    for z in sorted(bolunen, key=lambda x: x[-1].bit_dk - x[0].bas_dk, reverse=True)[:5]:
        vs = SU.zinciri_bol(z, k, a.bos_donus)
        yay = z[-1].bit_dk - z[0].bas_dk
        print(
            f"     {R._saat(z[0].bas_dk)}–{R._saat(z[-1].bit_dk)} "
            f"({yay // 60} sa {yay % 60} dk) → {len(vs)} sürücü:  "
            + "  |  ".join(" → ".join(g.sefer for g in v.gorevler) for v in vs)
        )

    if o["ihlalli_vardiya"]:
        print("\n  ⚠️  Bölmeye rağmen ihlal kalan vardiyalar var — tek görevin")
        print("      kendisi sınırı aşıyor demektir. Görev süresine bakın.")

    print("\n📌 Yönetime sunulacak cümle:")
    print(f"   'Model {r.min_arac} ARAÇ diyor; ama bu {n} SÜRÜCÜ demek.'")
    print("   Sözleşmede sürücü ücreti araç bedelinin içinde mi, ayrı mı?")
    print("   Zincirleme tavsiyesinin maliyet etkisi buna bağlı.")


# ──────────────────────────────────────────────────────────────────────────
def komut_dayaniklilik(a) -> None:
    """'N araç yeter' değil, 'N araç günlerin %X'inde yeter'.

    Devamsızlık, plansız katılım ve trafik sapması Monte Carlo ile
    simüle edilir. Kapasite riski ile SÜRE riski ayrı raporlanır —
    çünkü araç eklemek yalnız birincisini çözer.
    """
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI
    _vardiya_dogrula(a)

    _baslik(f"DAYANIKLILIK — {a.vardiya} · stokastik hizmet düzeyi")
    _uyari(a, mm)
    print("🔴 Devamsızlık ve trafik sapma oranları VARSAYIMDIR. Devamsızlık")
    print("   İK'dan, trafik sapması Faz 0 GPS izlerinden gelmeli.\n")

    yv = aktif_yolcular(yolcular, a.vardiya)
    if not yv:
        print(f"{a.vardiya} seferinde yolcu yok.")
        return

    d = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
    c = _coz(a, yv, a.vardiya, d, mm, a.vardiya)
    if not c:
        print("Çözüm bulunamadı.")
        return

    baz = max(s.sure_dk for s in c.seferler)
    sinir = a.sinir or C.KISITLAR.maks_yolculuk_dk
    kapasiteler = [x.kapasite for x in SOL.filo_olustur()]
    model = DY.BelirsizlikModeli(
        devamsizlik_orani=a.devamsizlik,
        trafik_sapma=a.trafik_sapma,
    )

    if isinstance(_model(a), G.SentetikTrafik):
        print("  ⚠️  SENTETİK seyahat modeli kullanılıyor. Sentetik süreler")
        print("      gerçek yollardan belirgin şekilde KISA çıkıyor; bu da")
        print("      süre riskini SIFIR gösterip gizliyor. Dayanıklılık")
        print("      analizi gerçek yol ağıyla koşulmalıdır.\n")

    print(
        R.tablo(
            ["Girdi", "Değer"],
            [
                ["Beklenen talep", f"{len(yv)} kişi"],
                ["Optimize çözümdeki araç", f"{c.arac_sayisi}"],
                ["En uzun rota (baz)", f"{baz:.0f} dk"],
                ["Süre sınırı", f"{sinir} dk"],
                ["Devamsızlık (varsayım)", f"%{100 * model.devamsizlik_orani:.0f}"],
                ["Plansız katılım (varsayım)", f"%{100 * model.plansiz_katilim_orani:.0f}"],
                ["Trafik sapması (varsayım)", f"%{100 * model.trafik_sapma:.0f}"],
                ["Simülasyon", f"{a.gun} gün"],
            ],
        )
    )

    taban = max(1, c.arac_sayisi - 2)
    araclar = a.araclar or list(range(taban, min(taban + 6, len(kapasiteler)) + 1))
    t = DY.hizmet_tablosu(len(yv), kapasiteler, baz, sinir, model, araclar, a.gun)

    print(
        "\n"
        + R.tablo(
            ["Araç", "Koltuk", "Hizmet düzeyi", "Kapasite yetmez", "Süre aşılır"],
            [
                [
                    str(x["arac"]),
                    str(x["koltuk"]),
                    f"%{x['hizmet_duzeyi']}",
                    f"%{x['kapasite_yetmedigi_gun']}",
                    f"%{x['sure_asildigi_gun']}",
                ]
                for x in t
            ],
        )
    )

    if t:
        print(
            f"\n  Talep dağılımı: ortanca {t[0]['talep_p50']} kişi · "
            f"p95 {t[0]['talep_p95']} kişi  (beklenen {len(yv)})"
        )

    n95, esik = DY.gereken_arac(len(yv), kapasiteler, 0.95, model, a.gun)
    print(f"\n  %95 KAPASİTE hizmet düzeyi için: {n95} araç (p95 talep {esik} kişi)")

    # süre riski araç sayısından bağımsız mı?
    sure_riskleri = {x["sure_asildigi_gun"] for x in t}
    if len(sure_riskleri) == 1 and sure_riskleri != {0.0}:
        risk = sure_riskleri.pop()
        print(f"\n  🔴 Araç EKLEMEK süre riskini çözmüyor — %{risk} sabit kalıyor.")
        print("     Süre riski ayrı bir kaldıraç ister: kademeli varış, durak")
        print("     azaltma veya sınırı gevşetme. Filo büyütmek para harcar,")
        print("     sorunu çözmez.")
        print(
            f"     Baz rota {baz:.0f} dk, sınır {sinir} dk — pay yalnızca "
            f"%{100 * (sinir - baz) / max(baz, 1):.0f}."
        )

    kendi = next((x for x in t if x["arac"] == c.arac_sayisi), None)
    saha = next((x for x in t if x["arac"] == C.SAHA_FILO_ADEDI), None)
    print("\n📌 Yönetime sunulacak cümle:")
    print(f"   'Model {c.arac_sayisi} araç diyor' DEĞİL;")
    if kendi:
        print(
            f"   '{c.arac_sayisi} araç günlerin %{kendi['hizmet_duzeyi']}'inde yeter"
            + (
                f"; mevcut {C.SAHA_FILO_ADEDI} araç %{saha['hizmet_duzeyi']}'ine karşılık gelir."
                if saha
                else "."
            )
        )
    print("   Fark, filoyu büyütmekle KAPANMIYOR — kalan risk süre riski.")


# ──────────────────────────────────────────────────────────────────────────
def komut_kisit(a) -> None:
    """Şoförün yerel bilgisi — yasak/saatli/zor bölgelerin ETKİSİNİ ölçer.

    Optimizatör haritada var olan her sokağı kullanılabilir sanıyor.
    Şoför bilir ki bilmez: alt geçit yüksekliği, pazar günü kapanan cadde,
    otobüsün dönemediği köşe. Bu bilgi modele girmezse çıktı sahada
    uygulanamaz ve şoför "bu iş böyle olmaz" der — projeyi öldüren cümle.
    """
    yolcular = _veri()
    _vardiya_dogrula(a)
    _baslik(f"SAHA KISITLARI — şoförün yerel bilgisi · {a.vardiya}")

    kisitlar = C.SAHA_KISITLARI
    if not kisitlar:
        print("Bu senaryoda saha kısıtı tanımlı değil.")
        print("Senaryo JSON'una 'saha_kisitlari' listesi ekleyin.")
        return

    print("🔴 Aşağıdaki kısıtlar ÖRNEKTİR. Gerçeği Faz 0'da ŞOFÖRDEN alınacak.\n")
    print(
        R.tablo(
            ["Bölge", "Tip", "Yarıçap", "Saat", "Kaynak"],
            [
                [
                    k.ad,
                    k.tip,
                    f"{k.yaricap_m:.0f} m",
                    f"{k.baslangic}–{k.bitis}" if k.baslangic else "her zaman",
                    k.kaynak or "—",
                ]
                for k in kisitlar
            ],
        )
    )

    yv = aktif_yolcular(yolcular, a.vardiya)
    if not yv:
        print(f"\n{a.vardiya} seferinde yolcu yok.")
        return

    saat = next((v.saat_dk for v in C.VARDIYALAR if v.kod == a.vardiya), None)
    eski = C.SAHA_KISITLARI
    satirlar = []
    try:
        for etiket, kk in [("Kısıt YOK", []), ("Kısıt VAR", kisitlar)]:
            C.SAHA_KISITLARI = kk
            u = S.uygunluk_matrisi(
                yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume, saat_dk=saat
            )
            d = S.duraklara_cevir(u, S.kume_sec(u))
            # yürüme mesafesi: durak konumu ↔ çalışanın buluşma noktası
            # (`u.yurume` aday kodlarıyla anahtarlı; durak kodları D001…)
            ev = {y.kod: y.ev for y in yv}
            atanan = [mesafe_m(x.konum, ev[yk]) for x in d.values() for yk in x.yolcular]
            satirlar.append(
                [
                    etiket,
                    str(len(u.elenen_aday)),
                    str(len(d)),
                    f"{sum(atanan) / max(len(atanan), 1):.0f} m",
                    f"{max(atanan):.0f} m",
                    str(len(u.yasak_istisnasi)),
                ]
            )
            son = u
    finally:
        C.SAHA_KISITLARI = eski

    print(
        "\n"
        + R.tablo(["Durum", "Elenen aday", "Durak", "Ort. yürüme", "En uzun", "İstisna"], satirlar)
    )

    if son.yasak_istisnasi:
        ek = list(son.yasak_istisnasi.values())
        print(f"\n  ⚠️  {len(ek)} çalışan yasak bölgede oturuyor ve yürüme sınırını")
        print(
            f"      AŞMAK zorunda: ortalama +{sum(ek) / len(ek):.0f} m, en fazla +{max(ek):.0f} m."
        )
        print("      Bu kişilere sınır dışı atama YAPILDI (taşımasız bırakılmadı),")
        print("      ama sahada tek tek konuşulması gereken isimler bunlar.")

    print("\n  Elenen aday noktalar (ilk 10):")
    for kod, ad in list(son.elenen_aday.items())[:10]:
        print(f"     {kod:8s} ← {ad}")

    print("\n📌 Faz 0 sorusu: 'Haritada görünen ama aslında giremediğiniz")
    print("   yerler neresi? Hangi saatlerde? Neden?' — cevap buraya girecek.")


# ──────────────────────────────────────────────────────────────────────────
def komut_plan(a) -> None:
    """Seferi çözer ve sonucu KALICI bir plana çevirir.

    Bu tür servis operasyonları çoğunlukla kâğıt ve sözlü iletişimle yürür; bu komut kâğıdın
    yerini alacak çıktıyı üretir: şoför föyü, durak listesi ve atama tablosu.
    """
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI
    yv = aktif_yolcular(yolcular, a.vardiya)
    if not yv:
        print(f"'{a.vardiya}' seferinde aktif yolcu yok.", file=sys.stderr)
        sys.exit(1)

    _baslik(f"PLAN ÜRETİMİ — {a.vardiya}")
    _uyari(a, mm)

    d = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
    c = _coz(a, yv, a.vardiya, d, mm, "plan")
    if c is None:
        print(f"Plan üretilemedi: bu sefer {_neden_yok()}.")
        sys.exit(1)

    sn_ad = a.senaryo or ""
    p = PL.olustur(
        c,
        yv,
        _model(a),
        parametreler={
            "ek_yurume_m": a.ek_yurume,
            "sure_siniri_dk": C.KISITLAR.maks_yolculuk_dk,
            "gercek_yol": not getattr(a, "sentetik", False),
        },
        senaryo=sn_ad,
        senaryo_baslik=C.TESIS_ADI,
    )
    dizin = PL.kaydet(p, AY.plan_dizini())

    print(
        R.tablo(
            ["Ölçüt", "Değer"],
            [
                ["Plan kodu", p.kod],
                ["Üretim", p.uretim.replace("T", " ")],
                ["Sefer", f"{p.sefer} — {p.sefer_ad}"],
                ["Araç", str(p.ozet["arac"])],
                ["Durak", str(p.ozet["durak"])],
                ["Yolcu", str(p.ozet["yolcu"])],
                ["Toplam km", str(p.ozet["km"])],
            ],
        )
    )
    print(f"\nKaydedildi: {dizin}")
    for f in sorted(dizin.iterdir()):
        print(f"   {f.name}")
    print("\n📌 `foy.html` şoföre verilecek çıktıdır; çalışan kimliği içermez.")
    print("   `atamalar.csv` çalışan-durak eşleşmesi içerir — ŞOFÖRLE PAYLAŞILMAZ.")


# ──────────────────────────────────────────────────────────────────────────
def komut_veri_onar(a) -> None:
    """Denize/göle düşen noktaları onarır.

    Sentetik üretici ilçe merkezleri etrafına Gauss dağılımı serpiyor;
    kıyı ilçelerinde noktaların bir kısmı suya düşüyor ve haritada
    doğrudan görünüyor. Bu komut onları KENDİ İLÇESİNDE yeniden
    örnekliyor — kıyıya yapıştırmıyor, çünkü yapıştırmak bütün durakları
    sahil şeridinde toplar.
    """
    yolcular = _veri()
    model = _model(a)
    _baslik("VERİ ONARIMI — suya düşen noktalar")

    if not hasattr(model, "yakin_yol"):
        print("⚠️  Sentetik seyahat modeli açık; yol bilgisi olmadan onarım")
        print("    yapılamaz. --sentetik bayrağını kaldırıp tekrar deneyin.")
        return

    once = VO.denetle(yolcular, model, a.esik)
    print(f"Eşik: {a.esik:.0f} m (yola bu mesafeden uzak nokta suda sayılır)\n")
    if not once:
        print("✅ Suya düşen nokta yok.")
        return

    print(f"Onarım öncesi {len(once)} nokta eşiğin dışında:")
    for kod, uz in once[:10]:
        print(f"   {kod}  {uz:>6.0f} m")
    if len(once) > 10:
        print(f"   … {len(once) - 10} nokta daha")

    if a.denetle:
        print("\n(yalnız denetim — değişiklik yapılmadı; onarmak için --denetle'yi kaldırın)")
        return

    print("\nOnarılıyor…", file=sys.stderr)
    sonuc = VO.onar(yolcular, model, a.esik)
    VR.yaz(yolcular, VERI)
    print("\n" + sonuc.ozet())
    kalan = VO.denetle(yolcular, model, a.esik)
    print(f"\nOnarım sonrası eşiğin dışında: {len(kalan)} nokta")
    print(f"Kaydedildi: {VERI}")


# ──────────────────────────────────────────────────────────────────────────
def komut_senaryolar(a) -> None:
    """Mevcut senaryoları listeler."""
    kok = AY.senaryo_dizini()
    _baslik("SENARYOLAR")
    if not kok.exists():
        print("senaryolar/ klasörü yok.")
        return
    for yol in sorted(kok.glob("*.json")):
        sn = SEN.yukle(yol)
        print(f"\n▸ {yol.stem}   —   {sn.ad}")
        print(f"    tesis     : {sn.tesis_adi}")
        print(f"    seferler  : {len(sn.seferler)} ({', '.join(x.kod for x in sn.seferler)})")
        print(
            f"    filo      : {sn.toplam_arac()} araç, {sn.toplam_koltuk()} koltuk "
            f"({', '.join(f'{a_.adet}×{a_.kapasite}' for a_ in sn.filo)})"
        )
        print(f"    sözleşme  : {sn.maliyet_modeli}")
        print(f"    sahiplik  : {sn.arac_sahipligi} (azami boşluk {sn.etkin_azami_bosluk} dk)")
        for u in SEN.dogrula(sn):
            print(f"    ⚠️  {u}")
        dv = (sn.notlar or {}).get("dogrulanmamis") or []
        for x in dv:
            print(f"    🔴 doğrulanmamış: {x}")
    print("\nKullanım:  cli.py <komut> --senaryo <ad>")


# ──────────────────────────────────────────────────────────────────────────
def komut_saha(a) -> None:
    """Faz 0 — GPS izini modele aktar."""
    from datetime import datetime

    _baslik("FAZ 0 — SAHA VERİSİ AKTARIMI")

    if a.islem == "ornek":
        # sahaya gitmeden boru hattını sınamak için sentetik iz
        yolcular = _veri()
        yv = aktif_yolcular(yolcular, a.vardiya)
        d = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
        c = _coz(a, yv, a.vardiya, d, a.maliyet or C.MALIYET_MODELI, "örnek")
        if c is None:
            print("Çözüm üretilemedi.")
            return
        sf = max(c.seferler, key=lambda x: len(x.durak_kodlari))
        noktalar = [c.duraklar[k].konum for k in sf.durak_kodlari] + [C.TESIS_KONUM]
        bas = datetime(2026, 7, 30, sf.kalkis_dk // 60, sf.kalkis_dk % 60)
        yol = SH.ornek_iz_uret(noktalar, bas, CIKTI / "ornek_iz.gpx")
        print(f"Örnek GPX izi üretildi: {yol}")
        print(f"  {len(noktalar)} durak · kalkış {R._saat(sf.kalkis_dk)}")
        print("\n⚠️  Bu SENTETİK bir izdir; gerçek saha kaydının yerini tutmaz.")
        print("    Amacı, sahaya gitmeden aktarım ve kalibrasyon kodunu sınamak.")
        print(f"\nSonraki adım:  cli.py saha aktar --iz {yol}")
        return

    if not a.iz:
        print("--iz ile bir GPX/CSV dosyası verin.", file=sys.stderr)
        sys.exit(1)

    yol = Path(a.iz)
    g = SH.sefer_cozumle(
        yol, etiket=a.etiket or yol.stem, asgari_bekleme_sn=a.bekleme, yaricap_m=a.yaricap
    )

    print(
        R.tablo(
            ["Ölçüt", "Değer"],
            [
                ["İz dosyası", yol.name],
                ["Nokta sayısı", f"{g.nokta_sayisi}"],
                ["Başlangıç → bitiş", f"{g.baslangic:%H:%M} → {g.bitis:%H:%M}"],
                ["Toplam süre", f"{g.sure_dk:.1f} dk"],
                ["Yolda geçen", f"{g.hareket_dk:.1f} dk"],
                ["Duraklamada geçen", f"{g.sure_dk - g.hareket_dk:.1f} dk"],
                ["Toplam mesafe", f"{g.toplam_km:.1f} km"],
                ["Ortalama hız", f"{g.ort_hiz_kmh:.1f} km/sa"],
                ["Tespit edilen duraklama", f"{len(g.duraklar)}"],
            ],
        )
    )

    print(
        "\n"
        + R.tablo(
            ["#", "Saat", "Bekleme", "Konum"],
            [
                [
                    str(d.sira),
                    f"{d.varis:%H:%M:%S}",
                    f"{d.bekleme_sn:.0f} sn",
                    f"{d.lat:.5f}, {d.lon:.5f}",
                ]
                for d in g.duraklar[: a.limit]
            ],
        )
    )
    if len(g.duraklar) > a.limit:
        print(f"... ({len(g.duraklar) - a.limit} duraklama daha)")

    cikti = CIKTI / f"duraklar_{yol.stem}.csv"
    SH.duraklari_csv_yaz(g, cikti)
    print(f"\n📄 Durak listesi: {cikti}")
    print("   'binen' sütunu BOŞ — GPS kaç kişi bindiğini bilemez, gözlemci sayar.")
    print("\n⚠️  Otomatik tespit gözden geçirilmeli: kırmızı ışıkta bekleme durak")
    print("    sayılmamalı; yolcu binmeyen duraklama silinmelidir.")

    if a.kalibre:
        print(f"\n{'─' * 78}\nTRAFİK KALİBRASYONU\n{'─' * 78}")
        try:
            k = KB.sefer_kalibre_et(g, _model(a))
        except ValueError as e:
            print(f"Kalibrasyon yapılamadı: {e}")
            return
        print(KB.rapor([k]))
        yeni, uyarilar = KB.katsayi_tablosu_uret([k])
        print(
            f"\nÖnerilen katsayı ({k.saat:02d}:00): {k.mevcut_katsayi:.2f} → {k.gercek_katsayi:.2f}"
        )
        for u in uyarilar:
            print(f"  ⚠️  {u}")
        print("\n📌 Katsayıyı kalıcı yapmak için senaryo dosyasına yazın;")
        print("   tek ölçüme dayanan katsayı ile yönetime sayı sunulmaz.")


# ──────────────────────────────────────────────────────────────────────────
def komut_yolcu(a) -> None:
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI

    if a.islem == "listele":
        _baslik(f"Yolcular ({sum(1 for y in yolcular if y.aktif)} aktif)")
        print(
            R.tablo(
                ["Kod", "Bölge", "Segment", "Çıkış", "Yürüme", "Durum"],
                [
                    [
                        y.kod,
                        y.bolge,
                        y.segment,
                        y.cikis,
                        f"{y.mevcut_yurume_m:.0f} m",
                        "aktif" if y.aktif else "pasif",
                    ]
                    for y in yolcular[: a.limit]
                ],
            )
        )
        if len(yolcular) > a.limit:
            print(f"... ({len(yolcular) - a.limit} kayıt daha)")
        return

    def coz_hepsi():
        yv = aktif_yolcular(yolcular, a.vardiya)
        d = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
        c = _coz(a, yv, a.vardiya, d, mm, "")
        if c is None:
            print("Bu sefer bu kısıtlarla çözülemedi — etki ölçülemiyor.", file=sys.stderr)
            return yv, None
        return yv, K.hesapla(c, yv, mm)

    yv_once, k_once = coz_hepsi()

    if a.islem == "ekle":
        bolge = next((b for b in C.BOLGELER if b.ad.lower().startswith(a.bolge.lower())), None)
        if bolge is None:
            print(f"Bölge bulunamadı: {a.bolge}")
            print("Seçenekler: " + ", ".join(b.ad for b in C.BOLGELER))
            return
        rng = random.Random()
        r = abs(rng.gauss(0, bolge.yayilim_km * 1000 / 2))
        ev = _kaydir(bolge.merkez, r, rng.uniform(0, 2 * math.pi))
        nk = _kaydir(ev, rng.uniform(*C.MEVCUT_YURUME_ARALIGI_M), rng.uniform(0, 2 * math.pi))
        v = next(x for x in C.VARDIYALAR if x.kod == a.vardiya)
        cikis = a.vardiya if v.yon == "donus" else "C19"
        seg = {"C15": "yonetici", "C17": "beyaz_yaka"}.get(cikis, "uretim")
        yeni = Yolcu(
            kod=f"P{len(yolcular) + 1:03d}",
            bolge=bolge.ad,
            ev=(round(ev[0], 6), round(ev[1], 6)),
            mevcut_nokta=(round(nk[0], 6), round(nk[1], 6)),
            segment=seg,
            cikis=cikis,
        )
        yolcular.append(yeni)
        etiket = f"+ {yeni.kod} eklendi ({bolge.ad}, {seg}, {cikis})"
    else:
        hedef = next((y for y in yolcular if y.kod == a.kod), None)
        if hedef is None:
            print(f"Yolcu bulunamadı: {a.kod}")
            return
        hedef.aktif = False
        etiket = f"− {hedef.kod} çıkarıldı ({hedef.bolge})"

    VR.yaz(yolcular, VERI)
    _, k_sonra = coz_hepsi()

    v = next(x for x in C.VARDIYALAR if x.kod == a.vardiya)
    _baslik(f"{etiket} — {v.ad} yeniden optimize edildi")
    if k_once is None or k_sonra is None:
        print(f"Önce/sonra kıyası yapılamadı: bu sefer {_neden_yok()}.")
        print("Değişiklik kaydedildi; etkisini görmek için süre sınırını veya")
        print("filoyu senaryo dosyasından gevşetin.")
        return
    k_once.etiket, k_sonra.etiket = "Önce", "Sonra"
    print(R.karsilastirma_tablosu(k_once, k_sonra))

    dk = k_sonra.gunluk_maliyet_tl - k_once.gunluk_maliyet_tl
    print(f"\nBu değişikliğin günlük maliyet etkisi: {dk:+,.0f} TL".replace(",", "."))
    print(f"Yıllık: {dk * K.ISGUNU_YIL:+,.0f} TL".replace(",", "."))
    print("\n→ Yeni çalışan eklemenin maliyeti artık GÖRÜNÜR.")
    print("  Mevcut sistemde bu etki hiç ölçülmüyordu.")


def _harita_seferleri(a) -> list[str]:
    """`--vardiyalar` listesini senaryoya göre çözer ve doğrular.

    ⚠️ 17.08.2026 — argparse varsayılanı `["GG", "C07"]` idi: tek bir
    tesisin sefer kodları koda gömülüydü. Başka senaryoda (Bursa: V1G/V2G/V3G) bu
    kodlar yok ve komut ham `StopIteration` ile çöküyordu. Senaryo bazlı
    varsayılan + temiz hata mesajı.
    """
    kodlar = [v.kod for v in C.VARDIYALAR]
    if not a.vardiyalar:
        gelis = [v.kod for v in C.VARDIYALAR if v.yon == "gelis"]
        donus = [v.kod for v in C.VARDIYALAR if v.yon == "donus"]
        secim = (gelis[:1] + donus[-1:]) or kodlar[:2]
        print(f"Sefer verilmedi — senaryodan seçildi: {', '.join(secim)}", file=sys.stderr)
        return secim

    gecersiz = [k for k in a.vardiyalar if k not in kodlar]
    if gecersiz:
        print(f"Geçersiz sefer kodu: {', '.join(gecersiz)}", file=sys.stderr)
        print(f"Bu senaryodaki seferler: {', '.join(kodlar)}", file=sys.stderr)
        sys.exit(2)
    return list(a.vardiyalar)


# ──────────────────────────────────────────────────────────────────────────
def komut_harita(a) -> None:
    yolcular = _veri()
    mm = a.maliyet or C.MALIYET_MODELI
    _uyari(a, mm)
    cozumler = []
    for kod in _harita_seferleri(a):
        yv = aktif_yolcular(yolcular, kod)
        if not yv:
            continue
        d = S.birlestir(yv, maks_yurume_m=a.yurume, maks_ek_yurume_m=a.ek_yurume)
        c = _coz(a, yv, kod, d, mm, f"optimize ek ≤{a.ek_yurume:.0f} m")
        if c:
            cozumler.append(c)

    print("Gerçek yol geometrisi çekiliyor…")
    yol = R.harita(cozumler, yolcular, CIKTI / "rota_haritasi.html", seyahat=_model(a))
    _baslik("Harita üretildi")
    print(f"Dosya: {yol}")
    print(f"Tarayıcıda aç:  open {yol}")


# ──────────────────────────────────────────────────────────────────────────
def _senaryo_on_yukle(argv: list[str]) -> None:
    """Parser kurulmadan ÖNCE senaryoyu uygula.

    `--vardiya` seçenekleri C.VARDIYALAR'dan türetiliyor; senaryo sonradan
    uygulanırsa yeni sefer kodları reddedilir. Bu yüzden argümanı elle
    ayıklayıp önce uyguluyoruz.
    """
    global VERI
    ad = None
    for i, x in enumerate(argv):
        if x == "--senaryo" and i + 1 < len(argv):
            ad = argv[i + 1]
        elif x.startswith("--senaryo="):
            ad = x.split("=", 1)[1]
    if not ad:
        # Senaryo verilmezse ana örnek senaryo kullanılır (web arayüzünün
        # varsayılanıyla aynı). Eskiden koda gömülü varsayılanlarla ve
        # senaryosuz bir veri dosyasıyla çalışıyordu.
        ad = VARSAYILAN_SENARYO
        if not (AY.senaryo_dizini() / f"{ad}.json").exists():
            return

    yol = Path(ad)
    if not yol.exists():
        yol = AY.senaryo_dizini() / f"{ad}.json"
    if not yol.exists():
        print(f"Senaryo bulunamadı: {ad}", file=sys.stderr)
        mevcut = sorted(AY.senaryo_dizini().glob("*.json"))
        print("Mevcut: " + ", ".join(x.stem for x in mevcut), file=sys.stderr)
        sys.exit(1)

    try:
        sen = SEN.yukle(yol)
    except SEN.SenaryoHatasi as e:
        print(f"Senaryo okunamadı — {e}", file=sys.stderr)
        sys.exit(1)
    uyarilar = C.senaryo_uygula(sen)
    # her senaryonun kendi veri dosyası — karışmasın
    VERI = VR.yolcu_dosyasi(yol.stem)

    print(f"📋 Senaryo: {sen.ad}  ({yol.name})", file=sys.stderr)
    print(
        f"   {sen.toplam_arac()} araç · {sen.toplam_koltuk()} koltuk · "
        f"{len(sen.seferler)} sefer · sahiplik={sen.arac_sahipligi} · "
        f"maliyet={sen.maliyet_modeli}",
        file=sys.stderr,
    )
    for u in uyarilar:
        print(f"   ⚠️  {u}", file=sys.stderr)
    dv = (sen.notlar or {}).get("dogrulanmamis") or []
    if dv:
        print(f"   🔴 Doğrulanmamış varsayım ({len(dv)})", file=sys.stderr)
    print(file=sys.stderr)


def main() -> None:
    _senaryo_on_yukle(sys.argv[1:])
    p = argparse.ArgumentParser(
        description="Personel servisi rota ve rotasyon optimizasyonu (prototip)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    alt = p.add_subparsers(dest="komut", required=True)

    def ortak(sp, vardiya=True):
        if vardiya:
            # ⚠️ choices= KULLANILMAZ. argparse seçenekleri import anında,
            # yani VARSAYILAN senaryo yüklüyken hesaplar; --senaryo ise sonra
            # uygulanır. Sonuç: başka bir senaryonun sefer kodları
            # ("V1G" gibi) geçersiz sayılıyordu. Doğrulama, senaryo
            # uygulandıktan SONRA yapılıyor (bkz. _vardiya_dogrula).
            sp.add_argument(
                "--vardiya", default=None, help="sefer kodu (senaryodaki koda göre değişir)"
            )
        sp.add_argument("--yurume", type=float, default=C.KISITLAR.maks_yurume_m)
        sp.add_argument(
            "--ek-yurume", dest="ek_yurume", type=float, default=C.KISITLAR.maks_ek_yurume_m
        )
        sp.add_argument(
            "--sure",
            type=int,
            default=40,
            help="çözücü süre limiti (sn) — kısa tutmak araç sayısını gereksiz yüksek gösterebilir",
        )
        sp.add_argument("--maliyet", choices=["arac_basi", "km_basi", "karma"], default=None)
        sp.add_argument(
            "--sentetik", action="store_true", help="OSRM yerine çevrimdışı tahmin kullan"
        )
        sp.add_argument(
            "--senaryo",
            default=None,
            help="senaryo dosyası (senaryolar/ altındaki ad veya tam yol)",
        )

    s = alt.add_parser("uret", help="sentetik yolcu üret")
    s.add_argument(
        "--adet",
        type=int,
        default=None,
        help="çalışan sayısı (varsayılan: senaryodaki değer, yoksa koltukların %%85'i)",
    )
    s.add_argument("--tohum", type=int, default=None)
    s.add_argument(
        "--sentetik", action="store_true", help="yola oturtmayı atla (OSRM'siz, çevrimdışı)"
    )
    s.add_argument(
        "--senaryo", default=None, help="senaryo dosyası (senaryolar/ altındaki ad veya tam yol)"
    )
    s.set_defaults(fn=komut_uret)

    s = alt.add_parser("coz", help="bir seferi optimize et ve karşılaştır")
    s.add_argument("--kart", action="store_true")
    s.add_argument(
        "--dongu",
        type=int,
        default=0,
        help="durak seçimi ↔ rotalama döngüsü adım sayısı (0 = tek geçiş)",
    )
    s.add_argument("--tohum-dongu", dest="tohum_dongu", type=int, default=7)
    ortak(s)
    s.set_defaults(fn=komut_coz)

    s = alt.add_parser("senaryo", help="karar tablosu: ek yürüme ↔ kazanç")
    s.add_argument("--esikler", type=int, nargs="+", default=[150, 300, 500])
    ortak(s)
    s.set_defaults(fn=komut_senaryo)

    s = alt.add_parser("sure", help="karar tablosu: azami yolculuk süresi ↔ araç")
    s.add_argument(
        "--sureler",
        type=int,
        nargs="+",
        default=[60, 75, 90, 105],
        help="denenecek azami yolculuk süreleri (dk)",
    )
    ortak(s)
    s.set_defaults(fn=komut_sure)

    s = alt.add_parser("kademeli", help="kademeli varış — en büyük yapısal kaldıraç")
    s.add_argument(
        "--kademeler",
        type=int,
        nargs="+",
        default=[60, 75, 90, 105, 120],
        help="ikinci kademenin gecikmesi (dk)",
    )
    s.add_argument("--gecis", type=int, default=10, help="devir için geçiş payı (dk)")
    ortak(s)
    s.set_defaults(fn=komut_kademeli)

    s = alt.add_parser("ortak", help="senaryo üretimi + sistem geneli ortak seçim (BiRD)")
    ortak(s, vardiya=False)
    s.set_defaults(fn=komut_ortak)

    s = alt.add_parser("saha", help="Faz 0 — GPS izini modele aktar")
    s.add_argument("islem", choices=["aktar", "ornek"])
    s.add_argument("--iz", help="GPX veya CSV iz dosyası")
    s.add_argument("--etiket", default="")
    s.add_argument(
        "--bekleme", type=int, default=20, help="duraklama sayılması için asgari süre (sn)"
    )
    s.add_argument("--yaricap", type=float, default=35.0, help="duraklama tespit yarıçapı (m)")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument(
        "--kalibre", action="store_true", help="izi modelle karşılaştır, trafik katsayısı öner"
    )
    ortak(s)
    s.set_defaults(fn=komut_saha)

    s = alt.add_parser("surucu", help="araç zinciri → SÜRÜCÜ vardiyası (kaç sürücü?)")
    s.add_argument("--gecis", type=int, default=10, help="görevler arası geçiş payı (dk)")
    s.add_argument("--bos-donus", dest="bos_donus", type=int, default=20)
    s.add_argument("--azami-bosluk", dest="azami_bosluk", type=int, default=None)
    s.add_argument(
        "--gunluk", type=int, default=9 * 60, help="azami günlük çalışma (dk) ⚠️ varsayım"
    )
    s.add_argument(
        "--kesintisiz", type=int, default=4 * 60 + 30, help="azami kesintisiz sürüş (dk) ⚠️ varsayım"
    )
    s.add_argument("--mola", type=int, default=45, help="zorunlu mola (dk) ⚠️ varsayım")
    ortak(s, vardiya=False)
    s.set_defaults(fn=komut_surucu)

    s = alt.add_parser(
        "dayaniklilik",
        # argparse help'i %% ile kaçırılmalı — çıplak %X
        # `_expand_help` içinde biçim dizesi sanılıp çöküyor
        help="stokastik hizmet düzeyi — 'N araç günlerin %%X'inde yeter'",
    )
    s.add_argument("--gun", type=int, default=2000, help="simüle edilecek gün sayısı")
    s.add_argument("--araclar", type=int, nargs="+", default=None, help="denenecek araç sayıları")
    s.add_argument(
        "--devamsizlik",
        type=float,
        default=0.06,
        help="gün başına gelmeyen oranı ⚠️ varsayım, İK'dan alınmalı",
    )
    s.add_argument(
        "--trafik-sapma",
        dest="trafik_sapma",
        type=float,
        default=0.12,
        help="süre çarpanı standart sapması ⚠️ varsayım",
    )
    s.add_argument("--sinir", type=int, default=None, help="süre sınırı (dk, boş = senaryodan)")
    ortak(s)
    s.set_defaults(fn=komut_dayaniklilik)

    s = alt.add_parser("kisit", help="şoförün yerel bilgisi — yasak/saatli bölgelerin etkisi")
    ortak(s)
    s.set_defaults(fn=komut_kisit)

    s = alt.add_parser("plan", help="seferi çöz ve kalıcı plan + şoför föyü üret")
    ortak(s)
    s.set_defaults(fn=komut_plan)

    s = alt.add_parser("veri-onar", help="denize düşen noktaları onar")
    s.add_argument(
        "--esik",
        type=float,
        default=VO.KARA_ESIGI_M,
        help="yola azami uzaklık (m); üstü suda sayılır",
    )
    s.add_argument("--denetle", action="store_true", help="yalnız listele, değiştirme")
    ortak(s, vardiya=False)
    s.set_defaults(fn=komut_veri_onar)

    s = alt.add_parser("senaryolar", help="mevcut senaryoları listele")
    s.set_defaults(fn=komut_senaryolar, senaryo=None)

    s = alt.add_parser("cizelge", help="KESİN minimum filo (günlük araç çizelgesi)")
    s.add_argument("--gecis", type=int, default=10, help="görevler arası geçiş payı (dk)")
    s.add_argument(
        "--bos-donus",
        dest="bos_donus",
        type=int,
        default=20,
        help="konum değiştirmek için boş sürüş süresi (dk)",
    )
    s.add_argument(
        "--azami-bosluk",
        dest="azami_bosluk",
        type=int,
        default=None,
        help="araç bizi en fazla kaç dk bekler (boş = senaryodan)",
    )
    ortak(s, vardiya=False)
    s.set_defaults(fn=komut_cizelge)

    s = alt.add_parser("rotasyon", help="çakışan seferlerde araç devri")
    s.add_argument("--gecis", type=int, default=10, help="devir için gereken süre (dk)")
    ortak(s, vardiya=False)
    s.set_defaults(fn=komut_rotasyon)

    s = alt.add_parser("yolcu", help="yolcu ekle / sil / listele")
    s.add_argument("islem", choices=["ekle", "sil", "listele"])
    s.add_argument("--kod")
    s.add_argument("--bolge", default="Esenyurt")
    s.add_argument("--limit", type=int, default=25)
    ortak(s)
    s.set_defaults(fn=komut_yolcu)

    s = alt.add_parser("harita", help="offline HTML harita üret")
    # ⚠️ Varsayılan senaryodan türetilir — sabit kod listesi YAZILMAZ
    # (bkz. _harita_seferleri).
    s.add_argument(
        "--vardiyalar",
        nargs="+",
        default=None,
        help="sefer kodları (boş = senaryodan ilk geliş + son çıkış)",
    )
    ortak(s, vardiya=False)
    s.set_defaults(fn=komut_harita)

    a = p.parse_args()
    # Sefer kodu doğrulaması TEK YERDE — komutların kendi çağırmasına
    # bırakılınca unutuluyordu (bkz. _vardiya_dogrula).
    if "vardiya" in vars(a):
        _vardiya_dogrula(a)
    a.fn(a)


if __name__ == "__main__":
    main()

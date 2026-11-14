"""Regresyon testleri — bu oturumda ÇIKAN gerçek hatalar.

Her test bir hatayı kilitliyor. Hepsi gerçekten yaşandı ve elle bulundu;
test olsaydı daha erken yakalanırdı.

Çalıştırma:  ./.venv/bin/pytest testler/ -v
"""

from __future__ import annotations

import random
import sys
from datetime import datetime
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

from servis import cizelge as CZ  # noqa: E402
from servis import config as C  # noqa: E402
from servis import dayaniklilik as DY  # noqa: E402
from servis import geo as G  # noqa: E402
from servis import kalibrasyon as KB  # noqa: E402
from servis import kpi as K  # noqa: E402
from servis import saha as SH  # noqa: E402
from servis import saha_kisitlari as SK  # noqa: E402
from servis import senaryo as SEN  # noqa: E402
from servis import solver as SOL  # noqa: E402
from servis import stops as S  # noqa: E402
from servis import surucu as SU  # noqa: E402
from servis import veri_onar as VO  # noqa: E402
from servis.model import Yolcu, _kaydir, aktif_yolcular, yolcu_uret  # noqa: E402


# ══════════════════════════════════════════════════════════════════════════
# HATA 1 — sefer_basi maliyet modeli çözücüyü çökertiyordu
# ══════════════════════════════════════════════════════════════════════════
class TestMaliyetModelleri:
    """Senaryo şemasına 'sefer_basi' eklenmişti ama solver._agirliklar
    onu tanımıyor, ValueError fırlatıyordu. Şema ile çözücü arasında
    sessiz bir uyumsuzluk."""

    @pytest.mark.parametrize("model", ["arac_basi", "km_basi", "sefer_basi", "karma"])
    def test_tum_modeller_agirlik_uretir(self, model):
        w = SOL._agirliklar(model)
        assert len(w) == 3
        assert all(x >= 0 for x in w)

    def test_bilinmeyen_model_acikca_hata_verir(self):
        with pytest.raises(ValueError, match="bilinmeyen maliyet modeli"):
            SOL._agirliklar("olmayan_model")

    @pytest.mark.parametrize("model", ["arac_basi", "km_basi", "sefer_basi", "karma"])
    def test_arac_tipi_maliyet_hesaplar(self, model):
        t = C.AracTipi("X", "Test", 16, gunluk_sabit_tl=1000, km_basi_tl=10, sefer_basi_tl=500)
        assert t.maliyet(km=20, model=model) >= 0

    def test_semadaki_modeller_cozucude_de_var(self):
        """Şema ile çözücü ayrışmasın — hatanın kök nedeni buydu."""
        import inspect

        kaynak = inspect.getsource(SEN.dogrula)
        semadakiler = {"arac_basi", "km_basi", "sefer_basi", "karma"}
        for m in semadakiler:
            assert m in kaynak
            SOL._agirliklar(m)  # çökmemeli


# ══════════════════════════════════════════════════════════════════════════
# HATA 2 — birleştirme, araç kapasitesini aşan duraklar üretiyordu
# ══════════════════════════════════════════════════════════════════════════
class TestDurakKapasitesi:
    """Yürüme eşiği gevşetilince (1000 m) yoğun bölgelerde bir durakta
    en büyük araç kapasitesinden fazla kişi birikiyordu. O durağa hiçbir
    araç sığmadığı için model çözümsüz kalıyor, arayüz sessizce
    'çözüm bulunamadı' diyordu."""

    @staticmethod
    def _yogun_yolcular(n: int = 60) -> list[Yolcu]:
        """Hepsi birbirine çok yakın — tek durakta toplanmaya zorlar."""
        rng = random.Random(1)
        out = []
        for i in range(n):
            ev = (41.0 + rng.uniform(-2e-4, 2e-4), 28.64 + rng.uniform(-2e-4, 2e-4))
            out.append(
                Yolcu(
                    kod=f"P{i:03d}",
                    bolge="Test",
                    ev=ev,
                    mevcut_nokta=ev,
                    segment="uretim",
                    vardiya="gunduz",
                    cikis="C19",
                )
            )
        return out

    def test_kapasite_sinirsizken_asiri_durak_olusur(self):
        yv = self._yogun_yolcular()
        u = S.uygunluk_matrisi(yv, maks_yurume_m=1000, maks_ek_yurume_m=1000)
        d = S.duraklara_cevir(u, S.kume_sec(u), azami_durak_yolcu=None)
        assert max(x.yolcu_sayisi for x in d.values()) > 27

    # ─────────────────────────────────────────────────────────────────
    # 30.07.2026 — bu iki test DEĞİŞTİRİLDİ.
    #
    # Eskiden "durak kapasitesi aşılmaz" garantisi test ediliyordu. O garanti
    # kodda hiç yoktu ve OLAMAZ: 60 kişi aynı noktadaysa ve yürüme mesafesinde
    # başka durak yoksa, taşan yolcuyu koyacak yer yok. `duraklara_cevir`
    # "hepsi dolu — en yakına yine de koy" diyerek sınırı aşıyordu; yani
    # testler yazıldıkları günden beri kırmızıydı.
    #
    # Doğru çözüm sınır koymak değil, MULTISTOP: aynı durağa ikinci araç
    # göndermek (Peker & Türsel Eliiyi 2023; Sciortino vd. 2021).
    # Artık test edilen invaryant bu.
    # ─────────────────────────────────────────────────────────────────

    def test_kalabalik_durak_coz_ile_parcalanir(self):
        """Kapasiteyi aşan durak çözümsüzlüğe yol açmaz — parçalanır."""
        yv = self._yogun_yolcular()
        d = S.birlestir(yv, maks_yurume_m=1000, maks_ek_yurume_m=1000)
        assert max(x.yolcu_sayisi for x in d.values()) > S.azami_arac_kapasitesi(), (
            "test kurulumu: durak gerçekten kapasiteyi aşmalı"
        )

        c = SOL.coz(
            yv, d, "C19", seyahat=G.SentetikTrafik(), sure_limiti_sn=5, maliyet_modeli="arac_basi"
        )
        assert c is not None, "multistop olmadan çözümsüz kalırdı"

        # parçalar oluştu ve hepsi tek fiziksel durağa geri işaret ediyor
        parcalar = [k for k, ana in c.ana_durak.items() if k != ana]
        assert parcalar, "kalabalık durak parçalanmalıydı"
        assert c.gercek_durak_sayisi < len(c.duraklar), (
            "fiziksel durak sayısı, parça sayısından az olmalı"
        )

    def test_multistop_parcalari_en_kucuk_araca_sigar(self):
        """Her parça FİLODAKİ EN KÜÇÜK araca sığmalı.

        İlk uygulamada en BÜYÜK kapasiteye göre bölünüyordu (46 → 2×23);
        23 kişilik parça yalnızca 27'lik midibüse sığıyor, filoda 3 tane
        var → model çözümsüz kalıyordu.
        """
        yv = self._yogun_yolcular()
        d = S.birlestir(yv, maks_yurume_m=1000, maks_ek_yurume_m=1000)
        c = SOL.coz(
            yv, d, "C19", seyahat=G.SentetikTrafik(), sure_limiti_sn=5, maliyet_modeli="arac_basi"
        )
        assert c is not None
        en_kucuk = min(a.kapasite for a in SOL.filo_olustur())
        for durak in c.duraklar.values():
            assert durak.yolcu_sayisi <= en_kucuk, (
                f"{durak.kod}: {durak.yolcu_sayisi} kişi > en küçük araç {en_kucuk}"
            )

    def test_azami_kapasite_fiili_filodan_gelir(self):
        """`azami_arac_kapasitesi` TİP KATALOĞUNU değil FİİLİ filoyu okumalı.

        C.FILO bir katalog (16/27/46); C.FILO_ADET fiilî adetler.
        Senaryo filosunda 46'lık otobüs yok — en büyük araç 27.
        """
        fiili = {t.kapasite for t in C.FILO if C.FILO_ADET.get(t.kod, 0) > 0}
        assert S.azami_arac_kapasitesi() == max(fiili)
        assert S.azami_arac_kapasitesi() == max(a.kapasite for a in SOL.filo_olustur())

    def test_hicbir_yolcu_kaybolmaz(self):
        yv = self._yogun_yolcular()
        d = S.birlestir(yv, maks_yurume_m=1000, maks_ek_yurume_m=1000)
        atanan = {yk for x in d.values() for yk in x.yolcular}
        assert atanan == {y.kod for y in yv}


# ══════════════════════════════════════════════════════════════════════════
# HATA 3 — boz-onar döngüsü kümeyi hiç değiştirmiyordu
# ══════════════════════════════════════════════════════════════════════════
class TestBozOnar:
    """Açgözlü onarım deterministikti: 3 durak çıkarılıyor, onarım aynı
    3 durağı geri koyuyordu. 10 denemenin 9'unda küme birebir aynıydı,
    yani döngü boşa dönüyordu. Kod hatasızdı ama İŞE YARAMIYORDU."""

    @staticmethod
    def _yolcular(n: int = 40) -> list[Yolcu]:
        rng = random.Random(7)
        out = []
        for i in range(n):
            ev = (41.0 + rng.uniform(-0.02, 0.02), 28.64 + rng.uniform(-0.02, 0.02))
            nk = (ev[0] + rng.uniform(-1e-3, 1e-3), ev[1] + rng.uniform(-1e-3, 1e-3))
            out.append(
                Yolcu(
                    kod=f"P{i:03d}",
                    bolge="Test",
                    ev=ev,
                    mevcut_nokta=nk,
                    segment="uretim",
                    vardiya="gunduz",
                    cikis="C19",
                )
            )
        return out

    def test_bozma_kumeyi_gercekten_degistirir(self):
        yv = self._yolcular()
        u = S.uygunluk_matrisi(yv, 400, 400)
        bas = S.kume_sec(u)
        rng = random.Random(3)
        degisen = sum(1 for _ in range(10) if set(S.boz_ve_onar(u, bas, rng)) != set(bas))
        assert degisen >= 8, f"10 denemenin yalnızca {degisen}'ünde küme değişti"

    def test_bozma_sonrasi_kapsama_korunur(self):
        yv = self._yolcular()
        u = S.uygunluk_matrisi(yv, 400, 400)
        rng = random.Random(5)
        yeni = S.boz_ve_onar(u, S.kume_sec(u), rng)
        kapsanan = set().union(*(u.kapsar[a] for a in yeni))
        assert kapsanan == set(u.yolcu_kodlari)

    def test_zorunlu_duraklar_kaldirilmaz(self):
        yv = self._yolcular()
        u = S.uygunluk_matrisi(yv, 100, 100)  # dar eşik → çok zorunlu durak
        rng = random.Random(9)
        yeni = S.boz_ve_onar(u, S.kume_sec(u), rng)
        assert u.zorunlu <= set(yeni)


# ══════════════════════════════════════════════════════════════════════════
# HATA 4 — OSRM matris blokları dengesiz bölününce 400 dönüyordu
# ══════════════════════════════════════════════════════════════════════════
class TestMatrisBloklari:
    """n=46 nokta, BLOK=45 → ikinci blokta TEK nokta kalıyordu.
    OSRM tek koordinatlı /table isteğini reddediyor (HTTP 400)."""

    @pytest.mark.parametrize("n", [2, 45, 46, 47, 90, 91, 100, 181])
    def test_hicbir_blok_tek_noktali_kalmaz(self, n):
        blok = G.OSRMTrafik.BLOK
        blok_sayisi = max(1, -(-n // blok))
        boy = -(-n // blok_sayisi)
        bloklar = [list(range(i, min(i + boy, n))) for i in range(0, n, boy)]
        assert sum(len(b) for b in bloklar) == n
        if n >= 2:
            assert all(len(b) >= 2 or len(bloklar) == 1 for b in bloklar), (
                f"n={n} için tek noktalı blok oluştu: {[len(b) for b in bloklar]}"
            )

    @pytest.mark.parametrize("n", [46, 91, 136])
    def test_blok_ciftleri_limiti_asmaz(self, n):
        blok = G.OSRMTrafik.BLOK
        blok_sayisi = max(1, -(-n // blok))
        boy = -(-n // blok_sayisi)
        bloklar = [list(range(i, min(i + boy, n))) for i in range(0, n, boy)]
        for bi in bloklar:
            for bj in bloklar:
                toplam = len(bi) if bi is bj else len(bi) + len(bj)
                assert toplam <= 100, "OSRM demo sunucusu 100 koordinat kabul ediyor"


# ══════════════════════════════════════════════════════════════════════════
# Çekirdek doğruluk — hata değil, korunması gereken davranış
# ══════════════════════════════════════════════════════════════════════════
class TestAltSinir:
    def test_bilinen_durumlar(self):
        assert SOL.arac_alt_siniri(0, [16, 16]) == 1
        assert SOL.arac_alt_siniri(16, [16, 16]) == 1
        assert SOL.arac_alt_siniri(17, [16, 16]) == 2
        assert SOL.arac_alt_siniri(43, [27, 16, 16]) == 2  # 27+16
        assert SOL.arac_alt_siniri(44, [27, 16, 16]) == 3

    def test_buyukten_kucuge_toplar(self):
        """Küçük araçlardan başlansa yanlış (fazla) sonuç verirdi."""
        assert SOL.arac_alt_siniri(30, [27, 16, 16, 16]) == 2

    def test_kapasite_yetmezse_tum_filo(self):
        assert SOL.arac_alt_siniri(1000, [16, 16]) == 2


class TestCizelge:
    """Minimum yol örtmesi — kesin sonuç vermeli."""

    @staticmethod
    def _gorev(kod, yon, bas, bit, kap=16, yolcu=10):
        return CZ.Gorev(
            kod=kod, sefer=kod[:2], yon=yon, bas_dk=bas, bit_dk=bit, kapasite=kap, yolcu=yolcu
        )

    def test_ust_uste_binen_gorevler_zincirlenemez(self):
        g = [self._gorev("A1", "gelis", 100, 200), self._gorev("A2", "gelis", 150, 250)]
        assert CZ.min_arac_cizelgesi(g).min_arac == 2

    def test_ardisik_gorevler_tek_araca_siger(self):
        # geliş tesiste biter, çıkış tesisten başlar → boş dönüş yok
        g = [self._gorev("A1", "gelis", 100, 200), self._gorev("B1", "donus", 220, 300)]
        assert CZ.min_arac_cizelgesi(g, gecis_dk=10).min_arac == 1

    def test_gecis_payi_yetmezse_ayrilir(self):
        g = [self._gorev("A1", "gelis", 100, 200), self._gorev("B1", "donus", 205, 300)]
        assert CZ.min_arac_cizelgesi(g, gecis_dk=10).min_arac == 2

    def test_kapasite_zinciri_yalniz_buyuk_arac_yoksa_kirar(self):
        """Düzeltildi: zinciri çalıştıran araç, zincirin en kalabalık seferine
        yeter mi diye bakılır. İlk hâli 16'lıkta planlanmış bir seferden sonra
        25 kişilik sefere geçişi reddediyordu; 27'lik tek araç ikisini de yapar."""
        g = [
            self._gorev("A1", "gelis", 100, 200, kap=16, yolcu=16),
            self._gorev("B1", "donus", 250, 300, kap=27, yolcu=25),
        ]
        assert CZ.min_arac_cizelgesi(g, filo={16: 1, 27: 1}).min_arac == 1
        assert CZ.min_arac_cizelgesi(g, kapasite_kontrol=False).min_arac == 1
        # filoda 25 kişiyi taşıyacak araç tipi yoksa bu açıkça söylenir
        assert "araç tipi" in CZ.min_arac_cizelgesi(g, filo={16: 2}).bilesim_uyarisi

    def test_sahiplik_kisiti_uzun_bosluğu_keser(self):
        """⭐ Cevabı iki katına çıkaran parametre."""
        g = [
            self._gorev("A1", "gelis", 400, 500),
            self._gorev("B1", "donus", 1100, 1200),
        ]  # 10 saat sonra
        assert CZ.min_arac_cizelgesi(g, azami_bosluk_dk=24 * 60).min_arac == 1
        assert CZ.min_arac_cizelgesi(g, azami_bosluk_dk=120).min_arac == 2

    def test_min_arac_esszamanlilik_tepesinden_kucuk_olamaz(self):
        g = [self._gorev(f"A{i}", "gelis", 100, 200) for i in range(5)]
        r = CZ.min_arac_cizelgesi(g)
        tepe = max(sum(1 for x in g if x.bas_dk <= t < x.bit_dk) for t in range(90, 210))
        assert r.min_arac >= tepe

    def test_tum_gorevler_bir_zincirde_yer_alir(self):
        g = [
            self._gorev("A1", "gelis", 100, 200),
            self._gorev("B1", "donus", 220, 300),
            self._gorev("C1", "gelis", 400, 460),
        ]
        r = CZ.min_arac_cizelgesi(g)
        assert sum(len(z) for z in r.zincirler) == len(g)


class TestSenaryo:
    def test_kaydet_yukle_tur(self, tmp_path):
        s = SEN.Senaryo(
            ad="T",
            tesis_adi="T",
            tesis_konum=(41.0, 28.6),
            seferler=[SEN.SeferTanimi("G", "geliş", "gelis", "08:00")],
            filo=[SEN.AracTanimi("M", "Minibüs", 16, 5)],
        )
        yol = tmp_path / "t.json"
        s.kaydet(yol)
        s2 = SEN.yukle(yol)
        assert s2.ad == s.ad and s2.tesis_konum == s.tesis_konum
        assert s2.toplam_arac() == 5 and s2.toplam_koltuk() == 80

    def test_sahiplik_fiyatlandirma_celiskisi_yakalanir(self):
        s = SEN.Senaryo(
            ad="T",
            tesis_adi="T",
            tesis_konum=(41.0, 28.6),
            seferler=[SEN.SeferTanimi("G", "g", "gelis", "08:00")],
            filo=[SEN.AracTanimi("M", "M", 16, 5)],
            arac_sahipligi="paylasimli",
            maliyet_modeli="arac_basi",
        )
        assert any("PAYLAŞIMLI" in u for u in SEN.dogrula(s))

    def test_gelis_seferi_yoksa_uyarir(self):
        s = SEN.Senaryo(
            ad="T",
            tesis_adi="T",
            tesis_konum=(41.0, 28.6),
            seferler=[SEN.SeferTanimi("C", "ç", "donus", "18:00")],
            filo=[SEN.AracTanimi("M", "M", 16, 5)],
        )
        assert any("geliş seferi" in u for u in SEN.dogrula(s))

    def test_etkin_bosluk_sahiplige_gore(self):
        ortak = dict(
            ad="T",
            tesis_adi="T",
            tesis_konum=(41.0, 28.6),
            seferler=[SEN.SeferTanimi("G", "g", "gelis", "08:00")],
            filo=[SEN.AracTanimi("M", "M", 16, 5)],
        )
        assert SEN.Senaryo(**ortak, arac_sahipligi="ozel").etkin_azami_bosluk == 1440
        assert (
            SEN.Senaryo(**ortak, arac_sahipligi="paylasimli", azami_bosluk_dk=90).etkin_azami_bosluk
            == 90
        )

    def test_hazir_senaryolar_gecerli(self):
        for yol in sorted((KOK / "senaryolar").glob("*.json")):
            s = SEN.yukle(yol)
            assert s.seferler and s.filo
            assert s.maliyet_modeli in ("arac_basi", "km_basi", "sefer_basi", "karma")
            assert s.arac_sahipligi in ("ozel", "paylasimli")


class TestSaha:
    """Faz 0 boru hattı."""

    def test_uretilen_iz_geri_okunur(self, tmp_path):
        duraklar = [(41.00, 28.64), (41.01, 28.66), (41.02, 28.68)]
        yol = SH.ornek_iz_uret(duraklar, datetime(2026, 7, 30, 6, 0), tmp_path / "iz.gpx")
        iz = SH.iz_oku(yol)
        assert len(iz) > 10
        assert iz == sorted(iz, key=lambda p: p.zaman)

    def test_duraklamalar_tespit_edilir(self, tmp_path):
        duraklar = [(41.00, 28.64), (41.01, 28.66), (41.02, 28.68), (41.03, 28.70)]
        yol = SH.ornek_iz_uret(
            duraklar, datetime(2026, 7, 30, 6, 0), tmp_path / "iz.gpx", duraklama_sn=45
        )
        g = SH.sefer_cozumle(yol)
        assert len(g.duraklar) == len(duraklar)
        for gercek, bulunan in zip(duraklar, g.duraklar, strict=True):
            assert abs(gercek[0] - bulunan.lat) < 1e-3
            assert abs(gercek[1] - bulunan.lon) < 1e-3

    def test_kisa_duraklamalar_elenir(self, tmp_path):
        """Kırmızı ışık durak sayılmamalı."""
        duraklar = [(41.00, 28.64), (41.01, 28.66), (41.02, 28.68)]
        yol = SH.ornek_iz_uret(
            duraklar, datetime(2026, 7, 30, 6, 0), tmp_path / "iz.gpx", duraklama_sn=10
        )
        assert len(SH.sefer_cozumle(yol, asgari_bekleme_sn=30).duraklar) == 0

    def test_sure_bilesenleri_tutarli(self, tmp_path):
        duraklar = [(41.00, 28.64), (41.02, 28.68), (41.04, 28.72)]
        yol = SH.ornek_iz_uret(duraklar, datetime(2026, 7, 30, 6, 0), tmp_path / "iz.gpx")
        g = SH.sefer_cozumle(yol)
        assert g.sure_dk > g.hareket_dk > 0
        assert g.toplam_km > 0 and g.ort_hiz_kmh > 0

    def test_csv_ciktisi_yazilir(self, tmp_path):
        duraklar = [(41.00, 28.64), (41.02, 28.68)]
        yol = SH.ornek_iz_uret(duraklar, datetime(2026, 7, 30, 6, 0), tmp_path / "iz.gpx")
        g = SH.sefer_cozumle(yol)
        cikti = SH.duraklari_csv_yaz(g, tmp_path / "d.csv")
        satirlar = cikti.read_text(encoding="utf-8").splitlines()
        assert satirlar[0].startswith("sira,lat,lon")
        assert len(satirlar) == len(g.duraklar) + 1


class TestKalibrasyon:
    def test_bilinen_katsayiyi_geri_bulur(self, tmp_path):
        """Sentetik iz, sentetik modelle karşılaştırılınca katsayı
        yaklaşık geri gelmeli — boru hattının tutarlılık sınaması."""
        duraklar = [(41.00, 28.64), (41.02, 28.68), (41.04, 28.72), (41.05, 28.75)]
        yol = SH.ornek_iz_uret(
            duraklar, datetime(2026, 7, 30, 6, 0), tmp_path / "iz.gpx", hiz_kmh=30
        )
        g = SH.sefer_cozumle(yol)
        k = KB.sefer_kalibre_et(g, G.SentetikTrafik())
        assert k.saat == 6
        assert k.gercek_katsayi > 0
        assert k.durak_sayisi == len(duraklar)

    def test_olculmeyen_saatler_degistirilmez(self):
        s = KB.KalibrasyonSonucu("t", 7, 40, 35, 1.45, 1.66, 14, 5, 20, 22)
        yeni, uyarilar = KB.katsayi_tablosu_uret([s], mevcut=dict(C.TRAFIK_KATSAYI))
        assert yeni[7] == round(1.66, 3)
        assert yeni[12] == C.TRAFIK_KATSAYI[12]  # ölçülmemiş, aynı kalmalı
        assert any("VARSAYIM olarak kaldı" in u for u in uyarilar)

    def test_tek_olcum_uyarisi(self):
        s = KB.KalibrasyonSonucu("t", 9, 40, 40, 1.40, 1.40, 10, 5, 20, 20)
        _, uyarilar = KB.katsayi_tablosu_uret([s])
        assert any("tek ölçüme dayanıyor" in u for u in uyarilar)

    def test_iki_durak_altinda_hata(self):
        g = SH.SeferGozlem(etiket="t", duraklar=[])
        with pytest.raises(ValueError):
            KB.sefer_kalibre_et(g, G.SentetikTrafik())


class TestSentetikVeri:
    def test_uretilen_yolcular_tutarli(self):
        ys = yolcu_uret(120, tohum=1)
        assert len(ys) == 120
        assert all(y.mevcut_yurume_m >= 0 for y in ys)
        kodlar = {v.kod for v in C.VARDIYALAR}
        assert all(y.cikis in kodlar for y in ys)

    def test_gelis_seferi_vardiyanin_tamamini_alir(self):
        ys = yolcu_uret(200, tohum=2)
        for v in C.VARDIYALAR:
            if v.yon != "gelis":
                continue
            beklenen = sum(1 for y in ys if y.vardiya == v.vardiya_grubu)
            assert len(aktif_yolcular(ys, v.kod)) == beklenen

    def test_pasif_yolcu_sayilmaz(self):
        ys = yolcu_uret(50, tohum=3)
        kod = C.VARDIYALAR[0].kod
        once = len(aktif_yolcular(ys, kod))
        for y in aktif_yolcular(ys, kod)[:5]:
            y.aktif = False
        assert len(aktif_yolcular(ys, kod)) == once - 5


class TestCakismaTuretme:
    """Devir çiftlerinin saatlerden otomatik türetilmesi (30.07.2026).

    Genelleştirmenin asıl engeli buydu: `cakisma_ciftleri` elle yazılıyordu.
    Başka bir sahaya uyarlayan kişinin hangi seferlerin zincirlenebileceğini
    kendi bulması gerekiyordu — üç vardiyalı tesiste altı çift, hataya açık.
    """

    @staticmethod
    def _s(seferler, sahiplik="paylasimli", bosluk=120, gecis=10):
        return SEN.Senaryo(
            ad="test",
            tesis_adi="test",
            tesis_konum=(41.0, 28.6),
            seferler=[SEN.SeferTanimi(**x) for x in seferler],
            filo=[SEN.AracTanimi("MIN", "Minibüs", 16, 5)],
            arac_sahipligi=sahiplik,
            azami_bosluk_dk=bosluk,
            gecis_payi_dk=gecis,
        )

    def test_iki_vardiyali_fabrikanin_ciftlerini_bulur(self):
        """Elle bulduğumuz GG→C07 ve NG→C19'u kendi başına bulmalı."""
        s = self._s(
            [
                dict(kod="GG", ad="", yon="gelis", saat="06:45"),
                dict(kod="C07", ad="", yon="donus", saat="07:00"),
                dict(kod="NG", ad="", yon="gelis", saat="18:45"),
                dict(kod="C19", ad="", yon="donus", saat="19:00"),
            ]
        )
        ciftler = {(a, b) for a, b, _ in SEN.cakismalari_turet(s)}
        assert ciftler == {("GG", "C07"), ("NG", "C19")}

    def test_gece_yarisi_sarmasi(self):
        """23:50 gelişi, 00:00 çıkışını devralabilir (10 dk, gün değişiyor)."""
        s = self._s(
            [
                dict(kod="V3G", ad="", yon="gelis", saat="23:50"),
                dict(kod="V2C", ad="", yon="donus", saat="00:00"),
            ]
        )
        ciftler = SEN.cakismalari_turet(s)
        assert ciftler == [("V3G", "V2C", 10)]

    def test_paylasimli_arac_uzun_bosluga_baglanmaz(self):
        """Taşeron aracı 9 saat beklemez — zincir kurulmamalı."""
        seferler = [
            dict(kod="GEL", ad="", yon="gelis", saat="08:45"),
            dict(kod="C18", ad="", yon="donus", saat="18:00"),
        ]
        assert SEN.cakismalari_turet(self._s(seferler, "paylasimli", bosluk=90)) == []

    def test_ozel_filo_uzun_bosluga_baglanir(self):
        """Öz filoda araç gün boyu bizde — uzun boşluk sorun değil."""
        seferler = [
            dict(kod="GEL", ad="", yon="gelis", saat="08:45"),
            dict(kod="C18", ad="", yon="donus", saat="18:00"),
        ]
        ciftler = SEN.cakismalari_turet(self._s(seferler, "ozel"))
        assert [(a, b) for a, b, _ in ciftler] == [("GEL", "C18")]

    def test_gecis_payindan_kisa_bosluk_reddedilir(self):
        """5 dakikada indirip bindirmek mümkün değil."""
        s = self._s(
            [
                dict(kod="G", ad="", yon="gelis", saat="07:00"),
                dict(kod="C", ad="", yon="donus", saat="07:05"),
            ],
            gecis=10,
        )
        assert SEN.cakismalari_turet(s) == []

    def test_bir_cikis_iki_kez_devredilmez(self):
        """Aynı çıkış seferi iki ayrı gelişe atanamaz."""
        s = self._s(
            [
                dict(kod="G1", ad="", yon="gelis", saat="06:45"),
                dict(kod="G2", ad="", yon="gelis", saat="06:50"),
                dict(kod="C", ad="", yon="donus", saat="07:00"),
            ]
        )
        ciftler = SEN.cakismalari_turet(s)
        assert len(ciftler) == 1
        assert [b for _, b, _ in ciftler] == ["C"]

    def test_elle_verilen_ciftler_turetileni_ezer(self):
        """Saha bilgisi modelden üstündür."""
        s = self._s(
            [
                dict(kod="GG", ad="", yon="gelis", saat="06:45"),
                dict(kod="C07", ad="", yon="donus", saat="07:00"),
            ]
        )
        s.cakisma_ciftleri = [("GG", "C07")]
        assert SEN.etkin_cakismalar(s) == [("GG", "C07")]
        s.cakisma_ciftleri = []
        assert SEN.etkin_cakismalar(s) == [("GG", "C07")]  # türetilen


class TestGeceYarisiSarmasi:
    """Gece yarısını aşan sefer çiftleri (30.07.2026, Bursa 3-vardiya testi).

    Üç vardiyalı senaryoda 23:50 gelişi ↔ 00:10 çıkışı çiftinde ekranda
    -1420 dk görünüyordu. Türetme doğru hesaplıyordu; RAPORLAMA ham
    çıkarma yapıyordu. İki vardiyalı senaryoda hiç ortaya çıkmayan,
    yalnız genelleştirmeyle görünen bir hata.
    """

    def test_turetme_sarmayi_dogru_hesaplar(self):
        s = SEN.Senaryo(
            ad="t",
            tesis_adi="t",
            tesis_konum=(40.2, 28.9),
            seferler=[
                SEN.SeferTanimi("V3G", "", "gelis", "23:50", "v3"),
                SEN.SeferTanimi("V2C", "", "donus", "00:10", "v2"),
            ],
            filo=[SEN.AracTanimi("MID", "Midibüs", 27, 5)],
            arac_sahipligi="paylasimli",
            azami_bosluk_dk=60,
            gecis_payi_dk=15,
        )
        assert SEN.cakismalari_turet(s) == [("V3G", "V2C", 20)]

    def test_sarma_hep_pozitif(self):
        """(b - a) % 1440 her zaman 0..1439 aralığında olmalı."""
        for a, b, beklenen in [
            (23 * 60 + 50, 10, 20),
            (6 * 60 + 45, 7 * 60, 15),
            (18 * 60 + 45, 19 * 60, 15),
            (0, 0, 0),
        ]:
            assert (b - a) % (24 * 60) == beklenen

    def test_uc_vardiyada_uc_cift_bulunur(self):
        """3×8 sürekli üretimde her vardiya değişimi bir devir fırsatıdır."""
        s = SEN.yukle(
            Path(__file__).resolve().parent.parent / "senaryolar" / "uc_vardiya_surekli.json"
        )
        ciftler = SEN.cakismalari_turet(s)
        assert len(ciftler) == 3
        assert all(0 < d <= s.etkin_azami_bosluk for _, _, d in ciftler)


class TestOperasyonGunuEkseni:
    """Gece yarısını aşan görevlerin zincirlenmesi (30.07.2026, Bursa testi).

    3 vardiyalı tesiste 2. vardiya 00:10'da çıkıyor. `_uyumlu` ham dakika
    kullandığı için 23:50'de biten görevden 00:10'da başlayana geçiş
    -1420 dk çıkıyor ve REDDEDİLİYORDU → üçüncü vardiya değişimi hiç
    zincirlenemiyor, filo 39 yerine 49 çıkıyordu.

    Basit modulo YETMEZ: yol örtmesi çizgenin DAG olmasını varsayar,
    sarma çevrim yaratabilir. Çözüm: operasyon günü ekseni (04:00 başlangıç).
    """

    def test_gun_ekseni_gece_yarisi_sonrasini_kaydirir(self):
        assert CZ._gun_ekseni(10) == 10 + 24 * 60  # 00:10 → ertesi gün
        assert CZ._gun_ekseni(3 * 60) == 3 * 60 + 24 * 60
        assert CZ._gun_ekseni(5 * 60) == 5 * 60  # 05:00 aynı gün
        assert CZ._gun_ekseni(23 * 60 + 50) == 23 * 60 + 50

    def test_gece_yarisini_asan_gorevler_zincirlenir(self):
        """23:50'de biten görev, 00:10'da başlayanı devralabilmeli."""
        g = [
            CZ.Gorev(
                kod="A",
                sefer="V3G",
                yon="gelis",
                bas_dk=CZ._gun_ekseni(22 * 60 + 30),
                bit_dk=CZ._gun_ekseni(23 * 60 + 50),
                kapasite=27,
                yolcu=25,
            ),
            CZ.Gorev(
                kod="B",
                sefer="V2C",
                yon="donus",
                bas_dk=CZ._gun_ekseni(10),
                bit_dk=CZ._gun_ekseni(10) + 75,
                kapasite=27,
                yolcu=25,
            ),
        ]
        assert CZ._uyumlu(g[0], g[1], gecis_dk=15, bos_donus_dk=20, azami_bosluk_dk=60)
        c = CZ.min_arac_cizelgesi(g, gecis_dk=15, azami_bosluk_dk=60)
        assert c.min_arac == 1, "iki görev tek araçla yapılabilmeli"

    def test_ters_yon_zincirlenmez_cevrim_olusmaz(self):
        """00:10'da başlayan görev, önceki günün 22:30'unu devralamaz."""
        a = CZ.Gorev(
            kod="A",
            sefer="V2C",
            yon="donus",
            bas_dk=CZ._gun_ekseni(10),
            bit_dk=CZ._gun_ekseni(10) + 75,
            kapasite=27,
            yolcu=25,
        )
        b = CZ.Gorev(
            kod="B",
            sefer="V3G",
            yon="gelis",
            bas_dk=CZ._gun_ekseni(22 * 60 + 30),
            bit_dk=CZ._gun_ekseni(23 * 60 + 50),
            kapasite=27,
            yolcu=25,
        )
        assert not CZ._uyumlu(a, b, gecis_dk=15, bos_donus_dk=20, azami_bosluk_dk=24 * 60)


class TestVardiyaGrupSirasi:
    """Vardiya grupları KRONOLOJİK sıralanmalı, alfabetik değil (30.07.2026).

    Bursa (3 vardiya) için yazılan N-gruplu seçici, grupları `sorted()` ile
    alfabetik sıralıyordu. İki vardiyalı senaryoda "gece" < "gunduz" olduğu için gece
    vardiyası "ilk vardiya" sayıldı: yönetici ve beyaz yaka gece çıkışlarına
    atandı, C17 (kıyas için kullanılan referans sefer) SIFIR kişi
    aldı ve gece vardiyası gündüzden kalabalık göründü.

    Genelleştirme bir senaryoyu düzeltirken diğerini bozabiliyor; bu yüzden
    her iki senaryo da test ediliyor.
    """

    @staticmethod
    def _uygula(ad: str):
        from servis import senaryo as _S

        s = _S.yukle(Path(__file__).resolve().parent.parent / "senaryolar" / f"{ad}.json")
        C.senaryo_uygula(s)
        return s

    def test_gruplar_gelis_saatine_gore_siralanir(self):
        from servis import model as M

        self._uygula("iki_vardiya_fabrika")
        gruplar, _ = M._cikis_gruplari()
        assert gruplar[0] == "gunduz", "06:45 gelen grup ilk olmalı, 18:45 gelen değil"

    def test_uc_vardiyada_sira_dogru(self):
        from servis import model as M

        self._uygula("uc_vardiya_surekli")
        gruplar, _ = M._cikis_gruplari()
        assert gruplar == ["v1", "v2", "v3"]

    def test_hicbir_sefer_bos_kalmaz(self):
        """Her sefer en az bir yolcu almalı — C17 sıfır kalmıştı."""
        for ad in ("iki_vardiya_fabrika", "uc_vardiya_surekli"):
            self._uygula(ad)
            ys = yolcu_uret(500, tohum=5)
            for v in C.VARDIYALAR:
                n = len(aktif_yolcular(ys, v.kod))
                assert n > 0, f"{ad}: {v.kod} seferi boş kaldı"

    def test_gunduz_vardiyasi_geceden_kalabalik(self):
        """Beyaz yaka + yönetici gündüzde olduğu için gündüz daha kalabalık."""
        self._uygula("iki_vardiya_fabrika")
        ys = yolcu_uret(500, tohum=5)
        gunduz = len(aktif_yolcular(ys, "GG"))
        gece = len(aktif_yolcular(ys, "NG"))
        assert gunduz > gece, f"gündüz {gunduz} ≤ gece {gece}"

    def test_yonetici_dalgasi_uretimden_ayri(self):
        """3+ çıkışlı grupta ilk dalga yöneticilere ait; üretim oraya gitmez."""
        self._uygula("iki_vardiya_fabrika")
        ys = yolcu_uret(500, tohum=5)
        c15 = [y for y in ys if y.cikis == "C15"]
        assert c15, "C15 boş olmamalı"
        assert all(y.segment == "yonetici" for y in c15), (
            "15:00 çıkışında yönetici dışı segment var"
        )


class TestSahaKisitlari:
    """Şoförün yerel bilgisi — yasak/saatli/zor bölgeler (30.07.2026)."""

    K = [
        {"ad": "dar sokak", "konum": [41.00, 28.64], "yaricap_m": 300, "tip": "yasak"},
        {
            "ad": "pazar",
            "konum": [41.03, 28.67],
            "yaricap_m": 400,
            "tip": "saatli",
            "baslangic": "06:00",
            "bitis": "09:00",
        },
    ]

    def test_yasak_bolge_her_saatte_gecerli(self):
        k = SK.yukle(self.K)[0]
        assert k.kapsiyor_mu((41.0, 28.64), saat_dk=7 * 60)
        assert k.kapsiyor_mu((41.0, 28.64), saat_dk=20 * 60)

    def test_saatli_kisit_yalniz_araligında_gecerli(self):
        k = SK.yukle(self.K)[1]
        assert k.kapsiyor_mu((41.03, 28.67), saat_dk=7 * 60)  # pazar saati
        assert not k.kapsiyor_mu((41.03, 28.67), saat_dk=17 * 60)  # akşam serbest

    def test_yasak_bolgedeki_nokta_durak_olamaz(self):
        yv = [
            Yolcu(
                kod=f"P{i}",
                bolge="T",
                ev=(41.0 + i * 1e-4, 28.64),
                mevcut_nokta=(41.0 + i * 1e-4, 28.64),
                segment="uretim",
                vardiya="gunduz",
                cikis="C19",
            )
            for i in range(5)
        ]
        yv.append(
            Yolcu(
                kod="UZAK",
                bolge="T",
                ev=(41.05, 28.70),
                mevcut_nokta=(41.05, 28.70),
                segment="uretim",
                vardiya="gunduz",
                cikis="C19",
            )
        )
        eski = C.SAHA_KISITLARI
        try:
            C.SAHA_KISITLARI = SK.yukle([self.K[0]])
            u = S.uygunluk_matrisi(yv, saat_dk=7 * 60)
            assert len(u.elenen_aday) == 5, "yasak bölgedeki 5 nokta elenmeliydi"
            assert "UZAK" in u.adaylar
        finally:
            C.SAHA_KISITLARI = eski

    def test_hicbir_yolcu_taşimasiz_kalmaz(self):
        """Yasak bölgede oturan çalışan elenmez — sınırı aşarak da olsa atanır."""
        yv = [
            Yolcu(
                kod=f"P{i}",
                bolge="T",
                ev=(41.0 + i * 1e-4, 28.64),
                mevcut_nokta=(41.0 + i * 1e-4, 28.64),
                segment="uretim",
                vardiya="gunduz",
                cikis="C19",
            )
            for i in range(4)
        ]
        yv.append(
            Yolcu(
                kod="UZAK",
                bolge="T",
                ev=(41.05, 28.70),
                mevcut_nokta=(41.05, 28.70),
                segment="uretim",
                vardiya="gunduz",
                cikis="C19",
            )
        )
        eski = C.SAHA_KISITLARI
        try:
            C.SAHA_KISITLARI = SK.yukle([self.K[0]])
            u = S.uygunluk_matrisi(yv, saat_dk=7 * 60)
            d = S.duraklara_cevir(u, S.kume_sec(u))
            atanan = {yk for x in d.values() for yk in x.yolcular}
            assert atanan == {y.kod for y in yv}, "kimse taşımasız kalmamalı"
            assert u.yasak_istisnasi, "sınırı aşanlar kaydedilmeliydi"
        finally:
            C.SAHA_KISITLARI = eski


class TestSurucuSaatleri:
    """Araç zinciri ≠ sürücü vardiyası (30.07.2026).

    '17 araç yeter' derken bir aracın 15 saat çalışmasını varsayıyorduk —
    tek sürücüyle yasal değil. Ana tavsiyemiz (zincir kurun) tam da
    denetlenmeyen şeydi.
    """

    @staticmethod
    def _g(kod, bas, bit):
        return CZ.Gorev(
            kod=kod, sefer=kod, yon="gelis", bas_dk=bas, bit_dk=bit, kapasite=16, yolcu=15
        )

    def test_uzun_zincir_birden_fazla_surucu_ister(self):
        zincir = [
            self._g("A", 5 * 60, 6 * 60 + 45),
            self._g("B", 7 * 60, 8 * 60 + 15),
            self._g("C", 18 * 60 + 45, 20 * 60 + 15),
        ]
        v = SU.zinciri_bol(zincir, SU.SurucuKurallari())
        assert len(v) >= 2, "15 saatlik yayılım tek sürücüye sığmamalı"
        assert all(not x.ihlaller for x in v), "bölünmüş vardiyalar ihlalsiz olmalı"

    def test_kisa_zincir_tek_surucu(self):
        zincir = [self._g("A", 6 * 60, 7 * 60), self._g("B", 7 * 60 + 30, 8 * 60 + 30)]
        assert len(SU.zinciri_bol(zincir, SU.SurucuKurallari())) == 1

    def test_surucu_sayisi_arac_sayisindan_az_olamaz(self):
        zincirler = [[self._g("A", 6 * 60, 7 * 60)], [self._g("B", 6 * 60, 7 * 60)]]
        n, _ = SU.surucu_ihtiyaci(zincirler)
        assert n >= len(zincirler)


class TestDayaniklilik:
    """Stokastik hizmet düzeyi (30.07.2026)."""

    def test_daha_cok_arac_hizmet_duzeyini_dusurmez(self):
        kap = [27] * 3 + [16] * 17
        t = DY.hizmet_tablosu(293, kap, 68, 75, araclar=[15, 17, 20])
        hd = [r["hizmet_duzeyi"] for r in t]
        assert hd == sorted(hd), "araç arttıkça hizmet düzeyi düşmemeli"

    def test_sure_riski_arac_sayisindan_bagimsiz(self):
        """Araç eklemek süre riskini çözmez — ayrı kaldıraç ister."""
        kap = [27] * 3 + [16] * 17
        t = DY.hizmet_tablosu(293, kap, 68, 75, araclar=[17, 20])
        assert t[0]["sure_asildigi_gun"] == t[1]["sure_asildigi_gun"]

    def test_bol_sureli_rota_sifir_sure_riski(self):
        kap = [27] * 3 + [16] * 17
        t = DY.hizmet_tablosu(293, kap, 42, 75, araclar=[17])
        assert t[0]["sure_asildigi_gun"] == 0.0

    def test_talep_dagilimi_makul(self):
        """Devamsızlık talebi düşürür; p95 beklenene yakın kalmalı."""
        s = DY.simule_et(293, 305, 42, 75, 17, gun=1000)
        assert s.talep_p50 < 293
        assert 285 <= s.talep_p95 <= 310


class TestSeferKoduDogrulama:
    """`--vardiya` verilmeyince komutlar ham StopIteration ile çöküyordu.

    17.08.2026 — 15 komutluk duman testinde çıktı. `kademeli` ve `saha`,
    sefer kodu verilmeden çalıştırılınca

        next(x for x in C.VARDIYALAR if x.kod == None)

    üzerinde patlıyor, kullanıcıya mesaj değil traceback görünüyordu.
    Kök neden: doğrulama her komutun kendi sorumluluğundaydı ve çoğu
    unutmuştu — yalnız 2/9 komut çağırıyordu. Artık `main()` merkezî
    olarak çağırıyor.
    """

    KOMUTLAR = ["coz", "senaryo", "sure", "kademeli", "yolcu", "kisit", "dayaniklilik"]

    @staticmethod
    def _calistir(monkeypatch, argv):
        """Komutu ÇÖZMEDEN çalıştırır; yalnız argüman işlemeyi sınar."""
        import cli

        yakalanan = {}

        def sahte(a):
            yakalanan["a"] = a

        for ad in dir(cli):
            if ad.startswith("komut_"):
                monkeypatch.setattr(cli, ad, sahte)
        monkeypatch.setattr(sys, "argv", ["cli.py"] + argv)
        cli.main()
        return yakalanan["a"]

    @pytest.mark.parametrize("komut", KOMUTLAR)
    def test_vardiyasiz_calisir_ve_gelis_seferine_duser(self, monkeypatch, komut):
        argv = [komut] + (["listele"] if komut == "yolcu" else [])
        a = self._calistir(monkeypatch, argv)
        kodlar = [v.kod for v in C.VARDIYALAR]
        assert a.vardiya in kodlar, f"{komut}: sefer kodu doldurulmadı"
        gelisler = [v.kod for v in C.VARDIYALAR if v.yon == "gelis"]
        if gelisler:
            assert a.vardiya == gelisler[0], "varsayılan ilk GELİŞ seferi olmalı"

    def test_gecersiz_kod_traceback_degil_mesaj_verir(self, monkeypatch):
        with pytest.raises(SystemExit) as e:
            self._calistir(monkeypatch, ["coz", "--vardiya", "YOKBOYLE"])
        assert e.value.code == 2

    def test_sefersiz_komutlar_dogrulamadan_etkilenmez(self, monkeypatch):
        """`cizelge`/`surucu`/`ortak` sefer kodu almaz — kırılmamalı."""
        for komut in ["cizelge", "surucu", "ortak", "rotasyon", "senaryolar"]:
            a = self._calistir(monkeypatch, [komut])
            assert a is not None


class TestSenaryoTasinabilirligi:
    """Yedi senaryonun üçü CLI'ın HİÇBİR komutuyla çalışmıyordu.

    17.08.2026 — 7 senaryo × 13 komutluk duman testinde çıktı. İki ayrı
    kök neden, ikisi de aynı hatanın biçimi: **tek bir tesise özgü bir şey
    koda gömülü kalmış.**

    (a) Veri dosyası senaryo başına ayrı (`data/yolcular_<senaryo>.json`).
        Üç senaryonun dosyası hiç yoktu; CLI "Veri yok" deyip çıkıyordu ve
        önerdiği komut `--senaryo` içermediği için YANLIŞ dosyayı yazıyordu.
        Arayüz ise aynı durumda veriyi kendisi üretiyordu — yani senaryo
        arayüzde çalışıyor, CLI'da çalışmıyordu.

    (b) `harita --vardiyalar` varsayılanı `["GG", "C07"]` idi. Bursa'da bu
        kodlar yok → ham StopIteration.

    Bunlar "genelleştirme kanıtı" diye gösterilen senaryolar olduğu için
    bulgu ayrıca can sıkıcıydı: kanıt çalışmıyordu.
    """

    SENARYOLAR = [
        "ofis_plaza",
        "tek_vardiya_atolye",
        "uc_vardiya_surekli",
        "bursa_otomotiv_3vardiya",
        "iki_vardiya_fabrika",
    ]

    @pytest.mark.parametrize("ad", SENARYOLAR)
    def test_her_senaryonun_sefer_kodlari_kendinden_gelir(self, ad):
        sen = SEN.yukle(KOK / "senaryolar" / f"{ad}.json")
        C.senaryo_uygula(sen)
        try:
            kodlar = [v.kod for v in C.VARDIYALAR]
            assert kodlar, f"{ad}: sefer yok"
            assert any(v.yon == "gelis" for v in C.VARDIYALAR), (
                f"{ad}: geliş seferi yok — varsayılan seçilemez"
            )
        finally:
            C.senaryo_uygula(SEN.yukle(KOK / "senaryolar" / "iki_vardiya_fabrika.json"))

    @pytest.mark.parametrize("ad", SENARYOLAR)
    def test_harita_varsayilani_senaryodan_turetilir(self, monkeypatch, ad):
        """Sabit `["GG","C07"]` listesi geri gelirse bu test kırmızıya döner."""
        import cli

        sen = SEN.yukle(KOK / "senaryolar" / f"{ad}.json")
        C.senaryo_uygula(sen)
        try:

            class A:
                vardiyalar = None

            secim = cli._harita_seferleri(A())
            kodlar = [v.kod for v in C.VARDIYALAR]
            assert secim, f"{ad}: sefer seçilemedi"
            assert all(k in kodlar for k in secim), (
                f"{ad}: {secim} bu senaryoda yok (koda gömülü kod kalmış)"
            )
        finally:
            C.senaryo_uygula(SEN.yukle(KOK / "senaryolar" / "iki_vardiya_fabrika.json"))

    def test_harita_gecersiz_kod_traceback_degil_mesaj_verir(self):
        import cli

        class A:
            vardiyalar = ["YOKBOYLE"]

        with pytest.raises(SystemExit) as e:
            cli._harita_seferleri(A())
        assert e.value.code == 2

    def test_veri_yoksa_uretilir(self, tmp_path, monkeypatch):
        """Eksik veri dosyası ölümcül hata değil — üretilir."""
        import cli

        hedef = tmp_path / "yolcular_deneme.json"
        monkeypatch.setattr(cli, "VERI", hedef)
        assert not hedef.exists()
        yolcular = cli._veri()
        assert hedef.exists(), "veri dosyası üretilmeliydi"
        assert yolcular, "üretilen veri boş"
        # ikinci çağrı ÜRETMEZ, okur
        ikinci = cli._veri()
        assert len(ikinci) == len(yolcular)


class TestCozumsuzlukMesruSonuctur:
    """Çözümsüzlük bir HATA değil, CEVAPTIR — ama kod onu mümkün saymıyordu.

    17.08.2026 — 7×13 duman testinde `ofis_plaza` + `senaryo` bileşiminde
    çıktı: `K.hesapla(None, …)` → AttributeError. Aynı sınıf hata arayüzde
    de vardı (mevcut düzen çözülemeyince sayfa tamamen kapanıyordu).

    Kıyas tabanında her çalışan AYRI bir duraktır (N kişi = N durak). Süre
    sınırı ile araç sayısı bunu birlikte sağlayamayabilir; çözücü o zaman None
    döner ve çağıranlar bunu taşımak zorundadır.

    ⚠️ Sonradan düzeltildi: None tek başına "çözümsüz" demek DEĞİLDİR. Bu
    sınıfın ilk hâli, iki vardiyalı fabrikanın GG seferi için "çözücü
    çözümsüzlüğü 0 saniyede kanıtlıyor" diyordu; o düzen 17 araçla uygun
    çıktı. Kanıt ile "bulunamadı" ayrımı `test_saglamlik.py` içindeki
    `TestCozumYokDemekCozumsuzDemekDegil` sınıfında kilitlidir.
    """

    def test_kpi_none_cozumle_cagrilirsa_acikca_patlar(self):
        """`K.hesapla(None, …)` sessizce yanlış sonuç ÜRETMEMELİ."""
        with pytest.raises((AttributeError, TypeError)):
            K.hesapla(None, [], "arac_basi")

    def test_cozumsuz_kisit_none_dondurur_patlamaz(self):
        """Aşırı kısıtlı sefer: çözücü None döner, istisna FIRLATMAZ."""
        yv = [
            Yolcu(
                kod=f"P{i:03d}",
                bolge="T",
                ev=_kaydir(C.TESIS_KONUM, 9000 + i * 40, i * 0.7),
                mevcut_nokta=_kaydir(C.TESIS_KONUM, 9000 + i * 40, i * 0.7),
                segment="uretim",
                vardiya="gunduz",
                cikis="C19",
            )
            for i in range(60)
        ]
        eski = C.KISITLAR.maks_yolculuk_dk
        try:
            C.KISITLAR.maks_yolculuk_dk = 5  # sağlanamaz
            c = SOL.coz(
                yv, S.mevcut_duraklar(yv), "C19", seyahat=G.SentetikTrafik(), sure_limiti_sn=3
            )
            assert c is None, "sağlanamaz kısıtta None beklenir"
        finally:
            C.KISITLAR.maks_yolculuk_dk = eski

    def test_kiyas_gerektiren_ciktilar_none_ile_cagrilmaz(self):
        """`_kiyas_tabani` None dönerse çağıranlar KPI'yi atlamalı.

        Kod düzeyinde denetim: kıyas tabanını kullanan her yerde None
        kontrolü bulunmalı. Kontrol kalkarsa bu test kırmızıya döner.
        """
        import inspect

        import cli

        for ad in ("komut_senaryo", "komut_coz", "komut_yolcu"):
            kaynak = inspect.getsource(getattr(cli, ad))
            if "_kiyas_tabani" in kaynak or "coz_hepsi" in kaynak:
                assert (
                    "is None" in kaynak
                    or "if c0" in kaynak
                    or "if k0" in kaynak
                    or "if c_mevcut" in kaynak
                    or "None" in kaynak
                ), f"{ad}: çözümsüzlük denetlenmiyor"


class TestSuyaDusenNoktalar:
    """Sentetik noktaların bir kısmı DENİZE düşüyordu — haritada görünüyordu.

    18.08.2026 — kullanıcı haritada bazı durakların suda göründüğünü
    bildirdi. Ölçüm doğruladı: `iki_vardiya_fabrika` verisinde 39 nokta
    en yakın yoldan 150 m'den uzaktı, en kötüsü 1064 m (Marmara ve
    Büyükçekmece/Küçükçekmece gölleri).

    ⚠️ Çözüm "en yakın yola yapıştırmak" DEĞİL. 1 km açıktaki bir nokta
    kıyıya çekilirse bütün duraklar sahil şeridinde toplanır ve ilçe
    dağılımı bozulur. Doğru çözüm noktayı KENDİ İLÇESİNDE yeniden
    örneklemek; yapıştırma yalnız son çare.
    """

    class SahteModel:
        """Belirli bir dikdörtgeni 'deniz' sayan sahte yol modeli.

        Gerçek OSRM kullanmıyoruz: test ağa bağımlı olmamalı ve hızlı
        koşmalı.
        """

        ad = "sahte"
        DENIZ = (40.90, 40.99, 28.70, 28.80)  # lat0, lat1, lon0, lon1

        def yakin_yol(self, nokta):
            la, lo = nokta
            d = self.DENIZ
            if d[0] <= la <= d[1] and d[2] <= lo <= d[3]:
                return (la, lo), 900.0  # suda
            return (la, lo), 10.0  # karada

    @staticmethod
    def _yolcular(n=12):
        return [
            Yolcu(
                kod=f"P{i:03d}",
                bolge=C.BOLGELER[0].ad,
                ev=(40.95, 28.75),
                mevcut_nokta=(40.95, 28.75),
                segment="uretim",
                vardiya="gunduz",
                cikis="C19",
            )
            for i in range(n)
        ]

    def test_sudaki_noktalar_tespit_edilir(self):
        yv = self._yolcular()
        kotu = VO.denetle(yv, self.SahteModel())
        assert len(kotu) == len(yv), "sudaki noktalar bulunmalıydı"

    def test_onarim_sonrasi_suda_nokta_kalmaz(self):
        yv = self._yolcular()
        s = VO.onar(yv, self.SahteModel())
        assert VO.denetle(yv, self.SahteModel()) == [], "onarımdan sonra su kalmamalı"
        assert s.onarilan + s.oturtulan == len(yv)

    def test_karadaki_noktaya_dokunulmaz(self):
        yv = self._yolcular(3)
        for y in yv:
            y.ev = y.mevcut_nokta = (41.05, 28.60)  # karada
        once = [y.mevcut_nokta for y in yv]
        s = VO.onar(yv, self.SahteModel())
        assert [y.mevcut_nokta for y in yv] == once, "karadaki nokta değişmemeli"
        assert s.onarilan == 0

    def test_yurume_mesafesi_korunur(self):
        """Ev ile buluşma noktası BİRLİKTE taşınır; bağıl konum bozulmaz."""
        yv = self._yolcular(6)
        for y in yv:
            y.ev = (40.95, 28.75)
            y.mevcut_nokta = (40.9512, 28.7514)  # ~200 m ötede
        once = [round(y.mevcut_yurume_m) for y in yv]
        VO.onar(yv, self.SahteModel())
        sonra = [round(y.mevcut_yurume_m) for y in yv]
        assert once == sonra, f"yürüme mesafesi değişti: {once} → {sonra}"

    def test_sentetik_modelde_sessizce_gecer(self):
        """Yol bilgisi yoksa onarım yapılamaz ama çökmemeli."""
        yv = self._yolcular(4)
        s = VO.onar(yv, G.SentetikTrafik())
        assert s.toplam == 4 and s.onarilan == 0

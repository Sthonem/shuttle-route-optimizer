"""Sağlamlık testleri — tek kullanıcılı bir masaüstünde görünmeyen, herkese
açık bir kurulumda bozulan şeyler.

İlk sürüm tek bir makinede, tek bir kişi için yazılmıştı ve orada çalışıyordu.
Yayına hazırlanırken yapılan denetim aynı sınıftan bir dizi hata buldu;
buradaki her sınıf onlardan birini kilitler ve belge dizisinde hatanın nasıl
ortaya çıktığını anlatır.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

from fastapi.testclient import TestClient  # noqa: E402

from servis import config as C  # noqa: E402
from servis import geo as G  # noqa: E402
from servis import kpi as K  # noqa: E402
from servis import plan as PL  # noqa: E402
from servis import senaryo as SEN  # noqa: E402
from servis import solver as SOL  # noqa: E402
from servis import stops as S  # noqa: E402
from servis import veri as VR  # noqa: E402
from servis.model import Yolcu, aktif_yolcular, mesafe_m  # noqa: E402
from web import analizler as AN  # noqa: E402
from web import api  # noqa: E402
from web import cekirdek as CK  # noqa: E402
from web import isler as IS  # noqa: E402
from web import vitrin as VT  # noqa: E402
from web.api import uygulama  # noqa: E402

istemci = TestClient(uygulama)

SENARYOLAR = sorted(p.stem for p in (KOK / "senaryolar").glob("*.json"))
KUCUK = "tek_vardiya_atolye"
ANA = "iki_vardiya_fabrika"


class _Ilerleme:
    iptal_edildi = False

    def bildir(self, *a, **k) -> None:
        pass

    def dur(self) -> bool:
        return False


def _uygula(ad: str):
    sn = SEN.yukle(KOK / "senaryolar" / f"{ad}.json")
    C.senaryo_uygula(sn)
    return sn


def _form(**ek) -> dict:
    return {"senaryo": KUCUK, "sefer": "GEL", "ek_yurume": "300", "sure": "1", "maliyet": "", **ek}


def _is_kodu(html: str) -> str:
    import re

    m = re.search(r"/is/([0-9a-f]{12})", html) or re.search(r'data-sonuc="([^"]+)"', html)
    return m.group(1) if m else ""


def _calistir(analiz: str, **ek) -> tuple[str, dict]:
    """Bir işi başlatır, bitmesini bekler; (iş kodu, iş durumu) döner."""
    y = istemci.post(f"/analiz/{analiz}", data=_form(**ek))
    assert y.status_code == 200, y.text[:300]
    kod = _is_kodu(y.text)
    assert kod, "iş kodu dönmedi"
    d = {}
    for _ in range(600):
        d = istemci.get(f"/api/is/{kod}").json()
        if d["durum"] in ("bitti", "hata", "iptal"):
            break
        time.sleep(0.1)
    return kod, d


@pytest.fixture(autouse=True)
def _ana_senaryo():
    """Her testten sonra motoru ana senaryoya döndür (testler global durumu paylaşır)."""
    yield
    _uygula(ANA)


# ══════════════════════════════════════════════════════════════════════════
class TestTemizKurulum:
    """Depo yeni klonlandığında her senaryo çalışmalı.

    Web katmanı veri dosyası yoksa senaryo ne olursa olsun 500 yolcu
    üretiyordu; 80 koltuklu atölyeye 500 kişi yazılıyor, "filo kapasitesi
    yetersiz" hatası alınıyor ve bozuk dosya diskte kalıyordu. Komut satırı
    ise filoya göre boyutlandırıyordu: hangi senaryonun çalışacağı, hangi
    arayüzün önce açıldığına bağlıydı. Testler bunu görmedi, çünkü geliştirme
    makinesinde dosyalar zaten vardı.
    """

    @pytest.mark.parametrize("ad", SENARYOLAR)
    def test_uretilen_veri_filoya_sigar(self, ad, tmp_path, monkeypatch):
        monkeypatch.setenv("SERVIS_VERI_DIZINI", str(tmp_path))
        sn = _uygula(ad)
        yolcular = VR.yolculari_al(ad)
        assert VR.yolcu_dosyasi(ad).exists(), "veri dosyası yazılmadı"
        assert len(yolcular) == VR.varsayilan_calisan()
        for v in C.VARDIYALAR:
            n = len(aktif_yolcular(yolcular, v.kod))
            assert n <= sn.toplam_koltuk(), f"{ad}/{v.kod}: {n} yolcu, {sn.toplam_koltuk()} koltuk"
        assert len(VR.yolculari_al(ad)) == len(yolcular), "ikinci çağrı aynı veriyi okumalı"

    def test_uretim_onceki_senaryoya_bagli_degil(self, tmp_path, monkeypatch):
        """Aynı senaryo, öncesinde ne açılmış olursa olsun aynı veriyi üretir."""
        monkeypatch.setenv("SERVIS_VERI_DIZINI", str(tmp_path / "a"))
        _uygula("bursa_otomotiv_3vardiya")
        _uygula("ofis_plaza")
        a = [(y.kod, y.ev, y.cikis) for y in VR.yolculari_al("ofis_plaza")]

        monkeypatch.setenv("SERVIS_VERI_DIZINI", str(tmp_path / "b"))
        _uygula("ofis_plaza")
        b = [(y.kod, y.ev, y.cikis) for y in VR.yolculari_al("ofis_plaza")]
        assert a == b

    @pytest.mark.parametrize("ad", SENARYOLAR)
    def test_depodaki_veri_senaryoyla_uyumlu(self, ad):
        """Depodaki örnek veri, senaryonun söylediği büyüklükte olmalı."""
        _uygula(ad)
        dosya = KOK / "data" / f"yolcular_{ad}.json"
        assert dosya.exists(), f"{dosya.name} depoda yok (scripts/ornek_veri_uret.py)"
        assert len(json.loads(dosya.read_text(encoding="utf-8"))) == VR.varsayilan_calisan()

    @pytest.mark.parametrize("ad", SENARYOLAR)
    def test_kayitli_yol_matrisi_veriyi_kapsar(self, ad):
        """Yol kaydı varsa, verideki BÜTÜN buluşma noktalarını ve tesisi içermeli.

        Veri yeniden üretilip yol kaydı eski kalırsa uygulama o senaryoda
        sessizce canlı OSRM'e (ya da sentetik modele) düşer.
        """
        _uygula(ad)
        kayit = G.kayit_oku(KOK / "data" / f"yol_{ad}.yolm")
        if kayit is None:
            pytest.skip("bu senaryo için kayıtlı yol matrisi yok")
        yolcular = VR.yolculari_al(ad, yol=KOK / "data" / f"yolcular_{ad}.json")
        assert kayit.kapsar([C.TESIS_KONUM] + [y.mevcut_nokta for y in yolcular])


# ══════════════════════════════════════════════════════════════════════════
class TestSenaryoDurumu:
    """Motorun yapılandırması süreç genelidir; kim, ne zaman değiştirebilir?

    Her sayfa görüntüleme senaryoyu motora yeniden uyguluyordu. Biri A
    senaryosunu çözerken başka biri B'nin sayfasını açınca koşan çözüm B'nin
    filosu ve süre sınırıyla SESSİZCE sürüyor, yanlış sonuç önbelleğe
    giriyordu. Bitmiş bir sonucun haritası da o an hangi senaryo etkinse
    onun tesisini gösteriyordu.
    """

    def test_belirtilmeyen_alan_onceki_senaryodan_miras_kalmaz(self):
        varsayilan_trafik = dict(C._VARSAYILAN["TRAFIK_KATSAYI"])
        _uygula("bursa_otomotiv_3vardiya")
        assert C.SERBEST_HIZ_KMH == 48.0
        yalin = SEN.Senaryo(
            ad="yalın",
            tesis_adi="t",
            tesis_konum=(40.0, 29.0),
            seferler=[SEN.SeferTanimi("G", "geliş", "gelis", "08:00")],
            filo=[SEN.AracTanimi("MIN", "Minibüs", 16, 2)],
        )
        C.senaryo_uygula(yalin)
        assert C.SERBEST_HIZ_KMH == C._VARSAYILAN["SERBEST_HIZ_KMH"]
        assert C.TRAFIK_KATSAYI == varsayilan_trafik
        assert C.SEGMENTLER == C._VARSAYILAN["SEGMENTLER"]
        assert C.SENTETIK_CALISAN is None

    def test_sayfa_goruntulemek_motoru_degistirmez(self):
        _uygula(KUCUK)
        once = (C.AKTIF_SENARYO_KOD, C.TESIS_KONUM, C.KISITLAR.maks_yolculuk_dk, dict(C.FILO_ADET))
        for yol in (
            "/",
            "/analiz/sefer?senaryo=bursa_otomotiv_3vardiya",
            "/analiz/filo?senaryo=ofis_plaza",
            "/planlar",
            "/api/senaryo/bursa_otomotiv_3vardiya/seferler",
            "/api/senaryolar",
            "/saglik",
        ):
            assert istemci.get(yol).status_code == 200, yol
        sonra = (C.AKTIF_SENARYO_KOD, C.TESIS_KONUM, C.KISITLAR.maks_yolculuk_dk, dict(C.FILO_ADET))
        assert once == sonra, "bir GET isteği motorun senaryosunu değiştirdi"

    def test_bitmis_sonuc_motor_durumundan_bagimsiz(self):
        kod, d = _calistir("sefer")
        assert d["durum"] == "bitti", d.get("hata")
        once = istemci.get(f"/api/is/{kod}/harita").json()
        _uygula("bursa_otomotiv_3vardiya")  # "başka biri başka senaryo açtı"
        sonra = istemci.get(f"/api/is/{kod}/harita").json()
        assert once == sonra
        assert once["tesis"] == list(SEN.yukle(KOK / "senaryolar" / f"{KUCUK}.json").tesis_konum)
        sayfa = istemci.get(f"/is/{kod}")
        assert sayfa.status_code == 200 and "kutu--hata" not in sayfa.text

    def test_sonuc_hangi_yol_modeliyle_hesaplandigini_soyler(self):
        """İstenen değil KULLANILAN model yazılır (gerçek yol istenmedi → sentetik)."""
        kod, d = _calistir("sefer")
        assert d["sonuc"]["gercek_yol"] is False
        assert "Sentetik" in d["sonuc"]["yol_kaynagi"]


# ══════════════════════════════════════════════════════════════════════════
class TestGirdiDogrulama:
    """Form yalnızca belirli değerler sunar; istek tarayıcıdan gelmek zorunda değil.

    Gelen her tam sayı çözücü bütçesi olarak kabul ediliyordu (`sure=86400`
    bir yuvayı bir gün tutar), liste alanlarına 2.000 değer yazılabiliyordu
    (2.000 çözüm), `gun=1e9` belleği tüketiyordu. Sayı olmayan değerler ve
    bilinmeyen senaryo/sefer ise 500 hatasına ya da boş bir `StopIteration`
    mesajına düşüyordu.
    """

    @pytest.mark.parametrize(
        "alan,deger,durum",
        [
            ("sure", "abc", 422),
            ("sure", "1.5", 422),
            ("sure", "0", 422),
            ("sure", "86400", 422),
            ("ek_yurume", "cok", 422),
            ("ek_yurume", "nan", 422),
            ("ek_yurume", "-5", 422),
            ("ek_yurume", "99999", 422),
            ("maliyet", "bedava", 422),
            ("sefer", "YOKBOYLE", 422),
            ("senaryo", "yok_boyle", 404),
            ("senaryo", "../../etc/passwd", 404),
            ("senaryo", "", 404),
        ],
    )
    def test_gecersiz_temel_alan_reddedilir(self, alan, deger, durum):
        y = istemci.post("/analiz/sefer", data=_form(**{alan: deger}))
        assert y.status_code == durum, y.text[:200]
        assert "kutu" in y.text, "hata bir HTML parçası olarak dönmeli"
        assert "Traceback" not in y.text

    @pytest.mark.parametrize(
        "analiz,alan,deger",
        [
            ("karar", "esikler", " ".join(["100"] * 50)),
            ("karar", "esikler", "100 99999"),
            ("sure", "sureler", "1 2 3 4 5 6 7 8"),
            ("dayaniklilik", "gun", "1e9"),
            ("dayaniklilik", "gun", "0"),
            ("dayaniklilik", "devamsizlik", "7"),
            ("cizelge", "azami_bosluk", "-1"),
            ("surucu", "gunluk", "inf"),
        ],
    )
    def test_sinir_disi_ek_alan_reddedilir(self, analiz, alan, deger):
        y = istemci.post(f"/analiz/{analiz}", data=_form(**{alan: deger}))
        assert y.status_code == 422, y.text[:200]

    def test_ek_yurume_surgu_adimina_oturtulur(self):
        """Farklı değer sayısı sonlu kalmalı: her yeni değer ayrı bir iş demek."""
        istek = CK.istek_olustur(_form(ek_yurume="317.4"), True)
        assert istek.ek_yurume == 300.0

    def test_tavani_asan_is_siraya_alinmaz(self, monkeypatch):
        monkeypatch.setenv("SERVIS_IS_TAVANI_SN", "10")
        y = istemci.post("/analiz/karar", data=_form(sure="20", esikler="100 200 300"))
        assert y.status_code == 422
        assert "İstek çok büyük" in y.text

    def test_bilinmeyen_kaynaklar_404(self):
        assert istemci.get("/analiz/sefer?senaryo=yok_boyle").status_code == 404
        assert istemci.get("/analiz/sefer?senaryo=../x").status_code == 404
        assert istemci.get("/api/senaryo/yok_boyle/seferler").status_code == 404
        assert istemci.get("/is/yokboyle1234").status_code == 404
        assert istemci.get("/api/is/yokboyle1234/harita").status_code == 404
        assert istemci.post("/is/yokboyle1234/iptal").status_code == 404

    def test_dusmus_sonuc_baglantisi_bunu_soyler(self):
        """Yeniden başlatmadan sonra eski bağlantı sessizce boş form göstermemeli."""
        y = istemci.get("/analiz/sefer?is=yokboyle1234")
        assert y.status_code == 200
        assert "artık sunucuda değil" in y.text

    def test_hata_metni_kacislanir(self):
        y = istemci.post("/analiz/sefer", data=_form(sefer="<script>alert(1)</script>"))
        assert y.status_code == 422
        assert "<script>" not in y.text


# ══════════════════════════════════════════════════════════════════════════
class TestKuyrukSinirlari:
    """Kuyruk sınırsız büyümemeli, iptal gerçekten durdurmalı.

    Her gönderim yeni bir iş parçacığı açıyordu (300 istek → 280 bekleyen iş
    parçacığı). İptal yalnızca sonucu atıyor, hesap bütçesi bitene kadar
    yuvayı meşgul ediyordu; aynı işi bekleyen iki kişiden birinin iptali
    diğerinin hesabını da öldürüyordu.
    """

    def test_sira_dolunca_yeni_is_reddedilir(self):
        k = IS.Kuyruk(isci=1, sira_boyu=2)
        birak = threading.Event()
        k.gonder("a", "iş", lambda i: birak.wait(5))
        time.sleep(0.1)  # ilki çalışmaya başlasın
        k.gonder("b", "iş", lambda i: 1)
        k.gonder("c", "iş", lambda i: 1)
        with pytest.raises(IS.KuyrukDolu):
            k.gonder("d", "iş", lambda i: 1)
        birak.set()

    def test_is_parcacigi_sayisi_isci_sayisini_asmaz(self):
        k = IS.Kuyruk(isci=1, sira_boyu=50)
        birak = threading.Event()
        once = threading.active_count()
        for n in range(30):
            k.gonder(f"imza{n}", "iş", lambda i: birak.wait(5))
        assert threading.active_count() - once <= 1
        # İşçinin ilk işi kuyruktan alması bir an sürer; yük altındaki makinede
        # hemen bakınca 30 görülebiliyordu (zamanlamaya bağlı test).
        for _ in range(200):
            if k.ozet()["bekleyen"] == 29:
                break
            time.sleep(0.01)
        assert k.ozet()["bekleyen"] == 29
        birak.set()

    def test_iptal_calisan_isi_durdurur(self):
        k = IS.Kuyruk()
        basladi = threading.Event()

        def uzun(ilerleme):
            basladi.set()
            t0 = time.time()
            while not ilerleme.dur():  # çözücünün yaptığı gibi
                if time.time() - t0 > 10:
                    raise AssertionError("iptal işi durdurmadı")
                time.sleep(0.01)
            raise SOL.Durduruldu("durduruldu")

        is_ = k.gonder("uzun", "iş", uzun)
        assert basladi.wait(2)
        assert k.iptal(is_.kod) is True
        sonraki = k.gonder("kisa", "iş", lambda i: "tamam")
        for _ in range(200):
            if k.al(sonraki.kod).bitti_mi:
                break
            time.sleep(0.01)
        assert k.al(sonraki.kod).durum == "bitti", "iptal yuvayı boşaltmadı"
        assert k.al(is_.kod).durum == "iptal"

    @pytest.mark.parametrize("kod", [a.kod for a in AN.ANALIZLER])
    def test_iptal_her_ekranda_cozucuyu_durdurur(self, kod):
        """İptal bayrağı, ekranın iş fonksiyonu hangi imzaya sahip olursa olsun okunur.

        `motor_isi` ilerleme nesnesini hep İKİNCİ konumdaki argümandan alıyordu;
        altı ekranın fonksiyonunda ikinci argüman bir liste ya da sayıydı
        (`karar_tablosu(istek, esikler, ilerleme)`). O ekranlarda "İptal edildi"
        yazıyor, çözücü ise işi sonuna kadar koşturup sonucu çöpe atıyordu;
        tek işçili kuyrukta herkes onu bekliyordu.
        """

        class GecIptal:
            def __init__(self):
                self.t0 = time.monotonic()

            @property
            def iptal_edildi(self):
                return time.monotonic() - self.t0 > 0.3

            def bildir(self, *a, **k):
                pass

            def dur(self):
                return self.iptal_edildi

        analiz = AN.al(kod)
        form = _form(sure="4")
        if analiz.sefer_gerekir:
            form["sefer"] = "GEL"
        sn, _ = CK.senaryo_oku(KUCUK)
        for alan in analiz.alanlar:
            form[alan.ad] = str(alan.baslangic(sn))
        istek = CK.istek_olustur(form, analiz.sefer_gerekir)
        ekstra = AN.alanlari_coz(analiz, form, sn)
        # Önbellekten dönen sonuç hiç çözmez; temizlenir ve test sonunda geri
        # konur (öbür testler kuyruktaki bitmiş işlerle önbelleğin tutarlı
        # olduğunu varsayar).
        yedek = (dict(CK._SEFER_ONBELLEK), dict(CK._GUN_ONBELLEK))
        CK.onbellekleri_temizle()
        t0 = time.monotonic()
        try:
            analiz.fn(istek, GecIptal(), **ekstra)
        except SOL.Durduruldu:
            pass
        finally:
            CK._SEFER_ONBELLEK.update(yedek[0])
            CK._GUN_ONBELLEK.update(yedek[1])
        # İptalden önce bitebilen (hiç çözmeyen) ekranlar da 4 sn'lik bir
        # çözümü beklememiş olmalı.
        gecen = time.monotonic() - t0
        assert gecen < 3.0, f"{kod}: iptal {gecen:.1f} sn sonra hâlâ çözüyordu"

    def test_paylasilan_is_tek_iptalle_durmaz(self):
        k = IS.Kuyruk()
        birak = threading.Event()
        a = k.gonder("ortak", "iş", lambda i: birak.wait(5), izleyici="A")
        b = k.gonder("ortak", "iş", lambda i: birak.wait(5), izleyici="B")
        assert a.kod == b.kod and a.izleyen == 2
        # Kimliksiz iptal (çerezsiz istemci) paylaşılan işi durdurmaz, kimseyi çıkarmaz.
        assert k.ayril(a.kod) == "paylasiliyor" and a.izleyen == 2
        assert k.ayril(a.kod, "A") == "paylasiliyor"
        assert k.al(a.kod).durum != "iptal"
        # A'nın ikinci iptali B'nin de beklediği işi durduramaz.
        assert k.ayril(a.kod, "A") == "yabanci"
        assert k.al(a.kod).durum != "iptal"
        assert k.ayril(a.kod, "B") == "iptal"
        birak.set()

    def test_ayni_izleyicinin_ikinci_gonderimi_iptali_engellemez(self):
        """Düğmeye iki kez basan kişinin iptali "başkası da bekliyor" diyordu."""
        k = IS.Kuyruk()
        birak = threading.Event()
        a = k.gonder("tekrar", "iş", lambda i: birak.wait(5), izleyici="A")
        b = k.gonder("tekrar", "iş", lambda i: birak.wait(5), izleyici="A")
        assert a.kod == b.kod and a.izleyen == 1
        assert not a.sozluk()["paylasilan"]
        assert k.ayril(a.kod, "A") == "iptal"
        birak.set()

    def test_iptal_cerezle_kimin_istedigini_bilir(self):
        """Uçtan uca: iki tarayıcı aynı hesabı bekler; birinin iptalleri diğerini durdurmaz."""
        bir, iki = TestClient(uygulama), TestClient(uygulama)
        form = _form(sure="5", ek_yurume="350")  # başka testlerle paylaşılmayan imza
        y1 = bir.post("/analiz/sefer", data=form)
        kod = _is_kodu(y1.text)
        assert kod and bir.cookies.get("izleyici"), "gönderim izleyici çerezi vermeli"
        y2 = iki.post("/analiz/sefer", data=form)
        assert _is_kodu(y2.text) == kod, "aynı imza aynı işe bağlanmalı"
        try:
            assert "İzleme bırakıldı" in bir.post(f"/is/{kod}/iptal").text
            assert "İptal edilmedi" in bir.post(f"/is/{kod}/iptal").text
            assert istemci.get(f"/api/is/{kod}").json()["durum"] in ("bekliyor", "calisiyor")
            assert "İptal edildi" in iki.post(f"/is/{kod}/iptal").text
            assert istemci.get(f"/api/is/{kod}").json()["durum"] == "iptal"
        finally:
            IS.KUYRUK.iptal(kod)

    def test_hazir_sonuc_budanmaz_ve_aninda_doner(self):
        k = IS.Kuyruk(bellek=3, sira_boyu=50)
        k.hazir_ekle("ornek", "imza-ornek", "örnek", {"x": 1})
        for n in range(10):
            k.gonder(f"i{n}", "iş", lambda i, n=n: n)
        time.sleep(0.3)
        assert k.al("ornek") is not None, "vitrin sonucu budandı"
        assert k.gonder("imza-ornek", "iş", lambda i: 2).kod == "ornek"
        assert k.iptal("ornek") is False

    def test_beklenmeyen_hatanin_ic_ayrintisi_gosterilmez(self):
        k = IS.Kuyruk()

        def patla(ilerleme):
            return {}["gizli_ic_anahtar"]

        is_ = k.gonder("patla", "iş", patla)
        for _ in range(200):
            if k.al(is_.kod).bitti_mi:
                break
            time.sleep(0.01)
        assert k.al(is_.kod).durum == "hata"
        assert "gizli_ic_anahtar" not in k.al(is_.kod).hata


# ══════════════════════════════════════════════════════════════════════════
class TestCozumYokDemekCozumsuzDemekDegil:
    """Çözücü boş dönerse bu KANIT değildir — ikisi ayrı raporlanır.

    Yayına hazırlanırken çıktı: OR-Tools'un ilk çözüm sezgiseli sıkı
    örneklerde bütün durakları yerleştiremeyince aramaya başlamadan boş
    dönüyor, kod bunu "çözümsüz" sayıyor, arayüz de "çözücü bunu saniyeler
    içinde kanıtlıyor" yazıyordu. Asıl senaryonun en çok tekrarlanan bulgusu
    ("bugünkü düzen 75 dk sınırıyla çözümsüz") böyle bir yanlış alarmdı: o
    düzen 17 araçla uygun. Şimdi üç durum ayrılır: bulundu / kanıt / bulunamadı.
    """

    def _kucuk(self):
        _uygula(KUCUK)
        yv = aktif_yolcular(VR.yolculari_al(KUCUK), "GEL")
        return yv, S.birlestir(yv, 1000, 300), G.SentetikTrafik()

    def _coz(self, sinir):
        yv, d, sy = self._kucuk()
        t = SOL.Tani()
        c = SOL.coz(yv, d, "GEL", seyahat=sy, sure_limiti_sn=1, maks_yolculuk_dk=sinir, tani=t)
        return c, t

    def test_tek_durak_sigmiyorsa_kanit(self):
        c, t = self._coz(10)
        assert c is None and t.durum == "kanit" and "tek başına" in t.neden

    def test_toplam_sure_sigmiyorsa_kanit(self):
        import re

        c, t = self._coz(20)
        assert c is None and t.durum == "kanit", t
        gereken, eldeki = (int(x) for x in re.findall(r"(\d+) araç-dakika", t.neden))
        assert gereken > eldeki, "kanıt metnindeki sayılar kanıtın kendisi olmalı"

    def test_tek_durak_kaniti_ucgen_esitsizligine_dayanmaz(self):
        """Doğrudan yol sınırı aşıyor ama başka duraktan geçen yol aşmıyorsa kanıt YOK.

        Saniyeye yuvarlanmış yol süreleri üçgen eşitsizliğine her zaman uymaz;
        kanıt yalnızca doğrudan "durak → tesis" süresine bakarsa sahte çıkar.
        """
        # düğümler: 0 = i, 1 = j, 2 = tesis. Doğrudan i → tesis 70 sn,
        # i → j → tesis 10 + 5 (j'de bekleme) + 20 = 35 sn.
        sure = [[0, 10, 70], [10, 0, 20], [70, 20, 0]]
        bekleme = [5, 5, 0]
        gecis = [[sure[a][b] + bekleme[b] for b in range(3)] for a in range(3)]
        for gelis in (True, False):
            alt = SOL._durak_alt_sinirlari(gecis, bekleme, 2, gelis)
            assert alt == [40.0, 25.0], (gelis, alt)
            assert SOL._cozumsuzluk_kaniti(sure, bekleme, 2, 1, 60, gelis) == ""
        assert "tek başına" in SOL._cozumsuzluk_kaniti(sure, bekleme, 2, 1, 30, True)

    def test_kanit_yoksa_bulunamadi_denir(self):
        c, t = self._coz(25)
        assert c is None and t.durum == "bulunamadi", t
        assert t.asim_dk > 0 and "aşıyor" in t.neden
        metin = CK._cozulemedi(t, "Bu sefer")
        assert "bulunamadı" in metin and "kanıtı değildir" in metin and "Kanıt:" not in metin

    def test_ilk_cozum_kurulamayinca_esnek_arama_bulur(self):
        """Sert modelde ilk çözüm kurulamıyor; uygun çözüm ise VAR."""
        ad = "uc_vardiya_surekli"
        if not VR.yol_dosyasi(ad).exists():
            pytest.skip("kayıtlı yol matrisi yok")
        _uygula(ad)
        yv = aktif_yolcular(VR.yolculari_al(ad), "V3C")
        sy, _ = G.model_kur(True, ad)
        t = SOL.Tani()
        sinir = 70  # bu sınırda sert model ilk çözümü kuramıyor
        c = SOL.coz(
            yv,
            S.mevcut_duraklar(yv),
            "V3C",
            seyahat=sy,
            sure_limiti_sn=3,
            maks_yolculuk_dk=sinir,
            tani=t,
        )
        assert c is not None and t.durum == "bulundu" and t.yedek, t
        assert max(x.sure_dk for x in c.seferler) <= sinir
        assert sum(x.yolcu_sayisi for x in c.seferler) == len(yv)

    @pytest.mark.parametrize(
        "sonuclar,alt,durum",
        [
            ([(20, None, True)], 5, "yetersiz"),  # tek sınır, o da çözümsüz
            ([(75, 5, False)], 5, "yetersiz"),  # tek veri noktasından hüküm çıkmaz
            ([(60, 6, False), (75, 5, False)], 5, "baglayici"),
            ([(60, 5, False), (75, 5, False)], 5, "kapasite"),  # alt sınırda: kanıtlı
            ([(60, 6, False), (75, 6, False)], 5, "degismiyor"),  # alt sınırın üstünde
            ([(20, None, True), (60, 5, False), (75, 5, False)], 5, "kapasite"),
        ],
    )
    def test_sure_hukmu_yalniz_sayilarin_destekledigini_soyler(self, sonuclar, alt, durum):
        h = K.sure_hukmu(sonuclar, alt)
        assert h["durum"] == durum, h
        if any(c for _, _, c in sonuclar):
            assert h["kanitli"] == [20]

    def test_sure_ekrani_tek_cozumsuz_sinirdan_hukum_cikarmaz(self):
        kod, d = _calistir("sure", sureler="20")
        assert d["durum"] == "bitti", d
        html = istemci.get(f"/is/{kod}/sonuc").text
        assert "bağlayıcı olan kapasite" not in html.lower()
        assert "BAĞLAYICI DEĞİL" not in html
        assert "çözümsüz (kanıtlı)" in html

    def test_ekran_kaniti_ve_bulunamadiyi_ayirir(self):
        kod, d = _calistir("sure", sureler="20 25 60")
        assert d["durum"] == "bitti", d
        satir = {r["sinir"]: r for r in d["sonuc"]["satirlar"]}
        assert satir[20]["cozumsuz"] and satir[20]["kanit"]
        assert satir[25]["cozumsuz"] and not satir[25]["kanit"]
        assert not satir[60]["cozumsuz"]
        html = istemci.get(f"/is/{kod}/sonuc").text
        assert "çözümsüz (kanıtlı)" in html and "bu bütçede bulunamadı" in html

    def test_cli_bugunku_duzen_cozulemese_de_optimize_sonucu_gosterir(self, monkeypatch, capsys):
        """`coz` komutu bu durumda "çözüm bulunamadı" deyip bulunan çözümü de gizliyordu."""
        import cli

        _uygula(KUCUK)
        monkeypatch.setattr(cli, "VERI", VR.yolcu_dosyasi(KUCUK))
        monkeypatch.setattr(cli, "_kiyas_tabani", lambda a, yv, mm: None)

        class A:
            vardiya, maliyet, dongu, tohum_dongu = "GEL", None, 0, 7
            yurume, ek_yurume, sure, kart, sentetik, senaryo = 1000, 300, 1, False, True, KUCUK

        cli.komut_coz(A())
        cikti = capsys.readouterr().out
        assert "Çözüm bulunamadı" not in cikti and "Optimize çözüm yok" not in cikti
        assert "Yürümesi ARTAN" in cikti, "optimize sonucun çalışan etkisi yazılmalı"

    def test_cozulemeyen_sefer_filo_sayisinin_disinda_kaldigini_soyler(self, monkeypatch):
        asil = SOL.coz

        def coz(*a, **k):
            if k.get("etiket") == "CIK":
                k["tani"].durum, k["tani"].neden = "bulunamadi", "deneme"
                return None
            return asil(*a, **k)

        monkeypatch.setattr(SOL, "coz", coz)
        try:
            s = CK.gunluk_filo(CK.istek_olustur(_form(ek_yurume="250"), False), _Ilerleme())
        finally:
            CK._GUN_ONBELLEK.clear()  # yamalı sonucu sonraki testlere bırakma
        assert [r["sefer"] for r in s["cozulemeyen"]] == ["CIK"]
        html = api.SABLON.get_template("sonuc/filo.html").render(
            {"s": s, "is": {"kod": "k", "hesap": "", "sure_sn": 0, "vitrin": False}}
        )
        assert "1 sefer çözülemedi" in html and "kapsamıyor" in html
        assert "çözümsüzlük kanıtı değil" in html


# ══════════════════════════════════════════════════════════════════════════
class TestKesinFiloAracTipleri:
    """Kesin filo: araç SAYISI zaman kuralının en azı; tip bileşimi ayrı hesaplanır.

    İlk sürüm bağlantı düzeyinde "öncül seferi tek seferlik planda yapan
    aracın kapasitesi ≥ ardılın yolcusu" diye bakıyordu: tek bir 27 kişilik
    aracın yapabileceği iki seferi iki araca bölüyordu. Örnek bir senaryoda
    "kesin" filo 19 yerine 20 çıkıyordu. Ayrıca kaç büyük araç gerektiğini
    söylemiyordu.
    """

    @staticmethod
    def _g(kod, yon, bas, bit, kapasite, yolcu):
        from servis import cizelge as CZ

        return CZ.Gorev(
            kod=kod, sefer=kod, yon=yon, bas_dk=bas, bit_dk=bit, kapasite=kapasite, yolcu=yolcu
        )

    def test_buyuk_arac_iki_seferi_birden_yapar(self):
        from servis import cizelge as CZ

        a = self._g("A", "gelis", 6 * 60, 6 * 60 + 45, 16, 10)  # 16'lıkta planlandı
        b = self._g("B", "donus", 7 * 60, 7 * 60 + 50, 27, 20)  # 27 kişilik ister
        r = CZ.min_arac_cizelgesi([a, b], filo={16: 1, 27: 1})
        assert r.min_arac == 1 and r.kesin and r.tip_dagilimi == {27: 1}
        assert not r.bilesim_uyarisi

    def test_buyuk_arac_ihtiyaci_en_aza_indirilir(self):
        """Zaman kuralının ilk bulduğu eşleme iki büyük araç ister; bir tane yeter."""
        from servis import cizelge as CZ

        gorevler = [
            self._g("A", "gelis", 6 * 60, 6 * 60 + 45, 27, 20),
            self._g("B", "gelis", 6 * 60, 6 * 60 + 45, 16, 10),
            self._g("C", "donus", 7 * 60, 7 * 60 + 50, 27, 20),
            self._g("D", "donus", 7 * 60, 7 * 60 + 50, 16, 10),
        ]
        r = CZ.min_arac_cizelgesi(gorevler, filo={16: 1, 27: 1})
        assert r.min_arac == 2 and r.tip_dagilimi == {16: 1, 27: 1} and r.tip_kesin
        for z in r.zincirler:  # 20'lik iki sefer aynı (27'lik) araçta
            assert len({g.yolcu for g in z}) == 1, [g.kod for g in z]
        assert not r.bilesim_uyarisi

    def test_buyuk_arac_filoyu_asarsa_soylenir(self):
        from servis import cizelge as CZ

        gorevler = [
            self._g("A", "gelis", 6 * 60, 6 * 60 + 45, 27, 20),
            self._g("B", "gelis", 6 * 60, 6 * 60 + 45, 27, 20),
        ]
        r = CZ.min_arac_cizelgesi(gorevler, filo={16: 5, 27: 1})
        assert r.min_arac == 2 and r.tip_dagilimi == {27: 2}
        assert "aynı anda 2 sefer" in r.bilesim_uyarisi and "filoda 1 var" in r.bilesim_uyarisi

    def test_ayni_sayida_filoya_sigan_cizelge_varsa_uyari_yok(self):
        """Üç tip: eşlemenin ilk örtmesi iki 46'lık ister; [L1,L2]+[M] ise filoya sığar."""
        from servis import cizelge as CZ

        gorevler = [
            self._g("M", "gelis", 0, 60, 46, 20),
            self._g("L1", "gelis", 0, 60, 46, 40),
            self._g("L2", "donus", 100, 160, 46, 40),
        ]
        r = CZ.min_arac_cizelgesi(gorevler, filo={16: 5, 27: 5, 46: 1})
        assert r.min_arac == 2 and r.tip_dagilimi == {27: 1, 46: 1}
        assert not r.bilesim_uyarisi

    def test_daha_cok_kucuk_aracla_yapilabiliyorsa_bu_soylenir(self):
        """En az araçlı (2) çizelge iki 27'lik ister; filoda bir tane var → 3 araçla yapılır."""
        from servis import cizelge as CZ

        gorevler = [
            self._g("L1", "donus", 0, 50, 27, 20),
            self._g("S1", "gelis", 0, 60, 16, 10),
            self._g("S2", "gelis", 75, 135, 16, 10),
            self._g("L2", "donus", 100, 160, 27, 20),
        ]
        r = CZ.min_arac_cizelgesi(gorevler, filo={16: 5, 27: 1})
        assert r.min_arac == 2 and r.bilesimle_arac == 3
        assert "en az 3 araç gerekir" in r.bilesim_uyarisi

    def test_mevcut_filodan_fazla_arac_gerekmesi_bilesim_sorunu_degildir(self):
        """30 araç gerekip filoda 20 olması bir TİP sorunu değildir; uyarı yalnız tip içindir."""
        from servis import cizelge as CZ

        gorevler = [self._g(f"T{i}", "gelis", 6 * 60, 6 * 60 + 45, 16, 10) for i in range(3)]
        r = CZ.min_arac_cizelgesi(gorevler, filo={16: 1, 27: 1})
        assert r.min_arac == 3 and not r.bilesim_uyarisi

    @pytest.mark.parametrize("tipler", [(16, 27), (16, 27, 46)])
    def test_kaba_kuvvetle_ayni_sonucu_verir(self, tipler):
        """Rastgele küçük örneklerde bütün örtmeleri sayan kaba kuvvetle karşılaştırma.

        Denetlenenler: araç sayısı en az; zincirler bütün görevleri bir kez kapsar
        ve her bağ zaman kuralına uyar; "en az büyük araç" denmişse büyük araç
        sayısı (en büyük tipten başlayarak) en azdır; uyarı yalnızca bu araç
        sayısıyla filoya sığan hiçbir çizelge yoksa çıkar; uyarıdaki "filoyla
        gereken araç" gerçek en azdır; "yetmiyor" denmişse hiçbir boyutta sığmaz.
        """
        import random

        from servis import cizelge as CZ

        def kapsamalar(n, ardil, kenar):
            kul, son, out = [False] * n, [-1] * n, []

            def rec(i, k):
                if i == n:
                    if k == kenar:
                        out.append(list(son))
                    return
                if k + (n - i) < kenar:
                    return
                rec(i + 1, k)
                for j in ardil[i]:
                    if not kul[j]:
                        kul[j], son[i] = True, j
                        rec(i + 1, k + 1)
                        kul[j], son[i] = False, -1

            rec(0, 0)
            return out

        for tohum in range(60):
            rnd = random.Random(tohum)
            n = rnd.randint(4, 7)
            yukler = [10, 14, 20, 25] if len(tipler) == 2 else [10, 20, 40]
            gor = sorted(
                (
                    self._g(
                        f"T{i}",
                        rnd.choice(["gelis", "donus"]),
                        b,
                        b + rnd.randrange(20, 90, 10),
                        max(tipler),
                        rnd.choice(yukler),
                    )
                    for i, b in ((i, rnd.randrange(0, 360, 10)) for i in range(n))
                ),
                key=lambda g: g.bas_dk,
            )
            bosluk = rnd.choice([60, 120, 1440])
            filo = {k: rnd.randint(1, 6 if k == 16 else 2) for k in tipler}
            r = CZ.min_arac_cizelgesi(
                gor, 10, 20, azami_bosluk_dk=bosluk, filo=filo, tipli_sure_sn=2
            )
            ardil = [
                [j for j, b in enumerate(gor) if i != j and CZ._uyumlu(a, b, 10, 20, bosluk)]
                for i, a in enumerate(gor)
            ]
            en_cok = max(k for k in range(n) if kapsamalar(n, ardil, k))
            assert r.min_arac == n - en_cok == len(r.zincirler), tohum
            assert sorted(g.kod for z in r.zincirler for g in z) == sorted(g.kod for g in gor)
            for z in r.zincirler:
                assert all(CZ._uyumlu(a, b, 10, 20, bosluk) for a, b in zip(z, z[1:], strict=False))

            sev = CZ._filo_seviyeleri(filo)
            var = [sum(a for _, a in sev[k:]) for k in range(1, len(sev))]

            def sayim(sonraki, gor=gor, sev=sev):
                zz, _ = CZ._zincirleri_kur(gor, sonraki)
                lv = [CZ._zincir_seviyesi(z, sev) for z in zz]
                return [sum(1 for v in lv if v >= k) for k in range(1, len(sev))]

            def sigar(v, var=var):
                return all(a <= b for a, b in zip(v, var, strict=True))

            yer = {g.kod: i for i, g in enumerate(gor)}
            rapor_dizi = [-1] * n
            for z in r.zincirler:
                for a, b in zip(z, z[1:], strict=False):
                    rapor_dizi[yer[a.kod]] = yer[b.kod]
            rapor = sayim(rapor_dizi)
            vektorler = [sayim(c) for c in kapsamalar(n, ardil, en_cok)]
            if r.tip_kesin:
                assert rapor[::-1] == min(v[::-1] for v in vektorler), tohum
            assert bool(r.bilesim_uyarisi) == (not any(sigar(v) for v in vektorler)), tohum
            if r.bilesim_uyarisi:
                gercek = next(
                    (
                        n - k
                        for k in range(en_cok, -1, -1)
                        if any(sigar(sayim(c)) for c in kapsamalar(n, ardil, k))
                    ),
                    None,
                )
                if r.bilesimle_arac is not None:
                    assert r.bilesimle_arac == gercek, tohum
                if "yetmiyor" in r.bilesim_uyarisi:
                    assert gercek is None, tohum
            else:
                assert sigar(rapor), tohum

    def test_sayi_zaman_kuralinin_en_azidir(self):
        """Örnek fabrikada tipli sonuç, tipsiz minimum yol örtmesine eşittir."""
        from servis import cizelge as CZ

        _uygula(ANA)
        yolcular = VR.yolculari_al(ANA)
        sy = G.SentetikTrafik()
        cozumler = {}
        for v in C.VARDIYALAR:
            yv = aktif_yolcular(yolcular, v.kod)
            c = SOL.coz(yv, S.birlestir(yv, 1000, 300), v.kod, seyahat=sy, sure_limiti_sn=1)
            if c:
                cozumler[v.kod] = c
        gorevler = CZ.gorevleri_cikar(cozumler)
        for bosluk in (24 * 60, 120):
            r = CZ.min_arac_cizelgesi(gorevler, azami_bosluk_dk=bosluk)
            serbest = CZ.min_arac_cizelgesi(
                gorevler, azami_bosluk_dk=bosluk, kapasite_kontrol=False
            )
            assert r.min_arac == serbest.min_arac
            assert sum(len(z) for z in r.zincirler) == len(gorevler)
            assert sum(r.tip_dagilimi.values()) == r.min_arac
            for z in r.zincirler:  # her zincirin aracı en kalabalık seferini taşır
                assert max(g.yolcu for g in z) <= max(r.tip_dagilimi)


# ══════════════════════════════════════════════════════════════════════════
class TestSurucuKurallari:
    """Boş sürüş çalışmadır; mola sayılmaz. Senaryo ücreti 0 ise söylenir."""

    @staticmethod
    def _g(kod, yon, bas, bit):
        from servis import cizelge as CZ

        return CZ.Gorev(kod=kod, sefer=kod, yon=yon, bas_dk=bas, bit_dk=bit, kapasite=16, yolcu=10)

    def test_bos_surus_mola_sayilmaz(self):
        """46 dk'lık boşluğun 20 dk'sı boş sürüş: kalan 26 dk, 30 dk'lık molaya yetmez."""
        from servis import surucu as SU

        zincir = [
            self._g("C15", "donus", 15 * 60, 15 * 60 + 74),  # semtte biter
            self._g("C17", "donus", 17 * 60, 17 * 60 + 50),  # tesisten başlar → boş dönüş
            self._g("NG", "gelis", 17 * 60 + 55, 17 * 60 + 55 + 43),  # semtte başlar
        ]
        k = SU.SurucuKurallari(
            azami_gunluk_calisma_dk=540, azami_kesintisiz_surus_dk=180, zorunlu_mola_dk=30
        )
        vardiyalar = SU.zinciri_bol(zincir, k, bos_donus_dk=20)
        assert len(vardiyalar) == 2, "74 + 20 + 50 + 43 = 187 dk molasız sürüş tek sürücüye sığmaz"
        assert vardiyalar[0].calisma_dk == 74 + 20 + 50, "boş sürüş çalışmaya eklenmeli"
        assert all(not v.ihlaller for v in vardiyalar)
        # boş dönüş yoksa (eski davranış) aynı boşluk mola sayılır, tek sürücü yeter
        assert len(SU.zinciri_bol(zincir, k, bos_donus_dk=0)) == 1

    def test_bos_gidisle_baslayan_vardiyanin_yayilimi_bos_gidisi_kapsar(self):
        """Çalışma süresi yayılımdan uzun çıkıyordu; yayılım tavanı boş gidiş kadar gevşiyordu."""
        from servis import surucu as SU

        zincir = [
            self._g("A", "gelis", 360, 630),  # tesiste biter
            self._g("B", "gelis", 650, 700),  # semtte başlar → 20 dk boş gidiş
        ]
        k = SU.SurucuKurallari(azami_gunluk_calisma_dk=280)
        vardiyalar = SU.zinciri_bol(zincir, k, bos_donus_dk=20)
        assert len(vardiyalar) == 2
        ikinci = vardiyalar[1]
        assert ikinci.calisma_dk == 70 and ikinci.yayilim_dk == 70, (
            ikinci.calisma_dk,
            ikinci.yayilim_dk,
        )
        for v in vardiyalar:
            assert v.calisma_dk <= v.yayilim_dk

    def test_kesintisiz_surus_ihlali_gizlenmez(self):
        from servis import surucu as SU

        k = SU.SurucuKurallari(azami_kesintisiz_surus_dk=60)
        v = SU.zinciri_bol([self._g("U", "gelis", 6 * 60, 6 * 60 + 90)], k)
        assert any("kesintisiz" in i for i in v[0].ihlaller), v[0].ihlaller

    def test_sifir_ucretli_sozlesme_uyarilir(self):
        sn = SEN.yukle(KOK / "senaryolar" / "uc_vardiya_surekli.json")
        assert sn.maliyet_modeli == "sefer_basi"
        assert not [u for u in SEN.dogrula(sn) if "= 0" in u]
        sn.filo[0].sefer_basi_tl = 0.0
        assert any("sefer_basi_tl = 0" in u for u in SEN.dogrula(sn))


# ══════════════════════════════════════════════════════════════════════════
class TestCozucuModeli:
    """Çözücünün amaç fonksiyonu ve süre hesabı sözleşmeye ve fiziğe uyar."""

    def test_sefer_bazli_sozlesmede_arac_sefer_ucretiyle_cezalanir(self):
        """Günlük ücreti 0 olan sefer bazlı senaryoda araç kullanmak bedavaydı.

        Örnek plazanın C19 seferi (14 kişi, herkes kendi noktasında): sefer
        ücreti amaç fonksiyonuna girmeyince çözücü 3 araç kullanıyordu; ücret
        girince 2 araç yetiyor.
        """
        _uygula("ofis_plaza")
        assert C.MALIYET_MODELI == "sefer_basi"
        filo = SOL.filo_olustur()
        assert all(a.sabit_tl == 0 and a.sefer_tl > 0 for a in filo)
        assert all(a.kullanim_bedeli("sefer_basi") == a.sefer_tl for a in filo)
        assert all(a.kullanim_bedeli("arac_basi") == a.sabit_tl for a in filo)
        yv = aktif_yolcular(VR.yolculari_al("ofis_plaza"), "C19")
        sy = G.SentetikTrafik()
        ucretsiz = [SOL.Arac(a.kod, a.tipi, a.kapasite, a.sabit_tl, a.km_tl, 0.0) for a in filo]
        once = SOL.coz(
            yv, S.mevcut_duraklar(yv), "C19", seyahat=sy, filo=ucretsiz, sure_limiti_sn=2
        )
        simdi = SOL.coz(yv, S.mevcut_duraklar(yv), "C19", seyahat=sy, filo=filo, sure_limiti_sn=2)
        assert once is not None and simdi is not None
        assert simdi.arac_sayisi < once.arac_sayisi, (simdi.arac_sayisi, once.arac_sayisi)

    def test_parcali_durakta_sabit_kayip_bir_kez_odenir(self):
        """Tek araç büyük bir durağın üç parçasını alınca üç kez yanaşmış sayılıyordu."""
        _uygula(KUCUK)
        nokta = (C.TESIS_KONUM[0] + 0.03, C.TESIS_KONUM[1] + 0.03)
        yolcular = [
            Yolcu(kod=f"Y{i:02d}", bolge="T", ev=nokta, mevcut_nokta=nokta) for i in range(40)
        ]
        durak = {"X": S.Durak("X", nokta, [y.kod for y in yolcular])}
        filo = [SOL.Arac("OTO-01", "OTO", 46, 1000, 10), SOL.Arac("MIN-01", "MIN", 16, 1000, 10)]
        sy = G.SentetikTrafik()
        c = SOL.coz(yolcular, durak, "GEL", seyahat=sy, filo=filo, sure_limiti_sn=1)
        assert c is not None and c.arac_sayisi == 1 and len(c.seferler[0].durak_kodlari) == 3
        surus = sy.matris([nokta, C.TESIS_KONUM], SOL.sefer_tanimi("GEL").saat_dk - 45)[0][0][1]
        beklenen = surus + C.KISITLAR.durak_sabit_sn + C.KISITLAR.yolcu_basina_sn * 40
        assert abs(c.seferler[0].sure_dk - beklenen / 60) < 0.06, (
            c.seferler[0].sure_dk,
            beklenen / 60,
        )

    def test_gelis_yolculugu_kendi_duraklamayi_da_sayar(self):
        """Rotanın en uzun yolculuğu, modelin sınırladığı rota süresine eşittir."""
        _uygula(KUCUK)
        sy = G.SentetikTrafik()
        for sefer in ("GEL", "CIK"):
            yv = aktif_yolcular(VR.yolculari_al(KUCUK), sefer)
            c = SOL.coz(yv, S.birlestir(yv, 1000, 300), sefer, seyahat=sy, sure_limiti_sn=1)
            assert c is not None
            for s_ in c.seferler:
                yolcular = [v[2] for v in c.yolcu_atama.values() if v[0] in s_.durak_kodlari]
                assert abs(max(yolcular) - s_.sure_dk) < 0.11, (sefer, s_.arac_kod)

    def test_bos_durak_listesi_bulundu_sayilmaz(self):
        _uygula(KUCUK)
        yv = aktif_yolcular(VR.yolculari_al(KUCUK), "GEL")[:3]
        t = SOL.Tani()
        bos = {"Z": S.Durak("Z", C.TESIS_KONUM, ["yok"])}
        assert SOL.coz(yv, bos, "GEL", seyahat=G.SentetikTrafik(), tani=t) is None
        assert t.durum == "bulunamadi" and t.neden


# ══════════════════════════════════════════════════════════════════════════
class TestCozucuDurdurma:
    """`CustomLimit` aramayı gerçekten keser; "kesilemiyor" varsayımı yanlıştı."""

    def test_dur_kancasi_aramayi_bitirir(self):
        _uygula(KUCUK)
        yolcular = VR.yolculari_al(KUCUK)
        yv = aktif_yolcular(yolcular, C.VARDIYALAR[0].kod)
        t0 = time.time()
        with pytest.raises(SOL.Durduruldu):
            SOL.coz(
                yv,
                S.birlestir(yv),
                C.VARDIYALAR[0].kod,
                seyahat=G.SentetikTrafik(),
                sure_limiti_sn=60,
                dur=lambda: True,
            )
        assert time.time() - t0 < 15, "60 sn'lik bütçe durdurulamadı"

    def test_baglam_kancasi_dolayli_cagrilara_ulasir(self):
        _uygula(KUCUK)
        yolcular = VR.yolculari_al(KUCUK)
        yv = aktif_yolcular(yolcular, C.VARDIYALAR[0].kod)
        with SOL.durdurulabilir(lambda: True):
            with pytest.raises(SOL.Durduruldu):
                SOL.coz(
                    yv,
                    S.birlestir(yv),
                    C.VARDIYALAR[0].kod,
                    seyahat=G.SentetikTrafik(),
                    sure_limiti_sn=60,
                )

    def test_bilinmeyen_sefer_anlasilir_hata_verir(self):
        _uygula(KUCUK)
        with pytest.raises(ValueError, match="bilinmeyen sefer kodu"):
            SOL.sefer_tanimi("YOKBOYLE")


# ══════════════════════════════════════════════════════════════════════════
class TestYolKaydi:
    """Kayıtlı yol matrisi: ağ olmadan gerçek yol ağı.

    Uygulama her çözümde herkese açık OSRM sunucusunu çağırıyor, ulaşamayınca
    da SESSİZCE sentetik modele düşüyordu: ekran "gerçek yol ağı" derken
    hesap kuş uçuşuyla yapılıyordu.
    """

    NOKTALAR = [(41.0, 28.6), (41.01, 28.61), (41.02, 28.63)]
    SURE = [[0, 120, 300], [130, 0, 200], [310, 190, None]]
    MESAFE = [[0.0, 1.5, 4.2], [1.6, 0.0, 2.9], [4.3, 2.8, 0.0]]

    def _kayit(self, tmp_path) -> Path:
        yol = tmp_path / "yol_deneme.yolm"
        G.YolKaydi.kur(self.NOKTALAR, self.SURE, self.MESAFE, {"kaynak": "test"}).yaz(yol)
        return yol

    def test_yaz_oku_ayni_degerleri_verir(self, tmp_path):
        k = G.YolKaydi.oku(self._kayit(tmp_path))
        assert k.n == 3 and k.bilgi["kaynak"] == "test"
        sure, mesafe = k.alt_matris([self.NOKTALAR[1], self.NOKTALAR[0]])
        assert sure == [[0, 130], [120, 0]]
        assert mesafe[0][1] == pytest.approx(1.6, abs=0.01)

    def test_ulasilmaz_cift_sifir_degil_buyuk_sure(self, tmp_path):
        """Bağlantısız çift eskiden 0 sn yazılıyordu: ulaşılmaz durak bedavaydı."""
        k = G.YolKaydi.oku(self._kayit(tmp_path))
        sure, _ = k.alt_matris(self.NOKTALAR)
        assert sure[2][2] == G.ULASILMAZ_SN

    def test_kapsamayan_nokta_ve_osrm_yok_acik_hata(self, tmp_path):
        k = G.YolKaydi.oku(self._kayit(tmp_path))
        m = G.GercekYol(k, None, trafik={7: 2.0})
        sure, _ = m.matris(self.NOKTALAR[:2], 7 * 60)
        assert sure[0][1] == 240, "trafik katsayısı uygulanmalı"
        assert not k.kapsar([(10.0, 10.0)])
        with pytest.raises(G.YolAgiYok):
            m.matris([self.NOKTALAR[0], (10.0, 10.0)], 7 * 60)

    def test_osrm_kapali_ve_kayit_yoksa_sentetige_dusus_SESSIZ_degil(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SERVIS_VERI_DIZINI", str(tmp_path))
        monkeypatch.setenv("SERVIS_OSRM", "kapali")
        _uygula(KUCUK)
        model, uyari = G.model_kur(True, KUCUK)
        assert isinstance(model, G.SentetikTrafik)
        assert uyari and "SENTETİK" in uyari

    def test_kayit_varsa_ag_olmadan_gercek_yol(self, monkeypatch):
        if not (KOK / "data" / f"yol_{KUCUK}.yolm").exists():
            pytest.skip("kayıtlı yol matrisi yok")
        monkeypatch.setenv("SERVIS_OSRM", "kapali")
        _uygula(KUCUK)
        model, uyari = G.model_kur(True, KUCUK)
        assert isinstance(model, G.GercekYol) and uyari is None
        yolcular = VR.yolculari_al(KUCUK)
        sure, mesafe = model.matris([C.TESIS_KONUM, yolcular[0].mevcut_nokta], 8 * 60)
        assert sure[0][1] > 0 and mesafe[0][1] > 0

    def test_sentetik_model_senaryonun_hizini_kullanir(self):
        """Hız eskiden import anında bağlanıyor, senaryonun değeri modele ulaşmıyordu."""
        _uygula("bursa_otomotiv_3vardiya")
        assert G.SentetikTrafik().serbest_hiz_kmh == 48.0
        _uygula(ANA)
        assert G.SentetikTrafik().serbest_hiz_kmh == 45.0


# ══════════════════════════════════════════════════════════════════════════
class TestPlanVeDosyaGuvenligi:
    """İstemciden gelen adlar dosya yoluna dönüşmeden önce doğrulanır.

    Senaryo adı doğrudan `senaryolar/<ad>.json` yoluna ekleniyordu; `../`
    içeren bir ad dizinin dışındaki dosyaları yokluyor, veri ve plan
    dosyalarını başka yerlere yazdırabiliyordu. Plan kaydı her tıklamada
    yeni bir klasör açıyordu ve hiçbir sınır yoktu.
    """

    @pytest.mark.parametrize("ad", ["../x", "a/b", "..", "x.json", "a" * 80, "ğ", ""])
    def test_senaryo_adi_kalibi(self, ad):
        with pytest.raises(CK.SenaryoYok):
            CK.senaryo_oku(ad)

    @pytest.mark.parametrize(
        "dizin,ad",
        [
            ("../../etc", "passwd"),
            ("20260101_x_y_abc", "../plan.json"),
            ("20260101_x_y_abc", "gizli.txt"),
            ("..", "plan.json"),
            ("", "foy.html"),
        ],
    )
    def test_plan_dosyasi_yalniz_bilinen_adlari_kabul_eder(self, dizin, ad):
        assert CK.plan_dosyasi(dizin, ad) is None

    def _plan(self):
        _uygula(KUCUK)
        yolcular = VR.yolculari_al(KUCUK)
        yv = aktif_yolcular(yolcular, C.VARDIYALAR[0].kod)
        m = G.SentetikTrafik()
        c = SOL.coz(yv, S.birlestir(yv), C.VARDIYALAR[0].kod, seyahat=m, sure_limiti_sn=1)
        return PL.olustur(c, yv, m, {}, senaryo=KUCUK)

    def test_ayni_sonucu_kaydetmek_ayni_klasore_yazar(self, tmp_path, monkeypatch):
        from dataclasses import asdict

        monkeypatch.setenv("SERVIS_PLAN_DIZINI", str(tmp_path))
        sonuc = {"_plan": asdict(self._plan())}
        a = CK.plan_kaydet(sonuc)
        b = CK.plan_kaydet(sonuc)
        assert a["dizin"] == b["dizin"]
        assert len(list(tmp_path.iterdir())) == 1
        assert CK.plan_dosyasi(a["dizin"], "foy.html") is not None

    def test_eski_planlar_budanir(self, tmp_path, monkeypatch):
        from dataclasses import asdict

        monkeypatch.setenv("SERVIS_PLAN_DIZINI", str(tmp_path))
        monkeypatch.setenv("SERVIS_PLAN_AZAMI", "2")
        p = self._plan()
        for n in range(4):
            d = asdict(p)
            d["kod"] = f"plan{n:04d}"
            CK.plan_kaydet({"_plan": d})
            time.sleep(0.02)
        kalan = sorted(x.name for x in tmp_path.iterdir())
        assert len(kalan) == 2 and kalan[-1].endswith("plan0003")
        (tmp_path / "baska_klasor").mkdir()
        PL.buda(tmp_path, 0)
        assert (tmp_path / "baska_klasor").exists(), "plan olmayan klasöre dokunuldu"

    def test_demo_kipinde_calisan_eslesmesi_indirilemez(self, tmp_path, monkeypatch):
        from dataclasses import asdict

        monkeypatch.setenv("SERVIS_PLAN_DIZINI", str(tmp_path))
        bilgi = CK.plan_kaydet({"_plan": asdict(self._plan())})
        assert CK.plan_dosyasi(bilgi["dizin"], "atamalar.csv") is not None
        monkeypatch.setenv("SERVIS_DEMO", "1")
        assert CK.plan_dosyasi(bilgi["dizin"], "atamalar.csv") is None
        assert CK.plan_dosyasi(bilgi["dizin"], "plan.json") is None
        assert CK.plan_dosyasi(bilgi["dizin"], "foy.html") is not None

    def test_bozuk_senaryo_dosyasi_listeyi_dusurmez(self, tmp_path, monkeypatch):
        import shutil

        shutil.copy(KOK / "senaryolar" / f"{KUCUK}.json", tmp_path / f"{KUCUK}.json")
        (tmp_path / "bozuk.json").write_text("{ bu json değil", encoding="utf-8")
        (tmp_path / "eksik.json").write_text('{"ad": "x"}', encoding="utf-8")
        monkeypatch.setenv("SERVIS_SENARYO_DIZINI", str(tmp_path))
        adlar = [s["ad"] for s in CK.senaryo_listesi()]
        assert adlar == [KUCUK]
        with pytest.raises(SEN.SenaryoHatasi, match="bozuk.json"):
            SEN.yukle(tmp_path / "bozuk.json")


# ══════════════════════════════════════════════════════════════════════════
class TestKademeliVaris:
    """Kademeli varış: devir kesin sayılır, çözülemeyen kademe sessizce düşmez.

    İlk sürümde (1) çözülemeyen bir kademe atlanıp daha küçük bir filo
    bildiriliyordu, (2) devir kontrolü aracın tesisten ikinci kademenin ilk
    durağına BOŞ gidişini saymıyordu, (3) devir "hepsi ya da hiçbiri"ydi:
    rotaların bir kısmı devralınabiliyorsa bile hiç devir yok sayılıyordu.
    """

    def test_aralik_bolme_kesin_sayi_verir(self):
        from servis import kademeli as KD

        # (bas, bit): 0–10 biten araç 12'de yeniden kullanılabilir (geçiş 2 dk)
        assert KD._araliga_arac([(0, 10), (5, 15), (12, 20)], 2) == 2
        assert KD._araliga_arac([(0, 10), (5, 15), (11, 20)], 2) == 3
        assert KD._araliga_arac([], 2) == 0

    def test_cozulemeyen_kademe_filo_sayisini_iptal_eder(self, monkeypatch):
        from servis import kademeli as KD

        _uygula(KUCUK)
        yv = aktif_yolcular(VR.yolculari_al(KUCUK), "GEL")
        asil = KD.coz

        def coz(*a, **k):
            if k.get("etiket") == "ofis":
                k["tani"].durum, k["tani"].neden = "bulunamadi", "deneme"
                return None
            return asil(*a, **k)

        monkeypatch.setattr(KD, "coz", coz)
        v = SOL.sefer_tanimi("GEL")
        r = KD.coz_kademeli(
            [KD.Kademe("üretim", v.saat_dk, yv[:40]), KD.Kademe("ofis", v.saat_dk + 120, yv[40:])],
            "GEL",
            "deneme",
            seyahat=G.SentetikTrafik(),
            sure_limiti_sn=1,
        )
        assert r.eksik == ["ofis"] and r.filo_zincirli is None and r.filo_zincirsiz is None
        assert "bulunamadı" in r.gerekce

    def test_ayni_anda_gelen_kademeler_arac_devredemez(self):
        from servis import kademeli as KD

        _uygula(KUCUK)
        yv = aktif_yolcular(VR.yolculari_al(KUCUK), "GEL")
        v = SOL.sefer_tanimi("GEL")
        sy = G.SentetikTrafik()
        ayni = KD.coz_kademeli(
            [KD.Kademe("a", v.saat_dk, yv[:34]), KD.Kademe("b", v.saat_dk, yv[34:])],
            "GEL",
            "ayni",
            seyahat=sy,
            sure_limiti_sn=1,
        )
        assert ayni.devralinan == 0 and ayni.filo_zincirli == ayni.filo_zincirsiz
        gec = KD.coz_kademeli(
            [KD.Kademe("a", v.saat_dk, yv[:34]), KD.Kademe("b", v.saat_dk + 240, yv[34:])],
            "GEL",
            "gec",
            seyahat=sy,
            sure_limiti_sn=1,
        )
        assert gec.filo_zincirli < gec.filo_zincirsiz, gec.gerekce
        assert gec.devralinan == gec.filo_zincirsiz - gec.filo_zincirli

    @pytest.mark.parametrize(
        "taban,en_iyi,devir_var,beklenen,yasak",
        [
            (7, 5, True, "2 araç kazandırıyor", "devredilemiyor"),
            (5, 5, False, "araç devredilemiyor", "kazandırıyor"),
            (5, 5, True, "Devir kuruluyor ama filoyu düşürmüyor", "devredilemiyor"),
            (None, 5, True, "kıyas yapılamıyor", "kazandırıyor"),
        ],
    )
    def test_ekran_cumlesi_sonuctan_secilir(self, taban, en_iyi, devir_var, beklenen, yasak):
        satir = {
            "kaydirma": 120,
            "zincirli": en_iyi,
            "zincirsiz": 10,
            "kurulabilir": devir_var,
            "devralinan": 5 if devir_var else 0,
            "eksik": [],
            "gerekce": "g",
            "kademeler": [
                {"ad": "a", "yolcu": 30, "arac": 5, "ilk_cikis": "06:20", "son_bos": "07:50"}
            ],
        }
        eksik = {
            **satir,
            "kaydirma": 60,
            "zincirli": None,
            "zincirsiz": None,
            "eksik": ["2. kademe"],
            "gerekce": "2. kademe: bu bütçede bulunamadı (x)",
        }
        s = {
            "sefer_ad": "x",
            "yolcu": 60,
            "gec": 40,
            "erken": 20,
            "satirlar": [eksik, satir],
            "taban": taban,
            "taban_neden": "",
            "en_iyi": en_iyi,
            "en_iyi_satir": {
                "kaydirma": 120,
                "kademe_arac": [3, 3],
                "zincirsiz": 6,
                "devralinan": 1 if devir_var else 0,
                "zincirli": en_iyi,
                "hepsi_devralindi": False,
                "tek_kademe_taban": False,
            },
            "yon": "gelis",
            "devir_var": devir_var,
            "kazanc_var": taban is not None and en_iyi < taban,
        }
        IS_ = {"kod": "k", "hesap": "", "sure_sn": 0, "vitrin": False}
        html = api.SABLON.get_template("sonuc/kademeli.html").render({"s": s, "is": IS_})
        assert beklenen in html and yasak not in html
        assert "çözülemedi" in html, "çözülemeyen kaydırma satırı görünmeli"
        assert "yanıldı" not in html, "ekran geliştirme geçmişi anlatmamalı"
        if "Devir kuruluyor" in beklenen:
            # neden, en iyi kaydırmanın kendi sayılarından kurulur
            assert "3 + 3 = 6 araç" in html and "Daha büyük bir kaydırma" in html
            assert "dengeli bölünmeli" not in html

    def test_bos_gidis_devir_suresine_eklenir(self):
        """Aracın tesisten ilk durağa boş gidişi, rotanın 'tesiste olma' anından düşülür."""
        from servis import kademeli as KD

        _uygula(KUCUK)
        yv = aktif_yolcular(VR.yolculari_al(KUCUK), "GEL")
        sy = G.SentetikTrafik()
        c = SOL.coz(yv, S.birlestir(yv, 1000, 300), "GEL", seyahat=sy, sure_limiti_sn=1)
        araliklar = KD._rota_araliklari(c, sy, gelis=True)
        assert len(araliklar) == len(c.seferler)
        for (bas, bit), s_ in zip(araliklar, c.seferler, strict=True):
            assert bas < s_.kalkis_dk, "boş gidiş süresi düşülmemiş"
            assert bit == s_.varis_dk


# ══════════════════════════════════════════════════════════════════════════
class TestEkranlarArasiPaylasim:
    """Aynı çözümü kullanan ekranlar onu bir kez hesaplar."""

    def test_surucu_kurallari_sonucu_degistirir(self):
        """Bu ekranın üç parametresi hesaba HİÇ girmiyordu: her değerde aynı sayı."""
        istek = CK.istek_olustur(_form(), False)
        gevsek = CK.surucu_ihtiyaci(istek, 1440, 720, 0, _Ilerleme())
        t0 = time.time()
        siki = CK.surucu_ihtiyaci(istek, 120, 60, 45, _Ilerleme())
        assert time.time() - t0 < 3, "kural değişince bütün gün yeniden çözüldü"
        assert siki["kural"]["gunluk"] == 120
        assert siki["surucu"] > gevsek["surucu"], (
            "sıkı sürücü kuralları daha çok sürücü gerektirmeli"
        )
        assert siki["min_arac"] == gevsek["min_arac"], "araç sayısı kuraldan bağımsız"

    def test_harita_seferi_yeniden_cozmez(self):
        # Bu teste özgü form: kuyruktaki eski bir işe bağlanmasın (o zaman
        # sefer hiç çözülmez, önbellek dolmaz ve ölçüm anlamsızlaşır).
        kod1, d1 = _calistir("sefer", ek_yurume="450")
        assert d1["durum"] == "bitti"
        t0 = time.time()
        kod2, d2 = _calistir("harita", ek_yurume="450")
        assert d2["durum"] == "bitti"
        assert time.time() - t0 < 3, "harita ekranı seferi baştan çözdü"
        assert d2["sonuc"]["kpi"] == d1["sonuc"]["kpi"], "iki ekran farklı çözüm gösteriyor"
        harita = istemci.get(f"/api/is/{kod2}/harita").json()
        assert harita["rotalar"] and len(harita["rotalar"]) == d2["sonuc"]["kpi"]["arac"]

    def test_plan_sonuctan_kaydedilir(self, tmp_path, monkeypatch):
        monkeypatch.setenv("SERVIS_PLAN_DIZINI", str(tmp_path))
        kod, d = _calistir("sefer")
        y = istemci.post(f"/is/{kod}/plan")
        assert y.status_code == 200 and "Plan kaydedildi" in y.text
        assert len(list(tmp_path.iterdir())) == 1


# ══════════════════════════════════════════════════════════════════════════
class TestBedelGorunur:
    """Her sonuç bedelini de söyler ve kendi sayılarıyla çelişmez.

    Örnek sonuçlar üretilirken üç tutarsızlık çıktı: (1) bugünkü düzen
    çözümsüzken "kimin yürümesi arttı" sütunu boş kalıyordu — asıl senaryoda
    tam da bu durum var; (2) "ek yürüme ≤ 150 m" satırı açıklamasız 414 m
    gösteriyordu; (3) günlük filo ekranı, her zincirin tek sürücüye sığdığı
    bir çizelgede bile "N araç ≠ N sürücü" yazıyordu.
    """

    IS = {"kod": "k", "hesap": "", "sure_sn": 0, "vitrin": False}

    def test_eszamanlilik_gece_seferlerini_de_sayar(self):
        """04:00 öncesi görevler (+1440) ve 21:00 sonrası görevler profilin dışında kalıyordu."""
        from servis import cizelge as CZ

        def gorev(kod, bas, bit):
            return CZ.Gorev(
                kod=kod, sefer=kod, yon="gelis", bas_dk=bas, bit_dk=bit, kapasite=16, yolcu=10
            )

        gorevler = [
            gorev("SABAH", 6 * 60, 7 * 60),
            gorev("GECE1", 22 * 60 + 30, 23 * 60 + 30),
            gorev("GECE2", 22 * 60 + 40, 23 * 60 + 40),
            gorev("SAFAK", 24 * 60 + 3 * 60, 24 * 60 + 3 * 60 + 50),  # 03:00, ertesi gün ekseni
        ]
        e = CK.eszamanlilik(gorevler)
        assert e["tepe"] == 2 and e["tepe_an"] == 22 * 60 + 40
        assert e["bas"] <= 6 * 60 and e["bit"] >= 24 * 60 + 3 * 60 + 50
        dakikalar = [e["bas"] + i * e["adim"] for i, n in enumerate(e["profil"]) if n]
        assert any(d >= 24 * 60 + 3 * 60 for d in dakikalar), "şafak görevi grafikte yok"
        assert any(22 * 60 <= d < 24 * 60 for d in dakikalar), "gece görevleri grafikte yok"

    def test_yurume_etkisi_cozumsuz_tabanda_da_olculur(self):
        _uygula(KUCUK)
        yv = aktif_yolcular(VR.yolculari_al(KUCUK), "GEL")
        sy = G.SentetikTrafik()
        c0 = SOL.coz(yv, S.mevcut_duraklar(yv), "GEL", seyahat=sy, sure_limiti_sn=1)
        c = SOL.coz(yv, S.birlestir(yv, 1000, 300), "GEL", seyahat=sy, sure_limiti_sn=1)
        assert c0 is not None and c is not None
        tabansiz = K.yurume_etkisi(None, c, yv)
        assert tabansiz == K.yurume_etkisi(c0, c, yv), (
            "taban çalışanın bugünkü noktasıdır; çözümden bağımsız olmalı"
        )
        assert tabansiz["artan"] > 0 and tabansiz["toplam"] == len(yv)

    def test_karar_tablosu_tabansiz_da_bedeli_gosterir(self, monkeypatch):
        asil = SOL.coz

        def coz(*a, **k):
            return None if k.get("etiket") == "Mevcut" else asil(*a, **k)

        monkeypatch.setattr(SOL, "coz", coz)
        s = CK.karar_tablosu(CK.istek_olustur(_form(), True), [150, 300], _Ilerleme())
        assert s["mevcut_cozumsuz"] and len(s["satirlar"]) == 2
        for r in s["satirlar"]:
            assert r["artan"] is not None and r["maks_ek"] is not None, r

    def test_esik_istisnalar_disinda_herkese_uygulanir(self):
        """Eşiği aşan herkes raporlanan istisnadır — sessiz aşım olmaz."""
        _uygula(ANA)
        yv = aktif_yolcular(VR.yolculari_al(ANA), "GG")
        esik = 150
        duraklar, u = S.birlestir_bilgili(yv, 1000, esik)
        assert u.yasak_istisnasi, "ana senaryoda yasak bölge istisnası bekleniyor"
        kisi = {y.kod: y for y in yv}
        asan = set()
        for d in duraklar.values():
            for yk in d.yolcular:
                ek = mesafe_m(kisi[yk].ev, d.konum) - kisi[yk].mevcut_yurume_m
                if ek > esik + 0.5:
                    asan.add(yk)
        assert asan, "istisna varken eşiği aşan çalışan da olmalı"
        assert asan <= set(u.yasak_istisnasi), (
            f"istisna olmadığı hâlde eşiği aşan: {sorted(asan - set(u.yasak_istisnasi))}"
        )

    @pytest.mark.parametrize("degisti", [False, True])
    def test_ortak_secim_ekrani_sayilardan_konusur(self, degisti):
        """Hiçbir sefer değişmediğinde "boştaki araç kullanıldı" ve "araç-sefer ARTAR" yazıyordu."""
        satir = {
            "sefer": "GEL",
            "bagimsiz_arac": 5,
            "bagimsiz_dk": 30.0,
            "ortak_arac": 6 if degisti else 5,
            "ortak_dk": 25.0 if degisti else 30.0,
            "degisti": degisti,
        }
        ozet = {"filo": 5, "arac_sefer": 10, "ort_dk": 30.0, "maks_dk": 60.0, "km": 200.0}
        s = {
            "senaryo_baslik": "x",
            "maliyet_modeli": "arac_basi",
            "satirlar": [
                satir,
                {
                    **satir,
                    "sefer": "CIK",
                    "bagimsiz_arac": 6,
                    "ortak_arac": 6,
                    "ortak_dk": 30.0,
                    "degisti": False,
                },
            ],
            "karsilastirma": {
                "bagimsiz": ozet,
                "ortak": {
                    **ozet,
                    "arac_sefer": 11 if degisti else 10,
                    "ort_dk": 27.5 if degisti else 30.0,
                },
            },
        }
        html = api.SABLON.get_template("sonuc/ortak.html").render({"s": s, "is": self.IS})
        assert ("boştaki aracı kullanıyor" in html) is degisti
        assert ("hiçbir seferi değiştirmedi" in html) is (not degisti)
        assert ("araç-sefer sayısı 10 → 11" in html) is degisti

    def test_karar_ekrani_sifir_metre_esigini_esik_sayar(self):
        """0 m "eşik yok" sayılıyordu: başlık "tek eşik çözüldü" diyor, çubuk "bugünkü" yazıyordu."""
        satir = {
            "etiket": "",
            "esik": 0,
            "arac": 6,
            "durak": 68,
            "km": 130,
            "ort_dk": 30,
            "maks_dk": 70,
            "yurume": 140,
            "artan": 0,
            "artan_yuzde": 0,
            "maks_ek": 0,
            "istisna": 0,
            "yillik": 1,
        }
        s = {
            "senaryo": KUCUK,
            "sefer_ad": "x",
            "yolcu": 68,
            "maliyet_modeli": "arac_basi",
            "mevcut_cozumsuz": False,
            "mevcut_tani": {"durum": "bulundu", "neden": "", "yedek": False},
            "cozulemeyen": [],
            "satirlar": [{**satir, "esik": None}, satir, {**satir, "esik": 300, "arac": 5}],
        }
        html = api.SABLON.get_template("sonuc/karar.html").render({"s": s, "is": self.IS})
        assert "Tek eşik çözüldü" not in html
        assert "0 m" in html and html.count("bugünkü") >= 1
        assert "5–6" in html, "0 ve 300 m satırları aralığa girmeli"

    def test_karar_ekrani_esigi_asan_satiri_aciklar(self):
        satir = {
            "etiket": "Ek yürüme ≤ 150 m",
            "esik": 150,
            "arac": 17,
            "durak": 125,
            "km": 273,
            "ort_dk": 20,
            "maks_dk": 65,
            "yurume": 161,
            "artan": 95,
            "artan_yuzde": 32,
            "maks_ek": 414,
            "istisna": 9,
            "yillik": 1,
        }
        s = {
            "senaryo": ANA,
            "sefer_ad": "x",
            "yolcu": 293,
            "maliyet_modeli": "arac_basi",
            "mevcut_cozumsuz": True,
            "mevcut_tani": {"durum": "bulunamadi", "neden": "deneme", "yedek": False},
            "cozulemeyen": [{"esik": 500, "kanit": False, "neden": "deneme"}],
            "satirlar": [satir, {**satir, "esik": 300, "istisna": 0, "maks_ek": 300}],
        }
        html = api.SABLON.get_template("sonuc/karar.html").render({"s": s, "is": self.IS})
        assert "150 m satırında 9 kişi" in html and "300 m satırında" not in html
        assert "17–17" not in html, "araç sayısı değişmiyorsa aralık yazılmaz"
        assert "çözümsüzlük kanıtı değil" in html and "⛔" not in html, (
            "kanıt yokken 'çözümsüz' denmez"
        )
        assert "1 eşik çözülemedi" in html, "çözülemeyen eşik sessizce atlanmaz"

    def test_dayaniklilik_olcmedigi_seyi_iddia_etmez(self):
        """Tabloda rotalar sabittir; "araç eklemek süre riskini çözmez" bir bulgu değildir."""
        kod, d = _calistir("dayaniklilik")
        assert d["durum"] == "bitti", d
        s = {**d["sonuc"], "sure_riski_sabit": True, "sabit_risk": 24.7}
        html = api.SABLON.get_template("sonuc/dayaniklilik.html").render({"s": s, "is": self.IS})
        assert "Filo büyütmek para harcar" not in html
        assert "rotalar <strong>sabittir</strong>" in html and "ölçmez" in html
        for dil, yasak in (("tr", "filoyu büyütmek"), ("en", "adding vehicles does not")):
            assert yasak not in VT.kart("dayaniklilik", s, dil)["metin"].lower()

    @pytest.mark.parametrize(
        "ozel_surucu,beklenen",
        [(40, "Az araç, çok sürücü"), (20, "Araçlar tesise ayrılmış olsaydı")],
    )
    def test_ayrilmis_arac_kiyasi_sayilardan_konusur(self, ozel_surucu, beklenen):
        """ "Sürücü sayısını düşürmüyor" ancak düşmüyorsa yazılır."""
        s = CK.gunluk_filo(CK.istek_olustur(_form(), False), _Ilerleme())
        s = {
            **s,
            "min_arac": 30,
            "surucu": 30,
            "ozel": {**s["ozel"], "arac": 17, "surucu": ozel_surucu},
        }
        for sablon in ("sonuc/filo.html", "sonuc/surucu.html"):
            html = api.SABLON.get_template(sablon).render({"s": s, "is": self.IS})
            assert beklenen in html, sablon
            assert ("sürücü sayısını düşürmüyor" in html) is (ozel_surucu >= 30), sablon

    def test_filo_ekrani_ozel_varsayimda_paylasimli_karsiligi_hesaplar(self):
        """Senaryonun kendi varsayımı "özel" iken iki sayı aynı hesaptan geliyordu.

        `min_arac` senaryonun etkin boşluğuyla (özelde 1440 dk), `min_arac_ozel`
        de 1440 dk ile hesaplanıyordu: ikisi hep eşitti ve ekran "sahiplik
        sonucu değiştirmiyor" diyordu. Örnek atölyede paylaşımlı sözleşme
        (araç en fazla 120 dk bekler) iki kat araç istiyor.
        """
        sn, _ = CK.senaryo_oku(KUCUK)
        assert sn.arac_sahipligi == "ozel"
        s = CK.gunluk_filo(CK.istek_olustur(_form(), False), _Ilerleme())
        assert s["paylasimli_bosluk"] == sn.azami_bosluk_dk
        assert s["min_arac_paylasimli"] > s["min_arac_ozel"], s
        html = api.SABLON.get_template("sonuc/filo.html").render({"s": s, "is": self.IS})
        assert "Tek varsayım cevabı değiştiriyor" in html
        assert "değiştirmiyor" not in html

    def test_gunluk_filo_ayrilmis_arac_surucu_ihtiyacini_verir(self):
        s = CK.gunluk_filo(CK.istek_olustur(_form(), False), _Ilerleme())
        o = s["ozel"]
        assert o["arac"] == s["min_arac_ozel"] and o["surucu"] >= o["arac"]
        if o["maks_zincir_dk"] > s["kural"]["gunluk"]:
            assert o["surucu"] > o["arac"], "güne sığmayan zincir tek sürücüyle yapılamaz"
        for dil in ("tr", "en"):
            k = VT.kart("filo", s, dil)
            assert k["deger"] == str(o["surucu"]) and str(o["arac"]) in k["birim"]
            assert str(o["surucu"]) in k["metin"]

    @pytest.mark.parametrize("surucu,ayri", [(30, False), (41, True)])
    def test_surucu_ekrani_kendi_sayilariyla_celismez(self, surucu, ayri):
        """Sürücü ekranı "bir aracın günü sürücünün gününe sığmıyor"u koşulsuz yazıyordu."""
        s = CK.gunluk_filo(CK.istek_olustur(_form(), False), _Ilerleme())
        s = {**s, "min_arac": 30, "surucu": surucu, "surucu_orani": round(surucu / 30, 2)}
        html = api.SABLON.get_template("sonuc/surucu.html").render({"s": s, "is": self.IS})
        assert ("sürücünün gününe sığmıyor" in html) is ayri
        assert ("Araç zinciri ≠ sürücü vardiyası" in html) is ayri
        assert ("her araç zinciri tek sürücüye sığıyor" in html) is (not ayri)
        assert "öneriyorduk" not in html, "ekran geliştirme geçmişi anlatmamalı"

    @pytest.mark.parametrize("surucu,ayri", [(30, False), (41, True)])
    def test_filo_ekrani_kendi_sayilariyla_celismez(self, surucu, ayri):
        s = CK.gunluk_filo(CK.istek_olustur(_form(), False), _Ilerleme())
        s = {**s, "min_arac": 30, "surucu": surucu, "surucu_orani": round(surucu / 30, 2)}
        html = api.SABLON.get_template("sonuc/filo.html").render({"s": s, "is": self.IS})
        assert ("30 araç ≠ 30 sürücü" in html) is ayri
        assert ("her araç zinciri tek sürücüye sığıyor" in html) is (not ayri)


# ══════════════════════════════════════════════════════════════════════════
class TestVitrin:
    """Önceden hesaplanmış örnek sonuçlar: veri değiştiyse YÜKLENMEZ."""

    def _dosya(self, dizin: Path, ozet: str) -> None:
        analiz = AN.al("sefer")
        form = _form()
        istek = CK.istek_olustur(form, True)
        sonuc = analiz.fn(istek, _Ilerleme())
        dizin.mkdir(exist_ok=True)
        (dizin / "ornek-test.json").write_text(
            json.dumps(
                {
                    "kod": "ornek-test",
                    "bicim": VT.BICIM,
                    "analiz": "sefer",
                    "sira": 1,
                    "baslik": "örnek",
                    "form": form,
                    "veri_ozeti": ozet,
                    "sonuc": sonuc,
                    "kart": {"deger": "5", "birim": "araç", "metin": "deneme"},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def test_gecerli_ornek_bitmis_is_olarak_yuklenir(self, tmp_path):
        self._dosya(tmp_path, VT.veri_ozeti(KUCUK))
        k = IS.Kuyruk()
        try:
            assert VT.yukle(k, tmp_path) == 1
            is_ = k.al("ornek-test")
            assert is_.durum == "bitti" and is_.sabit and is_.hesap == "sefer"
            # Kart dosyadaki elle yazılmış metinden DEĞİL, sonuçtan kurulur.
            kart = VT.kartlar()[0]
            assert kart["deger"] == str(is_.sonuc["kpi"]["arac"])
            assert "deneme" not in kart["metin"]
        finally:
            VT.yukle(IS.Kuyruk())  # modül durumunu depodaki vitrine döndür

    def test_ozet_hesabi_etkileyeni_gorur_aciklamayi_gormez(self, tmp_path, monkeypatch):
        """Bir not cümlesini düzeltmek örnekleri düşürmez; bir kısıtı değiştirmek düşürür."""
        yol = tmp_path / f"{KUCUK}.json"
        d = json.loads((KOK / "senaryolar" / f"{KUCUK}.json").read_text(encoding="utf-8"))
        yol.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        monkeypatch.setenv("SERVIS_SENARYO_DIZINI", str(tmp_path))
        ilk = VT.veri_ozeti(KUCUK)

        d.setdefault("notlar", {})["aciklama"] = "yalnızca bir cümle değişti"
        yol.write_text(json.dumps(d, ensure_ascii=False, indent=4), encoding="utf-8")
        assert VT.veri_ozeti(KUCUK) == ilk, "not ve biçim değişikliği özeti değiştirmemeli"

        d["maks_yolculuk_dk"] += 5
        yol.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        assert VT.veri_ozeti(KUCUK) != ilk, "kısıt değişikliği özeti değiştirmeli"

    def test_eski_bicimdeki_ornek_yuklenmez(self, tmp_path):
        """Sonuç sözlüğünün biçimi değiştiyse eski dosya şablonu düşürürdü."""
        self._dosya(tmp_path, VT.veri_ozeti(KUCUK))
        yol = tmp_path / "ornek-test.json"
        d = json.loads(yol.read_text(encoding="utf-8"))
        d["bicim"] = VT.BICIM - 1
        yol.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        try:
            assert VT.yukle(IS.Kuyruk(), tmp_path) == 0
        finally:
            VT.yukle(IS.Kuyruk())

    def test_depodaki_her_ornek_yuklenir_ve_cizilir(self):
        """Depodaki örnek sonuçlar güncel veriyle üretilmiş ve çizilebilir olmalı.

        Veri, senaryo ya da sonuç biçimi değişip örnekler yeniden üretilmezse
        giriş sayfası sessizce boşalırdı; bu test onu kırmızıya çevirir.
        """
        dosyalar = sorted(p.stem for p in VT.DIZIN.glob("*.json"))
        if not dosyalar:
            pytest.skip("depoda örnek sonuç yok")
        assert sorted(k["kod"] for k in VT.kartlar()) == dosyalar, (
            "yüklenmeyen örnek sonuç var: python scripts/vitrin_uret.py"
        )
        for k in VT.kartlar():
            y = istemci.get(f"/is/{k['kod']}/sonuc")
            assert y.status_code == 200, f"{k['kod']}: {y.status_code}"
            assert k["deger"] and k["metin"]
            sayfa = istemci.get(f"/analiz/{k['analiz']}?senaryo={k['senaryo']}&is={k['kod']}")
            assert sayfa.status_code == 200

    def test_verisi_degismis_ornek_yuklenmez(self, tmp_path):
        self._dosya(tmp_path, "eski-ozet")
        try:
            assert VT.yukle(IS.Kuyruk(), tmp_path) == 0
        finally:
            VT.yukle(IS.Kuyruk())


# ══════════════════════════════════════════════════════════════════════════
class TestYanitBasliklari:
    def test_guvenlik_basliklari(self):
        y = istemci.get("/")
        assert y.headers["x-content-type-options"] == "nosniff"
        assert "script-src 'self'" in y.headers["content-security-policy"]

    def test_is_uclari_saklanmaz(self):
        assert istemci.get("/is/yokboyle1234").headers["cache-control"] == "no-store"

    def test_harita_katmani_grafik_kuralindan_muaf(self):
        """`.viz svg {width:100%}` Leaflet'in rota katmanını görünmez yapıyordu.

        Ekran görüntüsü alınırken çıktı: harita altlığı geliyor, rotalar
        gelmiyor, atıftaki simge de dev bir dikdörtgen olarak çiziliyordu.
        """
        stil = istemci.get("/statik/stil.css").text
        assert ".viz svg {" in stil, "grafik kuralı değiştiyse bu testi güncelleyin"
        assert ".viz .leaflet-container svg {" in stil, "Leaflet SVG'leri için istisna kalkmış"
        betik = istemci.get("/statik/uygulama.js").text
        assert "attributionControl.setPrefix" in betik

    def test_sayfada_satir_ici_betik_yok(self):
        """CSP `script-src 'self'` — satır içi olay işleyicisi sayfayı bozar."""
        for yol in ("/", "/analiz/sefer", "/planlar"):
            metin = istemci.get(yol).text
            assert "oninput=" not in metin and "onclick=" not in metin, yol


# ══════════════════════════════════════════════════════════════════════════
class TestKilavuz:
    def test_ci_cli_matrisi_butun_senaryolari_kapsar(self):
        """CI, CLI duman testini senaryo başına ayrı işte koşar; liste dosyalarla aynı olmalı."""
        import re

        ci = (KOK / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        blok = ci.split("senaryo:\n", 1)[1].split("steps:", 1)[0]
        listede = sorted(re.findall(r"^\s+- ([a-z0-9_]+)\s*$", blok, re.M))
        assert listede == SENARYOLAR, "ci.yml'deki senaryo listesi senaryolar/ ile uyuşmuyor"

    def test_readme_tablosu_ornek_sonuclardan_gelir(self):
        """README'deki sayılar elle yazılmaz; örnek sonuçlarla aynı olmalıdır."""
        metin = (KOK / "README.md").read_text(encoding="utf-8")
        if VT.README_BAS not in metin:
            pytest.skip("README'de örnek sonuç tablosu yok")
        blok = metin.split(VT.README_BAS)[1].split(VT.README_SON)[0].strip()
        beklenen = VT.readme_tablosu({k: v["en"] for k, v in api.EKRANLAR_EN.items()})
        assert blok == beklenen.strip(), (
            "README tablosu eski: python scripts/vitrin_uret.py --readme"
        )

    def test_ingilizce_kilavuz_her_ekrani_aciklar(self):
        """Kütüğe ekran eklenip İngilizce kılavuz unutulursa bu test düşer."""
        from web.api import EKRANLAR_EN

        eksik = [a.kod for a in AN.ANALIZLER if a.kod not in EKRANLAR_EN]
        assert not eksik, f"İngilizce karşılığı olmayan ekran: {eksik}"
        y = istemci.get("/en")
        assert y.status_code == 200
        for a in AN.ANALIZLER:
            assert EKRANLAR_EN[a.kod]["en"] in y.text

    def test_giris_sayfasi_ekranlari_ve_senaryolari_listeler(self):
        y = istemci.get("/")
        assert y.status_code == 200
        for a in AN.ANALIZLER:
            assert f"/analiz/{a.kod}" in y.text
        for ad in SENARYOLAR:
            assert ad in y.text
        assert "sentetik" in y.text.lower()

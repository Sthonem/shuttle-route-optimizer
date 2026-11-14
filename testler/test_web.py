"""Web katmanı testleri — mimarinin genişletilebilirliğini KİLİTLER.

Buradaki en önemli test `test_yeni_analiz_eklemek_tek_kayit` — Streamlit
arayüzünde sekmeler indeksle bağlıydı (`sekme[0]`, `sekme[1]`…) ve araya üç
sekme eklerken bütün indeksleri elle kaydırmak gerekti. Bir tanesi kaçarsa
yanlış içerik yanlış sekmede çıkar ve HİÇBİR test bunu yakalamaz.

Yeni mimaride ekran = kütükteki bir kayıt. Bu testler o sözleşmeyi
denetliyor: menü, yönlendirme ve şablon kütükten türemeli.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

from fastapi.testclient import TestClient  # noqa: E402

from web import analizler as AN  # noqa: E402
from web.api import uygulama  # noqa: E402
from web.isler import Kuyruk  # noqa: E402

istemci = TestClient(uygulama)


# ══════════════════════════════════════════════════════════════════════════
class TestKutuk:
    """Kütük sözleşmesi — genişletme buradan yapılır."""

    def test_her_analizin_sablonu_var(self):
        eksik = [a.kod for a in AN.ANALIZLER if not (KOK / "web" / "sablonlar" / a.sablon).exists()]
        assert not eksik, f"şablonu olmayan analiz: {eksik}"

    def test_kodlar_tekil(self):
        kodlar = [a.kod for a in AN.ANALIZLER]
        assert len(kodlar) == len(set(kodlar))

    def test_yeni_analiz_eklemek_tek_kayit(self):
        """Kütüğe kayıt eklemek menüyü ve yönlendirmeyi KENDİLİĞİNDEN kurmalı.

        Streamlit'te bu böyle değildi: sekme eklemek gövdedeki bütün
        indekslerin elle kaydırılmasını gerektiriyordu.
        """
        for a in AN.ANALIZLER:
            y = istemci.get(f"/analiz/{a.kod}")
            assert y.status_code == 200, f"{a.kod} sayfası açılmıyor"
            assert a.ad in y.text, f"{a.kod} menüde/başlıkta yok"
        # menü her sayfada TÜM analizleri göstermeli
        y = istemci.get(f"/analiz/{AN.ANALIZLER[0].kod}")
        for a in AN.ANALIZLER:
            assert f"/analiz/{a.kod}" in y.text, f"{a.kod} menüde yok"

    def test_bilinmeyen_analiz_404(self):
        assert istemci.get("/analiz/yokboyle").status_code == 404

    def test_coklu_sayi_alani_ayristirilir(self):
        analiz = AN.al("karar")
        c = AN.alanlari_coz(analiz, {"esikler": "100, 250 400"})
        assert c["esikler"] == [100, 250, 400]

    def test_bozuk_alan_varsayilana_duser(self):
        analiz = AN.al("karar")
        c = AN.alanlari_coz(analiz, {"esikler": "abc"})
        assert c["esikler"] == [150, 300, 500]


# ══════════════════════════════════════════════════════════════════════════
class TestSayfalar:
    def test_anasayfa_ilk_analize_gider(self):
        y = istemci.get("/")
        assert y.status_code == 200
        assert AN.ANALIZLER[0].ad in y.text

    def test_saglik(self):
        d = istemci.get("/saglik").json()
        assert d["durum"] == "ayakta"
        assert d["analiz"] == len(AN.ANALIZLER)

    def test_sentetik_veri_uyarisi_her_sayfada(self):
        """Bu uyarı kaldırılamaz — çıktının ne olduğunu söyleyen tek satır."""
        for a in AN.ANALIZLER:
            y = istemci.get(f"/analiz/{a.kod}")
            assert "SENTETİK VERİ" in y.text, f"{a.kod}: uyarı yok"

    def test_varsayilan_senaryo_alfabetik_ilk_degil(self):
        """Alfabetik ilk Bursa ve onun V1G'si bilerek aşırı kısıtlı."""
        y = istemci.get("/")
        assert "iki_vardiya_fabrika" in y.text

    def test_api_senaryolar(self):
        d = istemci.get("/api/senaryolar").json()
        assert d and all("ad" in s for s in d)


# ══════════════════════════════════════════════════════════════════════════
class TestKuyruk:
    """Uzun çözümler istekten ayrıldı; kuyruğun sözleşmesi budur."""

    def test_ayni_imza_isi_TEKRARLAMAZ(self):
        k = Kuyruk()
        sayac = {"n": 0}

        def yavas(ilerleme):
            sayac["n"] += 1
            time.sleep(0.2)
            return "tamam"

        a = k.gonder("ayni", "iş", yavas)
        b = k.gonder("ayni", "iş", yavas)
        assert a.kod == b.kod, "aynı imza aynı işe bağlanmalı"
        _bekle(k, a.kod)
        assert sayac["n"] == 1, "hesap iki kez koştu"

    def test_farkli_imza_ayri_is(self):
        k = Kuyruk()
        a = k.gonder("bir", "iş", lambda i: 1)
        b = k.gonder("iki", "iş", lambda i: 2)
        assert a.kod != b.kod

    def test_hata_yakalanir_ve_raporlanir(self):
        k = Kuyruk()

        def patla(ilerleme):
            raise ValueError("bilerek")

        is_ = k.gonder("patlak", "iş", patla)
        _bekle(k, is_.kod)
        assert k.al(is_.kod).durum == "hata"
        assert "bilerek" in k.al(is_.kod).hata

    def test_hatali_is_yeniden_denenebilir(self):
        """Başarısız iş imzayı KİLİTLEMEMELİ."""
        k = Kuyruk()

        def patla(ilerleme):
            raise ValueError("x")

        a = k.gonder("ayni", "iş", patla)
        _bekle(k, a.kod)
        b = k.gonder("ayni", "iş", lambda i: "olur")
        assert b.kod != a.kod, "hatalı iş yeniden denenebilmeli"

    def test_ilerleme_bildirilir(self):
        k = Kuyruk()
        gorulen = []

        def is_fn(ilerleme):
            ilerleme.bildir(0.5, "yarısı")
            gorulen.append(k.al_ilerleme if False else 0.5)
            return "ok"

        is_ = k.gonder("ilerle", "iş", is_fn)
        _bekle(k, is_.kod)
        assert k.al(is_.kod).ilerleme == 1.0
        assert k.al(is_.kod).durum == "bitti"

    def test_iptal_sonucu_atar(self):
        """⚠️ Çözücü kesilemiyor: iptal SONUCU atar, hesabı durdurmaz."""
        k = Kuyruk()

        def yavas(ilerleme):
            time.sleep(0.4)
            return "gec gelen sonuc"

        is_ = k.gonder("iptal", "iş", yavas)
        assert k.iptal(is_.kod) is True
        time.sleep(0.7)
        assert k.al(is_.kod).durum == "iptal"
        assert k.al(is_.kod).sonuc is None, "iptal edilen işin sonucu atılmalı"

    def test_bitmis_is_iptal_edilemez(self):
        k = Kuyruk()
        is_ = k.gonder("bitti", "iş", lambda i: 1)
        _bekle(k, is_.kod)
        assert k.iptal(is_.kod) is False


def _bekle(k, kod, azami=5.0):
    t = time.time()
    while time.time() - t < azami:
        if k.al(kod).bitti_mi:
            return
        time.sleep(0.02)
    raise AssertionError("iş zamanında bitmedi")


# ══════════════════════════════════════════════════════════════════════════
class TestUctanUca:
    """Gerçek çözüm — küçük senaryo, sentetik süre modeli (ağ gerektirmez)."""

    @pytest.mark.parametrize("kod", [a.kod for a in AN.ANALIZLER])
    def test_analiz_sonuc_uretir(self, kod):
        analiz = AN.al(kod)
        veri = {
            "senaryo": "tek_vardiya_atolye",
            "ek_yurume": "300",
            "sure": "1",
            "maliyet": "",
        }  # gercek_yol YOK = sentetik
        if analiz.sefer_gerekir:
            seferler = istemci.get("/api/senaryo/tek_vardiya_atolye/seferler").json()
            veri["sefer"] = seferler[0]["kod"]
        if kod == "karar":
            veri["esikler"] = "300"

        y = istemci.post(f"/analiz/{kod}", data=veri)
        assert y.status_code == 200
        assert "is__baslik" in y.text or "kutu" in y.text

        is_kod = _is_kodu(y.text)
        assert is_kod, "iş kodu döndürülmedi"

        for _ in range(300):  # en çok ~60 sn
            d = istemci.get(f"/api/is/{is_kod}").json()
            if d["durum"] in ("bitti", "hata", "iptal"):
                break
            time.sleep(0.2)
        assert d["durum"] == "bitti", f"{kod}: {d.get('hata')}"

        s = istemci.get(f"/is/{is_kod}/sonuc?analiz={kod}")
        assert s.status_code == 200
        # `kutu--hata` YALNIZ gerçek başarısızlık içindir. Yüksek vurgulu
        # BULGULAR (çözümsüzlük, sürücü uyarısı) `kutu--kritik` kullanır.
        # Bu ayrımı ilk yazdığımda yapmamıştım ve test haklı olarak
        # `filo` ekranını kırmızı sandı — ayrım o yüzden var.
        assert "kutu--hata" not in s.text, f"{kod}: sonuçta hata kutusu var"
        assert "Hesap tamamlanamadı" not in s.text


def _is_kodu(html: str) -> str:
    import re

    # Yeni başlatılan iş kartında adres, aynı imzalı BİTMİŞ bir iş varsa
    # (kuyruk sonucu anında döndürür) sonuç kabuğundaki `data-sonuc` taşır.
    m = re.search(r"/is/([0-9a-f]{12})", html) or re.search(r'data-sonuc="([^"]+)"', html)
    return m.group(1) if m else ""


class TestPaylasilabilirSonuc:
    """`?is=<kod>` ile tamamlanmış sonuç doğrudan açılabilmeli.

    ⚠️ Bu sınıf ayrıca bir SIRA BAĞIMLILIĞI ortaya çıkardı: tek başına
    geçen test, tam takımda düşüyordu. Sebep kuyruğun tekrar-etmeme
    özelliğiydi — aynı imzalı iş daha önce koşulmuşsa `gonder` mevcut
    (bitmiş) işi döndürüyor, uç ise yine "iş kartı" gönderiyordu. Kart
    yalnız ÇALIŞAN işi yokluyor; bitmiş iş için yoklama hiç başlamıyor ve
    kullanıcı "Sonuç hazırlanıyor…" ekranında kalıyordu. Testin yakaladığı
    şey gerçek bir kullanıcı hatasıydı.

    18.08.2026 — bu uç eklenirken imzaya `**kw` yazılmıştı; FastAPI onu
    ZORUNLU bir sorgu parametresi ("kw") sanıp bütün analiz sayfalarını
    422 ile reddetti. Sayfa hâlâ "çalışıyor" göründüğü için fark edilmedi;
    hata ancak rapor için ekran görüntüsü alınırken ortaya çıktı —
    üretilen 7 figürün hepsi JSON hata sayfasıydı.

    Ders: FastAPI yönlendirmesinde `**kwargs` KULLANILMAZ; adı Python
    anahtar sözcüğü olan parametreler (`is`) `request.query_params`
    üzerinden okunur.
    """

    def test_sayfa_ek_sorgu_parametresiyle_bozulmaz(self):
        for a in AN.ANALIZLER:
            y = istemci.get(f"/analiz/{a.kod}")
            assert y.status_code == 200, f"{a.kod}: {y.status_code}"
            assert "detail" not in y.text[:200], f"{a.kod}: doğrulama hatası döndü"

    def test_bilinmeyen_is_kodu_sayfayi_bozmaz(self):
        y = istemci.get("/analiz/sefer?is=yokboyle1234")
        assert y.status_code == 200
        assert "Çalıştır" in y.text

    def test_tamamlanmis_is_sayfaya_gomulur(self):
        veri = {"senaryo": "tek_vardiya_atolye", "ek_yurume": "300", "sure": "1"}
        seferler = istemci.get("/api/senaryo/tek_vardiya_atolye/seferler").json()
        veri["sefer"] = seferler[0]["kod"]
        y = istemci.post("/analiz/sefer", data=veri)
        # Aynı sorgu daha önce koşulmuşsa POST doğrudan SONUCU döner
        # (bkz. api.calistir). O hâlde iş kodu gövdede olmayabilir.
        if "kahraman__deger" in y.text:
            return
        kod = _is_kodu(y.text)
        assert kod, "iş kodu da sonuç da dönmedi"
        for _ in range(300):
            if istemci.get(f"/api/is/{kod}").json()["durum"] in ("bitti", "hata", "iptal"):
                break
            time.sleep(0.2)
        sayfa = istemci.get(f"/analiz/sefer?is={kod}")
        assert sayfa.status_code == 200
        assert "kahraman__deger" in sayfa.text, "sonuç sayfaya gömülmedi"


class TestPlan:
    """Plan kaydı — sistemin "yönetim" iddiasını karşılayan parça.

    19.08.2026 — bu modül eklenmeden önce sistem her şeyi hesaplayıp
    EKRANDA gösteriyordu; hiçbir şey saklanmıyordu. Çözümler süreç içi
    kuyrukta duruyor, sunucu yeniden başlayınca siliniyordu. Hangi
    çalışanın hangi araca bindiği hesaplanıyor ama hiçbir yere
    yazılmıyordu. Bu tür operasyonlar kâğıtla yürüdüğü için kâğıdın yerini
    alacak BASILABİLİR çıktı sistemin eksik parçasıydı.
    """

    @staticmethod
    def _plan():
        from servis import config as C
        from servis import geo as G
        from servis import plan as PL
        from servis import senaryo as SEN
        from servis import solver as SOL
        from servis import stops as S
        from servis.model import aktif_yolcular, yukle

        sn = SEN.yukle(KOK / "senaryolar" / "tek_vardiya_atolye.json")
        C.senaryo_uygula(sn)
        y = yukle(KOK / "data" / "yolcular_tek_vardiya_atolye.json")
        yv = aktif_yolcular(y, C.VARDIYALAR[0].kod)
        m = G.SentetikTrafik()
        c = SOL.coz(yv, S.birlestir(yv), C.VARDIYALAR[0].kod, seyahat=m, sure_limiti_sn=2)
        assert c is not None
        return PL.olustur(c, yv, m, {"x": 1}, senaryo="tek_vardiya_atolye")

    def test_durak_saatleri_artan_sirada(self):
        """Föyün işe yaraması için saatlerin ilerlemesi gerekir."""
        p = self._plan()
        for r in p.rotalar:
            saatler = [d.saat for d in r.duraklar]
            assert saatler == sorted(saatler), f"{r.arac}: saatler artmıyor"

    def test_her_yolcu_bir_araca_atanir(self):
        p = self._plan()
        araclar = {a["arac"] for a in p.atamalar}
        assert "" not in araclar, "araçsız atama var"
        assert len(p.atamalar) == p.ozet["yolcu"]

    def test_foy_calisan_kimligi_icermez(self):
        """⚠️ KVKK — föy şoföre verilir; çalışan kodu taşımamalı."""
        p = self._plan()
        foy = __import__("servis.plan", fromlist=["plan"]).foy_html(p)
        for a in p.atamalar[:20]:
            assert a["yolcu"] not in foy, f"föyde çalışan kodu var: {a['yolcu']}"

    def test_kaydet_ve_geri_oku(self, tmp_path):
        from servis import plan as PL

        p = self._plan()
        dizin = PL.kaydet(p, tmp_path)
        for ad in ["plan.json", "rotalar.csv", "duraklar.csv", "atamalar.csv", "foy.html"]:
            assert (dizin / ad).exists(), f"{ad} yazılmadı"
        geri = PL.yukle(dizin)
        assert geri.kod == p.kod
        assert geri.ozet == p.ozet
        assert len(geri.rotalar) == len(p.rotalar)
        assert geri.rotalar[0].duraklar[0].saat == p.rotalar[0].duraklar[0].saat

    def test_listele_yeniden_eskiye(self, tmp_path):
        from servis import plan as PL

        p = self._plan()
        PL.kaydet(p, tmp_path)
        kayitlar = PL.listele(tmp_path)
        assert len(kayitlar) == 1
        assert kayitlar[0]["kod"] == p.kod

    def test_plan_dosyasi_yol_gecisine_kapali(self):
        """`dizin` istemciden geliyor — PLANLAR dışına çıkılamamalı."""
        from web import cekirdek as CK

        assert CK.plan_dosyasi("../../etc", "passwd") is None
        assert CK.plan_dosyasi("yokboyle", "plan.json") is None

    def test_planlar_sayfasi_acilir(self):
        y = istemci.get("/planlar")
        assert y.status_code == 200
        assert "Kayıtlı planlar" in y.text

    def test_sonucsuz_isten_plan_uretilemez(self):
        """Bilinmeyen iş 404 döner ve gösterilecek bir parça taşır."""
        y = istemci.post("/is/yokboyle1234/plan")
        assert y.status_code == 404
        assert "kutu" in y.text and "sunucuda değil" in y.text

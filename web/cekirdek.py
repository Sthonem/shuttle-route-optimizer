"""Motor sarmalayıcı — `servis/` paketi ile web katmanı arasındaki tek köprü.

`servis/` paketi hiçbir web/arayüz kütüphanesine bağımlı DEĞİL (tek üçüncü
parti bağımlılığı ortools, gerisi standart kütüphane). Bu dosya o sınırı
korur: web tarafı `servis/`'i doğrudan çağırmaz, buradan geçer.

╔══════════════════════════════════════════════════════════════════════════╗
║  MOTORUN YAPILANDIRMASI SÜREÇ GENELİDİR — BU DOSYA ONU ÜÇ KURALLA KORUR  ║
║                                                                          ║
║  `servis/config` modülü etkin senaryoyu global değişkenlerde tutar ve    ║
║  motor onları çözüm SIRASINDA okur. İlk sürümde her sayfa görüntüleme    ║
║  senaryoyu yeniden uyguluyordu: biri A senaryosunu çözerken başka biri   ║
║  B'nin sayfasını açınca koşan çözüm B'nin filosu ve süre sınırıyla       ║
║  SESSİZCE devam ediyor, yanlış sonuç önbelleğe giriyordu.                ║
║                                                                          ║
║    1. İstek işleyicileri senaryoyu yalnız OKUR (`senaryo_oku`); süreç    ║
║       durumuna dokunmaz.                                                 ║
║    2. Motoru çağıran her iş `@motor_isi` ile sarılıdır: tek bir kilit    ║
║       altında koşar, senaryoyu kendisi uygular.                          ║
║    3. Sonuç sözlüğü KENDİNE YETER: tesis, sefer adı, harita ve plan      ║
║       işin içinde hesaplanıp sonuca yazılır. İş bittikten sonra hiçbir   ║
║       istek motora ya da ağa geri dönmez.                                ║
╚══════════════════════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import contextvars
import functools
import hashlib
import inspect
import math
import re
import sys
import threading
import time
from collections import OrderedDict
from dataclasses import asdict, dataclass
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOK))

from servis import ayarlar as AY  # noqa: E402
from servis import cizelge as CZ  # noqa: E402
from servis import config as C  # noqa: E402
from servis import dayaniklilik as DY  # noqa: E402
from servis import geo as G  # noqa: E402
from servis import kademeli as KD  # noqa: E402
from servis import kpi as K  # noqa: E402
from servis import pareto as PR  # noqa: E402
from servis import plan as PL  # noqa: E402
from servis import report as R  # noqa: E402
from servis import senaryo as SEN  # noqa: E402
from servis import solver as SOL  # noqa: E402
from servis import stops as S  # noqa: E402
from servis import surucu as SU  # noqa: E402
from servis import veri as VR  # noqa: E402
from servis.model import Yolcu, aktif_yolcular, mesafe_m  # noqa: E402

SENARYO_ADI = re.compile(r"[A-Za-z0-9_-]{1,64}")
MALIYET_MODELLERI = ("arac_basi", "km_basi", "sefer_basi", "karma")
EK_YURUME_AZAMI = 800
EK_YURUME_ADIM = 50


class GecersizGirdi(ValueError):
    """İstemciden gelen değer kabul edilemez. Mesajı kullanıcıya gösterilir."""


class SenaryoYok(GecersizGirdi):
    """İstenen senaryo yok ya da adı geçersiz."""


# ══════════════════════════════════════════════════════════════════════════
# Senaryolar — SALT OKUMA. Buradaki hiçbir fonksiyon süreç durumunu değiştirmez.
# ══════════════════════════════════════════════════════════════════════════
_SENARYO_ONBELLEK: dict[str, tuple[float, object, list[str]]] = {}


def _senaryo_dosyalari() -> dict[str, Path]:
    dizin = AY.senaryo_dizini()
    if not dizin.exists():
        return {}
    return {p.stem: p for p in sorted(dizin.glob("*.json")) if SENARYO_ADI.fullmatch(p.stem)}


def senaryo_oku(ad: str):
    """Senaryoyu okur ve doğrular; (senaryo, uyarılar) döner.

    ⚠️ `ad` istemciden gelir. Dosya yolu ondan KURULMAZ: ad önce kalıba,
    sonra gerçekten var olan senaryoların listesine karşı denetlenir. İlk
    sürüm `senaryolar/<ad>.json` yolunu doğrudan birleştiriyordu; `../`
    içeren bir ad dizinin dışındaki dosyaları yokluyor, veri dosyasını da
    `data/` dışına yazdırabiliyordu.
    """
    if not isinstance(ad, str) or not SENARYO_ADI.fullmatch(ad):
        raise SenaryoYok("geçersiz senaryo adı")
    yol = _senaryo_dosyalari().get(ad)
    if yol is None:
        raise SenaryoYok(f"böyle bir senaryo yok: {ad}")
    damga = yol.stat().st_mtime
    hazir = _SENARYO_ONBELLEK.get(ad)
    if hazir and hazir[0] == damga:
        return hazir[1], list(hazir[2])
    try:
        sn = SEN.yukle(yol)
    except SEN.SenaryoHatasi as e:
        raise SenaryoYok(str(e)) from e
    uyarilar = SEN.dogrula(sn)
    _SENARYO_ONBELLEK[ad] = (damga, sn, uyarilar)
    return sn, list(uyarilar)


def senaryo_listesi() -> list[dict]:
    out = []
    for ad in _senaryo_dosyalari():
        try:
            sn, _ = senaryo_oku(ad)
        except SenaryoYok:
            continue  # bozuk dosya listeyi düşürmesin
        out.append(
            {
                "ad": ad,
                "baslik": sn.ad,
                "arac": sn.toplam_arac(),
                "koltuk": sn.toplam_koltuk(),
                "sefer": len(sn.seferler),
                "maliyet_modeli": sn.maliyet_modeli,
                "arac_sahipligi": sn.arac_sahipligi,
            }
        )
    return out


def seferler(sn) -> list[dict]:
    """Senaryonun seferleri — dosyadan, süreç durumundan DEĞİL."""
    return [{"kod": v.kod, "ad": v.ad, "yon": v.yon, "saat": v.saat} for v in sn.seferler]


def veri_damgasi(senaryo_ad: str) -> str:
    """Senaryo + veri dosyalarının değişim damgası — iş imzasına girer.

    Dosyalar değişirse eski sonuç yeni istek için kullanılmasın.
    """
    parcalar = []
    for yol in (
        _senaryo_dosyalari().get(senaryo_ad),
        VR.yolcu_dosyasi(senaryo_ad),
        VR.yol_dosyasi(senaryo_ad),
    ):
        try:
            parcalar.append(str(int(yol.stat().st_mtime)) if yol else "-")
        except OSError:
            parcalar.append("-")
    return ":".join(parcalar)


def yol_kaydi_var(senaryo_ad: str) -> bool:
    """Bu senaryo ağ olmadan gerçek yol ağıyla çözülebilir mi?"""
    return VR.yol_dosyasi(senaryo_ad).exists()


# ══════════════════════════════════════════════════════════════════════════
# İstek
# ══════════════════════════════════════════════════════════════════════════
@dataclass(frozen=True)
class Istek:
    senaryo: str
    sefer: str = ""
    ek_yurume: float = 300.0
    maliyet: str = ""
    sure: int = 40
    gercek_yol: bool = True

    def imza(self, ek: str = "") -> str:
        ham = (
            f"{self.senaryo}|{self.sefer}|{self.ek_yurume}|{self.maliyet}"
            f"|{self.sure}|{self.gercek_yol}|{ek}"
        )
        return hashlib.sha256(ham.encode()).hexdigest()[:16]


def istek_olustur(form, sefer_gerekir: bool) -> Istek:
    """Form değerlerini DOĞRULAYARAK isteğe çevirir; hatada `GecersizGirdi`.

    Form yalnızca belirli değerler sunar, ama istek tarayıcıdan gelmek
    zorunda değil. İlk sürüm gelen her tam sayıyı çözücü bütçesi olarak
    kabul ediyordu: `sure=86400` gönderen biri çözücü yuvasını bir gün
    tutabiliyordu. Sayı olmayan değerler de 500 hatasına düşüyordu.
    """
    senaryo = str(form.get("senaryo") or "")
    sn, _ = senaryo_oku(senaryo)

    sefer = ""
    if sefer_gerekir:
        kodlar = [v.kod for v in sn.seferler]
        sefer = str(form.get("sefer") or "")
        if not sefer:
            gelisler = [v.kod for v in sn.seferler if v.yon == "gelis"]
            sefer = (gelisler or kodlar)[0]
        elif sefer not in kodlar:
            raise GecersizGirdi(
                f"bu senaryoda '{sefer[:20]}' diye bir sefer yok (seferler: {', '.join(kodlar)})"
            )

    try:
        ek = float(form.get("ek_yurume") or 300)
    except (TypeError, ValueError):
        raise GecersizGirdi("ek yürüme mesafesi sayı olmalı") from None
    if not math.isfinite(ek) or ek < 0 or ek > EK_YURUME_AZAMI:
        raise GecersizGirdi(f"ek yürüme 0–{EK_YURUME_AZAMI} m aralığında olmalı")
    # Sürgünün adımına oturt: farklı değer sayısı sonlu kalsın (her yeni
    # değer ayrı bir iş ve ayrı bir yol matrisi demek).
    ek = float(round(ek / EK_YURUME_ADIM) * EK_YURUME_ADIM)

    maliyet = str(form.get("maliyet") or "")
    if maliyet and maliyet not in MALIYET_MODELLERI:
        raise GecersizGirdi("bilinmeyen sözleşme modeli")

    try:
        sure = int(str(form.get("sure") or AY.varsayilan_sure_sn()))
    except (TypeError, ValueError):
        raise GecersizGirdi("çözücü bütçesi tam sayı (saniye) olmalı") from None
    if not 1 <= sure <= AY.azami_sure_sn():
        raise GecersizGirdi(f"çözücü bütçesi 1–{AY.azami_sure_sn()} sn aralığında olmalı")

    return Istek(
        senaryo=senaryo,
        sefer=sefer,
        ek_yurume=ek,
        maliyet=maliyet,
        sure=sure,
        gercek_yol=form.get("gercek_yol") in ("on", "1", "true"),
    )


def sure_secenekleri() -> list[int]:
    """Formda sunulan bütçeler — kurulumun azami bütçesiyle sınırlı."""
    azami = AY.azami_sure_sn()
    secenekler = [s for s in (10, 20, 40, 60) if s <= azami]
    return secenekler or [azami]


# ══════════════════════════════════════════════════════════════════════════
# Motor bağlamı — kilit, durdurma, seyahat modeli
# ══════════════════════════════════════════════════════════════════════════
_MOTOR_KILIDI = threading.RLock()


@dataclass
class _Baglam:
    ilerleme: object
    son: float  # monoton saat — süre tavanı
    model: object = None
    model_icin: bool | None = None
    model_uyarisi: str | None = None

    def dur(self) -> bool:
        return bool(getattr(self.ilerleme, "iptal_edildi", False)) or time.monotonic() > self.son


_BAGLAM: contextvars.ContextVar[_Baglam | None] = contextvars.ContextVar(
    "servis_baglam", default=None
)


def motor_isi(fn):
    """Motoru çağıran iş fonksiyonlarını sarar.

    • Tek bir süreç geneli kilit altında koşturur (motor yapılandırması
      global olduğu için iki iş aynı anda koşamaz).
    • Çözücüye durdurma kancasını bağlar: iptal ve süre tavanı aramayı
      gerçekten bitirir.
    • Sonuca hangi seyahat modelinin FİİLEN kullanıldığını yazar.

    İç içe çağrılabilir (bir iş başka bir işin fonksiyonunu çağırabilir).

    ⚠️ `istek` ve `ilerleme` İMZADAN, ADIYLA bulunur. İlk sürüm ilerlemeyi
    hep ikinci konumdaki argüman sayıyordu; `karar_tablosu(istek, esikler,
    ilerleme)` gibi altı fonksiyonda ikinci argüman bir liste ya da sayıydı.
    Durdurma kancası o nesnenin `iptal_edildi` özelliğine bakıyor, hiç
    bulamıyor ve iptal edilen iş sonuna kadar çözülüyordu.
    """
    imza = inspect.signature(fn)
    if "istek" not in imza.parameters or "ilerleme" not in imza.parameters:
        raise TypeError(f"{fn.__name__}: motor işi 'istek' ve 'ilerleme' parametrelerini almalı")

    @functools.wraps(fn)
    def sar(*a, **kw):
        if _BAGLAM.get() is not None:  # zaten bir işin içindeyiz
            return fn(*a, **kw)
        argumanlar = imza.bind(*a, **kw).arguments
        istek, ilerleme = argumanlar["istek"], argumanlar["ilerleme"]
        with _MOTOR_KILIDI:
            baglam = _Baglam(ilerleme=ilerleme, son=time.monotonic() + AY.is_tavani_sn() * 1.5 + 60)
            jeton = _BAGLAM.set(baglam)
            try:
                with SOL.durdurulabilir(baglam.dur):
                    sonuc = fn(*a, **kw)
            except SOL.Durduruldu:
                if getattr(ilerleme, "iptal_edildi", False):
                    raise
                raise RuntimeError(
                    "Bu iş süre tavanını aştı ve durduruldu. Daha küçük bir "
                    "çözücü bütçesi ya da daha az değerle yeniden deneyin."
                ) from None
            finally:
                _BAGLAM.reset(jeton)
            if isinstance(sonuc, dict):
                sonuc.setdefault("senaryo", istek.senaryo)
                _yol_bilgisi(sonuc, baglam)
            return sonuc

    return sar


def _yol_bilgisi(sonuc: dict, baglam: _Baglam | None) -> None:
    """Sonuca, hesabın gerçekten hangi seyahat modeliyle yapıldığını yazar.

    İstenen ile kullanılan aynı olmayabilir (gerçek yol istenip sağlanamazsa
    sentetiğe düşülür). Ekran istenene değil KULLANILANA göre konuşmalı.
    """
    if baglam is None or baglam.model is None or "yol_kaynagi" in sonuc:
        return
    sonuc["gercek_yol"] = bool(getattr(baglam.model, "gercek", False))
    sonuc["yol_kaynagi"] = getattr(baglam.model, "ad", "")
    sonuc["yol_uyarisi"] = baglam.model_uyarisi


def _kontrol() -> None:
    """Uzun döngülerin başında: iptal ya da süre tavanı varsa işi bitir."""
    b = _BAGLAM.get()
    if b is not None and b.dur():
        raise SOL.Durduruldu("iş durduruldu")


def senaryo_uygula(ad: str):
    """Senaryoyu MOTORA uygular; (senaryo, uyarılar) döner.

    ⚠️ Süreç geneli durumu değiştirir. Yalnızca `@motor_isi` ile sarılı bir
    fonksiyonun içinden (yani motor kilidi altında) çağrılır. Sayfa
    göstermek için `senaryo_oku` kullanılır.
    """
    sn, _ = senaryo_oku(ad)
    uyarilar = C.senaryo_uygula(sn)
    return sn, uyarilar


def veri_yukle(senaryo_ad: str) -> list[Yolcu]:
    """Senaryonun yolcu verisi — yoksa senaryoya göre boyutlandırılıp üretilir.

    Kural ve gerekçesi `servis/veri.py`'de; komut satırı da aynı yolu kullanır.
    """
    return VR.yolculari_al(senaryo_ad)


def seyahat_modeli(gercek_yol: bool):
    """Bu işin seyahat modeli — senaryo uygulandıktan SONRA çağrılır.

    Model işe aittir. İlk sürümde süreç başına tek bir model saklanıyordu:
    ilk çözülen senaryonun trafik profili sonraki herkese uygulanıyor, OSRM'e
    bir kez ulaşılamaması da yeniden başlatılana kadar bütün "gerçek yol"
    sonuçlarını sessizce sentetiğe çeviriyordu.
    """
    b = _BAGLAM.get()
    if b is not None and b.model is not None and b.model_icin == gercek_yol:
        return b.model
    model, uyari = G.model_kur(gercek_yol, C.AKTIF_SENARYO_KOD)
    if b is not None:
        b.model, b.model_icin, b.model_uyarisi = model, gercek_yol, uyari
    return model


# ── küçük, sınırlı önbellekler (çözümleri ekranlar arasında paylaşmak için) ─
_SEFER_ONBELLEK: OrderedDict[str, dict] = OrderedDict()
_GUN_ONBELLEK: OrderedDict[str, dict] = OrderedDict()
_ONBELLEK_BOYU = 6


def _onbellekten(depo: OrderedDict, anahtar: str):
    hazir = depo.get(anahtar)
    if hazir is not None:
        depo.move_to_end(anahtar)
    return hazir


def _onbellege(depo: OrderedDict, anahtar: str, deger) -> None:
    depo[anahtar] = deger
    depo.move_to_end(anahtar)
    while len(depo) > _ONBELLEK_BOYU:
        depo.popitem(last=False)


def onbellekleri_temizle() -> None:
    _SEFER_ONBELLEK.clear()
    _GUN_ONBELLEK.clear()


# ══════════════════════════════════════════════════════════════════════════
# İşler
# ══════════════════════════════════════════════════════════════════════════
def _tani_sozluk(t: SOL.Tani) -> dict:
    """Çözücü tanısının sonuçta taşınan hâli (bkz. `servis.solver.Tani`)."""
    return {"durum": t.durum, "neden": t.neden, "yedek": t.yedek}


def _cozulemedi(t: SOL.Tani, ne: str) -> str:
    """Çözüm dönmediğinde söylenecek cümle — KANIT ile BÜTÇE ayrı tutulur.

    "Çözümsüz" yalnızca kanıt varken denir. Kanıt yoksa söylenen şey
    "bu bütçede bulunamadı"dır; ilk sürüm ikisini aynı kelimeyle anıyor ve
    bulamadığı her şeyi imkânsız diye sunuyordu.
    """
    if t.durum == "kanit":
        return f"{ne} bu kısıtlarla çözümsüz. Kanıt: {t.neden}."
    return (
        f"{ne} için bu bütçede uygun çözüm bulunamadı ({t.neden}). Bu bir çözümsüzlük "
        "kanıtı değildir: bütçeyi artırıp yeniden deneyin ya da kısıtları "
        "(süre sınırı, araç sayısı) gevşetin."
    )


def _sefer_paketi(istek: Istek, ilerleme) -> dict:
    """Tek seferin çözümü + sonuç sözlüğü. Ekranlar arasında paylaşılır.

    "Sefer çöz", "Harita" ve "Dayanıklılık" aynı çözümü kullanır; ilk sürüm
    her ekranda baştan çözüyordu (aynı sefer için iki ayrı çözüm, iki ayrı
    bekleme ve bazen iki farklı sonuç).
    """
    anahtar = istek.imza("sefer:" + veri_damgasi(istek.senaryo))
    sn, uyarilar = senaryo_uygula(istek.senaryo)
    hazir = _onbellekten(_SEFER_ONBELLEK, anahtar)
    if hazir is not None:
        ilerleme.bildir(0.9, "bu seferin çözümü hazır — yeniden çözülmüyor…")
        return hazir

    v = SOL.sefer_tanimi(istek.sefer)
    mm = istek.maliyet or C.MALIYET_MODELI
    yolcular = veri_yukle(istek.senaryo)
    yv = aktif_yolcular(yolcular, istek.sefer)
    if not yv:
        raise ValueError(f"'{istek.sefer}' seferinde aktif yolcu yok")

    ilerleme.bildir(0.05, "seyahat modeli hazırlanıyor…")
    sy = seyahat_modeli(istek.gercek_yol)

    ilerleme.bildir(0.15, "duraklar birleştiriliyor…")
    d_opt, uygunluk = S.birlestir_bilgili(yv, maks_yurume_m=1000, maks_ek_yurume_m=istek.ek_yurume)
    d_mevcut = S.mevcut_duraklar(yv)

    ilerleme.bildir(0.25, "bugünkü düzen çözülüyor…")
    t_mevcut = SOL.Tani()
    c_mevcut = SOL.coz(
        yv,
        d_mevcut,
        istek.sefer,
        seyahat=sy,
        sure_limiti_sn=istek.sure,
        maliyet_modeli=mm,
        etiket="Mevcut",
        tani=t_mevcut,
    )

    ilerleme.bildir(0.45, f"optimize çözülüyor ({istek.sure} sn bütçe)…")
    t_opt = SOL.Tani()
    c_opt = SOL.coz(
        yv,
        d_opt,
        istek.sefer,
        seyahat=sy,
        sure_limiti_sn=istek.sure,
        maliyet_modeli=mm,
        etiket=f"Optimize ≤{istek.ek_yurume:.0f} m",
        tani=t_opt,
    )
    if c_opt is None:
        raise RuntimeError(
            _cozulemedi(
                t_opt,
                f"Bu sefer ({len(yv)} yolcu, {C.KISITLAR.maks_yolculuk_dk} dk sınır, "
                f"{len(SOL.filo_olustur())} araç)",
            )
        )

    ilerleme.bildir(0.9, "göstergeler ve plan hazırlanıyor…")
    k_opt = K.hesapla(c_opt, yv, mm)
    k_mevcut = K.hesapla(c_mevcut, yv, mm) if c_mevcut else None
    yurume = K.yurume_etkisi(c_mevcut, c_opt, yv)
    alt = SOL.arac_alt_siniri(k_opt.yolcu_sayisi, [x.kapasite for x in SOL.filo_olustur()])
    plan = PL.olustur(
        c_opt,
        yv,
        sy,
        parametreler={
            "ek_yurume_m": istek.ek_yurume,
            "sure_siniri_dk": C.KISITLAR.maks_yolculuk_dk,
            "gercek_yol": bool(getattr(sy, "gercek", False)),
        },
        senaryo=istek.senaryo,
        senaryo_baslik=sn.ad,
    )

    sonuc = {
        "senaryo": istek.senaryo,
        "senaryo_baslik": sn.ad,
        "sefer": istek.sefer,
        "sefer_ad": v.ad,
        "yon": v.yon,
        "yolcu": len(yv),
        "uyarilar": uyarilar,
        # Bugünkü düzen çözülemediyse NEDEN: kanıt mı, bütçe mi (bkz. solver.Tani).
        "mevcut_cozumsuz": c_mevcut is None,
        "mevcut_tani": _tani_sozluk(t_mevcut),
        "alt_sinir": alt,
        "optimum_mu": k_opt.arac_sayisi == alt,
        "sure_siniri_dk": C.KISITLAR.maks_yolculuk_dk,
        "ek_yurume": istek.ek_yurume,
        "kpi": _kpi_sozluk(k_opt),
        "kpi_mevcut": _kpi_sozluk(k_mevcut) if k_mevcut else None,
        "yurume": yurume,
        # Eşiğin uygulanamadığı çalışanlar: buluşma noktası aracın yanaşamadığı
        # bölgede kalanlar. "En çok ek yürüme" eşiği aşıyorsa sebebi budur.
        "esik_istisnasi": len(uygunluk.yasak_istisnasi),
        # Renk, haritadaki çizgiyle AYNI kaynaktan gelir (report.RENKLER):
        # lejantla harita arasında renk kayması olmasın diye.
        "rotalar": [
            {
                "renk": R.RENKLER[i % len(R.RENKLER)],
                "arac": s_.arac_kod,
                "tip": s_.arac_tipi,
                "kapasite": s_.kapasite,
                "yolcu": s_.yolcu_sayisi,
                "durak": len(s_.durak_kodlari),
                "sure_dk": round(s_.sure_dk, 1),
                "km": round(s_.mesafe_km, 1),
                "doluluk": round(100 * s_.yolcu_sayisi / max(s_.kapasite, 1)),
                "kalkis": _saat(s_.kalkis_dk),
                "varis": _saat(s_.varis_dk),
            }
            for i, s_ in enumerate(sorted(c_opt.seferler, key=lambda x: x.kalkis_dk))
        ],
        # Harita ve plan İŞİN İÇİNDE hazırlanır; sonuç gösterilirken motora
        # ya da ağa geri dönülmez. Buradaki harita düz çizgilidir; yol
        # geometrisi "Harita" ekranının işinde eklenir.
        "harita": harita_verisi(c_opt, None),
        "_plan": asdict(plan),
        "plan_kod": plan.kod,
    }
    _yol_bilgisi(sonuc, _BAGLAM.get())
    paket = {"sonuc": sonuc, "cozum": c_opt}
    _onbellege(_SEFER_ONBELLEK, anahtar, paket)
    return paket


@motor_isi
def sefer_coz(istek: Istek, ilerleme) -> dict:
    """Tek seferi çözer: bugünkü düzen + optimize + KPI.

    ⚠️ Kıyas tabanı (bugünkü düzen) çözülemeyebilir; bu bir hata değildir,
    sonuç sözlüğünde ayrı bir bayrakla ve NEDENİYLE taşınır (`mevcut_tani`):
    ya çözümün olamayacağı kanıtlanmıştır ya da bu bütçede bulunamamıştır.
    """
    return dict(_sefer_paketi(istek, ilerleme)["sonuc"])


@motor_isi
def harita_coz(istek: Istek, ilerleme) -> dict:
    """Sefer çözümü + GERÇEK YOL GEOMETRİSİ.

    Çözüm "Sefer çöz" ile ortaktır (yeniden çözülmez); bu iş yalnızca
    rotaların hangi caddelerden geçtiğini ekler. Geometri canlı bir OSRM
    sunucusu ister; yoksa duraklar düz çizgiyle birleştirilir ve ekran bunu
    söyler.
    """
    paket = _sefer_paketi(istek, ilerleme)
    sonuc = dict(paket["sonuc"])
    if sonuc.get("gercek_yol"):
        sy = seyahat_modeli(istek.gercek_yol)
        if getattr(sy, "osrm", None) is not None:
            ilerleme.bildir(0.92, "yol geometrisi alınıyor…")
            sonuc["harita"] = harita_verisi(paket["cozum"], sy, ilerleme)
    return sonuc


def harita_verisi(cozum, seyahat, ilerleme=None) -> dict:
    """Rota çizgileri + durak noktaları — haritanın yiyeceği biçimde.

    `seyahat` verilirse çizgi yol geometrisini izler; verilmezse duraklar
    düz çizgiyle birleştirilir.
    """
    rotalar = []
    seferler_ = sorted(cozum.seferler, key=lambda x: x.kalkis_dk)
    yol_var = False
    for i, s_ in enumerate(seferler_):
        _kontrol()
        if ilerleme is not None:
            ilerleme.bildir(
                0.92 + 0.07 * i / max(len(seferler_), 1),
                f"yol geometrisi alınıyor ({i + 1}/{len(seferler_)})…",
            )
        cizgi = R.rota_cizgisi(cozum, s_, seyahat)
        yol_var = yol_var or len(cizgi) > len(s_.durak_kodlari) + 1
        rotalar.append(
            {
                "arac": s_.arac_kod,
                "renk": R.RENKLER[i % len(R.RENKLER)],
                "yolcu": s_.yolcu_sayisi,
                "km": round(s_.mesafe_km, 1),
                "sure_dk": round(s_.sure_dk),
                "cizgi": [[round(p[0], 5), round(p[1], 5)] for p in cizgi],
                "duraklar": [
                    {
                        "kod": kk,
                        "sira": sira,
                        "konum": [
                            round(cozum.duraklar[kk].konum[0], 6),
                            round(cozum.duraklar[kk].konum[1], 6),
                        ],
                        "yolcu": cozum.duraklar[kk].yolcu_sayisi,
                    }
                    for sira, kk in enumerate(s_.durak_kodlari, 1)
                ],
            }
        )
    return {
        "tesis": [C.TESIS_KONUM[0], C.TESIS_KONUM[1]],
        "tesis_ad": C.TESIS_ADI,
        "geometri": yol_var,
        "rotalar": rotalar,
    }


def _gun_paketi(istek: Istek, ilerleme) -> dict:
    """Günün BÜTÜN seferlerinin çözümü — filo, çizelge ve sürücü ekranları paylaşır.

    Bu üç ekranın pahalı kısmı aynıdır (her seferi bir kez çözmek); farkları
    milisaniye süren çizelgeleme adımındadır. İlk sürüm her ekranda ve her
    parametre değişikliğinde bütün günü baştan çözüyordu: "araç bizi kaç
    dakika bekler" değerini değiştirmek dakikalar sürüyordu.
    """
    gun = Istek(
        senaryo=istek.senaryo,
        ek_yurume=istek.ek_yurume,
        maliyet=istek.maliyet,
        sure=istek.sure,
        gercek_yol=istek.gercek_yol,
    )
    anahtar = gun.imza("gun:" + veri_damgasi(istek.senaryo))
    sn, uyarilar = senaryo_uygula(istek.senaryo)
    hazir = _onbellekten(_GUN_ONBELLEK, anahtar)
    if hazir is not None:
        ilerleme.bildir(0.85, "günün çözümleri hazır — yeniden çözülmüyor…")
        return hazir

    mm = istek.maliyet or C.MALIYET_MODELI
    yolcular = veri_yukle(istek.senaryo)
    sy = seyahat_modeli(istek.gercek_yol)

    satirlar = []
    aktif = [v for v in C.VARDIYALAR if aktif_yolcular(yolcular, v.kod)]
    for i, v in enumerate(aktif):
        _kontrol()
        yv = aktif_yolcular(yolcular, v.kod)
        ilerleme.bildir(
            0.05 + 0.8 * i / max(len(aktif), 1), f"{v.kod} çözülüyor ({i + 1}/{len(aktif)})…"
        )
        d = S.birlestir(yv, maks_yurume_m=1000, maks_ek_yurume_m=istek.ek_yurume)
        t = SOL.Tani()
        c = SOL.coz(
            yv,
            d,
            v.kod,
            seyahat=sy,
            sure_limiti_sn=istek.sure,
            maliyet_modeli=mm,
            etiket=v.kod,
            tani=t,
        )
        satirlar.append({"kod": v.kod, "ad": v.ad, "yv": yv, "cozum": c, "tani": _tani_sozluk(t)})

    paket = {
        "senaryo_baslik": sn.ad,
        "uyarilar": uyarilar,
        "mm": mm,
        "seferler": satirlar,
        "yol": {},
    }
    _yol_bilgisi(paket["yol"], _BAGLAM.get())
    _onbellege(_GUN_ONBELLEK, anahtar, paket)
    return paket


# Eşzamanlılık profili motordadır (komut satırı da kullanır).
eszamanlilik = CZ.eszamanlilik


def _cozulemeyenler(paket: dict) -> list[dict]:
    """Günün çözüm dönmeyen seferleri, nedenleriyle."""
    return [
        {
            "sefer": s_["kod"],
            "ad": s_["ad"],
            "yolcu": len(s_["yv"]),
            "kanit": s_["tani"]["durum"] == "kanit",
            "neden": s_["tani"]["neden"],
        }
        for s_ in paket["seferler"]
        if not s_["cozum"]
    ]


@motor_isi
def gunluk_filo(istek: Istek, ilerleme, kural: SU.SurucuKurallari | None = None) -> dict:
    """Tüm seferleri çözer, kesin minimum filoyu ve sürücü ihtiyacını verir."""
    paket = _gun_paketi(istek, ilerleme)
    mm = paket["mm"]

    cozumler, satirlar = {}, []
    for s_ in paket["seferler"]:
        c, yv = s_["cozum"], s_["yv"]
        if not c:
            satirlar.append(
                {
                    "sefer": s_["kod"],
                    "ad": s_["ad"],
                    "yolcu": len(yv),
                    "arac": None,
                    "cozumsuz": True,
                    "kanit": s_["tani"]["durum"] == "kanit",
                    "neden": s_["tani"]["neden"],
                }
            )
            continue
        cozumler[s_["kod"]] = c
        k = K.hesapla(c, yv, mm)
        satirlar.append(
            {
                "sefer": s_["kod"],
                "ad": s_["ad"],
                "yolcu": len(yv),
                "arac": c.arac_sayisi,
                "durak": c.gercek_durak_sayisi,
                "km": round(k.toplam_km),
                "ort_dk": round(k.ort_yolculuk_dk),
                "maks_dk": round(k.maks_yolculuk_dk),
                "cozumsuz": False,
            }
        )

    if not cozumler:
        raise RuntimeError("Hiçbir sefer çözülemedi — kısıtlar bu filoya ağır.")

    ilerleme.bildir(0.9, "çizelge ve sürücü hesabı…")
    gorevler = CZ.gorevleri_cikar(cozumler)
    azami = C.AZAMI_BOSLUK_DK
    r = CZ.min_arac_cizelgesi(gorevler, gecis_dk=10, bos_donus_dk=20, azami_bosluk_dk=azami)
    r_ozel = CZ.min_arac_cizelgesi(gorevler, gecis_dk=10, bos_donus_dk=20, azami_bosluk_dk=24 * 60)
    # Sahiplik kıyası İKİ UÇ arasında yapılır: araç gün boyu ayrılmış (1440 dk)
    # ile senaryonun yazdığı paylaşımlı bekleme süresi. `azami` bunun yerine
    # geçemez: senaryonun varsayımı "özel" ise o da 1440'tır ve ekran iki aynı
    # sayıyı kıyaslayıp "sahiplik fark etmiyor" diyordu.
    sn_ham, _ = senaryo_oku(istek.senaryo)
    pay_bosluk = sn_ham.azami_bosluk_dk
    r_pay = (
        r
        if pay_bosluk == azami
        else CZ.min_arac_cizelgesi(
            gorevler, gecis_dk=10, bos_donus_dk=20, azami_bosluk_dk=pay_bosluk
        )
    )
    kural = kural or SU.SurucuKurallari()
    n_sur, vardiyalar = SU.surucu_ihtiyaci(r.zincirler, kural)
    ozet = SU.ozet(vardiyalar, r.min_arac, kural)
    # Aynı hesap "araçlar gün boyu tesise ayrılmış" varsayımıyla: az araç
    # uzun zincir demektir, uzun zincir de tek sürücüye sığmaz. Araç sayısını
    # düşüren varsayımın sürücü sayısına ne yaptığı yan yana görülsün.
    n_sur_ozel, vardiyalar_ozel = SU.surucu_ihtiyaci(r_ozel.zincirler, kural)
    ozet_ozel = SU.ozet(vardiyalar_ozel, r_ozel.min_arac, kural)

    esz = eszamanlilik(gorevler)
    tepe, tepe_an = esz["tepe"], esz["tepe_an"]

    return {
        "senaryo": istek.senaryo,
        "senaryo_baslik": paket["senaryo_baslik"],
        "uyarilar": paket["uyarilar"],
        **paket["yol"],
        "seferler": satirlar,
        # Çözülemeyen seferler filo hesabına GİREMEZ; sayı onlar olmadan
        # hesaplanmıştır ve ekran bunu söylemek zorundadır.
        "cozulemeyen": _cozulemeyenler(paket),
        "min_arac": r.min_arac,
        "min_arac_ozel": r_ozel.min_arac,
        "min_arac_paylasimli": r_pay.min_arac,
        "paylasimli_bosluk": pay_bosluk,
        "kesin": r.kesin and r_ozel.kesin and r_pay.kesin,
        "bilesim_uyarisi": r.bilesim_uyarisi,
        "saha_filo": C.SAHA_FILO_ADEDI,
        "arac_sahipligi": C.ARAC_SAHIPLIGI,
        "azami_bosluk": azami,
        "tepe": tepe,
        "tepe_an": _saat(tepe_an),
        "surucu": n_sur,
        "surucu_orani": ozet["oran"],
        "kural": {
            "gunluk": kural.azami_gunluk_calisma_dk,
            "kesintisiz": kural.azami_kesintisiz_surus_dk,
            "mola": kural.zorunlu_mola_dk,
        },
        # İKİ AYRI yayılım: sürücünün vardiyası ile aracın gün boyu zinciri.
        # Yalnız birincisini göstermek yanıltıyordu — "38 dakikalık vardiya
        # için neden 2 sürücü?" sorusunun cevabı ikincisinde.
        "maks_yayilim_dk": ozet["maks_yayilim_dk"],
        "maks_zincir_dk": max((z[-1].bit_dk - z[0].bas_dk) for z in r.zincirler)
        if r.zincirler
        else 0,
        "ihlal": ozet["ihlalli_vardiya"],
        "ozel": {
            "arac": r_ozel.min_arac,
            "surucu": n_sur_ozel,
            "surucu_orani": ozet_ozel["oran"],
            "maks_zincir_dk": max((z[-1].bit_dk - z[0].bas_dk) for z in r_ozel.zincirler)
            if r_ozel.zincirler
            else 0,
            "ihlal": ozet_ozel["ihlalli_vardiya"],
        },
        "profil": esz["profil"],
        "profil_bas": esz["bas"],
        "profil_adim": esz["adim"],
        "zincirler": [
            {
                "gorev": len(z),
                "zincir": " → ".join(f"{g.sefer}@{_saat(g.bas_dk)}" for g in z),
                "yayilim": (z[-1].bit_dk - z[0].bas_dk),
                "surucu": len(SU.zinciri_bol(z, kural)),
                "gorevler": _gorev_listesi(z, SU.zinciri_bol(z, kural)),
            }
            for z in sorted(r.zincirler, key=lambda x: x[-1].bit_dk - x[0].bas_dk, reverse=True)
        ],
        "gantt": _gantt_penceresi(r.zincirler),
    }


@motor_isi
def karar_tablosu(istek: Istek, esikler: list[int], ilerleme) -> dict:
    """Ek yürüme eşiği ↔ kazanç. Seçim yönetimin, tabloyu doldurmak modelin."""
    sn, uyarilar = senaryo_uygula(istek.senaryo)
    v = SOL.sefer_tanimi(istek.sefer)
    mm = istek.maliyet or C.MALIYET_MODELI
    yolcular = veri_yukle(istek.senaryo)
    yv = aktif_yolcular(yolcular, istek.sefer)
    if not yv:
        raise ValueError(f"'{istek.sefer}' seferinde aktif yolcu yok")
    sy = seyahat_modeli(istek.gercek_yol)

    ilerleme.bildir(0.1, "bugünkü düzen…")
    t0 = SOL.Tani()
    c0 = SOL.coz(
        yv,
        S.mevcut_duraklar(yv),
        istek.sefer,
        seyahat=sy,
        sure_limiti_sn=istek.sure,
        maliyet_modeli=mm,
        etiket="Mevcut",
        tani=t0,
    )
    k0 = K.hesapla(c0, yv, mm) if c0 else None

    satirlar = []
    cozulemeyen = []  # çözüm dönmeyen eşikler — sessizce atlanmaz, nedeniyle listelenir
    if k0:
        satirlar.append(
            {
                "etiket": "Bugünkü (birleştirmesiz)",
                "esik": None,
                "arac": k0.arac_sayisi,
                "durak": k0.durak_sayisi,
                "km": round(k0.toplam_km),
                "ort_dk": round(k0.ort_yolculuk_dk),
                "maks_dk": round(k0.maks_yolculuk_dk),
                "yurume": round(k0.ort_yurume_m),
                "artan": None,
                "maks_ek": None,
                "yillik": k0.yillik_maliyet_tl,
            }
        )

    for i, esik in enumerate(esikler):
        _kontrol()
        ilerleme.bildir(0.2 + 0.75 * i / max(len(esikler), 1), f"ek yürüme ≤ {esik} m çözülüyor…")
        d, uygunluk = S.birlestir_bilgili(yv, maks_yurume_m=1000, maks_ek_yurume_m=esik)
        t = SOL.Tani()
        c = SOL.coz(
            yv,
            d,
            istek.sefer,
            seyahat=sy,
            sure_limiti_sn=istek.sure,
            maliyet_modeli=mm,
            etiket=f"ek ≤{esik} m",
            tani=t,
        )
        if c is None:
            cozulemeyen.append({"esik": esik, "kanit": t.durum == "kanit", "neden": t.neden})
            continue
        k = K.hesapla(c, yv, mm)
        e = K.yurume_etkisi(c0, c, yv)
        satirlar.append(
            {
                "etiket": f"Ek yürüme ≤ {esik} m",
                "esik": esik,
                "arac": k.arac_sayisi,
                "durak": k.durak_sayisi,
                "km": round(k.toplam_km),
                "ort_dk": round(k.ort_yolculuk_dk),
                "maks_dk": round(k.maks_yolculuk_dk),
                "yurume": round(k.ort_yurume_m),
                "artan": e["artan"] if e else None,
                "artan_yuzde": round(e["artan_yuzde"]) if e else None,
                "maks_ek": round(e["maks_ek_m"]) if e else None,
                # eşiğin uygulanamadığı çalışan sayısı (yasak bölge istisnası)
                "istisna": len(uygunluk.yasak_istisnasi),
                "yillik": k.yillik_maliyet_tl,
            }
        )

    return {
        "senaryo": istek.senaryo,
        "senaryo_baslik": sn.ad,
        "sefer": istek.sefer,
        "sefer_ad": v.ad,
        "yolcu": len(yv),
        "uyarilar": uyarilar,
        "mevcut_cozumsuz": c0 is None,
        "mevcut_tani": _tani_sozluk(t0),
        "cozulemeyen": cozulemeyen,
        "satirlar": satirlar,
        "maliyet_modeli": mm,
    }


def plan_kaydet(sonuc: dict) -> dict:
    """Bitmiş bir çözümün planını diske yazar.

    Plan, çözümle birlikte İŞİN İÇİNDE hazırlanmıştır; burada yalnızca
    dosyalar yazılır (motora dokunulmaz, ağ çağrısı yapılmaz). Aynı sonucu
    yeniden kaydetmek aynı klasöre yazar: ilk sürümde her tıklama yeni bir
    kodla yeni bir klasör açıyordu ve hiçbir sınır yoktu.
    """
    d = sonuc.get("_plan") if isinstance(sonuc, dict) else None
    if not d:
        raise ValueError("bu sonuçta kaydedilecek rota yok")
    p = PL.sozlukten(d)
    kok = AY.plan_dizini()
    with _PLAN_KILIDI:
        dizin = PL.kaydet(p, kok)
        PL.buda(kok, AY.plan_azami())
    return {
        "kod": p.kod,
        "dizin": dizin.name,
        "ozet": p.ozet,
        "uretim": p.uretim,
        "sefer_ad": p.sefer_ad,
        "rota": len(p.rotalar),
        "atama_indirilebilir": not AY.demo_kipi(),
    }


_PLAN_KILIDI = threading.Lock()


def plan_listesi() -> list[dict]:
    return PL.listele(AY.plan_dizini())


def plan_dosyasi(dizin: str, ad: str) -> Path | None:
    """Kayıtlı plan dosyasının yolu — hem klasör hem dosya adı doğrulanır.

    ⚠️ İkisi de istemciden gelir. Klasör adı planların adlandırma kalıbına,
    dosya adı bilinen beş dosyaya uymak zorunda; çözülen yol da plan
    dizininin altında kalmalı.

    Demo kipinde çalışan-durak eşleşmesini taşıyan iki dosya (`atamalar.csv`
    ve tam kayıt `plan.json`) indirilemez: veri sentetik olsa da "bu dosya
    paylaşılmaz" kuralı herkese açık bir bağlantıyla çelişir.
    """
    if not PL.DIZIN_KALIBI.fullmatch(dizin or "") or ad not in PL.DOSYALAR:
        return None
    if ad in ("atamalar.csv", "plan.json") and AY.demo_kipi():
        return None
    kok = AY.plan_dizini().resolve()
    hedef = (kok / dizin / ad).resolve()
    if not hedef.is_relative_to(kok):
        return None
    return hedef if hedef.is_file() else None


# ── yardımcılar ───────────────────────────────────────────────────────────
def _gorev_listesi(zincir, vardiyalar=None) -> list[dict]:
    """Zaman çizelgesi için görevleri yapısal olarak verir.

    Metin ("GG@05:44 → C07@07:10") bir zincirin ŞEKLİNİ göstermiyordu:
    görevlerin ne kadar sürdüğü, aralarında ne kadar boşluk olduğu, günün
    neresine düştüğü. Zincir bu projenin ana çıktısı; grafiği hak ediyor.
    """
    # her göreve hangi sürücü vardiyasına düştüğünü işaretle
    vardiya_no = {}
    for i, v in enumerate(vardiyalar or []):
        for g in v.gorevler:
            vardiya_no[id(g)] = i
    return [
        {
            "sefer": g.sefer,
            "bas": g.bas_dk,
            "bit": g.bit_dk,
            "sure": max(0, g.bit_dk - g.bas_dk),
            "yolcu": getattr(g, "yolcu", 0),
            "kapasite": getattr(g, "kapasite", 0),
            "yon": getattr(g, "yon", ""),
            "vardiya": vardiya_no.get(id(g), 0),
        }
        for g in zincir
    ]


def _gantt_penceresi(zincirler) -> dict:
    """Zaman çizelgesinin ekseni — bütün zincirleri kapsayan pencere."""
    if not zincirler:
        return {"bas": 0, "bit": 24 * 60, "isaretler": []}
    bas = min(z[0].bas_dk for z in zincirler)
    bit = max(z[-1].bit_dk for z in zincirler)
    bas = (bas // 60) * 60
    bit = -(-bit // 60) * 60
    adim = 60 if (bit - bas) <= 12 * 60 else 120
    return {
        "bas": bas,
        "bit": bit,
        "isaretler": [{"dk": t, "etiket": _saat(t)} for t in range(bas, bit + 1, adim)],
    }


def _kpi_sozluk(k) -> dict:
    return {
        "arac": k.arac_sayisi,
        "durak": k.durak_sayisi,
        "km": round(k.toplam_km, 1),
        "ort_dk": round(k.ort_yolculuk_dk, 1),
        "maks_dk": round(k.maks_yolculuk_dk, 1),
        "ort_yurume": round(k.ort_yurume_m),
        "yolcu": k.yolcu_sayisi,
        "yillik_tl": k.yillik_maliyet_tl,
        "gunluk_tl": k.gunluk_maliyet_tl,
    }


def _saat(dk: int) -> str:
    return f"{int(dk) // 60 % 24:02d}:{int(dk) % 60:02d}"


# ══════════════════════════════════════════════════════════════════════════
# Analizler
# ══════════════════════════════════════════════════════════════════════════
@motor_isi
def sure_tablosu(istek: Istek, sureler: list[int], ilerleme) -> dict:
    """Azami yolculuk süresi ↔ araç sayısı.

    Yürüme tablosunun eşi. Alt sınır analizi süre kısıtının araca mal
    olduğunu göstermişti; bu tablo o bedeli sayıya çeviriyor.

    Süre kısıtı bağlayıcı olmayabilir: iki vardiyalı fabrika senaryosunun GG
    seferinde 60/75/90/105 dk'nın hepsi aynı araç sayısını veriyor — kapasite
    bağlayıcı, süre değil. O durumda süre politikasını gevşetmek çalışana
    bedel, işletmeye sıfır kazançtır. Ekran bunu HESAPLANAN sonuçtan söyler.
    """
    sn, uyarilar = senaryo_uygula(istek.senaryo)
    v = SOL.sefer_tanimi(istek.sefer)
    mm = istek.maliyet or C.MALIYET_MODELI
    yolcular = veri_yukle(istek.senaryo)
    yv = aktif_yolcular(yolcular, istek.sefer)
    if not yv:
        raise ValueError(f"'{istek.sefer}' seferinde aktif yolcu yok")
    sy = seyahat_modeli(istek.gercek_yol)
    filo = SOL.filo_olustur()
    alt = SOL.arac_alt_siniri(len(yv), [x.kapasite for x in filo])

    d = S.birlestir(yv, maks_yurume_m=1000, maks_ek_yurume_m=istek.ek_yurume)
    satirlar = []
    for i, sinir in enumerate(sureler):
        _kontrol()
        ilerleme.bildir(0.1 + 0.85 * i / max(len(sureler), 1), f"{sinir} dk sınırıyla çözülüyor…")
        t = SOL.Tani()
        c = SOL.coz(
            yv,
            d,
            istek.sefer,
            seyahat=sy,
            filo=filo,
            sure_limiti_sn=istek.sure,
            maliyet_modeli=mm,
            maks_yolculuk_dk=sinir,
            etiket=f"{sinir} dk",
            tani=t,
        )
        if c is None:
            satirlar.append(
                {
                    "sinir": sinir,
                    "cozumsuz": True,
                    "kanit": t.durum == "kanit",
                    "neden": t.neden,
                    "politika": sinir == C.KISITLAR.maks_yolculuk_dk,
                }
            )
            continue
        k = K.hesapla(c, yv, mm)
        satirlar.append(
            {
                "sinir": sinir,
                "cozumsuz": False,
                "politika": sinir == C.KISITLAR.maks_yolculuk_dk,
                "arac": k.arac_sayisi,
                "alt_farki": k.arac_sayisi - alt,
                "doluluk": round(k.ort_doluluk_yuzde),
                "ort_dk": round(k.ort_yolculuk_dk),
                "maks_dk": round(k.maks_yolculuk_dk),
                "insani": (
                    k.en_erken_kalkis
                    if v.yon == "gelis"
                    else _saat(max(x.varis_dk for x in c.seferler))
                ),
            }
        )

    hukum = K.sure_hukmu([(r["sinir"], r.get("arac"), bool(r.get("kanit"))) for r in satirlar], alt)
    return {
        "senaryo_baslik": sn.ad,
        "sefer": istek.sefer,
        "sefer_ad": v.ad,
        "yolcu": len(yv),
        "alt_sinir": alt,
        "uyarilar": uyarilar,
        "yon": v.yon,
        "satirlar": satirlar,
        "hukum": hukum,
        "baglayici": hukum["durum"] == "baglayici",
        "politika_dk": C.KISITLAR.maks_yolculuk_dk,
        "insani_baslik": ("En erken kalkış" if v.yon == "gelis" else "En son varış"),
    }


@motor_isi
def dayaniklilik(istek: Istek, devamsizlik: float, trafik_sapma: float, gun: int, ilerleme) -> dict:
    """'N araç yeter' değil, 'N araç günlerin %X'inde yeter'.

    ⚠️ Sentetik seyahat modeliyle koşulursa süre riski SIFIR çıkar ve
    riski GİZLER (sentetik süreler gerçek yoldan belirgin kısa). Sonuçta
    ayrı bir bayrakla taşınıyor.
    """
    ilerleme.bildir(0.05, "sefer çözülüyor…")
    temel = _sefer_paketi(istek, ilerleme)["sonuc"]
    ilerleme.bildir(0.9, f"{gun} gün simüle ediliyor…")

    kapasiteler = [x.kapasite for x in SOL.filo_olustur()]
    baz = temel["kpi"]["maks_dk"]
    sinir = C.KISITLAR.maks_yolculuk_dk
    model = DY.BelirsizlikModeli(devamsizlik_orani=devamsizlik, trafik_sapma=trafik_sapma)
    taban = max(1, temel["kpi"]["arac"] - 2)
    araclar = list(range(taban, min(taban + 5, len(kapasiteler)) + 1))
    t = DY.hizmet_tablosu(temel["yolcu"], kapasiteler, baz, sinir, model, araclar, gun)
    n95, esik = DY.gereken_arac(temel["yolcu"], kapasiteler, 0.95, model, gun)

    riskler = {r["sure_asildigi_gun"] for r in t}
    return {
        "senaryo_baslik": temel["senaryo_baslik"],
        "sefer_ad": temel["sefer_ad"],
        "yolcu": temel["yolcu"],
        "uyarilar": temel["uyarilar"],
        "arac": temel["kpi"]["arac"],
        "baz_dk": baz,
        "sinir_dk": sinir,
        "gercek_yol": temel.get("gercek_yol", False),
        "yol_kaynagi": temel.get("yol_kaynagi", ""),
        "yol_uyarisi": temel.get("yol_uyarisi"),
        "gun": gun,
        "devamsizlik": round(100 * devamsizlik),
        "plansiz": round(100 * model.plansiz_katilim_orani),
        "trafik": round(100 * trafik_sapma),
        "satirlar": t,
        "saha_filo": C.SAHA_FILO_ADEDI,
        "gereken_95": n95,
        "esik_95": esik,
        "sure_riski_sabit": len(riskler) == 1 and riskler != {0.0},
        "sabit_risk": list(riskler)[0] if len(riskler) == 1 else None,
        "talep_dusuyor": bool(t) and t[0]["talep_p50"] < temel["yolcu"],
    }


@motor_isi
def saha_kisitlari(istek: Istek, ilerleme) -> dict:
    """Şoförün yerel bilgisi — yasak/saatli/zor bölgelerin ETKİSİ."""
    sn, uyarilar = senaryo_uygula(istek.senaryo)
    v = SOL.sefer_tanimi(istek.sefer)
    kisitlar = list(C.SAHA_KISITLARI)
    yolcular = veri_yukle(istek.senaryo)
    yv = aktif_yolcular(yolcular, istek.sefer)
    if not yv:
        raise ValueError(f"'{istek.sefer}' seferinde aktif yolcu yok")
    saat = v.saat_dk

    tanim = [
        {
            "ad": k.ad,
            "tip": k.tip,
            "yaricap": round(k.yaricap_m),
            "saat": f"{k.baslangic}–{k.bitis}" if k.baslangic else "her zaman",
            "ek_sn": k.ek_duraklama_sn,
            "kaynak": k.kaynak or "—",
        }
        for k in kisitlar
    ]
    if not kisitlar:
        return {
            "senaryo_baslik": sn.ad,
            "sefer_ad": v.ad,
            "kisitlar": [],
            "uyarilar": uyarilar,
            "satirlar": [],
            "elenen": {},
            "istisna": {},
        }

    # Motor kilidi altındayız; kısıtları geçici olarak kapatıp açmak güvenli.
    eski = C.SAHA_KISITLARI
    satirlar, son = [], None
    try:
        for i, (etiket, kk) in enumerate([("Kısıt YOK", []), ("Kısıt VAR", kisitlar)]):
            ilerleme.bildir(0.2 + 0.6 * i, f"{etiket} durumu ölçülüyor…")
            C.SAHA_KISITLARI = kk
            u = S.uygunluk_matrisi(
                yv, maks_yurume_m=1000, maks_ek_yurume_m=istek.ek_yurume, saat_dk=saat
            )
            d = S.duraklara_cevir(u, S.kume_sec(u))
            ev = {y.kod: y.ev for y in yv}
            mes = [mesafe_m(x.konum, ev[yk]) for x in d.values() for yk in x.yolcular]
            satirlar.append(
                {
                    "durum": etiket,
                    "elenen": len(u.elenen_aday),
                    "durak": len(d),
                    "ort": round(sum(mes) / max(len(mes), 1)),
                    "maks": round(max(mes)),
                    "istisna": len(u.yasak_istisnasi),
                }
            )
            son = u
    finally:
        C.SAHA_KISITLARI = eski

    ek = list(son.yasak_istisnasi.values())
    return {
        "senaryo_baslik": sn.ad,
        "uyarilar": uyarilar,
        "sefer_ad": v.ad,
        "kisitlar": tanim,
        "satirlar": satirlar,
        "elenen": list(son.elenen_aday.items())[:12],
        "istisna_sayisi": len(ek),
        "istisna_ort": round(sum(ek) / len(ek)) if ek else 0,
        "istisna_maks": round(max(ek)) if ek else 0,
    }


@motor_isi
def surucu_ihtiyaci(istek: Istek, gunluk: int, kesintisiz: int, mola: int, ilerleme) -> dict:
    """Araç zincirlerini SÜRÜCÜ vardiyalarına böler.

    ⚠️ İlk sürümde bu ekranın üç parametresi (günlük çalışma, kesintisiz
    sürüş, mola) hesaba HİÇ girmiyordu: fonksiyon onları alıp yok sayıyor,
    her değerde aynı sayıyı döndürüyordu. "Sınırlar varsayımdır, değiştirip
    bakın" diyen ekran, değiştirince hiçbir şey değiştirmiyordu.
    """
    kural = SU.SurucuKurallari(
        azami_gunluk_calisma_dk=int(gunluk),
        azami_kesintisiz_surus_dk=int(kesintisiz),
        zorunlu_mola_dk=int(mola),
    )
    return gunluk_filo(istek, ilerleme, kural=kural)


@motor_isi
def cizelge(istek: Istek, gecis: int, bos_donus: int, azami_bosluk: int, ilerleme) -> dict:
    """KESİN minimum filo — araç sahipliği duyarlılığıyla birlikte.

    Araç sahipliği bu projenin en etkili tek parametresi: cevabı iki
    katına kadar değiştiriyor. Bu ekran onu bir tabloya çeviriyor.
    """
    paket = _gun_paketi(istek, ilerleme)
    cozumler = {s_["kod"]: s_["cozum"] for s_ in paket["seferler"] if s_["cozum"]}
    if not cozumler:
        raise RuntimeError("Hiçbir sefer çözülemedi.")

    ilerleme.bildir(0.9, "sahiplik duyarlılığı…")
    gorevler = CZ.gorevleri_cikar(cozumler)
    duyarlilik = []
    for ad, bos in [
        ("ÖZEL — araç gün boyu bizim", 24 * 60),
        ("Paylaşımlı · 4 saat bekler", 240),
        ("Paylaşımlı · 2 saat bekler", 120),
        ("Paylaşımlı · 1 saat bekler", 60),
        ("Paylaşımlı · 30 dk bekler", 30),
    ]:
        rr = CZ.min_arac_cizelgesi(
            gorevler, gecis_dk=gecis, bos_donus_dk=bos_donus, azami_bosluk_dk=bos
        )
        duyarlilik.append(
            {
                "ad": ad,
                "bosluk": bos,
                "arac": rr.min_arac,
                "kesin": rr.kesin,
                "zincir": len(rr.zincirler),
                "bekleme_sa": round(rr.toplam_bekleme_dk / 60),
            }
        )

    r = CZ.min_arac_cizelgesi(
        gorevler, gecis_dk=gecis, bos_donus_dk=bos_donus, azami_bosluk_dk=azami_bosluk
    )
    esz = eszamanlilik(gorevler)
    tepe, tepe_an = esz["tepe"], esz["tepe_an"]

    return {
        "senaryo_baslik": paket["senaryo_baslik"],
        "uyarilar": paket["uyarilar"],
        **paket["yol"],
        "duyarlilik": duyarlilik,
        "cozulemeyen": _cozulemeyenler(paket),
        "min_arac": r.min_arac,
        "saha_filo": C.SAHA_FILO_ADEDI,
        "azami_bosluk": azami_bosluk,
        "senaryo_bosluk": C.AZAMI_BOSLUK_DK,
        "arac_sahipligi": C.ARAC_SAHIPLIGI,
        "tepe": tepe,
        "tepe_an": _saat(tepe_an),
        "aciklama": r.aciklama,
        # Sayı kanıtlı en az mı; değilse alt sınır. Filo bileşimi yetmiyorsa uyarı.
        "kesin": r.kesin,
        "alt_sinir": r.alt_sinir,
        "bilesim_uyarisi": r.bilesim_uyarisi,
        "tip_dagilimi": [{"kapasite": k, "arac": n} for k, n in r.tip_dagilimi.items()],
        "tip_kesin": r.tip_kesin,
        "bos_donus_sayisi": r.bos_donus_sayisi,
        "tepe_seferler": sorted({g.sefer for g in gorevler if g.bas_dk <= tepe_an < g.bit_dk}),
        "zincirler": [
            {
                "zincir": " → ".join(f"{g.sefer}@{_saat(g.bas_dk)}" for g in z),
                "gorev": len(z),
                "yayilim": z[-1].bit_dk - z[0].bas_dk,
                "gorevler": _gorev_listesi(z),
            }
            for z in sorted(r.zincirler, key=len, reverse=True)
        ],
        "gantt": _gantt_penceresi(r.zincirler),
        "tepeden_yuksek": r.min_arac > tepe,
    }


@motor_isi
def kademeli(istek: Istek, kademeler: list[int], gecis: int, ilerleme) -> dict:
    """Kademeli varış — Boston okul servisi vakasının kaldıracı.

    Segmentleri farklı saatlerde getirmek aynı aracın iki tur atmasına izin
    verir. Kazanç garantili DEĞİL: ikinci kademe yeterince geç değilse araç
    yetişemez ve iki ayrı set gerekir. Ekran her kaydırmayı ayrı çözer ve
    sonucu hesaplanan sayılardan söyler.
    """
    sn, uyarilar = senaryo_uygula(istek.senaryo)
    v = SOL.sefer_tanimi(istek.sefer)
    mm = istek.maliyet or C.MALIYET_MODELI
    yolcular = veri_yukle(istek.senaryo)
    yv = aktif_yolcular(yolcular, istek.sefer)
    if not yv:
        raise ValueError(f"'{istek.sefer}' seferinde aktif yolcu yok")
    sy = seyahat_modeli(istek.gercek_yol)

    erken, gec = KD.bol_segmente_gore(yv, {"yonetici", "beyaz_yaka"})
    if not erken or not gec:
        raise RuntimeError(
            "Bu seferde kademelendirilecek iki ayrı grup yok "
            f"({len(erken)} erken / {len(gec)} geç). Kademeli varış, farklı "
            "segmentleri farklı saatlerde getirmek demektir."
        )

    def _coz(kademeler, ad):
        return KD.coz_kademeli(
            kademeler,
            istek.sefer,
            ad,
            seyahat=sy,
            maks_ek_yurume_m=istek.ek_yurume,
            sure_limiti_sn=istek.sure,
            maliyet_modeli=mm,
            gecis_payi_dk=gecis,
        )

    # Kıyas tabanı: herkes aynı anda (bugünkü tek dalga). "Kazandırıyor mu"
    # sorusu bununla kıyaslanarak cevaplanır; ilk sürüm yalnız kaydırmaları
    # birbiriyle kıyaslıyordu.
    ilerleme.bildir(0.05, "tek dalga (kademesiz) çözülüyor…")
    tek = _coz([KD.Kademe("tek dalga", v.saat_dk, yv)], "tek dalga")

    satirlar = []
    for i, kay in enumerate(kademeler):
        _kontrol()
        ilerleme.bildir(0.15 + 0.8 * i / max(len(kademeler), 1), f"+{kay} dk kaydırma çözülüyor…")
        r = _coz(
            [
                KD.Kademe("1. kademe — üretim", v.saat_dk, gec),
                KD.Kademe(f"2. kademe — ofis (+{kay} dk)", v.saat_dk + kay, erken),
            ],
            f"+{kay} dk",
        )
        satirlar.append(
            {
                "kaydirma": kay,
                "zincirli": r.filo_zincirli,
                "zincirsiz": r.filo_zincirsiz,
                "kurulabilir": r.zincir_kurulabilir,
                "devralinan": r.devralinan,
                "eksik": r.eksik,
                "gerekce": r.gerekce,
                "kademeler": [
                    {
                        "ad": k.ad,
                        "yolcu": len(k.yolcular),
                        "arac": k.arac,
                        # yönden bağımsız iki an: ilk araç tesisten çıkar,
                        # son araç tesiste boşalır (boş gidiş/dönüş dahil)
                        "ilk_cikis": _saat(min(b for b, _ in k.rotalar)) if k.rotalar else None,
                        "son_bos": _saat(max(e for _, e in k.rotalar)) if k.rotalar else None,
                    }
                    for k in r.kademeler
                ],
            }
        )

    tam = [r for r in satirlar if not r["eksik"]]
    en_iyi = min((r["zincirli"] for r in tam), default=None)
    # Açıklama en iyi kaydırmanın KENDİ sayılarından kurulur (eşitlikte en çok
    # devralınan). İlk sürüm sayılardan türemeyen bir neden yazıyordu.
    enb = min(tam, key=lambda r: (r["zincirli"], -r["devralinan"]), default=None)
    en_iyi_satir = None
    if enb is not None:
        a = [k["arac"] for k in enb["kademeler"]]
        en_iyi_satir = {
            "kaydirma": enb["kaydirma"],
            "kademe_arac": a,
            "zincirsiz": enb["zincirsiz"],
            "devralinan": enb["devralinan"],
            "zincirli": enb["zincirli"],
            "hepsi_devralindi": enb["devralinan"] >= (a[-1] if a else 0),
            "tek_kademe_taban": tek.filo_zincirli is not None
            and max(a, default=0) >= tek.filo_zincirli,
        }
    return {
        "senaryo_baslik": sn.ad,
        "sefer_ad": v.ad,
        "yolcu": len(yv),
        "uyarilar": uyarilar,
        "erken": len(erken),
        "gec": len(gec),
        "satirlar": satirlar,
        "taban": tek.filo_zincirli,  # tek dalga; çözülemediyse None
        "taban_neden": tek.gerekce if tek.eksik else "",
        "en_iyi": en_iyi,
        "en_iyi_satir": en_iyi_satir,
        "yon": v.yon,
        "devir_var": any(r["devralinan"] for r in tam),
        "kazanc_var": en_iyi is not None
        and tek.filo_zincirli is not None
        and en_iyi < tek.filo_zincirli,
    }


@motor_isi
def ortak_secim(istek: Istek, ilerleme) -> dict:
    """BiRD — senaryo üretimi + sistem geneli ortak seçim.

    Filo tavanını TEK bağlayıcı sefer belirliyor. Bağlayıcı olmayan
    seferlerde araç sayısını kısmak hiçbir şey kazandırmaz (araç zaten
    kirada); o araçlar yolculuk süresini kısaltmak için kullanılmalı.
    """
    sn, uyarilar = senaryo_uygula(istek.senaryo)
    mm = istek.maliyet or C.MALIYET_MODELI
    yolcular = veri_yukle(istek.senaryo)
    sy = seyahat_modeli(istek.gercek_yol)

    senaryolar = {}
    aktif = [v for v in C.VARDIYALAR if aktif_yolcular(yolcular, v.kod)]
    for i, v in enumerate(aktif):
        _kontrol()
        ilerleme.bildir(
            0.05 + 0.8 * i / max(len(aktif), 1),
            f"{v.kod} için senaryolar üretiliyor ({i + 1}/{len(aktif)})…",
        )
        yv = aktif_yolcular(yolcular, v.kod)
        liste = PR.senaryolar_uret(
            yv, v.kod, seyahat=sy, maks_ek_yurume_m=istek.ek_yurume, sure_limiti_sn=istek.sure
        )
        if liste:
            senaryolar[v.kod] = liste
    if not senaryolar:
        raise RuntimeError("Hiçbir sefer için senaryo üretilemedi.")

    ilerleme.bildir(0.92, "ortak seçim yapılıyor…")
    bagimsiz, ortak, kars = PR.ortak_sec(senaryolar)

    def _ozet(o: dict) -> dict:
        return {
            "filo": o.get("filo"),
            "arac_sefer": o.get("toplam_arac"),
            "ort_dk": round(o.get("ort_yolculuk_dk") or 0, 1),
            "maks_dk": round(o.get("maks_yolculuk_dk") or 0, 1),
            "km": round(o.get("toplam_km") or 0, 1),
        }

    return {
        "senaryo_baslik": sn.ad,
        "uyarilar": uyarilar,
        "maliyet_modeli": mm,
        "satirlar": [
            {
                "sefer": kod,
                "bagimsiz_arac": bagimsiz[kod].arac,
                "bagimsiz_dk": round(bagimsiz[kod].ort_yolculuk_dk, 1),
                "ortak_arac": ortak[kod].arac,
                "ortak_dk": round(ortak[kod].ort_yolculuk_dk, 1),
                "degisti": ortak[kod].arac != bagimsiz[kod].arac,
            }
            for kod in sorted(senaryolar)
        ],
        "karsilastirma": {
            "bagimsiz": _ozet(kars.get("bagimsiz", {})),
            "ortak": _ozet(kars.get("ortak", {})),
        },
        "senaryo_sayisi": {k: len(v) for k, v in senaryolar.items()},
    }

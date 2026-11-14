"""FastAPI katmanı — ince tutuldu; iş mantığı `cekirdek.py`'de.

Yönlendirmeler ANALİZ BAŞINA YAZILMAZ. Tek bir `/analiz/{kod}` çifti var ve
hangi analiz olduğu kütükten (`analizler.ANALIZLER`) çözülür. Yeni ekran
eklemek yönlendirme eklemek değildir.

Sayfa akışı (sunucu HTML parçası üretir, istemci yerine koyar):
    1. Kullanıcı formu gönderir           → POST /analiz/{kod}
    2. Girdi doğrulanır, iş sıraya konur, iş kartı döner (kısmi HTML)
    3. Kart kendini yoklar                → GET  /is/{is_kod}
    4. İş bitince kart yerine sonuç gelir (aynı uç)

İstek işleyicileri motoru ÇAĞIRMAZ ve süreç durumunu değiştirmez: senaryoyu
yalnızca okur, işi sıraya koyar, bitmiş sonucu şablona verir. Motor yalnızca
kuyruktaki işin içinde, kilit altında koşar (bkz. cekirdek.motor_isi).

Hata sözleşmesi: geçersiz girdi 422, bilinmeyen kaynak 404, dolu sıra 503.
Parça uçları hata durumunda da bir HTML parçası döndürür; istemci onu
olduğu gibi gösterir. Ham istisna metni istemciye GÖNDERİLMEZ.
"""

from __future__ import annotations

import html
import importlib.metadata
import math
import re
import uuid
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from servis import ayarlar as AY

from . import analizler as AN
from . import cekirdek as CK
from . import vitrin as VT
from .isler import KUYRUK, KuyrukDolu

BURASI = Path(__file__).resolve().parent
SABLON = Jinja2Templates(directory=str(BURASI / "sablonlar"))

# Sürüm tek yerde durur: pyproject.toml. Kurulu paket yoksa (kurulmadan
# çalıştırma) yer tutucu gösterilir.
try:
    SURUM = importlib.metadata.version("shuttle-route-optimizer")
except importlib.metadata.PackageNotFoundError:
    SURUM = "0+yerel"

uygulama = FastAPI(
    title="Servis Rota Optimizasyonu",
    description="Vardiyalı personel servisi için rota ve filo karar destek "
    "sistemi. Bütün veriler sentetiktir.",
    version=SURUM,
    docs_url="/api/docs",
    redoc_url=None,
)
uygulama.mount("/statik", StaticFiles(directory=str(BURASI / "statik")), name="statik")

# Canlı stil kılavuzu. `scripts/tasarim_paketi.py` bunları GERÇEK stil.css'i
# gömerek üretir, yani kılavuz uygulamadan ayrışamaz. Üretilmemişse bağlantı
# da gösterilmez (eskiden her sayfada ölü bir bağlantı duruyordu).
_TASARIM = BURASI / "tasarim"
TASARIM_VAR = _TASARIM.exists()
if TASARIM_VAR:
    uygulama.mount("/tasarim", StaticFiles(directory=str(_TASARIM), html=True), name="tasarim")

# Şablonların her yerde ihtiyaç duyduğu sabitler — tek yerden.
SABLON.env.globals["ANALIZLER"] = AN.ANALIZLER
SABLON.env.globals["ikon"] = AN.ikon
SABLON.env.globals["TASARIM_VAR"] = TASARIM_VAR
SABLON.env.globals["DEMO"] = AY.demo_kipi

VT.yukle(KUYRUK)  # önceden hesaplanmış örnek sonuçlar (varsa)

_GUVENLIK = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https://tile.openstreetmap.org "
    "https://*.tile.openstreetmap.org; connect-src 'self'; "
    "frame-ancestors 'self'; base-uri 'self'; form-action 'self'"
)


@uygulama.middleware("http")
async def basliklar(request: Request, call_next):
    yanit = await call_next(request)
    yol = request.url.path
    yanit.headers.setdefault("X-Content-Type-Options", "nosniff")
    yanit.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if not yol.startswith("/api/docs"):  # Swagger kendi betiklerini CDN'den alır
        yanit.headers.setdefault("Content-Security-Policy", _GUVENLIK)
    # İş durumu her yoklamada değişir; ara katmanlar saklamasın.
    if yol.startswith(("/is/", "/api/is/", "/analiz/")):
        yanit.headers.setdefault("Cache-Control", "no-store")
    return yanit


# ── izleyici kimliği ──────────────────────────────────────────────────────
# Aynı hesabı bekleyenleri birbirinden ayırmak için tarayıcı başına rastgele
# bir kimlik. Kişisel veri taşımaz; yalnızca "bu iptali, işi bekleyenlerden
# biri mi istiyor" sorusunu cevaplar (bkz. web/isler.py — Kuyruk.ayril).
_IZLEYICI_CEREZ = "izleyici"
_IZLEYICI_KALIBI = re.compile(r"[0-9a-f]{32}")


def _izleyici(request: Request) -> str | None:
    ham = request.cookies.get(_IZLEYICI_CEREZ, "")
    return ham if _IZLEYICI_KALIBI.fullmatch(ham) else None


def _izleyici_cerezi(yanit, request: Request, kimlik: str):
    yanit.set_cookie(
        _IZLEYICI_CEREZ,
        kimlik,
        max_age=30 * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
        path="/",
    )
    return yanit


def _parca(mesaj: str, durum: int = 200, tur: str = "hata", baslik: str = "") -> HTMLResponse:
    """Kısa bir bilgi/hata parçası. Metin her zaman kaçışlanır."""
    ust = f'<span class="kutu__baslik">{html.escape(baslik)}</span> ' if baslik else ""
    return HTMLResponse(
        f'<div class="kutu kutu--{tur}">{ust}{html.escape(mesaj)}</div>', status_code=durum
    )


def _ortak(request: Request, **ek) -> dict:
    return {
        "request": request,
        "analizler": AN.ANALIZLER,
        "gruplar": AN.gruplu(),
        "senaryolar": CK.senaryo_listesi(),
        "secili_analiz": None,
        "secili_senaryo": "",
        **ek,
    }


def _varsayilan_senaryo(senaryolar: list[dict]) -> str:
    """Alfabetik ilk DEĞİL — ana örnek senaryo.

    Streamlit'te varsayılan alfabetik ilkti; o da Bursa'ydı ve Bursa'nın
    V1G seferi bilerek aşırı kısıtlı bir sınav senaryosu. Uygulama açılışta
    en ağır ve en yavaş senaryoya düşüyordu.
    """
    adlar = [s["ad"] for s in senaryolar]
    for tercih in ("iki_vardiya_fabrika",):
        if tercih in adlar:
            return tercih
    return adlar[0]


# ── sayfalar ──────────────────────────────────────────────────────────────
@uygulama.get("/", response_class=HTMLResponse)
def anasayfa(request: Request):
    """Giriş: bu araç ne, ne buldu, nereden başlanır.

    Eskiden kök adres doğrudan bir parametre formuydu; ilk kez gelen biri
    ne gördüğünü anlamadan dakikalar süren bir çözüm başlatmak zorundaydı.
    """
    senaryolar = CK.senaryo_listesi()
    return SABLON.TemplateResponse(
        request,
        "giris.html",
        _ortak(
            request,
            senaryolar=senaryolar,
            secili_analiz="_giris",
            secili_senaryo=_varsayilan_senaryo(senaryolar) if senaryolar else "",
            vitrin=VT.kartlar(),
            azami_sure=AY.azami_sure_sn(),
        ),
    )


# Ekran adlarının İngilizce karşılıkları ve ne cevapladıkları — İngilizce
# kılavuz sayfası için. Kütükteki her ekranın burada bir kaydı olmalı
# (testler/test_saglamlik.py bunu denetler).
EKRANLAR_EN = {
    "sefer": {
        "en": "Solve a trip",
        "ne": "Optimises one trip and compares it with today's arrangement.",
    },
    "filo": {
        "en": "Daily fleet",
        "ne": "Solves every trip of the day: concurrency profile, exact minimum "
        "fleet, vehicles versus drivers.",
    },
    "karar": {
        "en": "Decision table",
        "ne": "Extra-walking threshold against stops, vehicles and km — with "
        "the number of employees who pay for it.",
    },
    "harita": {"en": "Map", "ne": "The routes of a solved trip on a street map."},
    "sure": {
        "en": "Ride-time table",
        "ne": "How the vehicle count reacts to the maximum ride time; shows "
        "whether the limit or the capacity is binding.",
    },
    "cizelge": {
        "en": "Exact schedule",
        "ne": "Minimum path cover over the day's vehicle-trips and its "
        "sensitivity to vehicle ownership (dedicated or shared).",
    },
    "surucu": {
        "en": "Driver requirement",
        "ne": "Splits vehicle chains into driver shifts under assumed working-time rules.",
    },
    "dayaniklilik": {
        "en": "Robustness",
        "ne": "Monte Carlo service level under absenteeism and "
        "traffic deviation: 'enough on X% of days'.",
    },
    "kisit": {
        "en": "Field constraints",
        "ne": "Effect of the driver's local knowledge: no-go, timed and hard-to-reach zones.",
    },
    "kademeli": {
        "en": "Staggered arrival",
        "ne": "Bringing employee groups at different times so one vehicle "
        "can do two rounds — checked, not assumed.",
    },
    "ortak": {
        "en": "Joint selection",
        "ne": "Several solutions per trip, then one system-wide choice: idle "
        "vehicles are spent on shorter rides.",
    },
}


@uygulama.get("/en", response_class=HTMLResponse)
def kilavuz_en(request: Request):
    """İngilizce kılavuz: araç ne yapar, örnek ne gösteriyor, ekranlar nasıl okunur."""
    senaryolar = CK.senaryo_listesi()
    return SABLON.TemplateResponse(
        request,
        "giris_en.html",
        _ortak(
            request,
            senaryolar=senaryolar,
            secili_analiz="_en",
            secili_senaryo=_varsayilan_senaryo(senaryolar) if senaryolar else "",
            vitrin=VT.kartlar("en"),
            ekranlar=EKRANLAR_EN,
        ),
    )


@uygulama.get("/analiz/{kod}", response_class=HTMLResponse)
def sayfa(request: Request, kod: str, senaryo: str = ""):
    """Analiz sayfası. `?is=<kod>` verilirse tamamlanmış sonuç doğrudan gömülür.

    Sonuç bağlantısı böylece PAYLAŞILABİLİR oluyor: iş bir kez koşuluyor,
    bağlantı gönderilebiliyor ve yer imine eklenebiliyor. İşler bellekte
    tutulduğu için bağlantı sunucu yeniden başlayınca geçersizleşir; o
    durumda sayfa bunu AÇIKÇA söyler.
    """
    analiz = AN.al(kod)
    if not analiz:
        return HTMLResponse("Böyle bir analiz yok", status_code=404)

    senaryolar = CK.senaryo_listesi()
    if not senaryolar:
        return SABLON.TemplateResponse(request, "bos.html", _ortak(request))
    secili = senaryo or _varsayilan_senaryo(senaryolar)
    try:
        sn, uyarilar = CK.senaryo_oku(secili)
    except CK.SenaryoYok:
        return HTMLResponse('Böyle bir senaryo yok. <a href="/">Başa dön</a>', status_code=404)

    # Hazır sonuç istendiyse gövdeye göm
    hazir, kayip = "", False
    is_kod = request.query_params.get("is", "")
    if is_kod:
        is_ = KUYRUK.al(is_kod)
        if is_ and is_.durum == "bitti" and is_.hesap == kod:
            hazir = _sonuc_ciz(request, is_, analiz).body.decode("utf-8")
        elif not is_:
            kayip = True

    return SABLON.TemplateResponse(
        request,
        "sayfa.html",
        _ortak(
            request,
            analiz=analiz,
            secili_analiz=kod,
            secili_senaryo=secili,
            senaryo=sn,
            uyarilar=uyarilar,
            seferler=CK.seferler(sn),
            senaryolar=senaryolar,
            hazir=hazir,
            kayip=kayip,
            is_kod=is_kod,
            yalin=request.query_params.get("yalin") == "1",
            sure_secenekleri=CK.sure_secenekleri(),
            varsayilan_sure=AY.varsayilan_sure_sn(),
            yol_kaydi=CK.yol_kaydi_var(secili),
            osrm_acik=AY.osrm_acik(),
        ),
    )


# ── iş başlatma ───────────────────────────────────────────────────────────
@uygulama.post("/analiz/{kod}", response_class=HTMLResponse)
async def calistir(request: Request, kod: str):
    analiz = AN.al(kod)
    if not analiz:
        return _parca("Böyle bir analiz yok.", 404)

    form = dict(await request.form())
    try:
        istek = CK.istek_olustur(form, analiz.sefer_gerekir)
        sn, _ = CK.senaryo_oku(istek.senaryo)
        ekstra = AN.alanlari_coz(analiz, form, sn)
    except CK.SenaryoYok as e:
        return _parca(str(e), 404, baslik="Senaryo bulunamadı.")
    except CK.GecersizGirdi as e:
        return _parca(str(e), 422, baslik="Bu değerlerle çalıştırılamıyor.")

    # Bu istek kabaca ne kadar sürer? Tavanı aşan iş sıraya alınmaz.
    tahmin = analiz.cozum_adedi(sn, ekstra) * istek.sure
    if tahmin > AY.is_tavani_sn():
        return _parca(
            f"Bu istek yaklaşık {math.ceil(tahmin / 60)} dakika sürer; bu "
            f"kurulumda bir iş en çok {AY.is_tavani_sn() // 60} dakika "
            "sürebilir. Çözücü bütçesini ya da denenecek değer sayısını azaltın.",
            422,
            baslik="İstek çok büyük.",
        )

    def is_fn(ilerleme):
        return analiz.fn(istek, ilerleme, **ekstra)

    baslik = f"{analiz.ad} · {sn.ad}" + (f" · {istek.sefer}" if istek.sefer else "")
    izleyici = _izleyici(request) or uuid.uuid4().hex
    try:
        is_ = KUYRUK.gonder(
            AN.is_imzasi(analiz, istek, ekstra), baslik, is_fn, hesap=kod, izleyici=izleyici
        )
    except KuyrukDolu:
        return _parca(
            "Şu an çok sayıda hesap sırada bekliyor. Bir dakika sonra yeniden deneyin.",
            503,
            tur="uyari",
            baslik="Sunucu yoğun.",
        )

    # Aynı sorgu daha önce koşulduysa kuyruk mevcut işi döner. İş BİTMİŞSE
    # sonucu doğrudan ver — iş kartı göndermek kullanıcıyı "Sonuç
    # hazırlanıyor…" ekranında bırakıyordu: kart yalnız çalışan işi yokluyor,
    # bitmiş iş için yoklama başlamıyor ve ekran hiç güncellenmiyordu.
    # Hesap tekrarlanmadığı için bu aynı zamanda anında cevap demek.
    if is_.durum == "bitti":
        yanit = _sonuc_ciz(request, is_, analiz)
    else:
        yanit = _kart(request, is_, analiz)
    return _izleyici_cerezi(yanit, request, izleyici)


def _kart(request: Request, is_, analiz) -> HTMLResponse:
    return SABLON.TemplateResponse(
        request,
        "parca/is_karti.html",
        {"is": is_.sozluk(), "analiz": analiz, "sira": KUYRUK.sira(is_.kod)},
    )


# ── iş yoklama ────────────────────────────────────────────────────────────
@uygulama.get("/is/{is_kod}", response_class=HTMLResponse)
def is_durumu(request: Request, is_kod: str):
    is_ = KUYRUK.al(is_kod)
    if not is_:
        return _kayip_is()
    analiz = AN.al(is_.hesap)
    if is_.durum == "bitti":
        return _sonuc_ciz(request, is_, analiz)
    return _kart(request, is_, analiz)


@uygulama.get("/is/{is_kod}/sonuc", response_class=HTMLResponse)
def is_sonucu(request: Request, is_kod: str):
    is_ = KUYRUK.al(is_kod)
    if not is_:
        return _kayip_is()
    if is_.durum != "bitti":
        return _parca("Sonuç henüz hazır değil.", 409, tur="uyari")
    return _sonuc_ciz(request, is_, AN.al(is_.hesap))


def _kayip_is() -> HTMLResponse:
    return _parca(
        "İşler sunucu belleğinde tutulur; sunucu yeniden başladığında ya da "
        "çok sayıda yeni hesap yapıldığında eski sonuçlar düşer. Aynı "
        "parametrelerle yeniden çalıştırabilirsiniz.",
        404,
        tur="uyari",
        baslik="Bu sonuç artık sunucuda değil.",
    )


def _sonuc_ciz(request: Request, is_, analiz) -> HTMLResponse:
    """Bitmiş işin sonucunu, işi başlatan ekranın şablonuyla çizer.

    Hangi şablonun kullanılacağı işin kendisinden gelir (`is_.hesap`);
    istemcinin gönderdiği bir parametreye bakılmaz. Eskiden `?analiz=`
    parametresi başka bir ekranın şablonunu seçtirip 500'e düşürebiliyordu.
    """
    if analiz is None or not isinstance(is_.sonuc, dict):
        return _parca("Bu işin sonucu gösterilemiyor.", 404)
    baglam = {"request": request, "s": is_.sonuc, "is": is_.sozluk(), "analiz": analiz}
    govde = SABLON.get_template(analiz.sablon).render(baglam)
    return HTMLResponse(
        SABLON.get_template("parca/sonuc_kabuk.html").render({**baglam, "govde": govde})
    )


@uygulama.post("/is/{is_kod}/iptal", response_class=HTMLResponse)
def is_iptal(request: Request, is_kod: str):
    durum = KUYRUK.ayril(is_kod, _izleyici(request))
    if durum == "yok":
        return _kayip_is()
    if durum == "yabanci":
        return _parca(
            "Bu hesap başka bir tarayıcıdan başlatıldı; yalnızca onu bekleyenler "
            "iptal edebilir. Hesap sürüyor.",
            tur="uyari",
            baslik="İptal edilmedi.",
        )
    if durum == "bitmis":
        return _parca("Bu iş zaten tamamlanmış.", 409, tur="uyari")
    if durum == "paylasiliyor":
        return _parca(
            "Aynı hesabı bekleyen başka biri olduğu için hesap sürüyor; "
            "sizin için izleme bırakıldı.",
            tur="uyari",
            baslik="İzleme bırakıldı.",
        )
    return _parca(
        "Çözücü durduruldu; sıradaki iş başlayabilir.", tur="uyari", baslik="İptal edildi."
    )


# ── JSON uçları (başka sistemler için) ────────────────────────────────────
@uygulama.get("/api/senaryolar")
def api_senaryolar():
    return CK.senaryo_listesi()


@uygulama.get("/api/senaryo/{ad}/seferler")
def api_seferler(ad: str):
    try:
        sn, _ = CK.senaryo_oku(ad)
    except CK.SenaryoYok:
        return JSONResponse({"hata": "senaryo yok"}, status_code=404)
    return CK.seferler(sn)


@uygulama.get("/api/is/{is_kod}")
def api_is(is_kod: str):
    is_ = KUYRUK.al(is_kod)
    if not is_:
        return JSONResponse({"hata": "iş yok"}, status_code=404)
    d = is_.sozluk()
    d["analiz"] = is_.hesap
    if is_.durum == "bitti" and isinstance(is_.sonuc, dict):
        d["sonuc"] = _json_guvenli(
            {k: v for k, v in is_.sonuc.items() if not k.startswith("_") and k != "harita"}
        )
    return d


@uygulama.get("/api/is/{is_kod}/harita")
def api_harita(is_kod: str):
    """Rota çizgileri ve duraklar — işin içinde hazırlanmış, burada yalnız okunur."""
    is_ = KUYRUK.al(is_kod)
    if not is_ or is_.durum != "bitti" or not isinstance(is_.sonuc, dict):
        return JSONResponse({"hata": "sonuç yok"}, status_code=404)
    harita = is_.sonuc.get("harita")
    if not harita:
        return JSONResponse({"hata": "bu sonuçta rota yok"}, status_code=404)
    return harita


def _json_guvenli(deger):
    """NaN/sonsuz değerleri None yapar — JSON'da karşılıkları yok."""
    if isinstance(deger, float):
        return deger if math.isfinite(deger) else None
    if isinstance(deger, dict):
        return {k: _json_guvenli(v) for k, v in deger.items()}
    if isinstance(deger, (list, tuple)):
        return [_json_guvenli(v) for v in deger]
    return deger


# ── plan: kaydet, listele, indir ──────────────────────────────────────────
@uygulama.post("/is/{is_kod}/plan", response_class=HTMLResponse)
def is_plan(request: Request, is_kod: str):
    """Tamamlanmış çözümün planını diske yazar (yalnız dosya yazımı)."""
    is_ = KUYRUK.al(is_kod)
    if not is_:
        return _kayip_is()
    if is_.durum != "bitti" or not isinstance(is_.sonuc, dict):
        return _parca("Kaydedilecek sonuç henüz hazır değil.", 409, tur="uyari")
    try:
        bilgi = CK.plan_kaydet(is_.sonuc)
    except ValueError as e:
        return _parca(str(e), 422)
    except OSError:
        return _parca("Plan diske yazılamadı.", 500)
    return SABLON.TemplateResponse(request, "parca/plan_kaydi.html", {"plan": bilgi})


@uygulama.get("/planlar", response_class=HTMLResponse)
def planlar(request: Request):
    senaryolar = CK.senaryo_listesi()
    tumu = CK.plan_listesi()
    return SABLON.TemplateResponse(
        request,
        "planlar.html",
        _ortak(
            request,
            senaryolar=senaryolar,
            secili_analiz="_planlar",
            secili_senaryo=_varsayilan_senaryo(senaryolar) if senaryolar else "",
            planlar=tumu[:100],
            toplam=len(tumu),
        ),
    )


@uygulama.get("/plan/{dizin}/{ad}")
def plan_dosya(dizin: str, ad: str):
    yol = CK.plan_dosyasi(dizin, ad)
    if yol is None:
        return JSONResponse({"hata": "dosya yok"}, status_code=404)
    tur = (
        "text/html; charset=utf-8"
        if ad.endswith(".html")
        else "text/csv; charset=utf-8"
        if ad.endswith(".csv")
        else "application/json"
    )
    return FileResponse(yol, media_type=tur, filename=None if ad.endswith(".html") else ad)


_SENARYO_SAYISI = len(CK.senaryo_listesi())


@uygulama.get("/saglik")
def saglik():
    """Canlılık yoklaması — diske ve motora dokunmaz."""
    return {
        "durum": "ayakta",
        "analiz": len(AN.ANALIZLER),
        "senaryo": _SENARYO_SAYISI,
        "kuyruk": KUYRUK.ozet(),
    }

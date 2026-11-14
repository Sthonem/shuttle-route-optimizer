"""Vitrin — depoyla birlikte gelen, ÖNCEDEN HESAPLANMIŞ örnek sonuçlar.

Neden var:
    İlk kez gelen biri ilk sayıyı görmek için dakikalarca beklemek
    zorundaydı: varsayılan tıklama en kalabalık seferi iki kez çözüyordu.
    En güçlü ekranlar (kesin çizelge, günlük filo) bütün günü çözdüğü için
    en yavaş olanlardı.

    `scripts/vitrin_uret.py` seçili ekranları tam bütçeyle bir kez çözer ve
    sonucu `web/vitrin/<kod>.json` olarak yazar. Uygulama açılışta bunları
    BİTMİŞ İŞ olarak kuyruğa ekler:

      • giriş sayfasındaki kartlar gerçek sonuçlardan beslenir,
      • aynı parametrelerle gelen istek sonucu anında alır,
      • sonuç her zaman olduğu gibi `?is=<kod>` ile açılır.

    Sonuçlar elle yazılmaz ve kodla ayrışamaz: her dosya, üretildiği
    senaryo + veri + yol kaydının içerik özetini taşır; özet tutmuyorsa
    (veri değişmişse) o örnek YÜKLENMEZ. Eski bir sonucu yeni veriyle
    göstermektense hiç göstermemek doğrudur.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

from servis import veri as VR

from . import analizler as AN
from . import cekirdek as CK

DIZIN = Path(__file__).resolve().parent / "vitrin"

# Örnek sonuç dosyalarının BİÇİM sürümü. Bir ekranın sonuç sözlüğü değiştiğinde
# (alan eklendi/kalktı) artırılır: eski biçimdeki dosya yüklenmez, çünkü
# şablon onda olmayan bir alanı okumaya çalışıp sayfayı düşürürdü.
BICIM = 3
gunluk = logging.getLogger("servis.vitrin")

_KARTLAR: list[dict] = []


def _senaryo_ozu(yol: Path) -> bytes:
    """Senaryonun HESABI ETKİLEYEN kısmı — serbest metin notları dışarıda.

    Bir açıklama cümlesini düzeltmek örnek sonuçları geçersiz kılmamalı.
    `notlar` hesapta okunmaz; tek istisnası veri üretimini belirleyen
    `notlar.sentetik`'tir ve o özete girer. Geri kalan her alan (ad, tesis,
    seferler, filo, kısıtlar, saha kısıtları) özetin içindedir.
    """
    ham = yol.read_bytes()
    try:
        d = json.loads(ham.decode("utf-8"))
        notlar = d.pop("notlar", None)
        if isinstance(notlar, dict) and "sentetik" in notlar:
            d["_sentetik"] = notlar["sentetik"]
        return json.dumps(d, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    except (ValueError, AttributeError):
        return ham  # okunamayan dosya: olduğu gibi


def veri_ozeti(senaryo_ad: str) -> str:
    """Senaryo + yolcu verisi + yol kaydının İÇERİK özeti."""
    h = hashlib.sha256()
    senaryo = CK._senaryo_dosyalari().get(senaryo_ad)
    try:
        h.update(_senaryo_ozu(senaryo) if senaryo else b"-")
    except OSError:
        h.update(b"-")
    for yol in (VR.yolcu_dosyasi(senaryo_ad), VR.yol_dosyasi(senaryo_ad)):
        try:
            h.update(yol.read_bytes() if yol else b"-")
        except OSError:
            h.update(b"-")
    return h.hexdigest()[:16]


def _sure_metni(dk: float, dil: str) -> str:
    sa, d = int(dk) // 60, int(dk) % 60
    if dil == "en":
        return f"{sa} h {d} min" if sa else f"{d} min"
    return f"{sa} sa {d} dk" if sa else f"{d} dk"


def _sayi(x: float, dil: str) -> str:
    """Sayıyı dilin ondalık ayırıcısıyla yazar (Türkçede virgül)."""
    metin = f"{x:g}"
    return metin if dil == "en" else metin.replace(".", ",")


def _taban_cumlesi(s: dict, dil: str) -> str:
    """Bugünkü düzen çözülemediyse bunu söyleyen cümle; çözüldüyse "".

    "Çözümsüz" yalnız kanıt varken denir (bkz. `servis.solver.Tani`).
    """
    if not s.get("mevcut_cozumsuz"):
        return ""
    kanit = (s.get("mevcut_tani") or {}).get("durum") == "kanit"
    if dil == "en":
        return (
            "Picking everyone up at their own point is provably infeasible under the "
            "ride-time limit. "
            if kanit
            else "No feasible plan for picking everyone up at their own point was found "
            "within the time budget. "
        )
    return (
        "Herkesin kendi noktasından alındığı düzen süre sınırıyla çözümsüz (kanıtlı). "
        if kanit
        else "Herkesin kendi noktasından alındığı düzen için bu bütçede uygun çözüm bulunamadı. "
    )


def kart(analiz: str, s: dict, dil: str = "tr") -> dict:
    """Giriş sayfası kartı: bir sayı + onu açıklayan tek cümle.

    Sayılar da cümle de SONUÇTAN kurulur; elle yazılmış rakam yoktur. Metin
    yükleme anında üretilir, böylece ifadeyi değiştirmek için sonuçları
    yeniden hesaplamak gerekmez.
    """
    en = dil == "en"
    if analiz == "cizelge":
        ozel = next(d["arac"] for d in s["duyarlilik"] if d["bosluk"] == 1440)
        iki = next(d["arac"] for d in s["duyarlilik"] if d["bosluk"] == 120)
        if en:
            return {
                "deger": f"{ozel} ↔ {iki}",
                "birim": "vehicles",
                "metin": f"If the vehicles are dedicated to the plant all day, "
                f"{ozel} are enough; if the subcontractor will not let "
                f"one wait more than two hours, it takes {iki}. One "
                "contract assumption moves the answer more than any "
                "optimisation found.",
            }
        return {
            "deger": f"{ozel} ↔ {iki}",
            "birim": "araç",
            "metin": f"Araçlar gün boyu tesise ayrılmışsa {ozel} araç yetiyor; "
            f"taşeron aracı iki saatten uzun bekletmiyorsa {iki}. "
            "Tek bir sözleşme varsayımı, bulunan her optimizasyon "
            "kazancından daha çok şey değiştiriyor.",
        }
    if analiz == "filo":
        gorev = sum(r["arac"] for r in s["seferler"] if not r["cozumsuz"])
        o = s["ozel"]
        zincir = _sure_metni(o["maks_zincir_dk"], dil)
        if o["surucu"] <= o["arac"]:
            # Her zincir tek sürücüye sığıyor: "araç ≠ sürücü" denemez.
            if en:
                return {
                    "deger": str(o["arac"]),
                    "birim": "vehicles",
                    "metin": f"With dedicated vehicles the day's {gorev} vehicle-trips "
                    f"chain into {o['arac']} vehicles, and every chain fits one "
                    f"driver's day (longest {zincir}).",
                }
            return {
                "deger": str(o["arac"]),
                "birim": "araç",
                "metin": f"Araçlar tesise ayrılmışsa günün {gorev} araç-seferi "
                f"{o['arac']} araçla zincirleniyor ve her zincir tek sürücüye "
                f"sığıyor (en uzunu {zincir}).",
            }
        if en:
            return {
                "deger": str(o["surucu"]),
                "birim": f"drivers for {o['arac']} vehicles",
                "metin": f"With dedicated vehicles the day's {gorev} vehicle-trips "
                f"chain into {o['arac']} vehicles, but that schedule needs "
                f"{o['surucu']} drivers: the longest vehicle chain spans "
                f'{zincir}. "How many vehicles" is not "how many '
                'drivers".',
            }
        return {
            "deger": str(o["surucu"]),
            "birim": f"sürücü · {o['arac']} araç için",
            "metin": f"Araçlar tesise ayrılmışsa günün {gorev} araç-seferi "
            f"{o['arac']} araçla zincirleniyor, ama o çizelge "
            f"{o['surucu']} sürücü istiyor: en uzun araç zinciri {zincir} "
            'sürüyor. "Kaç araç" sorusunun cevabı "kaç sürücü" değil.',
        }
    if analiz == "karar":
        esikli = [r for r in s["satirlar"] if r["esik"] is not None]
        satir = next((r for r in esikli if r["esik"] == 300), esikli[-1])
        taban = next((r for r in s["satirlar"] if r["esik"] is None), None)
        if en:
            if not taban:
                kiyas = f" The trip then takes {satir['arac']} vehicles."
            else:
                arac = (
                    f"the vehicle count stays at {satir['arac']}"
                    if taban["arac"] == satir["arac"]
                    else f"the vehicle count goes from {taban['arac']} to {satir['arac']}"
                )
                kiyas = (
                    f" Against today's arrangement {arac}, distance goes from "
                    f"{taban['km']} to {satir['km']} km and the average ride from "
                    f"{taban['ort_dk']} to {satir['ort_dk']} min."
                )
            son = (
                f" The price: {satir['artan']} of {s['yolcu']} employees walk further than today."
                if satir.get("artan") is not None
                else ""
            )
            return {
                "deger": str(satir["durak"]),
                "birim": "stops",
                "metin": f"{_taban_cumlesi(s, dil)}Accepting up to {satir['esik']} m of extra "
                f"walking turns {s['yolcu']} pick-up points into {satir['durak']} "
                f"stops.{kiyas}{son}",
            }
        if not taban:
            kiyas = f" Sefer {satir['arac']} araçla yapılıyor."
        else:
            arac = (
                f"araç sayısı değişmiyor ({satir['arac']})"
                if taban["arac"] == satir["arac"]
                else f"araç {taban['arac']} → {satir['arac']}"
            )
            kiyas = (
                f" Bugünkü düzene göre {arac}; yol {taban['km']} → {satir['km']} km, "
                f"ortalama yolculuk {taban['ort_dk']} → {satir['ort_dk']} dk."
            )
        son = (
            f" Bedeli: {s['yolcu']} çalışandan {satir['artan']} kişi bugünkünden daha çok yürüyor."
            if satir.get("artan") is not None
            else ""
        )
        return {
            "deger": str(satir["durak"]),
            "birim": "durak",
            "metin": f"{_taban_cumlesi(s, dil)}{satir['esik']} m'ye kadar ek yürüme kabul "
            f"edilirse {s['yolcu']} buluşma noktası {satir['durak']} durağa iniyor.{kiyas}{son}",
        }
    if analiz == "dayaniklilik":
        kendi = next((r for r in s["satirlar"] if r["arac"] == s["arac"]), s["satirlar"][0])
        hd = _sayi(kendi["hizmet_duzeyi"], dil)
        # "Sorun koltuk değil süre" cümlesi ancak sayılar öyle diyorsa yazılır.
        sure_baskin = (
            kendi["sure_asildigi_gun"] >= 5 * max(kendi["kapasite_yetmedigi_gun"], 0.1)
            and kendi["sure_asildigi_gun"] >= 5
        )
        asim = _sayi(kendi["sure_asildigi_gun"], dil)
        baz, sinir = round(s["baz_dk"]), s["sinir_dk"]
        # Tabloda rotalar sabittir: eklenen araç yedek koltuktur. Kartın
        # söyleyebileceği de bu kadardır — "filo büyütmek süre riskini çözmez"
        # demek simülasyonun ölçmediği bir şeyi iddia etmek olurdu.
        if en:
            risk = (
                f" On nearly all the other days the problem is time, not seats: the "
                f"longest route ({baz} min against a {sinir}-minute limit) runs over on "
                f"{asim}% of days. Spare vehicles do not change that; shorter routes would."
                if sure_baskin
                else ""
            )
            return {
                "deger": f"{hd}%",
                "birim": "service level",
                "metin": f"Under absenteeism and traffic deviation, {s['arac']} "
                f"vehicles are enough on {hd}% of {s['gun']} simulated days.{risk}",
            }
        risk = (
            f" Kalan günlerin neredeyse hepsinde sorun koltuk değil süre: en uzun rota "
            f"({baz} dk; sınır {sinir} dk) günlerin %{asim} kadarında sınırı aşıyor. "
            "Yedek araç bunu değiştirmiyor; rotaları kısaltmak gerekiyor."
            if sure_baskin
            else ""
        )
        return {
            "deger": f"%{hd}",
            "birim": "hizmet düzeyi",
            "metin": f"Devamsızlık ve trafik sapması altında {s['arac']} araç, "
            f"simüle edilen {s['gun']} günün %{hd} kadarında yetiyor.{risk}",
        }
    if analiz == "sefer":
        k, k0 = s["kpi"], s.get("kpi_mevcut")
        if en:
            son = " — a better algorithm cannot lower it." if s["optimum_mu"] else "."
            ek = (
                f" Picking everyone up at their own point takes {k0['arac']} vehicles, "
                f"{round(k0['km'])} km and a longest ride of {round(k0['maks_dk'])} min; "
                f"with shared stops it is {k['arac']} vehicles, {round(k['km'])} km and "
                f"{round(k['maks_dk'])} min."
                if k0
                else " " + _taban_cumlesi(s, dil).strip()
            )
            return {
                "deger": str(k["arac"]),
                "birim": "vehicles",
                "metin": f"The busiest trip carries {s['yolcu']} people in "
                f"{k['arac']} vehicles; the lower bound from "
                f"capacity alone is {s['alt_sinir']}{son}{ek}".rstrip(),
            }
        son = " — daha iyi bir algoritma bunu düşüremez." if s["optimum_mu"] else "."
        ek = (
            f" Herkesin kendi noktasından alındığı düzen {k0['arac']} araç, "
            f"{round(k0['km'])} km ve en uzun yolculukta {round(k0['maks_dk'])} dk tutuyor; "
            f"ortak duraklarla {k['arac']} araç, {round(k['km'])} km ve "
            f"{round(k['maks_dk'])} dk."
            if k0
            else " " + _taban_cumlesi(s, dil).strip()
        )
        return {
            "deger": str(k["arac"]),
            "birim": "araç",
            "metin": f"En kalabalık seferde {s['yolcu']} kişi {k['arac']} "
            f"araçla taşınıyor; yalnız kapasiteden gelen alt sınır "
            f"{s['alt_sinir']}{son}{ek}".rstrip(),
        }
    if analiz == "harita":
        if en:
            nasil = (
                "following the road geometry" if s["harita"]["geometri"] else "on the street map"
            )
            return {
                "deger": str(round(s["kpi"]["km"])),
                "birim": "km",
                "metin": f"{s['kpi']['arac']} routes, {s['kpi']['durak']} stops — "
                f"{nasil}. Longest ride {round(s['kpi']['maks_dk'])} min.",
            }
        nasil = "gerçek yol geometrisiyle" if s["harita"]["geometri"] else "sokak haritası üzerinde"
        return {
            "deger": str(round(s["kpi"]["km"])),
            "birim": "km",
            "metin": f"{s['kpi']['arac']} rota, {s['kpi']['durak']} durak — "
            f"{nasil}. En uzun yolculuk {round(s['kpi']['maks_dk'])} dk.",
        }
    return {"deger": "", "birim": "", "metin": ""}


def yukle(kuyruk, dizin: Path | None = None) -> int:
    """Örnek sonuçları bitmiş iş olarak kuyruğa ekler; eklenen sayıyı döner."""
    _KARTLAR.clear()
    dizin = dizin or DIZIN
    if not dizin.exists():
        return 0
    for yol in sorted(dizin.glob("*.json")):
        try:
            d = json.loads(yol.read_text(encoding="utf-8"))
            if d.get("bicim") != BICIM:
                gunluk.warning(
                    "%s: eski biçim (%s, beklenen %s), örnek sonuç yüklenmedi "
                    "(scripts/vitrin_uret.py ile yeniden üretin)",
                    yol.name,
                    d.get("bicim"),
                    BICIM,
                )
                continue
            analiz = AN.al(d["analiz"])
            if analiz is None:
                raise ValueError(f"bilinmeyen analiz: {d['analiz']}")
            istek = CK.istek_olustur(d["form"], analiz.sefer_gerekir)
            sn, _ = CK.senaryo_oku(istek.senaryo)
            ekstra = AN.alanlari_coz(analiz, d["form"], sn)
            if d.get("veri_ozeti") != veri_ozeti(istek.senaryo):
                gunluk.warning(
                    "%s: veri değişmiş, örnek sonuç yüklenmedi "
                    "(scripts/vitrin_uret.py ile yeniden üretin)",
                    yol.name,
                )
                continue
            # Kart ÖNCE kurulur: sonucun biçimi eskiyse (alan eksikse) burada
            # düşer ve iş kuyruğa hiç eklenmez. Sıra tersken kartı kurulamayan
            # sonuç yine de "bitmiş iş" olarak yüklenip ekranı bozabiliyordu.
            bilgi = {
                "kod": d["kod"],
                "analiz": analiz.kod,
                "ad": analiz.ad,
                "cizim": analiz.cizim,
                "senaryo": istek.senaryo,
                "sira": d.get("sira", 99),
                "tr": kart(analiz.kod, d["sonuc"], "tr"),
                "en": kart(analiz.kod, d["sonuc"], "en"),
            }
            kuyruk.hazir_ekle(
                d["kod"],
                AN.is_imzasi(analiz, istek, ekstra),
                d["baslik"],
                d["sonuc"],
                hesap=analiz.kod,
            )
            _KARTLAR.append(bilgi)
        except Exception:
            gunluk.exception("%s: örnek sonuç yüklenemedi", yol.name)
    _KARTLAR.sort(key=lambda k: k["sira"])
    return len(_KARTLAR)


def kartlar(dil: str = "tr") -> list[dict]:
    """Giriş sayfası için: yüklenmiş örnek sonuçların özet kartları."""
    return [{**k, **k[dil]} for k in _KARTLAR]


# README'deki "what the example run shows" tablosu bu iki işaret arasındadır.
README_BAS = "<!-- vitrin:basla -->"
README_SON = "<!-- vitrin:bitis -->"


def readme_tablosu(ekran_adlari: dict[str, str]) -> str:
    """README tablosu — giriş sayfasındaki kartlarla AYNI kaynaktan.

    README'deki sayılar elle yazılmaz: `scripts/vitrin_uret.py --readme` bu
    tabloyu yeniden yazar, bir test de README'deki tablonun yüklü örnek
    sonuçlarla aynı olduğunu denetler. Veri ya da kod değişip sonuçlar
    yeniden üretildiğinde belge kendiliğinden eskimiş sayılmış olur.
    """
    satirlar = ["| Screen | Result | What it says |", "|---|---|---|"]
    for k in kartlar("en"):
        ad = ekran_adlari.get(k["analiz"], k["ad"])
        satirlar.append(f"| {ad} (`{k['ad']}`) | **{k['deger']} {k['birim']}** | {k['metin']} |")
    return "\n".join(satirlar)

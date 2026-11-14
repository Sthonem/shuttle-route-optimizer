"""Seyahat süresi / mesafe modeli.

Bu katman KASITLI OLARAK takılabilir (pluggable) tasarlandı.

  SentetikTrafik  — kuş uçuşu × dolambaç katsayısı × saat dilimi trafiği.
                    Ücretsiz, çevrimdışı, bağımlılıksız. Hızlı deneme içindir;
                    gerçek yoldan kısa süre verdiği için KISITLARI GİZLER.

  GercekYol       — gerçek yol ağı. İki kaynağı sırayla dener:
                      1. YolKaydi  — depodaki KAYITLI matris (ağ gerektirmez)
                      2. OSRMTrafik — canlı OSRM sunucusu (izin verilmişse)

Neden kayıtlı matris:
    Uygulama her çözümde herkese açık OSRM demo sunucusunu çağırıyordu.
    Tek kullanıcılı bir masaüstünde sorun değil; herkese açık bir demoda,
    gönüllülerin işlettiği bir servise yük bindirmek ve o servis cevap
    vermediğinde sessizce sentetik modele düşmek demek. Örnek senaryoların
    bütün aday noktaları arasındaki süre/mesafe bir kez hesaplanıp depoya
    konuldu; uygulama artık ağ olmadan da gerçek yol ağıyla çalışıyor.
    Kendi OSRM sunucunuz varsa `OSRM_URL` ile bağlanır, kod değişmez.

Gerçek projede yapılacak: GPS izlerinden kalibrasyon katsayısı çıkarıp
SERBEST_HIZ_KMH ve TRAFIK_KATSAYI değerlerini düzeltmek.
Kalibre edilmemiş bir matris üzerinden "%X iyileşme" iddiası yapılmaz.
"""

from __future__ import annotations

import hashlib
import json
import os
import ssl
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from array import array
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from . import ayarlar
from . import config as C
from .model import mesafe_m

Konum = tuple[float, float]

# Yol ağında birbirine bağlı olmayan iki nokta için süre. Sıfır yazmak
# (eski davranış) ulaşılmaz bir durağı BEDAVA gösteriyordu.
ULASILMAZ_SN = 65535


def _ssl_baglami() -> ssl.SSLContext:
    """HTTPS için sertifika doğrulama bağlamı.

    Bazı Python kurulumlarında (ör. python.org macOS paketi) sistem kök
    sertifikaları tanımlı değildir ve her HTTPS isteği doğrulama hatasıyla
    düşer. `certifi` kuruluysa onun sertifika demeti kullanılır. Doğrulama
    hiçbir koşulda KAPATILMAZ.
    """
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


class YolAgiYok(RuntimeError):
    """Gerçek yol ağı istenmiş ama ne kayıtlı matris ne OSRM kullanılabiliyor."""


class SeyahatModeli(Protocol):
    def matris(
        self, noktalar: Sequence[Konum], saat_dk: int
    ) -> tuple[list[list[int]], list[list[float]]]:
        """(süre_saniye_matrisi, mesafe_km_matrisi) döner."""
        ...


# ══════════════════════════════════════════════════════════════════════════
class SentetikTrafik:
    """Kuş uçuşu mesafeden yol süresi tahmini.

    ⚠️ Gerçek yol ağı DEĞİLDİR. Tek yönlü yollar, köprüler, kavşaklar
    modellenmez. Prototip ve yöntem gösterimi içindir.

    Parametreler verilmezse KURULDUĞU ANDAKİ senaryodan okunur. (Eskiden
    varsayılan argüman olarak import anında bağlanıyordu; senaryonun
    `serbest_hiz_kmh` değeri modele hiç ulaşmıyordu.)
    """

    ad = "Sentetik trafik modeli (kalibre edilmemiş)"
    gercek = False

    def __init__(
        self,
        serbest_hiz_kmh: float | None = None,
        dolambac: float | None = None,
        trafik: dict[int, float] | None = None,
    ) -> None:
        self.serbest_hiz_kmh = C.SERBEST_HIZ_KMH if serbest_hiz_kmh is None else serbest_hiz_kmh
        self.dolambac = C.DOLAMBAÇ_KATSAYISI if dolambac is None else dolambac
        self.trafik = dict(trafik or C.TRAFIK_KATSAYI)

    def katsayi(self, saat_dk: int) -> float:
        saat = (saat_dk // 60) % 24
        return self.trafik.get(saat, 1.0)

    def sure_sn(self, a: Konum, b: Konum, saat_dk: int) -> int:
        km = self.km(a, b)
        if km == 0:
            return 0
        hiz = self.serbest_hiz_kmh / self.katsayi(saat_dk)
        return int(round(km / hiz * 3600))

    def km(self, a: Konum, b: Konum) -> float:
        return mesafe_m(a, b) / 1000.0 * self.dolambac

    def matris(
        self, noktalar: Sequence[Konum], saat_dk: int
    ) -> tuple[list[list[int]], list[list[float]]]:
        n = len(noktalar)
        sure = [[0] * n for _ in range(n)]
        mesafe = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                km = self.km(noktalar[i], noktalar[j])
                sn = self.sure_sn(noktalar[i], noktalar[j], saat_dk)
                mesafe[i][j] = mesafe[j][i] = km
                sure[i][j] = sure[j][i] = sn
        return sure, mesafe


# ══════════════════════════════════════════════════════════════════════════
class YolKaydi:
    """Önceden hesaplanmış gerçek yol matrisi — ağ gerektirmez.

    Bir senaryonun BÜTÜN aday noktaları (çalışanların buluşma noktaları +
    tesis) arasındaki serbest akış süresi ve yol mesafesi. Durak seçimi
    yalnızca bu noktalar arasından seçim yaptığı için, hangi parametreyle
    çözülürse çözülsün istenen alt matris buradan çıkar.

    Dosya biçimi (`.yolm`): 6 baytlık imza, 4 baytlık başlık uzunluğu,
    JSON başlık (nokta listesi, birimler, kaynak), ardından zlib ile
    sıkıştırılmış iki `uint16` dizisi: süre (saniye) ve mesafe (10 m).
    Standart kütüphane dışında bağımlılık yok.
    """

    IMZA = b"YOLM1\n"
    MESAFE_BIRIMI_M = 10

    def __init__(
        self, koordlar: Sequence[Konum], sure: array, mesafe: array, bilgi: dict | None = None
    ) -> None:
        self.koordlar = [self._anahtar(k) for k in koordlar]
        self.n = len(self.koordlar)
        if len(sure) != self.n * self.n or len(mesafe) != self.n * self.n:
            raise ValueError("yol kaydı: matris boyutu nokta sayısıyla uyuşmuyor")
        self._sira = {k: i for i, k in enumerate(self.koordlar)}
        self._sure = sure
        self._mesafe = mesafe
        self.bilgi = bilgi or {}

    @staticmethod
    def _anahtar(p: Sequence[float]) -> Konum:
        return (round(float(p[0]), 6), round(float(p[1]), 6))

    def kapsar(self, noktalar: Sequence[Konum]) -> bool:
        return all(self._anahtar(p) in self._sira for p in noktalar)

    def alt_matris(self, noktalar: Sequence[Konum]) -> tuple[list[list[int]], list[list[float]]]:
        """(serbest akış süresi sn, mesafe km) — verilen sırayla."""
        idx = [self._sira[self._anahtar(p)] for p in noktalar]
        n, sure, mesafe = self.n, self._sure, self._mesafe
        birim = self.MESAFE_BIRIMI_M / 1000.0
        s_out, m_out = [], []
        for i in idx:
            taban = i * n
            s_out.append([sure[taban + j] for j in idx])
            m_out.append([mesafe[taban + j] * birim for j in idx])
        return s_out, m_out

    # ── kurma, yazma, okuma ───────────────────────────────────────────
    @classmethod
    def kur(
        cls,
        koordlar: Sequence[Konum],
        sure_sn: Sequence[Sequence[float]],
        mesafe_km: Sequence[Sequence[float]],
        bilgi: dict | None = None,
    ) -> YolKaydi:
        n = len(koordlar)
        sure, mesafe = array("H"), array("H")
        for i in range(n):
            for j in range(n):
                sn = sure_sn[i][j]
                sure.append(ULASILMAZ_SN if sn is None else min(ULASILMAZ_SN, int(round(sn))))
                km = mesafe_km[i][j] or 0.0
                mesafe.append(min(65535, int(round(km * 1000.0 / cls.MESAFE_BIRIMI_M))))
        return cls(koordlar, sure, mesafe, bilgi)

    def yaz(self, yol: Path) -> None:
        def _ham(a: array) -> bytes:
            if sys.byteorder == "big":
                a = array("H", a)
                a.byteswap()
            return zlib.compress(a.tobytes(), 9)

        s, m = _ham(self._sure), _ham(self._mesafe)
        baslik = json.dumps(
            {
                "n": self.n,
                "koordlar": [list(k) for k in self.koordlar],
                "sure_birimi": "s",
                "mesafe_birimi_m": self.MESAFE_BIRIMI_M,
                "sure_bayt": len(s),
                "mesafe_bayt": len(m),
                **self.bilgi,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        yol.parent.mkdir(parents=True, exist_ok=True)
        gecici = yol.with_name(f".{yol.name}.{os.getpid()}.tmp")
        try:
            with gecici.open("wb") as f:
                f.write(self.IMZA + struct.pack("<I", len(baslik)) + baslik + s + m)
            os.replace(gecici, yol)
        finally:
            gecici.unlink(missing_ok=True)

    @classmethod
    def oku(cls, yol: Path) -> YolKaydi:
        ham = Path(yol).read_bytes()
        if not ham.startswith(cls.IMZA):
            raise ValueError(f"{yol.name}: yol kaydı değil")
        k = len(cls.IMZA)
        (uzunluk,) = struct.unpack("<I", ham[k : k + 4])
        baslik = json.loads(ham[k + 4 : k + 4 + uzunluk].decode("utf-8"))
        govde = ham[k + 4 + uzunluk :]

        def _dizi(parca: bytes) -> array:
            a = array("H")
            a.frombytes(zlib.decompress(parca))
            if sys.byteorder == "big":
                a.byteswap()
            return a

        sb = baslik["sure_bayt"]
        sure = _dizi(govde[:sb])
        mesafe = _dizi(govde[sb : sb + baslik["mesafe_bayt"]])
        bilgi = {
            a: b
            for a, b in baslik.items()
            if a not in ("n", "koordlar", "sure_bayt", "mesafe_bayt")
        }
        return cls([tuple(p) for p in baslik["koordlar"]], sure, mesafe, bilgi)


_KAYIT_ONBELLEK: dict[str, tuple[tuple[float, int], YolKaydi]] = {}
_KAYIT_KILIDI = threading.Lock()


def kayit_oku(yol: Path) -> YolKaydi | None:
    """Kayıtlı yol matrisini okur (süreç içinde bir kez); yoksa/bozuksa None."""
    try:
        st = yol.stat()
    except OSError:
        return None
    damga = (st.st_mtime, st.st_size)
    with _KAYIT_KILIDI:
        hazir = _KAYIT_ONBELLEK.get(str(yol))
        if hazir and hazir[0] == damga:
            return hazir[1]
        try:
            kayit = YolKaydi.oku(yol)
        except Exception:
            return None
        _KAYIT_ONBELLEK[str(yol)] = (damga, kayit)
        return kayit


# ══════════════════════════════════════════════════════════════════════════
class OSRMTrafik:
    """Canlı OSRM sunucusu üzerinden gerçek yol ağı.

    ╔══════════════════════════════════════════════════════════════════════╗
    ║  ⚠️  VARSAYILAN SUNUCU HERKESE AÇIK DEMO SUNUCUSUDUR                 ║
    ║                                                                      ║
    ║  Gönderilen koordinatlar işletmeye ait olmayan üçüncü taraf bir      ║
    ║  sunucuya gider. Bu, YALNIZCA SENTETİK VERİ için kabul edilebilir.   ║
    ║                                                                      ║
    ║  GERÇEK çalışan buluşma noktaları BU SUNUCUYA GÖNDERİLEMEZ.          ║
    ║  Sahaya çıkarken şirket içi OSRM kurulacak:                          ║
    ║      1. Geofabrik'ten OSM Türkiye extract indir                      ║
    ║      2. osrm-extract / osrm-partition / osrm-customize               ║
    ║      3. osrm-routed --algorithm mld                                  ║
    ║      4. OSRM_URL=http://localhost:5000                               ║
    ║  Kod aynen çalışır; yalnızca adres değişir.                          ║
    ╚══════════════════════════════════════════════════════════════════════╝

    OSRM serbest akış süresi verir; saat dilimi trafiği ayrıca uygulanır.
    Gerçek kalibrasyon yine GPS izlerinden çıkacak.

    Önbellek: her sorgu kendi dosyasına yazılır (`cikti/osrm/<özet>.json`,
    geçici dosya + yer değiştirme). Eskiden tek bir JSON dosyası her sorguda
    baştan yazılıyordu: iki iş aynı anda yazınca dosya bozulabiliyor, dosya
    büyüdükçe her yazma yavaşlıyordu.
    """

    ad = "OSRM — gerçek yol ağı (canlı sunucu)"
    gercek = True
    DEMO = ayarlar.OSRM_GENEL
    # demo sunucusu tek istekte en fazla 100 koordinat kabul ediyor
    BLOK = 45
    BELLEK = 24  # süreç içinde tutulan sorgu sayısı

    _istek_kilidi = threading.Lock()
    _son_istek = 0.0
    _ssl: ssl.SSLContext | None = None

    def __init__(
        self,
        temel_url: str | None = None,
        trafik: dict[int, float] | None = None,
        onbellek: Path | None = None,
        bekleme_sn: float | None = None,
    ) -> None:
        self.temel_url = (temel_url or ayarlar.osrm_url()).rstrip("/")
        self.trafik = dict(trafik or C.TRAFIK_KATSAYI)
        self.yerel = "localhost" in self.temel_url or "127.0.0.1" in self.temel_url
        self.bekleme_sn = (
            (0.0 if self.yerel else ayarlar.osrm_bekleme_sn()) if bekleme_sn is None else bekleme_sn
        )
        self.onbellek_dizini = onbellek if onbellek is not None else ayarlar.cikti_dizini() / "osrm"
        self._bellek: OrderedDict[str, object] = OrderedDict()

    # ── önbellek ──────────────────────────────────────────────────────
    def _anahtar(self, etiket: str, noktalar: Sequence[Konum]) -> str:
        ham = etiket + "|" + ";".join(f"{p[1]:.5f},{p[0]:.5f}" for p in noktalar)
        return hashlib.sha1(ham.encode()).hexdigest()

    def _oku(self, anahtar: str):
        if anahtar in self._bellek:
            self._bellek.move_to_end(anahtar)
            return self._bellek[anahtar]
        yol = self.onbellek_dizini / f"{anahtar}.json"
        try:
            veri = json.loads(yol.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        self._hatirla(anahtar, veri)
        return veri

    def _hatirla(self, anahtar: str, veri) -> None:
        self._bellek[anahtar] = veri
        self._bellek.move_to_end(anahtar)
        while len(self._bellek) > self.BELLEK:
            self._bellek.popitem(last=False)

    def _yaz(self, anahtar: str, veri) -> None:
        self._hatirla(anahtar, veri)
        try:
            self.onbellek_dizini.mkdir(parents=True, exist_ok=True)
            yol = self.onbellek_dizini / f"{anahtar}.json"
            gecici = yol.with_name(f".{anahtar}.{os.getpid()}.{threading.get_ident()}.tmp")
            gecici.write_text(json.dumps(veri), encoding="utf-8")
            os.replace(gecici, yol)
        except OSError:
            pass  # salt okunur disk: önbellek yalnızca bellekte kalır

    # ── ağ ────────────────────────────────────────────────────────────
    def _istek(self, url: str, deneme_sayisi: int = 3, zaman_asimi: int = 60) -> dict:
        for deneme in range(deneme_sayisi):
            # Sunucunun kullanım koşuluna uy: istekler arasında bekle. Kilit,
            # aynı anda koşan iki işin birlikte sınırı aşmasını da önler.
            with OSRMTrafik._istek_kilidi:
                kalan = self.bekleme_sn - (time.monotonic() - OSRMTrafik._son_istek)
                if kalan > 0:
                    time.sleep(kalan)
                OSRMTrafik._son_istek = time.monotonic()
            try:
                istek = urllib.request.Request(
                    url, headers={"User-Agent": "shuttle-route-optimizer"}
                )
                if OSRMTrafik._ssl is None:
                    OSRMTrafik._ssl = _ssl_baglami()
                with urllib.request.urlopen(
                    istek, timeout=zaman_asimi, context=OSRMTrafik._ssl
                ) as r:
                    return json.loads(r.read().decode())
            except Exception:
                if deneme == deneme_sayisi - 1:
                    raise
                time.sleep(1.5 * (deneme + 1))
        raise RuntimeError("ulaşılamadı")

    def _koord(self, noktalar: Sequence[Konum]) -> str:
        return ";".join(f"{p[1]:.6f},{p[0]:.6f}" for p in noktalar)

    def katsayi(self, saat_dk: int) -> float:
        return self.trafik.get((saat_dk // 60) % 24, 1.0)

    # ── matris ────────────────────────────────────────────────────────
    def ham_matris(self, noktalar: Sequence[Konum], bildir=None) -> dict:
        """Serbest akış süresi (sn) ve mesafe (km) — trafik uygulanmamış."""
        anahtar = self._anahtar("table", noktalar)
        ham = self._oku(anahtar)
        if ham is not None:
            return ham

        n = len(noktalar)
        sure = [[0.0] * n for _ in range(n)]
        mesafe = [[0.0] * n for _ in range(n)]
        # Blokları DENGELİ böl. Eşit olmayan bölme, son blokta tek nokta
        # bırakabiliyor; OSRM tek koordinatlı /table isteğini 400 ile
        # reddediyor. (n=46, BLOK=45 → [45, 1] hatası buradan geliyordu.)
        blok_sayisi = max(1, -(-n // self.BLOK))
        boy = -(-n // blok_sayisi)
        bloklar = [list(range(i, min(i + boy, n))) for i in range(0, n, boy)]
        toplam, yapilan = len(bloklar) ** 2, 0

        for bi in bloklar:
            for bj in bloklar:
                yapilan += 1
                if bi is bj:
                    idx, kaynak, hedef = bi, list(range(len(bi))), list(range(len(bi)))
                else:
                    idx = bi + bj
                    kaynak = list(range(len(bi)))
                    hedef = list(range(len(bi), len(bi) + len(bj)))

                if len(idx) < 2:
                    # tek nokta: yalnızca kendine olan mesafe (0) var
                    continue

                url = (
                    f"{self.temel_url}/table/v1/driving/"
                    f"{self._koord([noktalar[k] for k in idx])}"
                    f"?annotations=duration,distance"
                    f"&sources={';'.join(map(str, kaynak))}"
                    f"&destinations={';'.join(map(str, hedef))}"
                )
                d = self._istek(url)
                if d.get("code") != "Ok":
                    raise RuntimeError(f"OSRM table hatası: {d.get('code')}")

                for a, gi in enumerate(bi):
                    for b, gj in enumerate(bj):
                        sn = d["durations"][a][b]
                        mt = (d.get("distances") or [[None]])[a][b]
                        sure[gi][gj] = float(ULASILMAZ_SN) if sn is None else float(sn)
                        mesafe[gi][gj] = 0.0 if mt is None else float(mt) / 1000.0
                if bildir:
                    bildir(yapilan, toplam)

        ham = {"sure": sure, "mesafe": mesafe}
        self._yaz(anahtar, ham)
        return ham

    def matris(
        self, noktalar: Sequence[Konum], saat_dk: int
    ) -> tuple[list[list[int]], list[list[float]]]:
        ham = self.ham_matris(noktalar)
        k = self.katsayi(saat_dk)
        sure_i = [
            [ULASILMAZ_SN if s >= ULASILMAZ_SN else int(round(s * k)) for s in satir]
            for satir in ham["sure"]
        ]
        mesafe_f = [[float(m) for m in satir] for satir in ham["mesafe"]]
        return sure_i, mesafe_f

    # ── yola oturtma ──────────────────────────────────────────────────
    def yakin_yol(self, nokta: Konum) -> tuple[Konum, float]:
        """Noktayı en yakın yola çeker.

        Dönüş: (yoldaki_nokta, kus_ucusu_uzaklik_m)

        Neden gerekli: sentetik üretim bölge merkezleri etrafına Gauss
        dağılımı koyuyor; Beylikdüzü/Avcılar/Büyükçekmece kıyı olduğu için
        noktaların bir kısmı DENİZE düşüyor. Denizdeki bir nokta rotalanınca
        OSRM onu kıyıdaki rastgele bir yola çekiyor ve rota saçmalıyor.

        Ayrıca gerçek hayatta da geçerli: bir servis durağı, aracın
        yanaşabileceği bir yolun üzerinde olmak zorundadır.
        """
        lat, lon = nokta
        url = f"{self.temel_url}/nearest/v1/driving/{lon:.6f},{lat:.6f}?number=1"
        d = self._istek(url)
        if d.get("code") != "Ok" or not d.get("waypoints"):
            return nokta, float("inf")
        w = d["waypoints"][0]
        ln, lt = w["location"]
        return (lt, ln), float(w.get("distance", 0.0))

    # ── gerçek yol geometrisi (harita için) ───────────────────────────
    def geometri(self, noktalar: Sequence[Konum]) -> list[Konum]:
        """Verilen durak sırasını gerçek yollardan izleyen çizgi döner.

        Dönüş: [(lat, lon), ...] — haritada doğrudan çizilebilir.
        Hata durumunda kuş uçuşu çizgiye düşer.
        """
        if len(noktalar) < 2:
            return list(noktalar)

        anahtar = self._anahtar("route", noktalar)
        hazir = self._oku(anahtar)
        if hazir is not None:
            return [tuple(p) for p in hazir]  # type: ignore[misc]

        cizgi: list[Konum] = []
        tam = True
        # OSRM /route de koordinat sınırına tabi — parça parça iste
        for bas in range(0, len(noktalar) - 1, self.BLOK - 1):
            parca = noktalar[bas : bas + self.BLOK]
            if len(parca) < 2:
                break
            url = (
                f"{self.temel_url}/route/v1/driving/{self._koord(parca)}"
                f"?overview=full&geometries=geojson"
            )
            try:
                # Geometri yalnızca haritanın görünüşü içindir. Yavaş veya
                # cevapsız bir sunucu yüzünden iş uzamamalı: tek deneme,
                # kısa zaman aşımı, sessizce kuş uçuşuna düş.
                d = self._istek(url, deneme_sayisi=1, zaman_asimi=15)
                if d.get("code") != "Ok":
                    raise RuntimeError(d.get("code"))
                koord = d["routes"][0]["geometry"]["coordinates"]
                cizgi.extend((lat, lon) for lon, lat in koord)
            except Exception:
                cizgi.extend(parca)  # yedek: kuş uçuşu
                tam = False

        if tam:  # yarım geometriyi kalıcı önbelleğe yazma
            self._yaz(anahtar, [list(p) for p in cizgi])
        return cizgi


# ══════════════════════════════════════════════════════════════════════════
class GercekYol:
    """Gerçek yol ağı: önce KAYITLI matris, yoksa canlı OSRM.

    Trafik profili kurulduğu andaki senaryodan alınır; model bir işe aittir,
    süreç genelinde paylaşılmaz (eskiden ilk çözülen senaryonun trafiği
    herkese uygulanıyordu).
    """

    gercek = True

    def __init__(
        self,
        kayit: YolKaydi | None,
        osrm: OSRMTrafik | None,
        trafik: dict[int, float] | None = None,
    ) -> None:
        if kayit is None and osrm is None:
            raise YolAgiYok("kayıtlı yol matrisi yok ve OSRM kullanılamıyor")
        self.kayit = kayit
        self.osrm = osrm
        self.trafik = dict(trafik or C.TRAFIK_KATSAYI)
        if osrm is not None:
            osrm.trafik = self.trafik
        self.kullanilan: set[str] = set()

    @property
    def ad(self) -> str:
        if self.kullanilan == {"osrm"} or self.kayit is None:
            return "Gerçek yol ağı — OSRM (canlı sunucu)"
        return "Gerçek yol ağı — kayıtlı matris (OSRM / OpenStreetMap)"

    @property
    def yerel(self) -> bool:
        """Koordinatlar üçüncü taraf bir sunucuya gidiyor mu? (True = gitmiyor)"""
        return self.osrm is None or self.osrm.yerel

    def katsayi(self, saat_dk: int) -> float:
        return self.trafik.get((saat_dk // 60) % 24, 1.0)

    def matris(
        self, noktalar: Sequence[Konum], saat_dk: int
    ) -> tuple[list[list[int]], list[list[float]]]:
        if self.kayit is not None and self.kayit.kapsar(noktalar):
            self.kullanilan.add("kayit")
            sure, mesafe = self.kayit.alt_matris(noktalar)
            k = self.katsayi(saat_dk)
            return (
                [
                    [ULASILMAZ_SN if s >= ULASILMAZ_SN else int(round(s * k)) for s in satir]
                    for satir in sure
                ],
                mesafe,
            )
        if self.osrm is not None:
            self.kullanilan.add("osrm")
            return self.osrm.matris(noktalar, saat_dk)
        raise YolAgiYok(
            "Bu noktalar kayıtlı yol matrisinde yok ve OSRM kapalı. "
            "Veri değiştiyse matrisi yeniden üretin (scripts/ornek_veri_uret.py) "
            "ya da SERVIS_OSRM=acik ile çalıştırın."
        )

    def geometri(self, noktalar: Sequence[Konum]) -> list[Konum]:
        """Yol geometrisi. OSRM yoksa durakları düz çizgiyle birleştirir."""
        if self.osrm is None:
            return list(noktalar)
        return self.osrm.geometri(noktalar)

    def yakin_yol(self, nokta: Konum) -> tuple[Konum, float]:
        if self.osrm is None:
            raise YolAgiYok("yola oturtma için OSRM gerekir (SERVIS_OSRM=acik)")
        return self.osrm.yakin_yol(nokta)


def model_kur(
    gercek_yol: bool = True, senaryo_kod: str | None = None
) -> tuple[SeyahatModeli, str | None]:
    """Seyahat modelini kurar; (model, uyarı) döner.

    Gerçek yol istenip sağlanamazsa SENTETİK modele düşülür ve bu SESSİZ
    OLMAZ: ikinci değer, kullanıcıya gösterilecek uyarıdır. Eskiden model
    süreç başına bir kez kurulup saklanıyordu; OSRM'e tek bir kez
    ulaşılamaması, yeniden başlatılana kadar bütün "gerçek yol" sonuçlarını
    sentetiğe çeviriyor ve arayüz bunu söylemiyordu.
    """
    if not gercek_yol:
        return SentetikTrafik(), None

    from .veri import yol_dosyasi  # döngüsel içe aktarmayı önler

    senaryo_kod = senaryo_kod or C.AKTIF_SENARYO_KOD
    kayit = kayit_oku(yol_dosyasi(senaryo_kod)) if senaryo_kod else None
    osrm: OSRMTrafik | None = None
    neden = "OSRM kapalı (SERVIS_OSRM=kapali)"
    if ayarlar.osrm_acik():
        osrm = OSRMTrafik()
        if kayit is None:
            # Kayıt yoksa her şey OSRM'e bağlı; erişimi şimdi sına.
            try:
                osrm.matris([C.TESIS_KONUM, (C.TESIS_KONUM[0] + 0.01, C.TESIS_KONUM[1])], 7 * 60)
            except Exception as e:
                osrm, neden = None, f"OSRM'e ulaşılamadı ({type(e).__name__})"

    if kayit is None and osrm is None:
        return SentetikTrafik(), (
            f"Gerçek yol ağı kullanılamadı: bu senaryo için kayıtlı yol matrisi "
            f"yok ve {neden}. Hesap SENTETİK seyahat modeliyle yapıldı; süreler "
            "gerçek yoldan kısa çıkar ve kısıtlar olduğundan gevşek görünür."
        )
    return GercekYol(kayit, osrm), None


def varsayilan_model(gercek_yol: bool = True) -> SeyahatModeli:
    """Öntanımlı seyahat modeli (uyarıyı yutar; yeni kod `model_kur` kullanır).

    gercek_yol=True  → kayıtlı matris veya OSRM; ikisi de yoksa sentetik
    gercek_yol=False → sentetik tahmin (çevrimdışı)
    """
    return model_kur(gercek_yol)[0]


def duraklama_sn(yolcu_sayisi: int) -> int:
    """Bir durakta kaybedilen süre."""
    return C.KISITLAR.durak_sabit_sn + C.KISITLAR.yolcu_basina_sn * yolcu_sayisi

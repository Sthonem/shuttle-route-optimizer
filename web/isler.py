"""Arka plan iş kuyruğu — uzun çözümleri isteğin dışına çıkarır.

╔══════════════════════════════════════════════════════════════════════════╗
║  NEDEN BU MODÜL VAR                                                      ║
║                                                                          ║
║  Çözücü sefer başına 20-60 saniye sürüyor ve bu SÜRE BİR HATA DEĞİL —    ║
║  kısaltmak sonucu bozuyor (kısa bütçede bir araç fazla çıkabiliyor).     ║
║  Yani uzun sürmesi kabul edilecek bir gerçek.                            ║
║                                                                          ║
║  Streamlit bunu sayfayı KİLİTLEYEREK gizliyordu: kullanıcı boş ekrana    ║
║  bakıyor, ilerleme göremiyor, iptal edemiyordu.                          ║
║                                                                          ║
║  Burada iş ayrı bir iş parçacığına alınıyor: istek anında biter, sonuç   ║
║  hazır olunca alınır. Aynı iş iki kez istenirse ikinci istek hesabı      ║
║  TEKRARLAMAZ, mevcut işe bağlanır.                                       ║
╚══════════════════════════════════════════════════════════════════════════╝

Tasarım notları:

  • Süreç içi (in-process) kuyruk. Redis/Celery YOK — tek süreçlik bir
    kurulum için gereksiz altyapı olurdu. Bedeli: uygulama TEK SÜREÇ olarak
    koşmalı (birden fazla uvicorn işçisi işleri birbirinden göremez) ve
    yeniden başlatma işleri siler.

  • SABİT sayıda işçi + SINIRLI sıra. İlk sürüm her gönderimde yeni bir iş
    parçacığı açıyordu; 300 istek 280 bekleyen iş parçacığı demekti. Şimdi
    sıra dolunca `KuyrukDolu` fırlatılır ve arayüz "şu an yoğun" der.

  • İş kimliği GİRDİNİN İMZASI. Aynı girdi = aynı iş; ikinci istek çalışan
    işe bağlanır, bitmiş işin sonucunu anında alır.

  • İptal GERÇEKTEN durdurur: iş fonksiyonuna verilen `Ilerleme.dur`
    çözücünün arama sınırına bağlanır (bkz. solver.durdurulabilir). İlk
    sürümde iptal yalnızca sonucu atıyor, hesap arkada bütçesi bitene kadar
    koşup yuvayı meşgul ediyordu.

  • Paylaşılan iş: aynı imzayla bağlanan herkes bir "izleyen"dir. Biri
    vazgeçince iş durmaz; son izleyen de vazgeçerse durur. (Herkese açık
    bir kurulumda çoğu kişi varsayılan formu gönderir; birinin iptali
    diğerlerinin hesabını öldürmemeli.)

    İzleyenler KİMLİKLE tutulur (web katmanında tarayıcı başına rastgele bir
    çerez). İlk sürüm çıplak bir sayaçtı: aynı kişi formu iki kez gönderince
    kendi iptali "başkası da bekliyor" deyip işi durdurmuyor, bir kişi iptali
    iki kez gönderince başkasının da beklediği iş duruyordu.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

gunluk = logging.getLogger("servis.isler")

DURUM_BEKLIYOR = "bekliyor"
DURUM_CALISIYOR = "calisiyor"
DURUM_BITTI = "bitti"
DURUM_HATA = "hata"
DURUM_IPTAL = "iptal"

BITMIS_DURUMLAR = {DURUM_BITTI, DURUM_HATA, DURUM_IPTAL}

GENEL_HATA = "Beklenmeyen bir hata oluştu. Ayrıntı sunucu günlüğünde."


class KuyrukDolu(RuntimeError):
    """Sırada bekleyen iş sayısı sınırda — yeni iş kabul edilmiyor."""


@dataclass
class Is:
    kod: str
    imza: str
    baslik: str
    hesap: str = ""  # hangi hesap (aynı hesabı birden çok ekran gösterebilir)
    durum: str = DURUM_BEKLIYOR
    ilerleme: float = 0.0  # 0.0 – 1.0
    adim: str = ""  # kullanıcıya gösterilen anlık adım
    sonuc: Any = None
    hata: str | None = None
    baslangic: float = field(default_factory=time.time)
    calisma_basi: float | None = None
    bitis: float | None = None
    izleyenler: set[str] = field(default_factory=set)  # bu işi bekleyenlerin kimlikleri
    sabit: bool = False  # vitrin sonucu: budanmaz, iptal edilmez
    _dur: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def sure_sn(self) -> float:
        if self.calisma_basi is None:
            return 0.0
        return (self.bitis or time.time()) - self.calisma_basi

    @property
    def bitti_mi(self) -> bool:
        return self.durum in BITMIS_DURUMLAR

    @property
    def izleyen(self) -> int:
        return len(self.izleyenler)

    def sozluk(self) -> dict:
        return {
            "kod": self.kod,
            "durum": self.durum,
            "ilerleme": round(self.ilerleme, 3),
            "adim": self.adim,
            "baslik": self.baslik,
            "sure_sn": round(self.sure_sn, 1),
            "hata": self.hata,
            "paylasilan": self.izleyen > 1,
            "vitrin": self.sabit,
        }


class Ilerleme:
    """İş fonksiyonuna verilen bildirim kanalı.

    İş fonksiyonu `servis/` paketinden bağımsız kalsın diye ayrı tutuldu:
    çözücü bu sınıfı bilmez, çağıran sarmalayıcı adımları kendisi bildirir.
    """

    def __init__(self, is_: Is, kilit: threading.Lock):
        self._is = is_
        self._kilit = kilit

    def bildir(self, oran: float, adim: str = "") -> None:
        with self._kilit:
            self._is.ilerleme = max(0.0, min(1.0, oran))
            if adim:
                self._is.adim = adim

    @property
    def iptal_edildi(self) -> bool:
        return self._is._dur.is_set()

    def dur(self) -> bool:
        """Çözücünün arama sınırına bağlanan fonksiyon."""
        return self._is._dur.is_set()


class Kuyruk:
    """Sabit işçili, sınırlı sıralı iş kuyruğu.

    Eşzamanlı iş sayısı sınırlı (`isci`), çünkü çözücü CPU-bağlı ve motorun
    yapılandırması süreç geneli: işler aynı anda koşmamalı.
    """

    BOSTA_BEKLEME_SN = 30.0

    def __init__(
        self,
        isci: int = 1,
        sira_boyu: int = 8,
        bellek: int = 64,
        azami_es_zamanli: int | None = None,
    ):
        self._isler: OrderedDict[str, Is] = OrderedDict()
        self._imza_kod: dict[str, str] = {}
        self._bekleyen: deque[tuple[Is, Callable[[Ilerleme], Any]]] = deque()
        self._kilit = threading.Lock()
        self._kosul = threading.Condition(self._kilit)
        self._isci = max(1, azami_es_zamanli or isci)
        self._sira_boyu = max(1, sira_boyu)
        self._bellek = bellek
        self._canli = 0  # yaşayan işçi sayısı
        self._bosta = 0  # iş bekleyen işçi sayısı

    # ── genel arayüz ──────────────────────────────────────────────────
    def gonder(
        self,
        imza: str,
        baslik: str,
        fn: Callable[[Ilerleme], Any],
        hesap: str = "",
        izleyici: str | None = None,
    ) -> Is:
        """İşi sıraya koyar. Aynı imzalı iş varsa ONU döner (tekrar etmez).

        `izleyici`: gönderenin kimliği. Aynı kimlik aynı işe ikinci kez
        bağlanırsa izleyen sayısı artmaz. Verilmezse her gönderim ayrı bir
        izleyen sayılır.

        Sıra doluysa `KuyrukDolu` fırlatır.
        """
        izleyici = izleyici or uuid.uuid4().hex
        with self._kosul:
            mevcut_kod = self._imza_kod.get(imza)
            if mevcut_kod:
                mevcut = self._isler.get(mevcut_kod)
                # Hatalı/iptal işi yeniden denenebilir olmalı; bitmiş
                # başarılı işi ve koşan işi paylaşırız.
                if mevcut and mevcut.durum in (DURUM_BEKLIYOR, DURUM_CALISIYOR, DURUM_BITTI):
                    if not mevcut.bitti_mi:
                        mevcut.izleyenler.add(izleyici)
                    return mevcut

            if len(self._bekleyen) >= self._sira_boyu:
                raise KuyrukDolu(
                    f"sırada {len(self._bekleyen)} iş bekliyor; biraz sonra yeniden deneyin"
                )

            is_ = Is(
                kod=uuid.uuid4().hex[:12],
                imza=imza,
                baslik=baslik,
                hesap=hesap,
                izleyenler={izleyici},
            )
            self._isler[is_.kod] = is_
            self._imza_kod[imza] = is_.kod
            self._bekleyen.append((is_, fn))
            self._buda()
            self._isci_baslat()
            self._kosul.notify()
        return is_

    def hazir_ekle(self, kod: str, imza: str, baslik: str, sonuc: Any, hesap: str = "") -> Is:
        """Önceden hesaplanmış (vitrin) bir sonucu bitmiş iş olarak ekler.

        Bu işler budanmaz ve iptal edilmez; aynı imzayla gelen istek sonucu
        ANINDA alır. Herkese açık kurulumda ilk tıklamanın dakikalarca
        beklememesi için.
        """
        with self._kilit:
            simdi = time.time()
            is_ = Is(
                kod=kod,
                imza=imza,
                baslik=baslik,
                hesap=hesap,
                durum=DURUM_BITTI,
                ilerleme=1.0,
                adim="önceden hesaplandı",
                sonuc=sonuc,
                baslangic=simdi,
                calisma_basi=simdi,
                bitis=simdi,
                sabit=True,
            )
            self._isler[kod] = is_
            self._imza_kod[imza] = kod
            return is_

    def al(self, kod: str) -> Is | None:
        with self._kilit:
            return self._isler.get(kod)

    def imzayla_al(self, imza: str) -> Is | None:
        with self._kilit:
            kod = self._imza_kod.get(imza)
            return self._isler.get(kod) if kod else None

    def sira(self, kod: str) -> int:
        """Bekleyen işin sıradaki yeri (1 = sıradaki ilk iş); beklemiyorsa 0."""
        with self._kilit:
            for i, (is_, _) in enumerate(self._bekleyen, 1):
                if is_.kod == kod:
                    return i
            return 0

    def ayril(self, kod: str, izleyici: str | None = None) -> str:
        """Bir izleyicinin işten vazgeçmesi.

        Dönüş: "iptal" (iş durduruldu) · "paylasiliyor" (başkaları bekliyor,
        iş sürüyor) · "yabanci" (bu kimlik işi izlemiyor; değişiklik yok) ·
        "bitmis" · "yok".

        Kimliksiz çağrı (çerezi olmayan istemci) işi yalnızca TEK izleyicisi
        varsa durdurur; kimseyi listeden çıkaramaz, çünkü kimi çıkaracağını
        bilemez.
        """
        with self._kosul:
            is_ = self._isler.get(kod)
            if not is_:
                return "yok"
            if is_.bitti_mi or is_.sabit:
                return "bitmis"
            if izleyici is None:
                if len(is_.izleyenler) > 1:
                    return "paylasiliyor"
            elif izleyici not in is_.izleyenler:
                return "yabanci"
            else:
                is_.izleyenler.discard(izleyici)
                if is_.izleyenler:
                    return "paylasiliyor"
            return self._durdur(is_)

    def _durdur(self, is_: Is) -> str:
        """İşi iptal eder (kilit altında çağrılır)."""
        is_.durum = DURUM_IPTAL
        is_.adim = "iptal edildi"
        is_.bitis = time.time()
        is_._dur.set()  # çözücü araması bunu görüp durur
        self._imza_kod.pop(is_.imza, None)
        self._bekleyen = deque((i, f) for i, f in self._bekleyen if i.kod != is_.kod)
        return "iptal"

    def iptal(self, kod: str) -> bool:
        """İşi izleyenlerden bağımsız olarak iptal eder; durdurulduysa True."""
        with self._kosul:
            is_ = self._isler.get(kod)
            if not is_ or is_.bitti_mi or is_.sabit:
                return False
            return self._durdur(is_) == "iptal"

    def listele(self) -> list[Is]:
        with self._kilit:
            return list(self._isler.values())[::-1]

    def ozet(self) -> dict:
        with self._kilit:
            return {
                "bekleyen": len(self._bekleyen),
                "calisan": sum(1 for i in self._isler.values() if i.durum == DURUM_CALISIYOR),
                "kayitli": len(self._isler),
                "sira_boyu": self._sira_boyu,
            }

    # ── iç işleyiş ────────────────────────────────────────────────────
    def _isci_baslat(self) -> None:
        """Kilit altında çağrılır: boşta işçi yoksa ve sınır dolmadıysa işçi açar."""
        if self._bosta == 0 and self._canli < self._isci:
            self._canli += 1
            threading.Thread(target=self._isci_dongu, daemon=True, name="servis-isci").start()

    def _isci_dongu(self) -> None:
        while True:
            with self._kosul:
                self._bosta += 1
                try:
                    while not self._bekleyen:
                        if not self._kosul.wait(timeout=self.BOSTA_BEKLEME_SN):
                            if not self._bekleyen:  # uzun süredir iş yok
                                self._canli -= 1
                                return
                finally:
                    self._bosta -= 1
                is_, fn = self._bekleyen.popleft()
                if is_.durum == DURUM_IPTAL:
                    continue
                is_.durum = DURUM_CALISIYOR
                is_.adim = "başlıyor…"
                is_.calisma_basi = time.time()
            self._kos(is_, fn)

    def _kos(self, is_: Is, fn: Callable[[Ilerleme], Any]) -> None:
        try:
            sonuc = fn(Ilerleme(is_, self._kilit))
        except Exception as e:
            with self._kilit:
                if is_.durum != DURUM_IPTAL:
                    is_.durum = DURUM_HATA
                    # Bilerek fırlatılan hatalar (ValueError/RuntimeError)
                    # kullanıcıya dönük cümle taşır; diğerleri iç ayrıntıdır.
                    beklenen = isinstance(e, (ValueError, RuntimeError)) and str(e)
                    is_.hata = str(e) if beklenen else GENEL_HATA
                    is_.adim = "hata"
                    is_.bitis = time.time()
                    self._imza_kod.pop(is_.imza, None)
                    if not beklenen:
                        gunluk.exception(
                            "iş %s (%s) beklenmeyen hatayla bitti", is_.kod, is_.baslik
                        )
            return

        with self._kilit:
            if is_.durum == DURUM_IPTAL:
                return  # sonuç atılır
            is_.sonuc = sonuc
            is_.durum = DURUM_BITTI
            is_.ilerleme = 1.0
            is_.adim = "tamamlandı"
            is_.bitis = time.time()

    def _buda(self) -> None:
        """En eski BİTMİŞ işleri unut — bellek sınırsız büyümesin."""
        while len(self._isler) > self._bellek:
            for kod, is_ in list(self._isler.items()):
                if is_.bitti_mi and not is_.sabit:
                    self._isler.pop(kod, None)
                    if self._imza_kod.get(is_.imza) == kod:
                        self._imza_kod.pop(is_.imza, None)
                    break
            else:
                return  # budanacak iş yok


def kuyruk_kur() -> Kuyruk:
    from servis import ayarlar

    return Kuyruk(isci=ayarlar.isci_sayisi(), sira_boyu=ayarlar.kuyruk_boyu())


KUYRUK = kuyruk_kur()

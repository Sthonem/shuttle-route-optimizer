"""OR-Tools ile rota optimizasyonu (CVRPTW).

Model: Kapasiteli, zaman kısıtlı, heterojen filolu araç rotalama.

  Sabah  : araçlar garajdan çıkar (sanal başlangıç), durakları gezer,
           TESİSTE biter.  → açık VRP, çoktan-teke toplama
  Akşam  : araçlar TESİSTEN kalkar, durakları gezer, biter.
           → tekten-çoka dağıtım

Amaç fonksiyonu:
    min  α·(araç sayısı) + β·(km maliyeti) + γ·(toplam süre)

α, β, γ ağırlıkları SÖZLEŞME MODELİNDEN gelir. Araç başı sabit ücretli
sözleşmede α baskındır; km düşürmek para kazandırmaz (Ankara vakasında
araç sayısı 6'da kalmıştı — Peker ve Türsel Eliiyi, 2023).
"""

from __future__ import annotations

import contextlib
import contextvars
import math
from collections.abc import Callable
from dataclasses import dataclass

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from . import config as C
from .cluster import araca_ata, sweep_adaylari
from .geo import SeyahatModeli, duraklama_sn, varsayilan_model
from .model import Cozum, Durak, Sefer, Yolcu, mesafe_m


class Durduruldu(RuntimeError):
    """Arama dışarıdan durduruldu (kullanıcı iptali ya da süre tavanı)."""


@dataclass
class Tani:
    """`coz` çözüm döndürmediğinde NEDEN — kanıt mı, bütçe mi.

    ⚠️ Eskiden `coz` None dönünce çağıranlar bunu "çözümsüz" diye sunuyor,
    arayüz de "çözücü bunu saniyeler içinde KANITLIYOR" yazıyordu. Kanıt
    yoktu: OR-Tools'un ilk çözüm sezgiseli, kısıtlar sıkıyken bütün durakları
    yerleştiremezse aramaya hiç başlamadan boş döner. Bu "bulamadım"dır,
    "yoktur" değil. Asıl senaryoda "bugünkü düzen 75 dk sınırıyla çözümsüz"
    denen sefer, süre sınırı esnetilerek arandığında 17 araçla UYGUN çıktı;
    projenin en çok tekrarlanan cümlelerinden biri yanlıştı.

    Şimdi üç durum ayrılır:

      bulundu      çözüm var (`yedek` True ise esnek süre aramasıyla bulundu)
      kanit        çözüm OLAMAZ; `neden` elle doğrulanabilir kanıtı söyler
      bulunamadi   bu bütçede uygun çözüm bulunamadı — KANIT DEĞİLDİR;
                   `neden` en iyi denemenin nerede kaldığını söyler
    """

    durum: str = "bulundu"
    neden: str = ""
    yedek: bool = False
    asim_dk: float = 0.0  # en iyi denemede en uzun rotanın sınırı aşımı
    yerlesmeyen: int = 0  # en iyi denemede yerleştirilemeyen durak


# Aramayı dışarıdan durdurma kancası.
#
# ⚠️ Eskiden "OR-Tools araması yarıda kesilemiyor" diye yazılıydı ve iptal
# edilen iş, bütçesi bitene kadar çözücü yuvasını meşgul ediyordu: kullanıcı
# "iptal edildi" görüyor, sıradaki iş ise bekliyordu. Kesilebiliyor:
# `Solver.CustomLimit` her arama adımında bir fonksiyon çağırır ve True
# dönünce aramayı bitirir.
#
# Kanca parametreyle de verilebilir, bağlamdan da okunabilir. Bağlam yolu,
# `coz`'u dolaylı çağıran modüllerin (kademeli, pareto) imzalarına dokunmadan
# web katmanının bütün çözümleri durdurabilmesi içindir.
_DUR: contextvars.ContextVar[Callable[[], bool] | None] = contextvars.ContextVar(
    "servis_dur", default=None
)


@contextlib.contextmanager
def durdurulabilir(dur: Callable[[], bool] | None):
    """Bu blok içindeki bütün `coz` çağrıları `dur()` True dönünce durur."""
    jeton = _DUR.set(dur)
    try:
        yield
    finally:
        _DUR.reset(jeton)


def sefer_tanimi(kod: str):
    """Uygulanmış senaryodaki sefer; yoksa anlaşılır bir hata.

    Çıplak `next(...)` bilinmeyen kodda boş bir `StopIteration` fırlatıyor ve
    kullanıcı "hata: StopIteration:" görüyordu.
    """
    for v in C.VARDIYALAR:
        if v.kod == kod:
            return v
    raise ValueError(
        f"bilinmeyen sefer kodu: {kod!r} "
        f"(bu senaryodaki seferler: {', '.join(v.kod for v in C.VARDIYALAR)})"
    )


@dataclass
class Arac:
    kod: str
    tipi: str
    kapasite: int
    sabit_tl: float  # araç-gün ücreti
    km_tl: float
    sefer_tl: float = 0.0  # sefer başı ücret (sefer bazlı sözleşmede)

    def kullanim_bedeli(self, maliyet_modeli: str) -> float:
        """Bu aracı BU SEFERDE kullanmanın sabit bedeli.

        Sefer bazlı sözleşmede tek bir seferde aracı kullanmak bir sefer
        ücretidir. İlk sürüm her modelde araç-gün ücretini kullanıyordu; günlük
        ücreti 0 olan bir sefer bazlı senaryoda araç kullanmak amaç
        fonksiyonunda bedavaydı ve çözücü araç sayısını hiç düşürmüyordu.
        Sefer ücreti girilmemişse (0) araç-gün ücretine düşülür.
        """
        if maliyet_modeli == "sefer_basi" and self.sefer_tl > 0:
            return self.sefer_tl
        return self.sabit_tl


def filo_olustur(adetler: dict[str, int] | None = None) -> list[Arac]:
    adetler = adetler or C.FILO_ADET
    tipler = {t.kod: t for t in C.FILO}
    filo: list[Arac] = []
    for kod, adet in adetler.items():
        t = tipler[kod]
        for i in range(adet):
            filo.append(
                Arac(
                    f"{kod}-{i + 1:02d}",
                    t.kod,
                    t.kapasite,
                    t.gunluk_sabit_tl,
                    t.km_basi_tl,
                    t.sefer_basi_tl,
                )
            )
    # büyük araçlar önce denensin
    filo.sort(key=lambda a: -a.kapasite)
    return filo


def arac_alt_siniri(toplam_yolcu: int, kapasiteler: list[int]) -> int:
    """Araç sayısı için TEORİK ALT SINIR.

    Kapasiteleri büyükten küçüğe toplarsın; toplam yolcu sayısını geçtiğin
    araç sayısı alt sınırdır. Bundan az araçla bu kadar kişi taşınamaz —
    hangi algoritma kullanılırsa kullanılsın.

    Neden değerli:
    Çözümün bu sınıra eşit olması, araç sayısı bakımından OPTİMUM bulunduğu
    anlamına gelir. "Daha iyi bir algoritma bulsak daha azını bulur muyduk?"
    sorusunu kesin olarak cevaplar. Sciortino vd. (2021) 20 örneğin 19'unda
    bu sınıra ulaşmayı başarı ölçütü olarak kullanıyor.
    """
    kalan = toplam_yolcu
    for i, k in enumerate(sorted(kapasiteler, reverse=True), start=1):
        kalan -= k
        if kalan <= 0:
            return i
    return len(kapasiteler)  # filo kapasitesi yetmiyor


def _durak_alt_sinirlari(
    gecis: list[list[int]], bekleme: list[int], S: int, gelis: bool
) -> list[float]:
    """Her durak için: o durağı içeren HER rotanın süresinin alt sınırı (sn).

    Doğrudan "durak → tesis" süresi bu sınırı ancak süre matrisi üçgen
    eşitsizliğine uyuyorsa verir. Saniyeye yuvarlanmış yol süreleri buna her
    zaman uymaz: başka bir duraktan geçen yol doğrudan yoldan birkaç saniye
    kısa olabilir. Kanıt iddiası bu varsayıma dayanmasın diye burada en kısa
    yol aranır (Dijkstra, yoğun matris, O(S²)): ara duraklardaki bekleme de
    yola eklenir.

        geliş : bekleme[i] + en kısa (i → … → tesis)
        çıkış : en kısa (tesis → … → i), i'deki bekleme dahil

    `gecis[a][b]` modelin kullandığı geçiş süresidir: yol + b'deki bekleme
    (kardeş parça indirimi dahil).
    """
    T = S
    if gelis:
        d = [float(gecis[i][T]) for i in range(S)]
    else:
        d = [float(gecis[T][i]) for i in range(S)]
    acik = set(range(S))
    while acik:
        u = min(acik, key=d.__getitem__)
        acik.discard(u)
        du = d[u]
        for v in acik:
            if gelis:  # v → u → … → tesis
                aday = gecis[v][u] + du
            else:  # tesis → … → u → v
                aday = du + gecis[u][v]
            if aday < d[v]:
                d[v] = aday
    return [bekleme[i] + d[i] for i in range(S)] if gelis else d


def _cozumsuzluk_kaniti(
    sure_m: list[list[int]],
    bekleme: list[int],
    S: int,
    V: int,
    ust_sinir: int,
    gelis: bool,
    gecis: list[list[int]] | None = None,
    indirim: int = 0,
) -> str:
    """Çözümün OLAMAYACAĞINI gösteren, elle doğrulanabilir bir kanıt; yoksa "".

    İki ucuz ama KESİN gerekçe aranır. İkisi de bulunamazsa hiçbir şey
    söylenmez — "kanıt yok" ile "çözüm var" aynı şey değildir.

    1. TEK DURAK: bir durağa uğrayıp tesise gitmek (ya da tesisten o durağa
       gitmek) en kısa yoldan bile sınırı aşıyorsa, o durak hiçbir rotaya
       sığmaz (bkz. `_durak_alt_sinirlari`).

    2. TOPLAM SÜRE: bir rotanın süresi = duraklarındaki bekleme + geçtiği
       yaylar. Gelişte her duraktan tam bir yay ÇIKAR (sonraki durağa ya da
       tesise), çıkışta her durağa tam bir yay GİRER. Demek ki bütün
       rotaların toplam süresi en az

           Σ bekleme  +  Σ (durağın en kısa çıkan/giren yayı)

       kadardır. Bu, araç sayısı × süre sınırını aşıyorsa çözüm yoktur.
       Bu kural üçgen eşitsizliği gerektirmez. (Sınır gevşektir: çoğu sıkı
       örneği yakalamaz. Yakaladığında kesindir.)

    Mesajlardaki dakikalar YUKARI yuvarlanır: "60 dk sürüyor, sınır 60 dk"
    gibi kendi içinde çelişen bir cümle çıkmasın.

    `gecis`: modelin geçiş matrisi (verilmezse yol + bekleme). `indirim`:
    aynı durağın parçaları arasında atlanabilecek sabit kayıpların toplamı;
    2. kural toplam beklemeden bunu düşer, yoksa kanıt fazla iddialı olur.
    """
    if S == 0:
        return ""
    T = S  # tesisin ilk kopyası; bütün kopyalar aynı satır/sütunu taşır
    if gecis is None:
        n = len(sure_m)
        gecis = [[sure_m[a][b] + bekleme[b] for b in range(n)] for a in range(n)]
    tek = [bekleme[i] + (sure_m[i][T] if gelis else sure_m[T][i]) for i in range(S)]
    if max(tek) > ust_sinir:
        # Doğrudan süre yalnızca bir aday gösterir; en kısa yol daha kısa
        # olabilir. Kanıt, en kısa yol da sınırı aşıyorsa verilir.
        tek = _durak_alt_sinirlari(gecis, bekleme, S, gelis)
        en_uzun = max(tek)
        if en_uzun > ust_sinir:
            adet = sum(1 for t in tek if t > ust_sinir)
            return (
                f"{adet} durak tek başına bile sınıra sığmıyor: en uzağına en kısa yoldan "
                f"bile duraklama dahil {math.ceil(en_uzun / 60)} dk gerekiyor, sınır "
                f"{ust_sinir // 60} dk"
            )

    komsu = list(range(S)) + [T]
    en_az = 0
    for i in range(S):
        if gelis:
            en_az += min(sure_m[i][j] for j in komsu if j != i)
        else:
            en_az += min(sure_m[j][i] for j in komsu if j != i)
    toplam = sum(bekleme[:S]) - indirim + en_az
    if toplam > V * ust_sinir:
        return (
            f"bütün duraklara uğramak en az {math.ceil(toplam / 60)} araç-dakika gerektiriyor; "
            f"eldeki {V} araç × {ust_sinir // 60} dk = {V * ust_sinir // 60} araç-dakika"
        )
    return ""


def _agirliklar(maliyet_modeli: str) -> tuple[float, float, float]:
    """(araç sabit ağırlığı, km ağırlığı, dakika ağırlığı)"""
    if maliyet_modeli == "arac_basi":
        return 1.0, 0.0, 3.0  # araç sayısı baskın, süre yalnızca eşitlik bozar
    if maliyet_modeli == "km_basi":
        return 0.05, 1.0, 2.0  # km baskın, küçük sabit maliyet istikrar için
    if maliyet_modeli == "sefer_basi":
        # Sefer başı ücrette maliyet = yapılan sefer sayısı. Tek bir sefer
        # içinde sefer sayısı = kullanılan araç sayısı olduğu için ağırlık
        # araç başına benzer; km ise ödemeyi etkilemez.
        return 1.0, 0.0, 3.0
    if maliyet_modeli == "karma":
        return 0.6, 1.0, 2.5
    raise ValueError(f"bilinmeyen maliyet modeli: {maliyet_modeli}")


def coz(
    yolcular: list[Yolcu],
    duraklar: dict[str, Durak],
    vardiya_kod: str,
    seyahat: SeyahatModeli | None = None,
    filo: list[Arac] | None = None,
    maliyet_modeli: str | None = None,
    sure_limiti_sn: int = 40,
    etiket: str = "",
    kume_baslangic: bool = True,
    saat_override: int | None = None,
    maks_yolculuk_dk: int | None = None,
    dur: Callable[[], bool] | None = None,
    tani: Tani | None = None,
) -> Cozum | None:
    """Verilen durak setini optimize eder. Çözüm bulunamazsa None döner.

    None "çözümsüz" demek DEĞİLDİR; nedenini `tani` söyler (bkz. `Tani`):
    ya çözümün olamayacağı kanıtlanmıştır ya da bu bütçede bulunamamıştır.

    `dur` (ya da `durdurulabilir` bağlamı) True dönerse arama biter ve
    `Durduruldu` fırlatılır — yarım kalmış bir aramanın sonucu sunulmaz.
    """
    tani = tani if tani is not None else Tani()
    tani.durum, tani.neden, tani.yedek, tani.asim_dk, tani.yerlesmeyen = (
        "bulundu",
        "",
        False,
        0.0,
        0,
    )
    seyahat = seyahat or varsayilan_model()
    filo = filo or filo_olustur()
    maliyet_modeli = maliyet_modeli or C.MALIYET_MODELI
    w_arac, w_km, w_dk = _agirliklar(maliyet_modeli)
    dur = dur or _DUR.get()

    vardiya = sefer_tanimi(vardiya_kod)
    gelis = vardiya.yon == "gelis"
    # kademeli varış analizinde aynı sefer farklı saatte çözülür (trafik değişir)
    hedef_dk = vardiya.saat_dk if saat_override is None else saat_override

    # ilgili yolcuları içeren durakları süz
    ilgili = {y.kod for y in yolcular}
    aktif_duraklar = [
        Durak(d.kod, d.konum, [yk for yk in d.yolcular if yk in ilgili]) for d in duraklar.values()
    ]
    aktif_duraklar = [d for d in aktif_duraklar if d.yolcu_sayisi > 0]
    if not aktif_duraklar:
        tani.durum, tani.neden = "bulunamadi", "bu duraklarda bu seferin yolcusu yok"
        return None

    toplam_yolcu = sum(d.yolcu_sayisi for d in aktif_duraklar)
    if toplam_yolcu > sum(a.kapasite for a in filo):
        raise ValueError(
            f"Filo kapasitesi yetersiz: {toplam_yolcu} yolcu, "
            f"{sum(a.kapasite for a in filo)} koltuk"
        )

    # ── MULTISTOP — aynı durağa birden fazla araç
    #
    # Bir durakta en büyük araç kapasitesinden fazla kişi birikirse o durağa
    # hiçbir araç sığmaz ve model çözümsüz kalır. Önceki çözüm, taşan yolcuyu
    # DAHA UZAKTAKİ durağa göndermekti — yani çalışanı fazladan yürütmek.
    #
    # Ankara vaka çalışmasının (Peker & Türsel Eliiyi 2023) gerekçesi tam
    # tersini söylüyor: klasik okul servisi modelinde çalışan başka durağa
    # yürütülür, ama personel servisinde çalışan memnuniyeti korunmalıdır —
    # bu yüzden AYNI DURAĞA İKİNCİ ARAÇ gönderilir. Sciortino vd. (2021) de
    # "Creating Multistops" operatörüyle aynı şeyi yapıyor.
    #
    # Uygulama: kalabalık durak, aynı koordinatta birden çok "parça" düğüme
    # bölünür. Parçalar arası mesafe 0 olduğu için çözücü isterse birkaçını
    # tek araca da alabilir — esneklik korunur. Her parça kendi duraklama
    # süresini öder; bu gerçekçidir, çünkü iki otobüsün durması iki duruştur.
    #
    # ⚠️ Bölme boyutu EN KÜÇÜK araca göre, en büyüğe göre DEĞİL.
    #    İlk denemede en büyüğe göre bölmüştüm: 46 kişilik durak → 2 × 23.
    #    Ama 23 kişilik parça yalnızca 27'lik midibüse sığıyor ve filoda
    #    sadece 3 tane var → model ÇÖZÜMSÜZ kaldı.
    #    En küçüğe göre bölündüğünde (46 → 16+15+15) her parça HER araca
    #    sığar; esneklik en yüksek, çözümsüzlük riski sıfır.
    en_kucuk_kap = min(a.kapasite for a in filo)
    _parcali: list[Durak] = []
    ana_durak: dict[str, str] = {}  # parça kodu -> ana durak kodu
    for d in aktif_duraklar:
        if d.yolcu_sayisi <= en_kucuk_kap:
            _parcali.append(d)
            ana_durak[d.kod] = d.kod
            continue
        adet = -(-d.yolcu_sayisi // en_kucuk_kap)  # ceil
        boy = -(-d.yolcu_sayisi // adet)  # dengeli böl
        for p in range(adet):
            alt = d.yolcular[p * boy : (p + 1) * boy]
            if not alt:
                continue
            kod = f"{d.kod}·{p + 1}"
            _parcali.append(Durak(kod=kod, konum=d.konum, yolcular=alt))
            ana_durak[kod] = d.kod
    aktif_duraklar = _parcali

    # ── düğüm yerleşimi
    #
    #   0 .. S-1        duraklar
    #   S .. S+V-1      TESİS kopyaları  (araç başına bir tane)
    #   S+V .. S+2V-1   sanal serbest düğümler (araç başına bir tane)
    #
    # Neden kopya: OR-Tools'un ReadAssignmentFromRoutes'u, birden çok aracın
    # AYNI başlangıç/bitiş düğümünü paylaşmasından hoşlanmıyor
    # ("start node for vehicle N was already used") ve sweep ile ürettiğimiz
    # başlangıç çözümünü sessizce reddediyor. Her araca kendi düğümünü
    # vererek zincirin gerçekten çalışmasını sağlıyoruz.
    # TESİS kopyaları aynı koordinatta olduğu için mesafeler doğru kalır;
    # sanal düğümler her yere 0 maliyetlidir (araç garajdan çıkar).
    S, V = len(aktif_duraklar), len(filo)
    n = S + 2 * V

    kucuk_noktalar = [d.konum for d in aktif_duraklar] + [C.TESIS_KONUM]
    temsili_saat = hedef_dk - 45 if gelis else hedef_dk
    k_sure, k_mesafe = seyahat.matris(kucuk_noktalar, temsili_saat)

    def _kucuk(i: int) -> int:
        """tam düğüm indeksi -> küçük matris indeksi (S = tesis)"""
        return i if i < S else S

    sure_m = [[0] * n for _ in range(n)]
    mesafe_m_ = [[0.0] * n for _ in range(n)]
    for i in range(n):
        if i >= S + V:  # sanal başlangıç: her yere bedava
            continue
        for j in range(n):
            if j >= S + V:
                continue
            sure_m[i][j] = k_sure[_kucuk(i)][_kucuk(j)]
            mesafe_m_[i][j] = k_mesafe[_kucuk(i)][_kucuk(j)]

    talep = [d.yolcu_sayisi for d in aktif_duraklar] + [0] * (2 * V)
    bekleme = [duraklama_sn(d.yolcu_sayisi) for d in aktif_duraklar] + [0] * (2 * V)

    # ── geçiş değerleri: Python fonksiyonu DEĞİL, hazır matris
    #
    # ⚠️ Eskiden maliyet, talep ve süre birer Python geri çağrısıydı. Çözücü
    # arama boyunca onları milyonlarca kez çağırıyor ve her çağrıda GIL'i
    # tutuyordu: bir iş çözülürken web sunucusunun bütün istekleri (sayfa,
    # stil dosyası, ilerleme yoklaması) ~200 kat yavaşlıyordu. Değerler zaten
    # baştan hesaplanmış listelerdi; matris olarak verilince arama C++
    # tarafında kalıyor, hem sunucu cevap veriyor hem aynı bütçede daha çok
    # arama yapılıyor.
    gecis_sn = [[sure_m[a][b] + bekleme[b] for b in range(n)] for a in range(n)]

    # Aynı fiziksel durağın parçaları (multistop) arasında geçen araç, sabit
    # yanaşma/kalkış kaybını İKİNCİ KEZ ödemez: zaten oradadır. İlk sürüm her
    # parçaya kaybın tamamını yazıyordu; bir araç üç parçayı birden alınca
    # aynı noktada üç kez yanaşmış sayılıyordu.
    gruplar: dict[str, list[int]] = {}
    for i, d in enumerate(aktif_duraklar):
        gruplar.setdefault(ana_durak[d.kod], []).append(i)
    sabit_kayip = C.KISITLAR.durak_sabit_sn
    for grup in gruplar.values():
        for a in grup:
            for b in grup:
                if a != b:
                    gecis_sn[a][b] -= sabit_kayip
    kardes_indirimi = sabit_kayip * (S - len(gruplar))  # en çok bu kadar kayıp atlanabilir

    tesis_dugum = [S + v for v in range(V)]
    sanal_dugum = [S + V + v for v in range(V)]
    baslangic = sanal_dugum if gelis else tesis_dugum
    bitis = tesis_dugum if gelis else sanal_dugum

    # Azami yolculuk süresi — duyarlılık analizinde dışarıdan verilir
    # (bkz. cli.komut_sure). Verilmezse politika değeri kullanılır.
    sure_siniri_dk = C.KISITLAR.maks_yolculuk_dk if maks_yolculuk_dk is None else maks_yolculuk_dk
    ust_sinir = sure_siniri_dk * 60

    # ── KANIT: bu kısıtlarla çözüm OLAMAZ mı? (aramadan önce, saniyenin altında)
    kanit = _cozumsuzluk_kaniti(
        sure_m, bekleme, S, V, ust_sinir, gelis, gecis=gecis_sn, indirim=kardes_indirimi
    )
    if kanit:
        tani.durum, tani.neden = "kanit", kanit
        return None

    # Süre aşımının saniye başına cezası (yalnız esnek kipte kullanılır).
    ceza_sn = max(
        100_000,
        4 * max(int(round(100 * w_arac * a.kullanim_bedeli(maliyet_modeli))) for a in filo),
    )

    def _kur(esnek: bool = False, atla: bool = False):
        """Rotalama modelini kurar.

        esnek  azami yolculuk süresi sert kısıt değil, ağır cezalı hedef olur
        atla   duraklar (çok daha ağır bir cezayla) atlanabilir olur

        İkisi de yalnız YEDEK aramada kullanılır: sert modelde ilk çözüm
        sezgiseli boş dönerse uygun bir çözümün var olup olmadığını aramak için.
        """
        manager = pywrapcp.RoutingIndexManager(n, V, baslangic, bitis)
        routing = pywrapcp.RoutingModel(manager)

        # ── geçiş değerleri: Python fonksiyonu DEĞİL, hazır matris
        #
        # ⚠️ Eskiden maliyet, talep ve süre birer Python geri çağrısıydı. Çözücü
        # arama boyunca onları milyonlarca kez çağırıyor ve her çağrıda GIL'i
        # tutuyordu: bir iş çözülürken web sunucusunun bütün istekleri (sayfa,
        # stil dosyası, ilerleme yoklaması) ~200 kat yavaşlıyordu. Değerler zaten
        # baştan hesaplanmış listelerdi; matris olarak verilince arama C++
        # tarafında kalıyor, hem sunucu cevap veriyor hem aynı bütçede daha çok
        # arama yapılıyor.

        # ── maliyet (araç tipine göre farklı — km ücreti aynı olanlar paylaşır)
        maliyet_idx: dict[float, int] = {}
        for v, arac in enumerate(filo):
            if arac.km_tl not in maliyet_idx:
                maliyet_idx[arac.km_tl] = routing.RegisterTransitMatrix(
                    [
                        [
                            int(
                                round(
                                    100
                                    * (
                                        w_km * arac.km_tl * mesafe_m_[a][b]
                                        + w_dk * gecis_sn[a][b] / 60.0
                                    )
                                )
                            )
                            for b in range(n)
                        ]
                        for a in range(n)
                    ]
                )
            routing.SetArcCostEvaluatorOfVehicle(maliyet_idx[arac.km_tl], v)
            # araç kullanmanın sabit bedeli — sözleşme modelini buraya taşıyoruz
            routing.SetFixedCostOfVehicle(
                int(round(100 * w_arac * arac.kullanim_bedeli(maliyet_modeli))), v
            )

        # ── kapasite
        talep_idx = routing.RegisterUnaryTransitVector(talep)
        routing.AddDimensionWithVehicleCapacity(
            talep_idx, 0, [a.kapasite for a in filo], True, "Kapasite"
        )

        # ── süre (azami yolculuk süresi)
        sure_idx = routing.RegisterTransitMatrix(gecis_sn)
        # Esnek kipte sert tavan sınırın üç katıdır; sınırın kendisi cezalı bir
        # yumuşak üst sınır olur (rota bitişinde). Ceza, bir araç eklemenin
        # bedelinden büyük seçilir: çözücü süreyi aşmaktansa araç ekler.
        routing.AddDimension(sure_idx, 0, ust_sinir * (3 if esnek else 1), True, "Sure")
        boyut = routing.GetDimensionOrDie("Sure")
        boyut.SetGlobalSpanCostCoefficient(1)
        if esnek:
            for v in range(V):
                boyut.SetCumulVarSoftUpperBound(routing.End(v), ust_sinir, ceza_sn)
        if atla:
            for i in range(S):
                routing.AddDisjunction([manager.NodeToIndex(i)], 600 * ceza_sn)

        if dur is not None:
            routing.AddSearchMonitor(routing.solver().CustomLimit(dur))
        return manager, routing

    manager, routing = _kur()

    # ── ALGORİTMA ZİNCİRİ ────────────────────────────────────────────
    #
    #   A) SWEEP kümeleme → başlangıç çözümü → GLS ile iyileştir
    #   B) PARALLEL_CHEAPEST_INSERTION → GLS ile iyileştir
    #   → ikisi yarıştırılır, amaç fonksiyonu düşük olan kazanır
    #
    # Neden yarıştırma: sweep temiz, kesişmeyen "pasta dilimi" rotalar
    # üretir ve GLS iyi bir başlangıçtan çok daha hızlı yakınsar. Ama her
    # zaman kazanmaz — özellikle duraklar tek bir koridora dizilmişse
    # açgözlü başlangıç daha iyi olabilir. İkisini de çalıştırmak ucuz.
    def _params(sn: int):
        p = pywrapcp.DefaultRoutingSearchParameters()
        p.local_search_metaheuristic = (
            routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
        )
        p.time_limit.FromSeconds(max(sn, 1))
        p.log_search = False
        return p

    yarisma: list[tuple[int, object]] = []
    # A kolu yalnızca "iyi bir başlangıç işe yarıyor mu" sorusunu sınar;
    # bütçenin çoğu B'ye kalmalı, yoksa asıl aramayı aç bırakırız.
    yari = max(sure_limiti_sn // 4, 3)

    # A) sweep zinciri — birkaç aday kümeleme denenir, ilk GEÇERLİ olan
    #    başlangıç çözümü olarak kullanılır. (Kapasiteye sığan bir kümeleme
    #    azami yolculuk süresini ihlal edebilir; o zaman OR-Tools başlangıcı
    #    reddeder ve sıradaki adaya geçilir.)
    if kume_baslangic and S > V:
        kapasiteler = [a.kapasite for a in filo]
        for kumeler in sweep_adaylari(aktif_duraklar, kapasiteler, C.TESIS_KONUM):
            rotalar = araca_ata(kumeler, aktif_duraklar, kapasiteler)
            if rotalar is None:
                continue
            try:
                bas = routing.ReadAssignmentFromRoutes(rotalar, True)
            except Exception:
                bas = None
            if bas is None:
                continue
            s = routing.SolveFromAssignmentWithParameters(bas, _params(yari))
            if s is not None:
                yarisma.append((s.ObjectiveValue(), s))
                break

    # B) klasik açgözlü başlangıç
    p = _params(sure_limiti_sn - yari if yarisma else sure_limiti_sn)
    p.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    s = routing.SolveWithParameters(p)
    if s is not None:
        yarisma.append((s.ObjectiveValue(), s))

    if dur is not None and dur():
        raise Durduruldu("arama durduruldu")

    # C) YEDEK — sert modelde ilk çözüm kurulamadıysa bu "çözümsüz" demek
    #    değildir. Süre sınırı esnetilip (gerekirse duraklar da atlanabilir
    #    yapılıp) yeniden aranır; aşım ve atlanan durak SIFIRA inerse bulunan
    #    çözüm sert modelin de çözümüdür. İnmezse None dönülür ve en iyi
    #    denemenin nerede kaldığı `tani`ya yazılır — kanıt diye sunulmaz.
    if not yarisma:
        tani.durum, tani.neden = "bulunamadi", "çözücü bir başlangıç çözümü kuramadı"
        for atla in (False, True):
            manager, routing = _kur(esnek=True, atla=atla)
            p = _params(sure_limiti_sn)
            p.first_solution_strategy = (
                routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
            )
            s = routing.SolveWithParameters(p)
            if dur is not None and dur():
                raise Durduruldu("arama durduruldu")
            if s is None:
                continue
            boyut = routing.GetDimensionOrDie("Sure")
            asim_sn = max(
                (
                    s.Value(boyut.CumulVar(routing.End(v))) - ust_sinir
                    for v in range(V)
                    if not routing.IsEnd(s.Value(routing.NextVar(routing.Start(v))))
                ),
                default=0,
            )
            yerlesmeyen = sum(
                1
                for i in range(S)
                if s.Value(routing.NextVar(manager.NodeToIndex(i))) == manager.NodeToIndex(i)
            )
            if asim_sn <= 0 and yerlesmeyen == 0:
                yarisma.append((s.ObjectiveValue(), s))
                tani.durum, tani.neden, tani.yedek = "bulundu", "", True
            else:
                tani.asim_dk = round(max(asim_sn, 0) / 60, 1)
                tani.yerlesmeyen = yerlesmeyen
                parca = []
                if yerlesmeyen:
                    parca.append(f"{yerlesmeyen} durak yerleştirilemedi")
                if asim_sn > 0:
                    parca.append(
                        f"en uzun rota {sure_siniri_dk} dk sınırını "
                        f"{max(1, round(asim_sn / 60))} dk aşıyor"
                    )
                tani.neden = "en iyi denemede " + ", ".join(parca)
            break
    if not yarisma:
        return None
    sonuc = min(yarisma, key=lambda x: x[0])[1]

    # ── çözümü oku
    seferler: list[Sefer] = []
    yolcu_atama: dict[str, tuple[str, float, float]] = {}
    ev = {y.kod: y.ev for y in yolcular}

    for v, arac in enumerate(filo):
        idx = routing.Start(v)
        if routing.IsEnd(sonuc.Value(routing.NextVar(idx))):
            continue  # bu araç kullanılmadı

        durak_kodlari: list[str] = []
        biniş_sn: dict[str, int] = {}
        gecen = 0
        km = 0.0
        yolcu = 0

        while not routing.IsEnd(idx):
            dugum = manager.IndexToNode(idx)
            sonraki_idx = sonuc.Value(routing.NextVar(idx))
            sonraki = manager.IndexToNode(sonraki_idx)

            # Durağa VARIŞ anı (duraklamadan önce) ve duraklama sonrası.
            varis_an = gecen + sure_m[dugum][sonraki]
            gecen += gecis_sn[dugum][sonraki]
            km += mesafe_m_[dugum][sonraki]

            if sonraki < S:
                d = aktif_duraklar[sonraki]
                durak_kodlari.append(d.kod)
                yolcu += d.yolcu_sayisi
                for yk in d.yolcular:
                    # gelişte yolculuk araç durağa yanaştığında başlar,
                    # çıkışta yolcu indiğinde (duraklama sonunda) biter
                    biniş_sn[yk] = varis_an if gelis else gecen
            idx = sonraki_idx

        toplam_sn = gecen
        if gelis:
            varis = hedef_dk - C.KISITLAR.tesise_varis_tamponu_dk
            kalkis = varis - int(round(toplam_sn / 60))
        else:
            kalkis = hedef_dk
            varis = kalkis + int(round(toplam_sn / 60))

        seferler.append(
            Sefer(
                arac_kod=arac.kod,
                arac_tipi=arac.tipi,
                kapasite=arac.kapasite,
                durak_kodlari=durak_kodlari,
                yolcu_sayisi=yolcu,
                sure_dk=round(toplam_sn / 60, 1),
                mesafe_km=round(km, 2),
                kalkis_dk=kalkis,
                varis_dk=varis,
            )
        )

        # yolcu bazında araçta geçen süre
        for dk_kod in durak_kodlari:
            d = next(x for x in aktif_duraklar if x.kod == dk_kod)
            for yk in d.yolcular:
                # İki yönde de yolcunun kendi durağındaki duraklama dahildir;
                # böylece rotanın en uzun yolculuğu, modelin sınırladığı rota
                # süresine eşit olur. (İlk sürüm gelişte kendi duraklamayı
                # dışarıda bırakıyordu: iki yön farklı tanımla ölçülüyordu.)
                if gelis:
                    araçta = (toplam_sn - biniş_sn[yk]) / 60.0
                else:
                    araçta = biniş_sn[yk] / 60.0
                yurume = mesafe_m(ev[yk], d.konum)
                yolcu_atama[yk] = (dk_kod, round(yurume, 1), round(araçta, 1))

    return Cozum(
        vardiya=vardiya_kod,
        yon=vardiya.yon,
        seferler=seferler,
        duraklar={d.kod: d for d in aktif_duraklar},
        yolcu_atama=yolcu_atama,
        ana_durak=ana_durak,
        etiket=etiket or maliyet_modeli,
    )

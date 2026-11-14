"""Durak seçimi — projenin ana tezi.

Mevcut sistemde her yolcunun kendi ikili anlaşmayla belirlenmiş noktası var.
Bu modül, birbirine yakın noktaları ortak duraklarda birleştirir.

Yöntem: açgözlü küme örtme (greedy set covering) + **boz-onar döngüsü**.

Neden döngü:
    İlk sürümde durak kümesi bir kez seçilip sabitleniyordu; rotalama
    sonucu durak seçimine geri beslenmiyordu. Sciortino, Lewis & Thompson
    (2021) bunun literatürdeki standart eksik olduğunu gösteriyor ve
    çözümü şu: durak kümesini seç → rotala → kümeyi BOZ → onar → yeniden
    rotala. Küçük bozma (ortalama 3 durak), büyük etki.

İki yürüme kısıtı birlikte uygulanır:
  1. maks_yurume_m     — evden durağa mutlak mesafe (hizmet standardı)
  2. maks_ek_yurume_m  — BUGÜNKÜ noktaya göre EK mesafe (değişim yönetimi)
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from . import config as C
from .model import Durak, Yolcu, mesafe_m


@dataclass
class Uygunluk:
    """Hangi yolcu hangi aday durağa atanabilir — bir kez hesaplanır.

    Bu yapı boz-onar döngüsünün her adımında yeniden kullanılır; mesafe
    hesabını tekrar tekrar yapmamak için ayrı tutuldu.
    """

    adaylar: list[str]
    konum: dict[str, tuple[float, float]]
    kapsar: dict[str, set[str]]  # aday durak -> atanabilecek yolcular
    yurume: dict[tuple[str, str], float]  # (aday, yolcu) -> yürüme mesafesi
    zorunlu: set[str] = field(default_factory=set)
    yolcu_kodlari: list[str] = field(default_factory=list)
    # şoförün yerel bilgisi nedeniyle elenen aday noktalar: kod -> kısıt adı
    elenen_aday: dict[str, str] = field(default_factory=dict)
    # yasak bölge yüzünden yürüme sınırını AŞMAK ZORUNDA kalanlar: kod -> ek metre
    yasak_istisnasi: dict[str, float] = field(default_factory=dict)


def uygunluk_matrisi(
    yolcular: list[Yolcu],
    maks_yurume_m: float | None = None,
    maks_ek_yurume_m: float | None = None,
    saat_dk: int | None = None,
) -> Uygunluk:
    """Aday durak = mevcut buluşma noktaları.

    Böylece üretilen duraklar fiilen kullanılan, aracın yanaşabildiği
    noktalardır — haritadan rastgele seçilmiş koordinatlar değil.
    """
    maks_yurume_m = maks_yurume_m if maks_yurume_m is not None else C.KISITLAR.maks_yurume_m
    maks_ek = maks_ek_yurume_m if maks_ek_yurume_m is not None else C.KISITLAR.maks_ek_yurume_m

    konum = {y.kod: y.mevcut_nokta for y in yolcular}

    # ── ŞOFÖRÜN YEREL BİLGİSİ (saha_kisitlari.py)
    # Yasak bölgeye düşen noktalar DURAK OLARAK seçilemez. Yolcu elenmez —
    # o çalışan en yakın uygun durağa yürür. Kimse taşımasız kalmaz.
    from .saha_kisitlari import adaylari_ele

    _aday_kodlar, _elenen = adaylari_ele(
        [y.kod for y in yolcular], konum, getattr(C, "SAHA_KISITLARI", []), saat_dk=saat_dk
    )
    _uygun_aday = set(_aday_kodlar)

    kapsar: dict[str, set[str]] = {}
    yurume: dict[tuple[str, str], float] = {}

    for aday in yolcular:
        if aday.kod not in _uygun_aday:
            kapsar[aday.kod] = set()  # yasak bölge — durak olamaz
            continue
        kume: set[str] = set()
        for y in yolcular:
            d = mesafe_m(y.ev, aday.mevcut_nokta)
            # Mutlak limit, çalışanın BUGÜN yürüdüğü mesafeden küçük olamaz:
            # evini taşıyamayız. Bu, her yolcunun kendi noktasının daima
            # uygun kalmasını garanti eder (kapsama her zaman mümkün).
            etkin_limit = max(maks_yurume_m, y.mevcut_yurume_m)
            if d <= etkin_limit and d - y.mevcut_yurume_m <= maks_ek:
                kume.add(y.kod)
                yurume[(aday.kod, y.kod)] = d
        kapsar[aday.kod] = kume

    # ── YASAK BÖLGE İSTİSNASI
    # Bir çalışanın buluşma noktası yasak bölgedeyse ve yürüme mesafesinde
    # başka uygun aday yoksa, o kişi KAPSANAMAZ. Eskiden burada çöküyorduk.
    #
    # Gerçekte olan da tam budur: yasak bölgede oturan çalışan, sınırın
    # ötesinde yürümek zorunda kalır. Model bunu SESSİZCE çözmemeli ama
    # çökmemeli de — istisna olarak kaydedip raporlamalı, çünkü bu doğrudan
    # bir İK konusudur ("5 kişi 400 m yürüyecek, kabul ediyor musunuz?").
    istisna: dict[str, float] = {}
    if _uygun_aday:
        for y in yolcular:
            if any(y.kod in kapsar[a] for a in _uygun_aday):
                continue
            # sınırı yok sayarak en yakın UYGUN adaya ata
            en_yakin, en_mesafe = None, None
            for a in _uygun_aday:
                d = mesafe_m(y.ev, konum[a])
                if en_mesafe is None or d < en_mesafe:
                    en_yakin, en_mesafe = a, d
            if en_yakin is not None:
                kapsar[en_yakin].add(y.kod)
                yurume[(en_yakin, y.kod)] = en_mesafe
                istisna[y.kod] = en_mesafe - y.mevcut_yurume_m

    # zorunlu durak: bir yolcunun ulaşabildiği TEK aday ise kaldırılamaz
    sayac: dict[str, list[str]] = {y.kod: [] for y in yolcular}
    for aday_kod, kume in kapsar.items():
        for yk in kume:
            sayac[yk].append(aday_kod)
    zorunlu = {adaylar[0] for adaylar in sayac.values() if len(adaylar) == 1}

    return Uygunluk(
        adaylar=[k for k in (y.kod for y in yolcular) if k in _uygun_aday],
        konum=konum,
        kapsar=kapsar,
        yurume=yurume,
        zorunlu=zorunlu,
        yolcu_kodlari=[y.kod for y in yolcular],
        elenen_aday=_elenen,
        yasak_istisnasi=istisna,
    )


def _acgozlu_ort(
    u: Uygunluk,
    baslangic: list[str] | None = None,
    rng: random.Random | None = None,
    tercih_disi: set[str] | None = None,
) -> list[str]:
    """Açgözlü küme örtme.

    İki ekleme, boz-onar döngüsünün gerçekten işe yaraması için zorunlu:

    `rng` verilirse — **rastgele eşitlik bozma (GRASP tarzı).** Saf açgözlü
    seçim deterministiktir: 3 durak çıkarıp onardığında aynı 3 durağı geri
    koyar ve küme hiç değişmez. Ölçtük: 10 denemenin 9'unda küme birebir
    aynı çıkıyordu, yani döngü boşa dönüyordu. Artık en iyiye yakın adaylar
    arasından rastgele seçim yapılıyor.

    `tercih_disi` — **yumuşak tabu.** Az önce çıkarılan duraklar, kapsama
    başka türlü sağlanabiliyorsa geri alınmaz. Sciortino vd. (2021) de
    "önce kümede olmayan duraklardan seç, olmazsa çıkarılanı geri ekle"
    diyor.
    """
    secilen = list(baslangic or [])
    tercih_disi = tercih_disi or set()
    kalan = set(u.yolcu_kodlari)
    for s in secilen:
        kalan -= u.kapsar[s]

    while kalan:
        adaylar: list[tuple[tuple, str]] = []
        for aday in u.adaylar:
            if aday in secilen:
                continue
            kapsanan = u.kapsar[aday] & kalan
            if not kapsanan:
                continue
            adaylar.append(
                (
                    (-len(kapsanan), sum(u.yurume[(aday, yk)] for yk in kapsanan)),
                    aday,
                )
            )
        if not adaylar:
            raise RuntimeError(f"kapsanamayan yolcular: {kalan}")

        # önce tercih dışı olmayanlara bak; hiçbiri kapsamıyorsa hepsine düş
        havuz = [x for x in adaylar if x[1] not in tercih_disi] or adaylar
        havuz.sort(key=lambda x: x[0])

        if rng is None:
            secim = havuz[0][1]
        else:
            # kısıtlı aday listesi: en iyiyle aynı kapsama sayısına sahip olanlar
            en_iyi_kapsama = havuz[0][0][0]
            kisitli = [x for x in havuz if x[0][0] == en_iyi_kapsama]
            secim = rng.choice(kisitli)[1]

        secilen.append(secim)
        kalan -= u.kapsar[secim]
    return secilen


def kume_sec(u: Uygunluk) -> list[str]:
    """Zorunlu durakları alarak başla, kalanı açgözlü tamamla."""
    return _acgozlu_ort(u, baslangic=sorted(u.zorunlu))


def boz_ve_onar(
    u: Uygunluk, secilen: list[str], rng: random.Random, ortalama_kaldirma: int = 3
) -> list[str]:
    """Durak kümesini boz, kapsamayı onar.

    Sciortino vd. (2021) kaldırma sayısını Binom(α, 3/α) dağılımından
    çekiyor — yani ortalama 3 durak. Küçük bozma kasıtlı: büyük bozma
    çözümü rastgeleye çevirir, küçük bozma yerel optimumdan çıkarır.

    Zorunlu duraklar (bir yolcunun tek seçeneği) asla kaldırılmaz.
    """
    kaldirilabilir = [s for s in secilen if s not in u.zorunlu]
    if not kaldirilabilir:
        return list(secilen)

    n = len(kaldirilabilir)
    p = min(1.0, ortalama_kaldirma / max(n, 1))
    kaldir = {s for s in kaldirilabilir if rng.random() < p}
    if not kaldir:  # en az bir tane çıkar
        kaldir = {rng.choice(kaldirilabilir)}

    kalan_kume = [s for s in secilen if s not in kaldir]
    return _acgozlu_ort(u, baslangic=kalan_kume, rng=rng, tercih_disi=kaldir)


def duraklara_cevir(
    u: Uygunluk, secilen: list[str], azami_durak_yolcu: int | None = None
) -> dict[str, Durak]:
    """Seçilen aday kümesinden Durak nesneleri üretir; yolcuyu en yakına atar.

    `azami_durak_yolcu` — bir durakta en fazla kaç yolcu olabilir.

    Neden gerekli: yürüme eşiği gevşetildiğinde (ör. 1000 m) yoğun
    bölgelerde bir durakta EN BÜYÜK ARAÇ KAPASİTESİNDEN fazla kişi
    birikebiliyor. O durağa hiçbir araç sığmıyor ve model ÇÖZÜMSÜZ
    kalıyordu. ARTIK GEREKLİ DEĞİL: çözücü tarafında gerçek multistop var
    (bkz. solver.coz — kapasiteyi aşan durak aynı koordinatta parçalara
    bölünüp birden fazla araca dağıtılıyor). Bu yüzden varsayılan None:
    yolcu artık DAİMA en yakın durağına gidiyor, kapasite yüzünden daha
    uzağa yürütülmüyor.

    Parametre geriye dönük uyumluluk için korundu; verilirse eski
    davranış (taşanı bir sonraki durağa gönder) uygulanır.
    """
    kapasite = azami_durak_yolcu
    yuk: dict[str, int] = {a: 0 for a in secilen}
    atama: dict[str, str] = {}

    # yolcuları en yakın durağa olan mesafeye göre sırala — dar seçenekli
    # yolcular önce yerleşsin (aksi hâlde onlara yer kalmayabilir)
    def _secenekler(yk: str) -> list[tuple[float, str]]:
        return sorted((u.yurume[(a, yk)], a) for a in secilen if yk in u.kapsar[a])

    sirali = sorted(u.yolcu_kodlari, key=lambda yk: len(_secenekler(yk)))
    for yk in sirali:
        secenek = _secenekler(yk)
        if not secenek:
            atama[yk] = None
            continue
        yerlesti = False
        for _, aday in secenek:
            if kapasite is None or yuk[aday] < kapasite:
                atama[yk] = aday
                yuk[aday] += 1
                yerlesti = True
                break
        if not yerlesti:  # hepsi dolu — en yakına yine de koy
            atama[yk] = secenek[0][1]
            yuk[secenek[0][1]] += 1

    duraklar: dict[str, Durak] = {}
    for sira, aday in enumerate(sorted(set(atama.values())), start=1):
        kod = f"D{sira:03d}"
        duraklar[kod] = Durak(
            kod=kod,
            konum=u.konum[aday],
            yolcular=[yk for yk, ak in atama.items() if ak == aday],
        )
    return duraklar


# ──────────────────────────────────────────────────────────────────────────
def mevcut_duraklar(yolcular: list[Yolcu]) -> dict[str, Durak]:
    """Bugünkü durum: her yolcunun kendi noktası = ayrı bir durak."""
    return {
        f"M{i:03d}": Durak(kod=f"M{i:03d}", konum=y.mevcut_nokta, yolcular=[y.kod])
        for i, y in enumerate(yolcular, start=1)
    }


def azami_arac_kapasitesi() -> int:
    """FİİLEN FİLODA BULUNAN en büyük araç kapasitesi.

    ⚠️ Düzeltme (30.07.2026): Önceki sürüm `C.FILO` üzerinden okuyordu —
    ama o bir TİP KATALOĞU (16/27/46). Senaryo filosunda 46'lık otobüs yok
    (`C.FILO_ADET` = {MIN:17, MID:3}), en büyük araç 27 kişilik.

    Sonuç: sınır 46 sanılıyor, 28-46 kişilik duraklar üretiliyor ve bu
    duraklara HİÇBİR ARAÇ SIĞMIYOR → model çözümsüz kalıyor. Hata yalnızca
    yürüme eşiği gevşetildiğinde ortaya çıktığı için fark edilmemiş.

    Artık adet tanımıyla kesişim alınıyor.
    """
    mevcut = [t.kapasite for t in C.FILO if C.FILO_ADET.get(t.kod, 0) > 0]
    return max(mevcut, default=max((t.kapasite for t in C.FILO), default=10**6))


def birlestir(
    yolcular: list[Yolcu],
    maks_yurume_m: float | None = None,
    maks_ek_yurume_m: float | None = None,
    azami_durak_yolcu: int | None = None,
) -> dict[str, Durak]:
    """Tek geçişli birleştirme (geriye dönük uyumluluk için korunuyor).

    Döngülü sürüm için: `optimize.iteratif_coz`
    """
    u = uygunluk_matrisi(yolcular, maks_yurume_m, maks_ek_yurume_m)
    # Kapasite sınırı YOK: multistop çözücü tarafında hallediliyor, yolcu
    # en yakın durağına gidiyor (bkz. duraklara_cevir dokümantasyonu).
    return duraklara_cevir(u, kume_sec(u), azami_durak_yolcu=azami_durak_yolcu)


def birlestir_bilgili(
    yolcular: list[Yolcu],
    maks_yurume_m: float | None = None,
    maks_ek_yurume_m: float | None = None,
) -> tuple[dict[str, Durak], Uygunluk]:
    """`birlestir` ile aynı duraklar + onları üreten uygunluk bilgisi.

    Çağıran, eşiğin KİMLER İÇİN UYGULANAMADIĞINI raporlayabilsin diye:
    buluşma noktası aracın yanaşamadığı bölgede kalan çalışan, eşik ne olursa
    olsun en yakın izinli durağa yürür (`Uygunluk.yasak_istisnasi`). Bunu
    söylemeyen bir tablo "ek yürüme ≤ 150 m" satırında 414 m gösterir ve
    kendi başlığıyla çelişir.
    """
    u = uygunluk_matrisi(yolcular, maks_yurume_m, maks_ek_yurume_m)
    return duraklara_cevir(u, kume_sec(u)), u


def yurume_ozeti(yolcular: list[Yolcu], duraklar: dict[str, Durak]) -> dict:
    """Kaç kişinin yürümesi arttı / azaldı / değişmedi."""
    ev = {y.kod: y.ev for y in yolcular}
    mevcut = {y.kod: y.mevcut_yurume_m for y in yolcular}

    artan = azalan = ayni = 0
    farklar, yeni_mesafeler = [], []
    for d in duraklar.values():
        for yk in d.yolcular:
            yeni = mesafe_m(ev[yk], d.konum)
            fark = yeni - mevcut[yk]
            farklar.append(fark)
            yeni_mesafeler.append(yeni)
            if fark > 20:
                artan += 1
            elif fark < -20:
                azalan += 1
            else:
                ayni += 1

    n = max(len(farklar), 1)
    return {
        "yolcu_sayisi": len(farklar),
        "yurumesi_artan": artan,
        "yurumesi_azalan": azalan,
        "degismeyen": ayni,
        "artan_yuzde": round(100 * artan / n, 1),
        "ort_yeni_yurume_m": round(sum(yeni_mesafeler) / n, 1),
        "ort_mevcut_yurume_m": round(sum(mevcut.values()) / max(len(mevcut), 1), 1),
        "maks_ek_yurume_m": round(max(farklar) if farklar else 0, 1),
    }

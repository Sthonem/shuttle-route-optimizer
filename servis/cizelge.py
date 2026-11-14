"""Günlük araç çizelgeleme — KESİN minimum filo.

Neden gerekli:
    `kademeli.py` ve `rotasyon` komutları filo ihtiyacını YAKLAŞIK hesaplıyor:
    "değişim anında max(geliş, çıkış)". Ama gerçekte bir araç bütün gün
    boyunca bir sefer ZİNCİRİ yapıyor ve seferler birbiriyle yarışıyor.

    Örnek çelişki: kademeli analiz "06:45'te gelen araçlar 08:15 kademesini
    de toplar" diyor. Ama o araçların 12'si zaten 07:00'de gece vardiyasını
    eve götürüyor. Aynı araç ikisini birden yapamaz.

    Bu modül bütün günü tek seferde çözerek kesin cevabı veriyor.

Yöntem — minimum yol örtmesi (minimum path cover):
    Her araç-seferi bir "görev". İki görev arasına, biri bitince diğerine
    yetişilebiliyorsa ok çiziyoruz. Bu bir yönlü çevrimsiz çizge (DAG).
    Bütün görevleri kapsayan en az sayıda yol = minimum araç sayısı.

    König teoremi gereği:
        min_yol = görev_sayısı − maksimum_ikili_eşleme

    Bu KESİN bir sonuç — sezgisel değil. Polinom zamanda çözülüyor.

Uyumluluk kuralları (araç nerede biter, nerede başlar):
    geliş  → tesiste biter        çıkış → tesisten başlar   ✓ doğrudan
    çıkış  → semtte biter         geliş → semtte başlar     ✓ doğrudan
                                                              ("bırak-sonra-al")
    geliş  → tesiste biter        geliş → semtte başlar     + boş dönüş
    çıkış  → semtte biter         çıkış → tesisten başlar   + boş dönüş
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import config as C
from .model import Cozum


@dataclass
class Gorev:
    """Bir aracın tek bir seferi — çizelgenin atomu."""

    kod: str
    sefer: str
    yon: str  # "gelis" | "donus"
    bas_dk: int  # görev başlangıcı
    bit_dk: int  # görev bitişi
    kapasite: int
    yolcu: int

    @property
    def biter_tesiste(self) -> bool:
        return self.yon == "gelis"

    @property
    def baslar_tesiste(self) -> bool:
        return self.yon == "donus"


@dataclass
class Cizelge:
    gorevler: list[Gorev]
    zincirler: list[list[Gorev]]
    min_arac: int
    bos_donus_sayisi: int = 0
    toplam_bekleme_dk: int = 0
    aciklama: str = ""
    # Araç SAYISI her zaman kesindir (minimum yol örtmesi, araç tipi serbest).
    # Tip bileşimi ayrı bir sorudur: bu kadar araçla en az kaç büyük araç
    # gerekir? `tip_kesin` o en azın kanıtlanıp kanıtlanmadığını söyler.
    kesin: bool = True
    alt_sinir: int = 0
    tip_dagilimi: dict[int, int] = field(default_factory=dict)  # kapasite → araç
    tip_kesin: bool = True
    # Gereken büyük araç sayısı senaryonun filosundakini aşıyorsa açıklaması.
    bilesim_uyarisi: str = ""
    # Filodaki büyük araç sayısıyla gereken en az araç (yalnız aşım varsa;
    # filoya hiç sığmıyorsa ya da süre bittiyse None).
    bilesimle_arac: int | None = None


# Operasyon günü 04:00'te başlar. Bundan ÖNCEKİ saatler önceki günün
# devamıdır ve +24 saat kaydırılır.
#
# 🔴 NEDEN GEREKLİ (30.07.2026, Bursa 3-vardiya testi):
#    Üç vardiyalı tesiste 2. vardiya 00:10'da çıkıyor. Ham dakika ile
#    23:50'de biten bir görevden 00:10'da başlayana geçiş −1420 dakika
#    çıkıyor ve `_uyumlu` bunu REDDEDİYORDU. Sonuç: üçüncü vardiya
#    değişimi hiç zincirlenemiyor, filo 39 yerine 49 çıkıyordu.
#
#    Basitçe modulo eklemek YETMEZ: yol örtmesi algoritması görev
#    çizgesinin ÇEVRİMSİZ (DAG) olmasını varsayar. Sarma eklenirse
#    "a→b ve b→a" çevrimleri oluşabilir ve sonuç sessizce bozulur.
#    Doğru çözüm zamanı mutlak bir eksene taşımaktır.
GUN_BASI_DK = 4 * 60


def _gun_ekseni(dk: int) -> int:
    """Saati operasyon günü eksenine taşır (04:00 öncesi = ertesi gün)."""
    return dk + 24 * 60 if dk < GUN_BASI_DK else dk


def eszamanlilik(gorevler, adim: int = 5) -> dict:
    """Gün boyu eşzamanlı araç ihtiyacı — OPERASYON GÜNÜ ekseninde.

    Görevler 04:00'te başlayan bir gün ekseninde durur (04:00 öncesi
    ertesi gündür, +1440; bkz. cizelge._gun_ekseni). İlk sürüm profili
    00:00–24:00, grafiği sabit 04:00–21:00 penceresinde hesaplıyordu: gece
    ve şafak seferleri ne tepe hesabına ne grafiğe giriyordu. Profil artık
    görevlerin kapsadığı aralıkta hesaplanır; grafik de o aralığı gösterir.
    """
    if not gorevler:
        return {"tepe": 0, "tepe_an": 0, "bas": 4 * 60, "bit": 4 * 60, "adim": adim, "profil": []}
    bas = (min(g.bas_dk for g in gorevler) // 60) * 60
    bit = -(-max(g.bit_dk for g in gorevler) // 60) * 60
    sayac = [0] * (bit - bas)
    for g in gorevler:
        for t in range(g.bas_dk - bas, g.bit_dk - bas):
            sayac[t] += 1
    tepe = max(sayac)
    tepe_an = bas + sayac.index(tepe)
    return {
        "tepe": tepe,
        "tepe_an": tepe_an,
        "bas": bas,
        "bit": bit,
        "adim": adim,
        # her adımın EN YÜKSEK değeri: 5 dakikalık örneklemede kısa bir tepe
        # kaybolmasın
        "profil": [max(sayac[i : i + adim]) for i in range(0, len(sayac), adim)],
    }


def gorevleri_cikar(cozumler: dict[str, Cozum]) -> list[Gorev]:
    """Çözümlerden görev listesi üretir (operasyon günü ekseninde)."""
    gorevler: list[Gorev] = []
    for kod, c in cozumler.items():
        v = next(x for x in C.VARDIYALAR if x.kod == kod)
        for i, s in enumerate(c.seferler, start=1):
            bas = _gun_ekseni(s.kalkis_dk)
            bit = s.varis_dk if s.varis_dk >= s.kalkis_dk else s.varis_dk + 24 * 60
            bit = bas + (bit - s.kalkis_dk)  # süreyi koru, ekseni kaydır
            gorevler.append(
                Gorev(
                    kod=f"{kod}-{i:02d}",
                    sefer=kod,
                    yon=v.yon,
                    bas_dk=bas,
                    bit_dk=bit,
                    kapasite=s.kapasite,
                    yolcu=s.yolcu_sayisi,
                )
            )
    return sorted(gorevler, key=lambda g: g.bas_dk)


def _uyumlu(
    a: Gorev,
    b: Gorev,
    gecis_dk: int,
    bos_donus_dk: int,
    azami_bosluk_dk: int,
) -> bool:
    """a görevini yapan araç, ZAMAN ve YER bakımından b görevini de yapabilir mi?

    Araç tipi burada değil, zincir düzeyinde denetlenir (bkz.
    `min_arac_cizelgesi`). İlk sürüm `a.kapasite < b.yolcu` diye bağlantı
    düzeyinde bakıyordu: a'yı tek seferlik planda yapan aracın tipini, zinciri
    gerçekten çalıştıracak araç sanıyordu. 16 kişilik planlanmış bir sabah
    seferinden sonra 20 kişilik bir akşam seferine geçiş reddediliyor, oysa
    27 kişilik tek bir araç ikisini de yapabiliyordu; sonuç "kesin minimum"
    değildi.
    """
    # araç a'yı bitirdiğinde nerede? b'ye başlamak için nereye gitmeli?
    ayni_yer = a.biter_tesiste == b.baslar_tesiste
    ek = 0 if ayni_yer else bos_donus_dk
    if a.bit_dk + gecis_dk + ek > b.bas_dk:
        return False

    # ⭐ SAHİPLİK KISITI
    # Araçlar taşeronun ve gün içinde başka müşterilere de gidiyorsa,
    # uzun boşluklarda araç BİZDE DEĞİLDİR. "Sabah seferini yapan araç
    # 11 saat bekleyip akşam seferini de yapar" varsayımı yalnızca
    # araç bize ÖZEL ise geçerlidir.
    return b.bas_dk - a.bit_dk <= azami_bosluk_dk


def _filo_seviyeleri(filo: dict[int, int] | None) -> list[tuple[int, int]]:
    """(kapasite, adet), küçükten büyüğe. Verilmezse senaryonun filosundan."""
    if filo is None:
        filo = {}
        for t in C.FILO:
            adet = C.FILO_ADET.get(t.kod, 0)
            if adet > 0:
                filo[t.kapasite] = filo.get(t.kapasite, 0) + adet
    return sorted((k, n) for k, n in filo.items() if n > 0)


def _gereken_seviye(yolcu: int, seviyeler: list[tuple[int, int]]) -> int:
    """Bu yükü taşıyabilen en küçük kapasite seviyesinin indeksi; yoksa -1."""
    for i, (kap, _) in enumerate(seviyeler):
        if kap >= yolcu:
            return i
    return -1


def _zincir_seviyesi(z: list[Gorev], seviyeler: list[tuple[int, int]]) -> int:
    """Zincirin istediği en küçük kapasite seviyesi (en kalabalık görevine göre)."""
    return _gereken_seviye(max(g.yolcu for g in z), seviyeler)


def _buyuk_alt_siniri(gorevler: list[Gorev], seviyeler: list[tuple[int, int]], k: int) -> int:
    """k. seviye ve üstünü isteyen görevlerden AYNI ANDA süren en çok kaç tane var?

    Aynı anda süren iki görev aynı araçta olamaz; bu sayı o seviyeden
    gereken araç sayısının alt sınırıdır.
    """
    olaylar = []
    for g in gorevler:
        if _gereken_seviye(g.yolcu, seviyeler) >= k:
            olaylar += [(g.bas_dk, 1), (g.bit_dk, -1)]
    en, simdi = 0, 0
    for _, d in sorted(olaylar, key=lambda o: (o[0], o[1])):
        simdi += d
        en = max(en, simdi)
    return en


def _tipli_model(
    gorevler: list[Gorev],
    ardil: list[list[int]],
    seviyeler: list[tuple[int, int]],
    sure_sn: float,
    sabit_zincir: int | None = None,
    tavan: list[int] | None = None,
    ipucu: list[int] | None = None,
) -> tuple[str, list[int] | None, int | None]:
    """Araç tipli minimum yol örtmesi (CP-SAT).

    x[i,j] = 1: aynı araç i'den sonra j'yi yapar; her görevin en çok bir
    ardılı ve bir öncülü vardır, zincir sayısı = görev − Σx. Her görevin
    zincirine bir kapasite seviyesi verilir (yükünü taşıyabilen); bağlı
    görevler aynı seviyededir. c_k = k. seviye ve üstündeki zincir sayısı.

      sabit_zincir  zincir sayısı bu değere sabitlenir; amaç büyük araçları
                    en büyük tipten başlayarak sözlük sırasıyla azaltmaktır
      (verilmezse)  amaç önce zincir sayısı, sonra aynı sırayla büyük araçlar
      tavan         her k ≥ 1 için c_k ≤ tavan[k-1] (filodaki büyük araçlar)

    Dönüş: (durum, ardıl dizisi, zincir sayısı); durum "kesin" (en iyiliği
    kanıtlandı) | "bulundu" | "yetmiyor" (kısıtlar sağlanamaz, kanıtlı) |
    "bilinmiyor" (süre bitti, çözüm yok).
    """
    from ortools.sat.python import cp_model

    n, m = len(gorevler), len(seviyeler)
    model = cp_model.CpModel()
    x = {(i, j): model.NewBoolVar(f"x{i}_{j}") for i in range(n) for j in ardil[i]}
    gelen: list[list] = [[] for _ in range(n)]
    for (_i, j), v in x.items():
        gelen[j].append(v)
    for i in range(n):
        model.Add(sum(x[i, j] for j in ardil[i]) <= 1)
        model.Add(sum(gelen[i]) <= 1)
    if sabit_zincir is not None:
        model.Add(sum(x.values()) == n - sabit_zincir)
    if ipucu is not None:
        for (i, j), v in x.items():
            model.AddHint(v, 1 if ipucu[i] == j else 0)

    # y[i][l]: i'nin zinciri l. seviye araçla yapılır (yükünü taşıyan seviyeler)
    y = []
    for i, g in enumerate(gorevler):
        alt = _gereken_seviye(g.yolcu, seviyeler)
        if alt < 0:
            return "yetmiyor", None, None
        satir = [model.NewBoolVar(f"y{i}_{l}") if l >= alt else None for l in range(m)]
        model.AddExactlyOne([v for v in satir if v is not None])
        y.append(satir)
    for (i, j), v in x.items():
        for l in range(m):
            yi = y[i][l] if y[i][l] is not None else 0
            yj = y[j][l] if y[j][l] is not None else 0
            model.Add(yi == yj).OnlyEnforceIf(v)

    # u[i][k] ≥ (i zincir başı) ∧ (seviye_i ≥ k): zincir başı = 1 − Σ gelen
    c = []
    for k in range(1, m):
        terimler = []
        for i in range(n):
            ust = [y[i][l] for l in range(k, m) if y[i][l] is not None]
            if not ust:
                continue
            u = model.NewBoolVar(f"u{i}_{k}")
            model.Add(u >= sum(ust) - sum(gelen[i]))
            terimler.append(u)
        c.append(sum(terimler) if terimler else 0)
        if tavan is not None:
            model.Add(c[-1] <= tavan[k - 1])

    # Sözlük sırası: bir üst seviye araç, alttaki her sayıdan ağır basar.
    taban = n + 1
    tip_amaci = sum(c[k - 1] * taban ** (k - 1) for k in range(1, m))
    if sabit_zincir is None:
        model.Minimize((n - sum(x.values())) * taban**m + tip_amaci)
    else:
        model.Minimize(tip_amaci)

    cozucu = cp_model.CpSolver()
    cozucu.parameters.max_time_in_seconds = sure_sn
    cozucu.parameters.num_workers = 4
    durum = cozucu.Solve(model)
    if durum == cp_model.INFEASIBLE:
        return "yetmiyor", None, None
    if durum not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return "bilinmiyor", None, None
    sonraki = [-1] * n
    for (i, j), v in x.items():
        if cozucu.Value(v):
            sonraki[i] = j
    zincir = n - sum(1 for j in sonraki if j >= 0)
    return ("kesin" if durum == cp_model.OPTIMAL else "bulundu"), sonraki, zincir


def _tip_dagilimi(zincirler: list[list[Gorev]], seviyeler: list[tuple[int, int]]) -> dict[int, int]:
    """Her zincire yükünü taşıyan en küçük tipi ver; kapasite → araç sayısı."""
    dagilim: dict[int, int] = {}
    for z in zincirler:
        sev = _zincir_seviyesi(z, seviyeler)
        kap = seviyeler[sev][0] if sev >= 0 else max(g.yolcu for g in z)
        dagilim[kap] = dagilim.get(kap, 0) + 1
    return dict(sorted(dagilim.items()))


def _zincirleri_kur(gorevler: list[Gorev], sonraki: list[int]) -> tuple[list[list[Gorev]], int]:
    """Ardıl dizisinden zincirler ve boş dönüş sayısı."""
    n = len(gorevler)
    oncul = [False] * n
    for j in sonraki:
        if j >= 0:
            oncul[j] = True
    zincirler, bos_donus = [], 0
    for bas in (i for i in range(n) if not oncul[i]):
        zincir, i = [], bas
        while i != -1:
            if zincir and zincir[-1].biter_tesiste != gorevler[i].baslar_tesiste:
                bos_donus += 1
            zincir.append(gorevler[i])
            i = sonraki[i]
        zincirler.append(zincir)
    return zincirler, bos_donus


def min_arac_cizelgesi(
    gorevler: list[Gorev],
    gecis_dk: int = 10,
    bos_donus_dk: int = 20,
    kapasite_kontrol: bool = True,
    azami_bosluk_dk: int = 24 * 60,
    filo: dict[int, int] | None = None,
    tipli_sure_sn: float = 10.0,
) -> Cizelge:
    """KESİN minimum araç sayısı — minimum yol örtmesi — ve gereken tip bileşimi.

    1. Zaman/yer/sahiplik kuralıyla en az zincir: König teoremi,
           min_arac = görev_sayısı − maksimum_eşleme
       Araç tipi serbest seçilebildiğinde bu KESİN en azdır: her zincir,
       en kalabalık görevini taşıyan bir araçla yapılır.
    2. `kapasite_kontrol` açıksa bu sayıyla en az kaç BÜYÜK araç gerektiği
       hesaplanır (CP-SAT; aynı anda süren büyük görev sayısı alt sınırına
       zaten eşitse model kurulmaz). Sonuç, senaryonun filosundaki büyük araç
       sayısıyla kıyaslanır ve aşıyorsa açıkça yazılır.

    ⚠️ İlk sürüm tipi bağlantı düzeyinde denetliyordu (`a.kapasite <
    b.yolcu`): öncül seferi tek seferlik planda yapan aracın tipini, zinciri
    çalıştıracak araç sanıyordu. 27 kişilik tek bir aracın yapabileceği iki
    seferi iki araca bölüyor, "kesin" filoyu gereğinden büyük veriyordu.
    """
    n = len(gorevler)
    if n == 0:
        return Cizelge([], [], 0)

    # ardıl listesi (DAG kenarları)
    ardil: list[list[int]] = [[] for _ in range(n)]
    for i, a in enumerate(gorevler):
        for j, b in enumerate(gorevler):
            if i != j and _uyumlu(a, b, gecis_dk, bos_donus_dk, azami_bosluk_dk):
                ardil[i].append(j)

    # maksimum ikili eşleme (Kuhn — artırıcı yol)
    eslesen_sag = [-1] * n  # sağdaki j'yi hangi i tutuyor
    eslesen_sol = [-1] * n

    def artir(i: int, gorulen: list[bool]) -> bool:
        for j in ardil[i]:
            if gorulen[j]:
                continue
            gorulen[j] = True
            if eslesen_sag[j] == -1 or artir(eslesen_sag[j], gorulen):
                eslesen_sag[j] = i
                eslesen_sol[i] = j
                return True
        return False

    eslesme = 0
    for i in range(n):
        if artir(i, [False] * n):
            eslesme += 1
    min_arac = n - eslesme
    sonraki = eslesen_sol
    aciklama = f"{n} görev − {eslesme} eşleme = {min_arac} araç"

    tip_kesin, uyari, dagilim, bilesimle_arac = True, "", {}, None
    seviyeler = _filo_seviyeleri(filo) if kapasite_kontrol else []
    m = len(seviyeler)

    def seviye_sayimi(ardil_dizisi: list[int]) -> list[int]:
        """k = 1..m-1 için k. seviye ve üstünü isteyen zincir sayısı."""
        zz, _ = _zincirleri_kur(gorevler, ardil_dizisi)
        sev = [_zincir_seviyesi(z, seviyeler) for z in zz]
        return [sum(1 for v in sev if v >= k) for k in range(1, m)]

    tasinamaz = [g for g in gorevler if seviyeler and _gereken_seviye(g.yolcu, seviyeler) < 0]
    if tasinamaz:
        uyari = (
            f"{max(g.yolcu for g in tasinamaz)} kişilik bir seferi taşıyacak araç tipi filoda yok."
        )
    elif m >= 2:
        # 1) Bu araç sayısıyla en az büyük araç (en büyük tipten başlayarak).
        #    Her seviye kendi alt sınırındaysa (aynı anda süren o büyüklükteki
        #    görev sayısı) eşlemenin örtmesi zaten en iyidir; model kurulmaz.
        alt = [_buyuk_alt_siniri(gorevler, seviyeler, k) for k in range(1, m)]
        if seviye_sayimi(sonraki) != alt:
            durum, cozum, _ = _tipli_model(
                gorevler, ardil, seviyeler, tipli_sure_sn, sabit_zincir=min_arac, ipucu=sonraki
            )
            if cozum is not None:
                sonraki = cozum
            tip_kesin = durum == "kesin"
        # 2) Filodaki büyük araçlara sığıyor mu?
        var = [sum(adet for _, adet in seviyeler[k:]) for k in range(1, m)]
        istek = seviye_sayimi(sonraki)
        if any(a > b for a, b in zip(istek, var, strict=True)):
            # Aynı araç sayısıyla filoya sığan başka bir çizelge var mı?
            durum, cozum, _ = _tipli_model(
                gorevler, ardil, seviyeler, tipli_sure_sn, sabit_zincir=min_arac, tavan=var
            )
            if cozum is not None:
                sonraki, tip_kesin = cozum, False  # sığıyor; en az büyük araç iddiası yok
            else:
                k = next(k for k in range(m - 1) if istek[k] > var[k])
                kap = seviyeler[k + 1][0]
                if alt[k] > var[k]:
                    uyari = (
                        f"Filodaki {kap}+ kişilik araçlar yetmiyor: aynı anda {alt[k]} sefer "
                        f"bu büyüklükte araç istiyor, filoda {var[k]} var."
                    )
                else:
                    d3, _, n3 = _tipli_model(gorevler, ardil, seviyeler, tipli_sure_sn, tavan=var)
                    bilesimle_arac = n3 if d3 == "kesin" else None
                    if n3 is not None:
                        uyari = (
                            f"En az araçlı çizelge ({min_arac} araç) {istek[k]} adet {kap}+ "
                            f"kişilik araç istiyor; filoda {var[k]} var. Filodaki büyük "
                            f"araçlarla {'en az ' if d3 == 'kesin' else ''}{n3} araç gerekir "
                            "(fark küçük araçlarla kapanır)."
                        )
                    elif d3 == "yetmiyor":
                        uyari = (
                            f"Filodaki {kap}+ kişilik araçlar yetmiyor: bu büyüklükte araç "
                            f"isteyen seferler, kaç küçük araç eklenirse eklensin {var[k]} "
                            "araçla zincirlenemiyor."
                        )
                    else:
                        uyari = (
                            f"En az araçlı çizelge ({min_arac} araç) {istek[k]} adet {kap}+ "
                            f"kişilik araç istiyor; filoda {var[k]} var. Filodaki büyük "
                            "araçlarla çizelge süre sınırında kurulamadı."
                        )
    zincirler, bos_donus = _zincirleri_kur(gorevler, sonraki)
    if seviyeler and not tasinamaz:
        dagilim = _tip_dagilimi(zincirler, seviyeler)

    bekleme = sum(z[i + 1].bas_dk - z[i].bit_dk for z in zincirler for i in range(len(z) - 1))
    return Cizelge(
        gorevler=gorevler,
        zincirler=zincirler,
        min_arac=min_arac,
        bos_donus_sayisi=bos_donus,
        toplam_bekleme_dk=bekleme,
        aciklama=aciklama,
        kesin=True,
        alt_sinir=min_arac,
        tip_dagilimi=dagilim,
        tip_kesin=tip_kesin,
        bilesim_uyarisi=uyari,
        bilesimle_arac=bilesimle_arac,
    )

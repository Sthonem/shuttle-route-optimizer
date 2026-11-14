"""Analiz kütüğü — uygulamanın genişleme noktası.

╔══════════════════════════════════════════════════════════════════════════╗
║  BU DOSYA NEDEN VAR — STREAMLIT'TE ÖĞRENİLEN DERS                        ║
║                                                                          ║
║  Streamlit arayüzünde sekmeler bir listeye gömülüydü ve gövdeleri        ║
║  `sekme[0]`, `sekme[1]`… diye İNDEKSLE bağlanıyordu. Araya üç yeni       ║
║  sekme eklerken bütün indeksleri elle kaydırmak gerekti                  ║
║  (`sekme[2]`→`sekme[5]`, `sekme[3]`→`sekme[6]`, …). Bir tanesini         ║
║  kaçırsanız yanlış içerik yanlış sekmede çıkar ve HİÇBİR TEST bunu       ║
║  yakalamaz — çünkü kod çalışıyor, sadece yanlış yerde.                   ║
║                                                                          ║
║  Burada ekran = bu listeye eklenen BİR KAYIT. Sıra, menü, form alanları, ║
║  yönlendirme, iş kuyruğu bağlantısı hepsi kayıttan türer.                ║
║                                                                          ║
║  YENİ EKRAN EKLEMEK:                                                     ║
║    1. `web/cekirdek.py` içine `(istek, ilerleme) -> dict` fonksiyonu     ║
║    2. Buraya bir `Analiz(...)` kaydı                                     ║
║    3. `web/sablonlar/sonuc/<kod>.html` şablonu                           ║
║  Başka hiçbir dosyaya dokunulmaz — ne yönlendirme, ne menü, ne form.     ║
╚══════════════════════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import cekirdek as CK


# ── form alanı tanımı ─────────────────────────────────────────────────────
@dataclass(frozen=True)
class Alan:
    """Formda görünecek ek girdi. Şablon bunu kendisi çizer."""

    ad: str
    etiket: str
    tip: str = "sayi"  # sayi | metin | secim | coklu_sayi
    varsayilan: object = None
    secenekler: tuple = ()
    yardim: str = ""
    en_az: float | None = None  # tek değer için alt sınır (çoklu alanda her değer için)
    en_cok: float | None = None
    en_fazla: int = 5  # çoklu alanda en fazla kaç değer
    tam: bool = True  # sayı tam sayı mı olmalı
    # Varsayılan senaryoya bağlıysa: senaryo -> değer
    senaryodan: Callable | None = None

    def baslangic(self, sn=None):
        """Formda gösterilecek ve boş bırakılınca kullanılacak değer."""
        if self.senaryodan is not None and sn is not None:
            return self.senaryodan(sn)
        return self.varsayilan


# Menü grupları — tasarım "Akış" ile "Analizler"i ayırıyor.
# Akış: kurulum → sonuç → rota → plan → karşılaştırma (sıralı bir iş).
# Analizler: bağımsız sorular, sırası yok.
GRUP_AKIS = "Akış"
GRUP_ANALIZ = "Analizler"


@dataclass(frozen=True)
class Analiz:
    kod: str  # URL parçası ve şablon adı
    ad: str  # menüde görünen ad
    ikon: str  # emoji — yalnız geriye dönük uyumluluk
    ozet: str  # menü altı tek satır
    fn: Callable  # cekirdek'teki iş fonksiyonu
    sefer_gerekir: bool = True  # sefer seçici gösterilsin mi
    alanlar: tuple[Alan, ...] = ()
    uyari: str = ""  # ekranın başında kırmızı kutu
    sure_ipucu: str = ""  # ne kadar sürer beklentisi
    grup: str = GRUP_ANALIZ  # menüde hangi başlık altında
    cizim: str = "kutu"  # SVG ikon anahtarı (bkz. IKONLAR)
    # Bu ekran kaç çözüm koşar? (senaryo, ek alanlar) -> adet. İstek kabul
    # edilmeden önce toplam süre tahmini için kullanılır.
    cozum_adedi: Callable = lambda sn, ek: 2

    @property
    def sablon(self) -> str:
        return f"sonuc/{self.kod}.html"


# ── kayıtlı analizler ─────────────────────────────────────────────────────
# Sıra buradaki sıradır; menü de sonuç yönlendirmesi de bundan türer.
ANALIZLER: tuple[Analiz, ...] = (
    Analiz(
        kod="sefer",
        grup=GRUP_AKIS,
        cizim="pano",
        ad="Sefer çöz",
        ikon="🚌",
        ozet="Tek seferi optimize et, bugünküyle karşılaştır",
        fn=lambda istek, ilerleme: CK.sefer_coz(istek, ilerleme),
        sefer_gerekir=True,
        sure_ipucu="İki çözüm koşar; seçilen bütçenin ~2 katı sürer.",
    ),
    Analiz(
        kod="filo",
        grup=GRUP_AKIS,
        cizim="liste",
        ad="Günlük filo",
        ikon="📐",
        ozet="Tüm seferler + kesin minimum filo + sürücü ihtiyacı",
        fn=lambda istek, ilerleme: CK.gunluk_filo(istek, ilerleme),
        sefer_gerekir=False,
        cozum_adedi=lambda sn, ek: len(sn.seferler),
        sure_ipucu="Bütün seferleri çözer — en uzun süren ekran. Çözümler "
        "Kesin çizelge ve Sürücü ihtiyacı ekranlarıyla ortaktır.",
        uyari="Araç sahipliği varsayımı sonucu iki katına kadar değiştirir. "
        "Senaryodaki değer doğrulanmadan filo sayısı sunulmamalı.",
    ),
    Analiz(
        kod="karar",
        grup=GRUP_AKIS,
        cizim="karsi",
        ad="Karar tablosu",
        ikon="📊",
        ozet="Ek yürüme eşiği ↔ kazanç; seçim yönetimin",
        fn=lambda istek, ilerleme, esikler=None: CK.karar_tablosu(
            istek, esikler or [150, 300, 500], ilerleme
        ),
        sefer_gerekir=True,
        alanlar=(
            Alan(
                ad="esikler",
                etiket="Ek yürüme eşikleri (m)",
                tip="coklu_sayi",
                varsayilan="150 300 500",
                en_az=0,
                en_cok=800,
                en_fazla=5,
                yardim="Boşlukla ayırın (en fazla 5). Her eşik ayrı bir çözüm demektir.",
            ),
        ),
        cozum_adedi=lambda sn, ek: 1 + len(ek.get("esikler") or []),
        sure_ipucu="Eşik sayısı + 1 kadar çözüm koşar.",
    ),
    Analiz(
        kod="harita",
        grup=GRUP_AKIS,
        cizim="rota",
        ad="Harita",
        ikon="🗺️",
        ozet="Rotalar sokak haritası üzerinde",
        fn=lambda istek, ilerleme: CK.harita_coz(istek, ilerleme),
        sefer_gerekir=True,
        sure_ipucu="Sefer daha önce çözüldüyse yeniden çözülmez; yalnız yol geometrisi eklenir.",
    ),
    Analiz(
        kod="sure",
        grup=GRUP_ANALIZ,
        cizim="saat",
        ad="Süre tablosu",
        ikon="⏱️",
        ozet="Azami yolculuk süresi ↔ araç sayısı",
        fn=lambda istek, ilerleme, sureler=None: CK.sure_tablosu(
            istek, sureler or [60, 75, 90, 105], ilerleme
        ),
        sefer_gerekir=True,
        alanlar=(
            Alan(
                ad="sureler",
                etiket="Denenecek süre sınırları (dk)",
                tip="coklu_sayi",
                varsayilan="60 75 90 105",
                en_az=20,
                en_cok=240,
                en_fazla=5,
                yardim="Boşlukla ayırın (en fazla 5). Her sınır ayrı bir çözüm demektir.",
            ),
        ),
        cozum_adedi=lambda sn, ek: len(ek.get("sureler") or []),
        sure_ipucu="Sınır sayısı kadar çözüm koşar.",
        uyari="Süre sınırı her zaman bağlayıcı değildir. Bağlayıcı olan "
        "kapasiteyse sınırı gevşetmek araç kazandırmaz: çalışana bedel, "
        "işletmeye sıfır kazanç. Tablo hangisinin geçerli olduğunu "
        "hesaplanan sayılardan gösterir.",
    ),
    Analiz(
        kod="cizelge",
        grup=GRUP_AKIS,
        cizim="plan",
        ad="Kesin çizelge",
        ikon="🗓️",
        ozet="Minimum yol örtmesi + araç sahipliği duyarlılığı",
        fn=lambda istek, ilerleme, gecis=10, bos_donus=20, azami_bosluk=1440: CK.cizelge(
            istek, int(gecis), int(bos_donus), int(azami_bosluk), ilerleme
        ),
        sefer_gerekir=False,
        alanlar=(
            Alan(
                ad="gecis",
                etiket="Görevler arası geçiş payı (dk)",
                varsayilan=10,
                en_az=0,
                en_cok=120,
            ),
            Alan(
                ad="bos_donus",
                etiket="Konum değiştirme (boş sürüş, dk)",
                varsayilan=20,
                en_az=0,
                en_cok=180,
            ),
            Alan(
                ad="azami_bosluk",
                etiket="Araç bizi en fazla kaç dk bekler",
                varsayilan=1440,
                en_az=0,
                en_cok=1440,
                senaryodan=lambda sn: sn.etkin_azami_bosluk,
                yardim="Varsayılan senaryodan gelir. 1440 = araç gün boyu "
                "bize özel. Bu TEK parametre cevabı iki katına "
                "çıkarabilir; değiştirmek yeniden çözüm gerektirmez.",
            ),
        ),
        cozum_adedi=lambda sn, ek: len(sn.seferler),
        sure_ipucu="Bütün seferleri bir kez çözer; parametre değişince "
        "yalnız çizelge yeniden kurulur (anında).",
        uyari="Zincirleme adımı kesindir: verilen seferler için en az araç "
        "(minimum yol örtmesi) ve bu sayıyla en az kaç büyük araç gerektiği. "
        "Seferlerin rotaları ise sezgiseldir.",
    ),
    Analiz(
        kod="surucu",
        grup=GRUP_ANALIZ,
        cizim="kisi",
        ad="Sürücü ihtiyacı",
        ikon="🧑‍✈️",
        ozet="Araç zinciri ≠ sürücü vardiyası",
        fn=lambda istek, ilerleme, gunluk=540, kesintisiz=270, mola=45: CK.surucu_ihtiyaci(
            istek, int(gunluk), int(kesintisiz), int(mola), ilerleme
        ),
        sefer_gerekir=False,
        alanlar=(
            Alan(
                ad="gunluk",
                etiket="Azami günlük çalışma (dk)",
                varsayilan=540,
                en_az=60,
                en_cok=1440,
            ),
            Alan(
                ad="kesintisiz",
                etiket="Azami kesintisiz sürüş (dk)",
                varsayilan=270,
                en_az=30,
                en_cok=720,
            ),
            Alan(ad="mola", etiket="Zorunlu mola (dk)", varsayilan=45, en_az=0, en_cok=240),
        ),
        cozum_adedi=lambda sn, ek: len(sn.seferler),
        sure_ipucu="Bütün seferleri bir kez çözer; kural değişince yalnız "
        "zincirler yeniden bölünür (anında).",
        uyari="🔴 Buradaki süre sınırları VARSAYIMDIR, hukuki görüş DEĞİLDİR. "
        "Karayolu Taşıma Yönetmeliği ve İş Kanunu'ndaki süreler işin "
        "niteliğine ve sözleşmeye göre değişir; İSG/hukuk sorumlusu "
        "doğrulamalıdır.",
    ),
    Analiz(
        kod="dayaniklilik",
        grup=GRUP_ANALIZ,
        cizim="zar",
        ad="Dayanıklılık",
        ikon="🎲",
        ozet="'N araç yeter' değil, 'günlerin %X'inde yeter'",
        fn=lambda istek, ilerleme, devamsizlik=0.06, trafik_sapma=0.12, gun=2000: CK.dayaniklilik(
            istek, float(devamsizlik), float(trafik_sapma), int(gun), ilerleme
        ),
        sefer_gerekir=True,
        alanlar=(
            Alan(
                ad="devamsizlik",
                etiket="Devamsızlık oranı",
                varsayilan=0.06,
                en_az=0,
                en_cok=0.5,
                tam=False,
                yardim="⚠️ Varsayım — İK'dan alınmalı. 0–0,5 arası.",
            ),
            Alan(
                ad="trafik_sapma",
                etiket="Trafik sapması",
                varsayilan=0.12,
                en_az=0,
                en_cok=1,
                tam=False,
                yardim="⚠️ Varsayım — saha ölçümünden (GPS izleri) gelmeli.",
            ),
            Alan(ad="gun", etiket="Simüle edilecek gün", varsayilan=2000, en_az=100, en_cok=20000),
        ),
        sure_ipucu="Bir çözüm + Monte Carlo (simülasyon saniyeler sürer).",
        uyari="Sentetik seyahat modeliyle koşulursa süre riski SIFIR çıkar ve "
        "riski GİZLER. Bu analiz gerçek yol ağıyla koşulmalıdır.",
    ),
    Analiz(
        kod="kisit",
        grup=GRUP_ANALIZ,
        cizim="engel",
        ad="Saha kısıtları",
        ikon="🚧",
        ozet="Şoförün yerel bilgisi: yasak / saatli / zor bölgeler",
        fn=lambda istek, ilerleme: CK.saha_kisitlari(istek, ilerleme),
        sefer_gerekir=True,
        cozum_adedi=lambda sn, ek: 0,
        sure_ipucu="Çözüm koşmaz — yalnız durak seçimini iki kez ölçer, hızlıdır.",
        uyari="🔴 Senaryodaki bölgeler ÖRNEKTİR. Gerçeği sahada şoförden "
        "alınır. Yanlış kısıt, olmayan bir sorunu çözer.",
    ),
    Analiz(
        kod="kademeli",
        grup=GRUP_ANALIZ,
        cizim="kademe",
        ad="Kademeli varış",
        ikon="⏰",
        ozet="Farklı segmentleri farklı saatlerde getirmek",
        fn=lambda istek, ilerleme, kademeler=None, gecis=10: CK.kademeli(
            istek, kademeler or [60, 90, 120], int(gecis), ilerleme
        ),
        sefer_gerekir=True,
        alanlar=(
            Alan(
                ad="kademeler",
                etiket="İkinci kademenin gecikmesi (dk)",
                tip="coklu_sayi",
                varsayilan="60 90 120",
                en_az=0,
                en_cok=300,
                en_fazla=4,
                yardim="Boşlukla ayırın (en fazla 4).",
            ),
            Alan(
                ad="gecis", etiket="Devir için geçiş payı (dk)", varsayilan=10, en_az=0, en_cok=120
            ),
        ),
        cozum_adedi=lambda sn, ek: 2 * len(ek.get("kademeler") or []) + 1,
        sure_ipucu="Kademe sayısı × 2 + 1 çözüm koşar (tek dalga kıyası dahil) — uzun sürer.",
        uyari="Yaklaşık yöntemler bu kaldıraçtan büyük kazanç vaat edebilir. "
        "Burada her kaydırma ayrı çözülür ve devrin gerçekten "
        "kurulabildiği denetlenir; kazanç varsa da yoksa da hesaplanan "
        "sayılar söyler.",
    ),
    Analiz(
        kod="ortak",
        grup=GRUP_ANALIZ,
        cizim="dal",
        ad="Ortak seçim",
        ikon="🔀",
        ozet="Senaryo üretimi + sistem geneli ortak seçim (BiRD)",
        fn=lambda istek, ilerleme: CK.ortak_secim(istek, ilerleme),
        sefer_gerekir=False,
        cozum_adedi=lambda sn, ek: 3 * len(sn.seferler),
        sure_ipucu="Her sefer için üç senaryo üretir — EN UZUN ekran.",
        uyari="Filo tavanını TEK bağlayıcı sefer belirler. Bağlayıcı olmayan "
        "seferlerde araç kısmak hiçbir şey kazandırmaz — o araçlar "
        "yolculuk süresini kısaltmak için kullanılmalı.",
    ),
)

# ── SVG ikonlar ───────────────────────────────────────────────────────────
# Tasarım emoji değil ÇİZGİ İKON kullanıyor: emoji platforma göre değişiyor
# ve menüde hizasız duruyordu. Tek stroke ağırlığı (1.8) bütün ikonlarda.
IKONLAR: dict[str, str] = {
    "kurulum": '<path d="M4 6h16M4 12h10M4 18h6"/><circle cx="18" cy="12" r="2"/>',
    "pano": '<path d="M4 19V5"/><path d="M4 19h16"/><path d="M7 15l4-5 3 3 4-6"/>',
    "liste": '<path d="M4 7h9M4 12h13M4 17h6"/>',
    "rota": '<circle cx="6" cy="6" r="2.2"/><circle cx="18" cy="18" r="2.2"/>'
    '<path d="M8 7c4 1 2 6 6 8"/>',
    "plan": '<rect x="3" y="6" width="9" height="4" rx="1"/>'
    '<rect x="8" y="14" width="12" height="4" rx="1"/>',
    "karsi": '<rect x="4" y="9" width="6" height="10" rx="1"/>'
    '<rect x="14" y="5" width="6" height="14" rx="1"/>',
    "saat": '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>',
    "kisi": '<circle cx="12" cy="8" r="3.2"/><path d="M5 20a7 7 0 0 1 14 0"/>',
    "zar": '<rect x="4" y="4" width="16" height="16" rx="3"/>'
    '<circle cx="9" cy="9" r="1.1"/><circle cx="15" cy="15" r="1.1"/>'
    '<circle cx="15" cy="9" r="1.1"/><circle cx="9" cy="15" r="1.1"/>',
    "engel": '<path d="M4 8h16v8H4z"/><path d="M4 8l16 8M20 8L4 16"/>',
    "kademe": '<path d="M4 18h5v-5h5V8h6"/>',
    "dal": '<circle cx="6" cy="12" r="2.2"/><circle cx="18" cy="6" r="2.2"/>'
    '<circle cx="18" cy="18" r="2.2"/><path d="M8 11l8-4M8 13l8 4"/>',
    "kutu": '<rect x="4" y="4" width="16" height="16" rx="3"/>',
}


def ikon(cizim: str, boyut: int = 15) -> str:
    """Menü ikonu — tek stroke ağırlığı, currentColor."""
    ic = IKONLAR.get(cizim, IKONLAR["kutu"])
    return (
        f'<svg width="{boyut}" height="{boyut}" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
        f'stroke-linejoin="round" aria-hidden="true">{ic}</svg>'
    )


def gruplu() -> list[tuple[str, list[Analiz]]]:
    """Menüyü tasarımdaki gibi gruplayarak verir."""
    out: dict[str, list[Analiz]] = {}
    for a in ANALIZLER:
        out.setdefault(a.grup, []).append(a)
    sira = [GRUP_AKIS, GRUP_ANALIZ]
    return [(g, out[g]) for g in sira if g in out] + [
        (g, v) for g, v in out.items() if g not in sira
    ]


KUTUK: dict[str, Analiz] = {a.kod: a for a in ANALIZLER}


def al(kod: str) -> Analiz | None:
    return KUTUK.get(kod)


def is_imzasi(analiz: Analiz, istek, ekstra: dict) -> str:
    """İşin kimliği: aynı ekran + aynı girdi + aynı veri = aynı iş.

    Veri damgası imzaya girer; senaryo ya da veri dosyası değişirse eski
    sonuç yeni istek için kullanılmaz.
    """
    return istek.imza(f"{analiz.kod}:{sorted(ekstra.items())}:{CK.veri_damgasi(istek.senaryo)}")


def alanlari_coz(analiz: Analiz, form: dict, sn=None) -> dict:
    """Form değerlerini analiz fonksiyonunun beklediği tipe çevirir ve SINIRLAR.

    Ekran başına elle ayrıştırma yazmamak için: alan tanımı tipi
    biliyorsa dönüşümü de o bilir.

    Okunamayan değer varsayılana düşer (yanlış yazılmış bir sayı hesabı
    durdurmasın). Sınır dışı değer ve fazla uzun liste ise REDDEDİLİR
    (`CK.GecersizGirdi`): `esikler` alanına 2.000 sayı yazan biri 2.000
    çözüm başlatabiliyor, `gun=1e9` belleği tüketebiliyordu.
    """
    out: dict = {}
    for alan in analiz.alanlar:
        ham = form.get(alan.ad)
        varsayilan = alan.baslangic(sn)
        if ham is None or ham == "":
            ham = varsayilan
        if alan.tip == "coklu_sayi":
            try:
                degerler = [int(x) for x in str(ham).replace(",", " ").split()]
            except ValueError:
                degerler = [int(x) for x in str(varsayilan).split()]
            if not degerler:
                degerler = [int(x) for x in str(varsayilan).split()]
            if len(degerler) > alan.en_fazla:
                raise CK.GecersizGirdi(
                    f"'{alan.etiket}': en fazla {alan.en_fazla} değer girilebilir"
                )
            for d in degerler:
                _sinir_denetle(alan, d)
            out[alan.ad] = degerler
        elif alan.tip == "sayi":
            try:
                deger = float(ham)
            except (TypeError, ValueError):
                deger = float(varsayilan)
            if deger != deger or deger in (float("inf"), float("-inf")):
                raise CK.GecersizGirdi(f"'{alan.etiket}': geçerli bir sayı girin")
            _sinir_denetle(alan, deger)
            out[alan.ad] = int(round(deger)) if alan.tam else deger
        else:
            out[alan.ad] = ham
    return out


def _sinir_denetle(alan: Alan, deger: float) -> None:
    if (
        alan.en_az is not None
        and deger < alan.en_az
        or alan.en_cok is not None
        and deger > alan.en_cok
    ):
        aralik = (
            f"{alan.en_az:g}–{alan.en_cok:g}"
            if alan.en_az is not None and alan.en_cok is not None
            else (f"en az {alan.en_az:g}" if alan.en_az is not None else f"en çok {alan.en_cok:g}")
        )
        raise CK.GecersizGirdi(f"'{alan.etiket}': {aralik} aralığında olmalı")

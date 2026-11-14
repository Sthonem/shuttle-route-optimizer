"""Plan üretimi, kaydı ve şoför föyü.

╔══════════════════════════════════════════════════════════════════════════╗
║  NEDEN BU MODÜL VAR — "YÖNETİM" İDDİASINI KARŞILAYAN PARÇA               ║
║                                                                          ║
║  Sistem bugüne kadar her şeyi hesaplayıp EKRANDA gösteriyordu; hiçbir    ║
║  şey saklanmıyordu. Çözümler süreç içi iş kuyruğunda duruyor, sunucu     ║
║  yeniden başlayınca siliniyordu. Hangi çalışanın hangi araca bindiği     ║
║  (`Cozum.yolcu_atama`) HESAPLANIYOR ama hiçbir yere yazılmıyordu.        ║
║                                                                          ║
║  Oysa bu tür operasyonlar çoğunlukla kâğıt ve sözlü iletişimle yürür.    ║
║  Kâğıdın yerini alacak şey tam olarak BASILABİLİR BİR PLAN; o olmadan    ║
║  sistem "görünürlük aracı" olarak kalır, yönetim aracı olmaz.            ║
║                                                                          ║
║  Bu modül üç şey ekliyor:                                                ║
║    1. Planın diske YAZILMASI (tarih + sürüm ile, geri okunabilir)        ║
║    2. Tablo programlarına açılabilir CSV çıktıları                       ║
║    3. Şoförün eline verilecek YAZDIRILABİLİR föy                         ║
╚══════════════════════════════════════════════════════════════════════════╝

⚠️ KVKK: Şoför föyü yalnızca durak kodu, saat ve KİŞİ SAYISI içerir; çalışan
   kimliği taşımaz. Çalışan-durak eşleşmesi ayrı bir dosyada tutulur ve
   föyle birlikte dağıtılmaz.
"""

from __future__ import annotations

import csv
import html
import json
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from . import config as C
from .geo import duraklama_sn
from .model import Cozum, Yolcu


# ── veri yapıları ─────────────────────────────────────────────────────────
@dataclass
class DurakSatiri:
    sira: int
    durak: str
    saat: str
    kisi: int
    enlem: float
    boylam: float


@dataclass
class RotaSatiri:
    arac: str
    tip: str
    kapasite: int
    yolcu: int
    km: float
    sure_dk: float
    kalkis: str
    varis: str
    doluluk: int
    duraklar: list[DurakSatiri] = field(default_factory=list)


@dataclass
class Plan:
    kod: str
    uretim: str
    senaryo: str
    senaryo_baslik: str
    sefer: str
    sefer_ad: str
    yon: str
    parametreler: dict
    ozet: dict
    rotalar: list[RotaSatiri] = field(default_factory=list)
    atamalar: list[dict] = field(default_factory=list)

    @property
    def dizin_adi(self) -> str:
        gun = self.uretim[:10].replace("-", "")
        return f"{gun}_{self.senaryo}_{self.sefer}_{self.kod}"


def _saat(dk: float) -> str:
    dk = int(round(dk))
    return f"{dk // 60 % 24:02d}:{dk % 60:02d}"


# ── plan üretimi ──────────────────────────────────────────────────────────
def olustur(
    cozum: Cozum,
    yolcular: list[Yolcu],
    seyahat,
    parametreler: dict | None = None,
    senaryo: str = "",
    senaryo_baslik: str = "",
) -> Plan:
    """Çözümü, saklanabilir ve basılabilir bir PLANA dönüştürür.

    Durak saatleri burada hesaplanır: çözüm nesnesi yalnızca sefer başlangıç
    ve bitişini tutuyor, durak bazlı saat yok. Föyün işe yaraması için
    şoförün her durağa kaçta uğrayacağı gerekiyor.
    """
    v = next((x for x in C.VARDIYALAR if x.kod == cozum.vardiya), None)
    arac_of_durak: dict[str, str] = {}

    rotalar: list[RotaSatiri] = []
    for s in sorted(cozum.seferler, key=lambda x: x.kalkis_dk):
        duraklar = [cozum.duraklar[k] for k in s.durak_kodlari]
        for k in s.durak_kodlari:
            arac_of_durak[k] = s.arac_kod

        # nokta dizisi: gelişte duraklar → tesis, dönüşte tesis → duraklar
        noktalar = [d.konum for d in duraklar]
        dizi = (
            (noktalar + [C.TESIS_KONUM]) if cozum.yon == "gelis" else ([C.TESIS_KONUM] + noktalar)
        )
        try:
            sure_m, _ = seyahat.matris(dizi, v.saat_dk if v else 8 * 60)
        except Exception:
            sure_m = None

        satirlar: list[DurakSatiri] = []
        t = float(s.kalkis_dk)

        # Her duraktaki duraklama (dk). Aynı durağın bir önceki parçasından
        # gelindiyse sabit yanaşma kaybı yeniden ödenmez (çözücüyle aynı).
        bekleme = [
            (
                duraklama_sn(d.yolcu_sayisi)
                - (
                    C.KISITLAR.durak_sabit_sn
                    if i > 0 and cozum.ana(s.durak_kodlari[i]) == cozum.ana(s.durak_kodlari[i - 1])
                    else 0
                )
            )
            / 60.0
            for i, d in enumerate(duraklar)
        ]

        if cozum.yon == "gelis":
            for i, d in enumerate(duraklar):
                satirlar.append(
                    DurakSatiri(
                        i + 1,
                        d.kod,
                        _saat(t),
                        d.yolcu_sayisi,
                        round(d.konum[0], 6),
                        round(d.konum[1], 6),
                    )
                )
                t += bekleme[i]
                if sure_m is not None and i + 1 < len(dizi):
                    t += sure_m[i][i + 1] / 60.0
        else:
            for i, d in enumerate(duraklar):
                if sure_m is not None:
                    t += sure_m[i][i + 1] / 60.0
                satirlar.append(
                    DurakSatiri(
                        i + 1,
                        d.kod,
                        _saat(t),
                        d.yolcu_sayisi,
                        round(d.konum[0], 6),
                        round(d.konum[1], 6),
                    )
                )
                t += bekleme[i]

        rotalar.append(
            RotaSatiri(
                arac=s.arac_kod,
                tip=s.arac_tipi,
                kapasite=s.kapasite,
                yolcu=s.yolcu_sayisi,
                km=round(s.mesafe_km, 1),
                sure_dk=round(s.sure_dk, 1),
                kalkis=_saat(s.kalkis_dk),
                varis=_saat(s.varis_dk),
                doluluk=round(100 * s.yolcu_sayisi / max(s.kapasite, 1)),
                duraklar=satirlar,
            )
        )

    atamalar = [
        {
            "yolcu": yk,
            "durak": dk,
            "arac": arac_of_durak.get(dk, ""),
            "yurume_m": round(yur),
            "arac_dk": round(sure, 1),
        }
        for yk, (dk, yur, sure) in sorted(cozum.yolcu_atama.items())
    ]

    return Plan(
        kod=uuid.uuid4().hex[:8],
        uretim=datetime.now().isoformat(timespec="seconds"),
        senaryo=senaryo,
        senaryo_baslik=senaryo_baslik,
        sefer=cozum.vardiya,
        sefer_ad=(v.ad if v else cozum.vardiya),
        yon=cozum.yon,
        parametreler=parametreler or {},
        ozet={
            "arac": len(rotalar),
            "durak": cozum.gercek_durak_sayisi,
            "yolcu": sum(r.yolcu for r in rotalar),
            "km": round(sum(r.km for r in rotalar), 1),
            "maks_sure_dk": round(max((r.sure_dk for r in rotalar), default=0), 1),
        },
        rotalar=rotalar,
        atamalar=atamalar,
    )


# ── kayıt ve okuma ────────────────────────────────────────────────────────
def kaydet(plan: Plan, kok: Path) -> Path:
    """Planı diske yazar: JSON + üç CSV + yazdırılabilir föy.

    Klasör adı tarih ve senaryo içerir; böylece "1 Eylül'den geçerli plan"
    diye saklanabilir ve geriye dönük karşılaştırılabilir.
    """
    dizin = kok / plan.dizin_adi
    dizin.mkdir(parents=True, exist_ok=True)

    (dizin / "plan.json").write_text(
        json.dumps(asdict(plan), ensure_ascii=False, indent=1), encoding="utf-8"
    )

    with (dizin / "rotalar.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(
            [
                "arac",
                "tip",
                "kapasite",
                "yolcu",
                "doluluk_%",
                "durak",
                "km",
                "sure_dk",
                "kalkis",
                "varis",
            ]
        )
        for r in plan.rotalar:
            w.writerow(
                [
                    r.arac,
                    r.tip,
                    r.kapasite,
                    r.yolcu,
                    r.doluluk,
                    len(r.duraklar),
                    r.km,
                    r.sure_dk,
                    r.kalkis,
                    r.varis,
                ]
            )

    with (dizin / "duraklar.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["arac", "sira", "durak", "saat", "kisi", "enlem", "boylam"])
        for r in plan.rotalar:
            for d in r.duraklar:
                w.writerow([r.arac, d.sira, d.durak, d.saat, d.kisi, d.enlem, d.boylam])

    # ⚠️ Bu dosya şoförle PAYLAŞILMAZ — çalışan-durak eşleşmesi içerir.
    with (dizin / "atamalar.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["yolcu", "durak", "arac", "yurume_m", "arac_dk"])
        for a in plan.atamalar:
            w.writerow([a["yolcu"], a["durak"], a["arac"], a["yurume_m"], a["arac_dk"]])

    (dizin / "foy.html").write_text(foy_html(plan), encoding="utf-8")
    return dizin


def sozlukten(d: dict) -> Plan:
    """`asdict(plan)` ile üretilmiş sözlükten Plan nesnesini geri kurar."""
    d = dict(d)
    d["rotalar"] = [
        RotaSatiri(**{**r, "duraklar": [DurakSatiri(**x) for x in r["duraklar"]]})
        for r in d["rotalar"]
    ]
    return Plan(**d)


def yukle(dizin: Path) -> Plan:
    return sozlukten(json.loads((dizin / "plan.json").read_text(encoding="utf-8")))


DIZIN_KALIBI = re.compile(r"\d{8}_[A-Za-z0-9_-]+")
DOSYALAR = ("foy.html", "duraklar.csv", "rotalar.csv", "atamalar.csv", "plan.json")


def buda(kok: Path, azami: int) -> int:
    """En yeni `azami` planı tutar, eskilerini siler; silinen sayıyı döner.

    Herkese açık bir kurulumda "planı kaydet" düğmesine her basış diske beş
    dosya yazar; sınır olmadan disk dolana kadar büyür. Yalnızca bu modülün
    yazdığı klasörlere (adı kalıba uyan ve içinde plan.json olan) dokunulur.
    """
    if not kok.exists():
        return 0
    planlar = sorted(
        (
            d
            for d in kok.iterdir()
            if d.is_dir() and DIZIN_KALIBI.fullmatch(d.name) and (d / "plan.json").exists()
        ),
        key=lambda d: (d / "plan.json").stat().st_mtime,
        reverse=True,
    )
    silinen = 0
    for dizin in planlar[max(azami, 0) :]:
        for ad in DOSYALAR:
            (dizin / ad).unlink(missing_ok=True)
        try:
            dizin.rmdir()
            silinen += 1
        except OSError:
            pass  # içinde başka dosya var; dokunma
    return silinen


def listele(kok: Path) -> list[dict]:
    """Kayıtlı planların özetleri — yeniden eskiye."""
    if not kok.exists():
        return []
    out = []
    for dizin in kok.iterdir():
        yol = dizin / "plan.json"
        if not DIZIN_KALIBI.fullmatch(dizin.name) or not yol.is_file():
            continue
        try:
            d = json.loads(yol.read_text(encoding="utf-8"))
            out.append(
                {
                    "kod": d["kod"],
                    "dizin": dizin.name,
                    "uretim": d["uretim"],
                    "senaryo": d["senaryo"],
                    "sefer": d["sefer"],
                    "sefer_ad": d.get("sefer_ad", ""),
                    "ozet": d.get("ozet", {}),
                }
            )
        except Exception:
            continue  # bozuk kayıt listeyi düşürmesin
    # Klasör adı tarihle başlar ama saat içermez; aynı gün içinde de
    # yeniden eskiye sıralansın diye üretim zamanına göre sıralanır.
    out.sort(key=lambda p: p["uretim"], reverse=True)
    return out


# ── şoför föyü ────────────────────────────────────────────────────────────
def foy_html(plan: Plan) -> str:
    """Yazdırılabilir şoför föyü — araç başına bir sayfa.

    Kâğıdın yerini alacak çıktı budur. Bilerek sade: dış bağımlılık yok,
    siyah-beyaz yazıcıda okunur, her araç ayrı sayfaya düşer.
    """
    e = html.escape
    p = plan
    bloklar = []
    for r in p.rotalar:
        satirlar = "".join(
            f"<tr><td class='s'>{d.sira}</td><td class='k'>{e(d.durak)}</td>"
            f"<td class='t'>{e(d.saat)}</td><td class='s'>{d.kisi}</td>"
            f"<td class='n'></td></tr>"
            for d in r.duraklar
        )
        yon = "Duraklardan tesise" if p.yon == "gelis" else "Tesisten duraklara"
        bloklar.append(f"""
<section class="arac">
  <header>
    <div>
      <h1>{e(r.arac)}</h1>
      <div class="alt">{e(p.sefer_ad)} · {yon}</div>
    </div>
    <table class="ust">
      <tr><th>Tarih</th><td>{e(p.uretim[:10])}</td>
          <th>Plan</th><td class="k">{e(p.kod)}</td></tr>
      <tr><th>Araç tipi</th><td>{e(r.tip)} · {r.kapasite} koltuk</td>
          <th>Yolcu</th><td>{r.yolcu} kişi (%{r.doluluk})</td></tr>
      <tr><th>Kalkış</th><td>{e(r.kalkis)}</td>
          <th>Varış</th><td>{e(r.varis)}</td></tr>
      <tr><th>Mesafe</th><td>{r.km} km</td>
          <th>Süre</th><td>{r.sure_dk:.0f} dk</td></tr>
    </table>
  </header>

  <table class="duraklar">
    <thead><tr><th>#</th><th>Durak</th><th>Saat</th><th>Kişi</th>
      <th>İmza / not</th></tr></thead>
    <tbody>{satirlar}</tbody>
  </table>

  <footer>
    <div class="imza"><span>Şoför adı, imza</span></div>
    <div class="imza"><span>Sorumlu, imza</span></div>
  </footer>
</section>""")

    return f"""<!doctype html>
<html lang="tr"><head><meta charset="utf-8">
<title>Şoför föyü — {e(p.sefer_ad)} — {e(p.uretim[:10])}</title>
<style>
  @page {{ size: A4; margin: 16mm 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: "Times New Roman", Georgia, serif; font-size: 11pt;
         color: #000; margin: 0; }}
  .arac {{ page-break-after: always; padding-bottom: 8mm; }}
  .arac:last-child {{ page-break-after: auto; }}
  header {{ display: flex; justify-content: space-between; align-items: flex-start;
            gap: 10mm; border-bottom: 2px solid #000; padding-bottom: 3mm;
            margin-bottom: 4mm; }}
  h1 {{ margin: 0; font-size: 20pt; letter-spacing: .5pt; }}
  .alt {{ font-size: 10pt; margin-top: 1mm; }}
  table.ust {{ border-collapse: collapse; font-size: 9.5pt; }}
  table.ust th {{ text-align: left; padding: .5mm 3mm .5mm 0; font-weight: 700; }}
  table.ust td {{ padding: .5mm 6mm .5mm 0; }}
  table.duraklar {{ width: 100%; border-collapse: collapse; font-size: 11pt; }}
  table.duraklar th {{ border-bottom: 1.5px solid #000; text-align: left;
                       padding: 2mm 2mm; font-size: 9.5pt;
                       text-transform: uppercase; letter-spacing: .4pt; }}
  table.duraklar td {{ border-bottom: 1px solid #999; padding: 3mm 2mm; }}
  td.s {{ width: 12mm; text-align: center; }}
  td.k {{ font-family: "Courier New", monospace; font-weight: 700; }}
  td.t {{ width: 22mm; font-weight: 700; }}
  td.n {{ width: 55mm; }}
  footer {{ display: flex; gap: 20mm; margin-top: 10mm; }}
  .imza {{ flex: 1; border-top: 1px solid #000; padding-top: 1.5mm;
           font-size: 9pt; }}
  .not {{ margin-top: 6mm; font-size: 8.5pt; border-top: 1px dashed #999;
          padding-top: 2mm; }}
  @media screen {{ body {{ max-width: 190mm; margin: 12mm auto;
                          padding: 0 6mm; }} }}
</style></head>
<body>
{"".join(bloklar)}
<div class="not">
  Bu föy <strong>{e(p.uretim[:16].replace("T", " "))}</strong> tarihinde
  <strong>{e(p.kod)}</strong> kodlu plandan üretilmiştir. Föyde çalışan
  kimlik bilgisi bulunmaz; yalnızca durak kodu, saat ve kişi sayısı yer alır.
  Saatler modelden hesaplanmış tahminî değerlerdir.
</div>
</body></html>"""

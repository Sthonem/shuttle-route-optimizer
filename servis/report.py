"""Konsol tabloları, rota kartları ve harita çıktısı."""

from __future__ import annotations

from pathlib import Path

from . import config as C
from .kpi import KPI, karsilastir
from .model import Cozum, Yolcu

# Kategorik palet — dataviz becerisinin doğrulanmış referans sırası.
# ⚠️ SIRA SABİTTİR ve renk körlüğü güvenliğinin mekanizmasıdır, süs değil:
# `validate_palette.js` bu sırayı uygulamanın açık ve koyu yüzeylerine karşı
# doğruladı. Eski palet 16 rastgele renkti ve hiç denetlenmemişti.
#
# 8'den fazla rota olursa renk tekrar eder; kimliği taşıyan asıl kanal
# LEJANT ve araç kodudur (doğrudan etiket), renk yalnız destek.
RENKLER = [
    "#2a78d6",
    "#eb6834",
    "#1baf7a",
    "#eda100",
    "#e87ba4",
    "#008300",
    "#4a3aa7",
    "#e34948",
]


def _saat(dk: int) -> str:
    dk = int(dk) % (24 * 60)
    return f"{dk // 60:02d}:{dk % 60:02d}"


def tablo(basliklar: list[str], satirlar: list[list[str]]) -> str:
    genis = [len(b) for b in basliklar]
    for s in satirlar:
        for i, h in enumerate(s):
            genis[i] = max(genis[i], len(str(h)))
    ayrac = "─┼─".join("─" * g for g in genis)
    out = [" │ ".join(b.ljust(genis[i]) for i, b in enumerate(basliklar)), ayrac]
    for s in satirlar:
        out.append(" │ ".join(str(h).ljust(genis[i]) for i, h in enumerate(s)))
    return "\n".join(out)


def kpi_tablosu(k: KPI) -> str:
    satirlar = [
        ["Yolcu", f"{k.yolcu_sayisi}"],
        ["Araç", f"{k.arac_sayisi}"],
        ["Durak", f"{k.durak_sayisi}"],
        ["Toplam mesafe", f"{k.toplam_km:.1f} km"],
        ["Toplam araç-dakika", f"{k.toplam_arac_dk:.0f} dk"],
        ["Ort. yolculuk", f"{k.ort_yolculuk_dk:.1f} dk"],
        ["Maks. yolculuk", f"{k.maks_yolculuk_dk:.1f} dk"],
        ["Ort. doluluk", f"%{k.ort_doluluk_yuzde:.1f}"],
        ["Ort. yürüme", f"{k.ort_yurume_m:.0f} m"],
        ["En erken kalkış", k.en_erken_kalkis],
        ["Günlük maliyet", f"{k.gunluk_maliyet_tl:,.0f} TL".replace(",", ".")],
        ["Yıllık maliyet", f"{k.yillik_maliyet_tl:,.0f} TL".replace(",", ".")],
    ]
    return tablo(["Ölçüt", k.etiket], satirlar)


def karsilastirma_tablosu(once: KPI, sonra: KPI) -> str:
    rows = karsilastir(once, sonra)
    satirlar = [
        [
            r["Ölçüt"],
            r["Mevcut"],
            r["Optimize"],
            r["Fark"],
            r["%"],
            "✓"
            if r["iyilesme"]
            else ("—" if r["Fark"].startswith("+0") or r["Fark"].startswith("-0") else "▲"),
        ]
        for r in rows
    ]
    return tablo(["Ölçüt", "Mevcut", "Optimize", "Fark", "%", ""], satirlar)


def yurume_tablosu(etki: dict) -> str:
    satirlar = [
        ["Yürümesi azalan", f"{etki['azalan']}", f"%{etki['azalan_yuzde']}"],
        ["Değişmeyen", f"{etki['ayni']}", f"%{etki['ayni_yuzde']}"],
        ["Yürümesi ARTAN", f"{etki['artan']}", f"%{etki['artan_yuzde']}"],
        ["En çok ek yürüme", f"{etki['maks_ek_m']:.0f} m", ""],
        ["Ortalama ek yürüme", f"{etki['ort_ek_m']:.0f} m", ""],
    ]
    return tablo(["Çalışan etkisi", "Kişi", "Oran"], satirlar)


def rota_kartlari(cozum: Cozum) -> str:
    v = next(x for x in C.VARDIYALAR if x.kod == cozum.vardiya)
    parcalar = [f"### {v.ad}  ({'toplama' if cozum.yon == 'gelis' else 'dağıtım'})", ""]
    for s in sorted(cozum.seferler, key=lambda x: x.kalkis_dk):
        parcalar.append(
            f"**{s.arac_kod}** ({s.arac_tipi}, {s.kapasite} koltuk) — "
            f"{s.yolcu_sayisi} yolcu, doluluk %{100 * s.yolcu_sayisi / s.kapasite:.0f}"
        )
        parcalar.append(
            f"  Kalkış {_saat(s.kalkis_dk)} → Varış {_saat(s.varis_dk)}  "
            f"| {s.sure_dk:.0f} dk | {s.mesafe_km:.1f} km | {len(s.durak_kodlari)} durak"
        )
        sira = " → ".join(s.durak_kodlari)
        hedef = "TESİS" if cozum.yon == "gelis" else ""
        bas = "" if cozum.yon == "gelis" else "TESİS → "
        parcalar.append(f"  {bas}{sira}" + (f" → {hedef}" if hedef else ""))
        parcalar.append("")
    return "\n".join(parcalar)


def rota_cizgisi(cozum: Cozum, sefer, seyahat=None) -> list[tuple[float, float]]:
    """Bir seferin harita çizgisi.

    seyahat modelinde `geometri()` varsa GERÇEK yol geometrisi kullanılır;
    yoksa duraklar arası kuş uçuşu çizilir.
    """
    noktalar = [cozum.duraklar[k].konum for k in sefer.durak_kodlari]
    sira = noktalar + [C.TESIS_KONUM] if cozum.yon == "gelis" else [C.TESIS_KONUM] + noktalar
    if seyahat is not None and hasattr(seyahat, "geometri"):
        try:
            g = seyahat.geometri(sira)
            if len(g) >= 2:
                return g
        except Exception:
            pass
    return sira


def harita(
    cozumler: list[Cozum],
    yolcular: list[Yolcu],
    cikti: Path,
    baslik: str = "Servis rota planı",
    seyahat=None,
    koyu: bool = False,
) -> Path:
    """Offline HTML harita.

    `seyahat` bir OSRM modeli ise rotalar GERÇEK YOLLARDAN geçirilir.
    Verilmezse duraklar arası kuş uçuşu çizilir.
    """
    import folium

    # Altlık: OpenStreetMap'in kendi karoları — anahtar gerektirmez.
    # (Eski CARTO karoları anahtarsız isteklere "API KEY REQUIRED" yazan bir
    # yer tutucu döndürmeye başladı; harita o yazıyla kaplanıyordu.)
    # Koyu temada aynı karolar CSS süzgeciyle karartılır; aksi hâlde koyu
    # arayüzün ortasında beyaz bir dikdörtgen kalıyordu.
    m = folium.Map(location=list(C.TESIS_KONUM), zoom_start=12, tiles="OpenStreetMap")
    if koyu:
        m.get_root().header.add_child(
            folium.Element(
                "<style>.leaflet-tile-pane{filter:invert(1) hue-rotate(180deg) "
                "brightness(.95) contrast(.9)}</style>"
            )
        )

    folium.Marker(
        list(C.TESIS_KONUM),
        tooltip=C.TESIS_ADI,
        icon=folium.Icon(color="black", icon="industry", prefix="fa"),
    ).add_to(m)

    ev_katman = folium.FeatureGroup(name="Çalışan konumları (sentetik)", show=False)
    for y in yolcular:
        folium.CircleMarker(
            list(y.ev),
            radius=2,
            color="#999",
            fill=True,
            fill_opacity=0.5,
            tooltip=f"{y.kod} · {y.bolge}",
        ).add_to(ev_katman)
    ev_katman.add_to(m)

    for cozum in cozumler:
        v = next(x for x in C.VARDIYALAR if x.kod == cozum.vardiya)
        katman = folium.FeatureGroup(name=f"{v.ad} — {cozum.etiket}", show=True)

        for i, s in enumerate(sorted(cozum.seferler, key=lambda x: x.kalkis_dk)):
            renk = RENKLER[i % len(RENKLER)]
            cizgi = rota_cizgisi(cozum, s, seyahat)

            folium.PolyLine(
                [list(p) for p in cizgi],
                color=renk,
                weight=4,
                opacity=0.8,
                tooltip=f"{s.arac_kod} · {s.yolcu_sayisi} yolcu · {s.sure_dk:.0f} dk "
                f"· {s.mesafe_km:.1f} km",
            ).add_to(katman)

            for sira, k in enumerate(s.durak_kodlari, start=1):
                d = cozum.duraklar[k]
                folium.CircleMarker(
                    list(d.konum),
                    radius=4 + d.yolcu_sayisi * 0.5,
                    color=renk,
                    fill=True,
                    fill_opacity=0.9,
                    tooltip=f"{k} ({sira}. durak) · {d.yolcu_sayisi} kişi · {s.arac_kod}",
                ).add_to(katman)
        katman.add_to(m)

    folium.LayerControl(collapsed=False).add_to(m)

    uyari = (
        '<div style="position:fixed;bottom:12px;left:12px;z-index:9999;background:#fff;'
        "border:1px solid #c00;border-radius:6px;padding:8px 12px;font:12px/1.4 sans-serif;"
        'max-width:340px;box-shadow:0 2px 8px rgba(0,0,0,.15)">'
        '<b style="color:#c00">SENTETİK VERİ — PROTOTİP</b><br>'
        "Yolcular ve konumlar üretilmiştir; gerçek çalışan verisi değildir.<br>"
        "Süreler kalibre edilmemiştir.</div>"
    )
    m.get_root().html.add_child(folium.Element(uyari))

    cikti.parent.mkdir(parents=True, exist_ok=True)
    m.save(str(cikti))
    return cikti

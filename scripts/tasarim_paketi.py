#!/usr/bin/env python3
"""Tasarım sistemi sayfalarını üretir — canlı stil kılavuzu (/tasarim).

    python scripts/tasarim_paketi.py          # web/tasarim/ altına yazar

╔══════════════════════════════════════════════════════════════════════════╗
║  TEK KAYNAK: web/statik/stil.css                                         ║
║                                                                          ║
║  Önizlemeler elle yazılmaz, BURADAN ÜRETİLİR ve gerçek CSS'i gömer.      ║
║  Sebep: elle yazılan bir bileşen kütüphanesi uygulamadan sessizce        ║
║  ayrışır — kütüphanede güzel görünen buton üründe başka türlü çıkar.     ║
║  Burada ikisi aynı dosyayı kullanıyor; jeton değişince önizleme de       ║
║  değişiyor.                                                              ║
║                                                                          ║
║  Her önizlemenin ilk satırındaki `<!-- @dsCard group="…" -->` satırı,    ║
║  sayfaları bir tasarım aracına pano kartı olarak aktarmak içindir.       ║
╚══════════════════════════════════════════════════════════════════════════╝
"""

from __future__ import annotations

import sys
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
STIL = KOK / "web" / "statik" / "stil.css"
CIKTI = KOK / "web" / "tasarim"


def sayfa(kod: str, ad: str, grup: str, altyazi: str, govde: str) -> str:
    css = STIL.read_text(encoding="utf-8")
    return f"""<!-- @dsCard group="{grup}" -->
<!doctype html>
<html lang="tr"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{ad}</title>
<style>
{css}
body {{ padding: 28px; background: var(--zemin); }}
.ds-baslik {{ margin-bottom: 4px; }}
.ds-alt {{ color: var(--metin-3); font-size: var(--olcek-sm);
           margin-bottom: 22px; max-width: 62ch; }}
.ds-bolum {{ margin-bottom: 26px; }}
.ds-etiket {{ font-size: var(--olcek-xs); font-weight: 650; letter-spacing: .05em;
              text-transform: uppercase; color: var(--metin-3); margin-bottom: 8px; }}
</style></head>
<body>
<h1 class="ds-baslik">{ad}</h1>
<p class="ds-alt">{altyazi}</p>
{govde}
</body></html>
"""


# ── bileşenler ────────────────────────────────────────────────────────────
def renkler() -> str:
    seri = "".join(
        f'<div style="flex:1;min-width:78px"><div style="height:52px;'
        f'border-radius:var(--yaricap-sm);background:var(--seri-{i})"></div>'
        f'<div class="ds-etiket" style="margin-top:6px">Seri {i}</div></div>'
        for i in range(1, 9)
    )
    durum = "".join(
        f'<div style="flex:1;min-width:96px"><div style="height:52px;'
        f'border-radius:var(--yaricap-sm);background:var(--durum-{k})"></div>'
        f'<div class="ds-etiket" style="margin-top:6px">{a}</div></div>'
        for k, a in [("iyi", "iyi"), ("uyari", "uyarı"), ("ciddi", "ciddi"), ("kritik", "kritik")]
    )
    yuzey = "".join(
        f'<div style="flex:1;min-width:96px"><div style="height:52px;border:var(--kenar);'
        f'border-radius:var(--yaricap-sm);background:var(--{k})"></div>'
        f'<div class="ds-etiket" style="margin-top:6px">{k}</div></div>'
        for k in ["zemin", "yuzey", "yuzey-2", "yuzey-3", "vurgu", "vurgu-zemin"]
    )
    return sayfa(
        "renkler",
        "Renkler",
        "Foundations",
        "Kategorik sıra <strong>sabittir ve döngüye sokulmaz</strong> — sıra "
        "renk körlüğü güvenliğinin mekanizması, süsü değil. Uygulamanın "
        "yüzeylerine karşı doğrulandı (açık #f6f7f9 / koyu #171b21); ikisi de "
        "bütün kapıları geçti. Açık temada dört seri 3:1 altında kalıyor, bu "
        "yüzden her grafiğin doğrudan etiketi ve tablo eşi var. Durum renkleri "
        "ayrıdır: asla 'seri 5' olarak kullanılmaz ve daima ikon + etiketle gelir.",
        f'<div class="ds-bolum"><div class="ds-etiket">Kategorik (grafik serileri)</div>'
        f'<div style="display:flex;gap:8px;flex-wrap:wrap">{seri}</div></div>'
        f'<div class="ds-bolum"><div class="ds-etiket">Durum</div>'
        f'<div style="display:flex;gap:8px;flex-wrap:wrap">{durum}</div></div>'
        f'<div class="ds-bolum"><div class="ds-etiket">Yüzeyler</div>'
        f'<div style="display:flex;gap:8px;flex-wrap:wrap">{yuzey}</div></div>',
    )


def tipografi() -> str:
    satirlar = [
        ("kahraman", "3.25rem", "Görünüm başına TEK kahraman rakam", "17"),
        ("2xl", "1.75rem", "Bölüm başlığı", "Günlük filo ihtiyacı"),
        ("xl", "1.375rem", "Sayfa başlığı", "Sefer çöz"),
        ("lg", "1.0625rem", "Kart başlığı", "Araç zincirleri"),
        ("md", "0.9375rem", "Gövde", "Bugünkü düzen bu kısıtlarla çözümsüz."),
        ("sm", "0.8125rem", "İkincil", "17 zincir · yayılıma göre sıralı"),
        ("xs", "0.75rem", "Etiket / yardım", "ÖLÇÜT"),
    ]
    govde = "".join(
        f'<div style="display:flex;align-items:baseline;gap:20px;padding:10px 0;'
        f'border-bottom:1px solid var(--cizgi)">'
        f'<code style="min-width:120px;color:var(--metin-3)">--olcek-{k}</code>'
        f'<span style="min-width:74px;color:var(--metin-3);font-size:var(--olcek-xs)">{b}</span>'
        f'<span style="font-size:{b};font-weight:{"660" if k == "kahraman" else "500"};'
        f'letter-spacing:{"-.03em" if k == "kahraman" else "normal"}">{o}</span>'
        f'<span style="margin-left:auto;color:var(--metin-3);'
        f'font-size:var(--olcek-xs)">{n}</span></div>'
        for k, b, n, o in satirlar
    )
    return sayfa(
        "tipografi",
        "Tipografi",
        "Foundations",
        "Tek aile: sistem sans. Büyük tek rakamlar <strong>orantılı</strong> "
        "rakam kullanır (tabular rakamlar büyük puntoda gevşek görünür); "
        "<code>tabular-nums</code> yalnız dikey hizalanması gereken sütunlarda "
        "— tablo satırları ve eksen etiketleri.",
        govde,
    )


def kahraman_ve_gosterge() -> str:
    return sayfa(
        "kahraman",
        "Kahraman rakam ve göstergeler",
        "Components",
        "Önceki tasarımın sorunu buydu: beş gösterge eşit büyüklükteydi, "
        "hangisinin <em>cevap</em> olduğu belli değildi. Kural: görünüm başına "
        "tek kahraman rakam, destekleyiciler belirgin şekilde küçük.",
        """<div class="kahraman">
  <div class="kahraman__sol">
    <div class="kahraman__ad">Günlük filo ihtiyacı</div>
    <div class="kahraman__deger">17<span class="kahraman__birim">araç</span></div>
  </div>
  <div class="kahraman__yan"><p class="kahraman__not">Sahada <strong>20</strong>
    araç var. Eşzamanlılık tepesi <strong>17</strong> @ 06:37.
    Bu çizelge <strong>34 sürücü</strong> gerektiriyor.</p></div>
</div>
<div class="gostergeler">
  <div class="gosterge"><div class="gosterge__ad">Durak</div>
    <div class="gosterge__deger">96</div>
    <div class="gosterge__fark gosterge__fark--iyi">−197
      <span class="sessiz" style="font-weight:400">· bugünkü 293</span></div></div>
  <div class="gosterge"><div class="gosterge__ad">Toplam km</div>
    <div class="gosterge__deger">247</div>
    <div class="gosterge__alt">bugünküyle aynı</div></div>
  <div class="gosterge"><div class="gosterge__ad">Maks. yolculuk</div>
    <div class="gosterge__deger">63<span style="font-size:var(--olcek-md);
      font-weight:500"> dk</span></div>
    <div class="gosterge__fark gosterge__fark--kotu">+4 dk</div></div>
</div>""",
    )


def durum_kutulari() -> str:
    return sayfa(
        "kutular",
        "Durum kutuları",
        "Components",
        "Dört katman, dört ayrı iş: <code>bilgi</code> bağlam, "
        "<code>uyari</code> doğrulanmamış varsayım, <code>kritik</code> yüksek "
        "vurgulu <em>bulgu</em>, <code>hata</code> yalnız gerçek başarısızlık. "
        "Son ikisi aynı renktedir ama farklı şeydir — bu ayrım bir testin "
        "'ekranda hata var mı' sorusunu anlamlı kılıyor. Renk tek başına anlam "
        "taşımaz: her kutu ikon ve etiketle gelir.",
        """<div class="kutu kutu--bilgi"><span class="kutu__baslik">Bağlam.</span>
  Hangi satırın seçileceği yönetim kararıdır; modelin işi tabloyu doldurmaktı.</div>
<div class="kutu kutu--iyi"><span class="kutu__baslik">✅ Optimum.</span>
  Araç sayısı teorik alt sınırda — daha iyi bir algoritma bunu düşüremez.</div>
<div class="kutu kutu--uyari"><span class="kutu__baslik">⚠️ Doğrulanmamış varsayım.</span>
  Süre sınırları varsayımdır, hukuki görüş değildir; İSG/hukuk doğrulamalı.</div>
<div class="kutu kutu--kritik"><span class="kutu__baslik">⛔ Bulgu.</span>
  Bugünkü düzen bu kısıtlarla çözümsüz. Kanıt: 3 durak tek başına bile
  sınıra sığmıyor. Bu bir hata değil, bulgudur.</div>
<div class="kutu kutu--hata"><span class="kutu__baslik">Hesap tamamlanamadı.</span>
  Yalnız gerçek başarısızlıkta kullanılır.</div>

<div class="ds-bolum" style="margin-top:26px">
  <div class="ds-etiket">Katlanabilir uyarı yığını</div>
  <details class="uyari-yigin"><summary>⚠️ Sentetik veri · prototip
    <span class="sessiz" style="font-weight:400">— 3 uyarı, okumak için açın</span>
  </summary><div class="uyari-yigin__ic">
    <div class="kutu kutu--kritik"><span class="kutu__baslik">SENTETİK VERİ.</span>
      Buradaki hiçbir yüzde veya TL rakamı gerçek sonuç olarak sunulamaz.</div>
  </div></details>
  <p class="sessiz" style="font-size:var(--olcek-sm)">Uyarılar kaldırılamaz —
    çıktının ne olduğunu söyleyen tek şey onlar. Ama sayfayı üç kutuyla açmak
    sonucu gömüyordu; tek satıra indirildi, bilgi kaybı yok.</p>
</div>""",
    )


def form_ve_dugme() -> str:
    return sayfa(
        "form",
        "Form ve düğmeler",
        "Components",
        "Her alan bir <em>yardım satırı</em> taşır ve o satır teknik değil "
        "<strong>karar</strong> anlatır: 'bu bir hizmet seviyesi kararıdır, "
        "teknik değil'. Formun kendisi analiz kütüğünden üretilir.",
        """<div style="max-width:300px">
  <div class="alan">
    <label class="alan__etiket">Sefer</label>
    <select><option>GG · 06:45 · Gündüz geliş</option></select>
  </div>
  <div class="alan">
    <label class="alan__etiket">Azami ek yürüme: 300 m</label>
    <input type="range" min="0" max="800" step="50" value="300">
    <span class="alan__yardim">Çalışanın bugünkü noktasına göre kabul edilen
      ek yürüme. Bu bir hizmet seviyesi kararıdır, teknik değil.</span>
  </div>
  <div class="alan">
    <label class="alan__etiket">Çözücü bütçesi</label>
    <select><option>40 sn — önerilen</option></select>
    <span class="alan__yardim">40 sn altında araç sayısı olduğundan yüksek
      çıkabilir.</span>
  </div>
  <label class="onay"><input type="checkbox" checked> Gerçek yol ağı (OSRM)</label>
  <div style="height:12px"></div>
  <button class="dugme dugme--birincil">Çalıştır</button>
  <div style="height:8px"></div>
  <button class="dugme dugme--ikincil">İptal</button>
</div>""",
    )


def is_karti() -> str:
    return sayfa(
        "is-karti",
        "İş kartı (uzun hesap)",
        "Components",
        "Çözücü sefer başına 20–60 saniye sürüyor ve bu bir hata değil — "
        "süreyi kısaltmak sonucu bozuyor. Kart bunu gizlemiyor: adım, süre, "
        "iptal ve <em>neden uzun sürdüğünün</em> açıklaması birlikte.",
        """<div class="is">
  <div class="is__ust">
    <div><div class="is__baslik">Günlük filo · iki_vardiya_fabrika</div>
      <div class="is__adim">C19 çözülüyor (4/7)…</div></div>
    <div style="text-align:right"><div class="is__sure">26.3 sn</div>
      <button class="dugme dugme--ikincil"
        style="padding:.2rem .5rem;margin-top:.25rem">İptal</button></div>
  </div>
  <div class="ilerleme"><div class="ilerleme__ic" style="width:57%"></div></div>
  <small class="sessiz">Çözücü uzun sürüyorsa bu bir hata değil: süreyi
    kısaltmak sonucu bozuyor (20 sn'de 4 araç, 40–60 sn'de 3 araç).</small>
</div>
<div style="height:16px"></div>
<div class="is">
  <div class="is__ust"><div><div class="is__baslik">Sıraya alındı</div>
    <div class="is__adim">başlıyor…</div></div></div>
  <div class="ilerleme ilerleme--belirsiz"><div class="ilerleme__ic"></div></div>
</div>""",
    )


def tablo() -> str:
    return sayfa(
        "tablo",
        "Tablo",
        "Components",
        "Sayılar sağa yaslı ve <code>tabular-nums</code>; başlıklar yapışkan. "
        "Doluluk gibi oranlar çubuk + rakam olarak birlikte verilir — çubuk "
        "hızlı karşılaştırma, rakam kesinlik.",
        """<div class="tablo-sar"><table>
  <thead><tr><th>Araç</th><th>Tip</th><th class="sayi">Yolcu</th>
    <th style="width:130px">Doluluk</th><th class="sayi">Süre</th>
    <th class="sayi">km</th></tr></thead>
  <tbody>
  <tr><td class="mono">MID-01</td><td class="sessiz">MID · 27</td>
    <td class="sayi">27</td>
    <td><div class="sira" style="gap:var(--bosluk-2);flex-wrap:nowrap">
      <div class="cubuk"><div class="cubuk__ic cubuk__ic--tam" style="width:100%"></div></div>
      <small class="mono" style="min-width:34px">100%</small></div></td>
    <td class="sayi">30.6 dk</td><td class="sayi">11.8</td></tr>
  <tr class="vurgulu-satir"><td class="mono">MIN-01</td><td class="sessiz">MIN · 16</td>
    <td class="sayi">16</td>
    <td><div class="sira" style="gap:var(--bosluk-2);flex-wrap:nowrap">
      <div class="cubuk"><div class="cubuk__ic cubuk__ic--tam" style="width:100%"></div></div>
      <small class="mono" style="min-width:34px">100%</small></div></td>
    <td class="sayi">31.1 dk</td><td class="sayi">12.0</td></tr>
  <tr><td class="mono">MIN-07</td><td class="sessiz">MIN · 16</td>
    <td class="sayi">11</td>
    <td><div class="sira" style="gap:var(--bosluk-2);flex-wrap:nowrap">
      <div class="cubuk"><div class="cubuk__ic" style="width:69%"></div></div>
      <small class="mono" style="min-width:34px">69%</small></div></td>
    <td class="sayi">44.2 dk</td><td class="sayi">18.4</td></tr>
  </tbody></table></div>
<div style="height:14px"></div>
<div class="sira">
  <span class="rozet">nötr</span>
  <span class="rozet rozet--iyi">optimum</span>
  <span class="rozet rozet--uyari">2 sürücü</span>
  <span class="rozet rozet--hata">çözümsüz</span>
</div>""",
    )


def gantt() -> str:
    zincir = [
        ("Araç 1", [("C05", 300, 375, 1), ("GG", 400, 465, 1), ("C07", 480, 545, 2)]),
        ("Araç 2", [("GG", 354, 465, 1), ("C19", 1140, 1205, 2)]),
        ("Araç 3", [("GG", 344, 465, 1), ("C17", 1020, 1085, 2)]),
        ("Araç 4", [("NG", 1065, 1125, 1), ("C19", 1140, 1215, 2)]),
    ]
    bas, bit, sol, alan, sh = 240, 1260, 108, 876, 18
    ust, h = 22, len(zincir) * (sh + 6) + 38
    parca = []
    for t in range(bas, bit + 1, 120):
        x = sol + alan * (t - bas) / (bit - bas)
        parca.append(
            f'<line class="izgara" x1="{x:.1f}" y1="{ust - 6}" '
            f'x2="{x:.1f}" y2="{h - 14}"/>'
            f'<text class="etiket" x="{x:.1f}" y="{ust - 10}" '
            f'text-anchor="middle">{t // 60:02d}:{t % 60:02d}</text>'
        )
    for i, (ad, gorevler) in enumerate(zincir):
        y = ust + i * (sh + 6)
        parca.append(
            f'<g class="gantt__satir"><rect class="gantt__zemin" x="{sol}" '
            f'y="{y}" width="{alan}" height="{sh}" rx="3"/>'
            f'<text class="etiket" x="{sol - 8}" y="{y + sh * 0.7:.0f}" '
            f'text-anchor="end">{ad}</text>'
        )
        for j, (kod, b, e, v) in enumerate(gorevler):
            if j:
                pb = gorevler[j - 1][2]
                x1 = sol + alan * (pb - bas) / (bit - bas)
                x2 = sol + alan * (b - bas) / (bit - bas)
                parca.append(
                    f'<line class="gantt__bos" x1="{x1:.1f}" '
                    f'y1="{y + sh / 2:.0f}" x2="{x2:.1f}" y2="{y + sh / 2:.0f}"/>'
                )
            x = sol + alan * (b - bas) / (bit - bas)
            w = max(alan * (e - b) / (bit - bas), 3)
            parca.append(
                f'<rect class="mark gantt__gorev" x="{x:.1f}" y="{y}" '
                f'width="{w:.1f}" height="{sh}" fill="var(--seri-{v})">'
                f"<title>{kod}</title></rect>"
            )
            if w > 34:
                parca.append(
                    f'<text class="etiket etiket--ic" x="{x + w / 2:.1f}" '
                    f'y="{y + sh * 0.68:.0f}" text-anchor="middle">{kod}</text>'
                )
        parca.append("</g>")
    svg = (
        f'<svg viewBox="0 0 1000 {h}" role="img" aria-label="Araç zincirleri">'
        + "".join(parca)
        + f'<line class="eksen" x1="{sol}" y1="{h - 12}" x2="984" y2="{h - 12}"/></svg>'
    )
    return sayfa(
        "gantt",
        "Zaman çizelgesi (araç zincirleri)",
        "Charts",
        "Projenin ana çıktısı. Eskiden metin dizisiydi — "
        "<code>GG@05:44 → C07@07:10</code> — ve zincirin <em>şeklini</em> "
        "göstermiyordu: görev süreleri, aradaki boşluklar, günün neresine "
        "düştüğü. Kesikli çizgi aracın beklediği zaman; renk sürücü "
        "vardiyasıdır, yani bir satırda iki renk 'bu aracı gün içinde iki "
        "sürücü kullanıyor' demektir.",
        f'<div class="viz"><div class="viz__baslik">'
        f'<span class="viz__ad">Araç zincirleri — günün şekli</span>'
        f'<small class="sessiz">renk = sürücü vardiyası</small></div>{svg}'
        '<div class="aciklama">'
        '<span class="aciklama__oge"><span class="aciklama__im" '
        'style="background:var(--seri-1)"></span>görev (araç çalışıyor)</span>'
        '<span class="aciklama__oge"><span class="aciklama__im" '
        'style="background:transparent;border-top:1px dashed var(--eksen);height:0">'
        "</span>boşluk (araç bekliyor)</span></div></div>",
    )


def grafikler() -> str:
    veri = [0, 0, 2, 5, 9, 14, 17, 17, 12, 4, 1, 0, 0, 0, 0, 2, 6, 6, 3, 1, 0]
    sol, alt, alan, h, dy, enb = 34, 26, 954, 190, 152, 17
    ax = alan / len(veri)
    ust_yol = " ".join(
        f"L {sol + i * ax:.1f} {h - alt - dy * v / enb:.1f} L {sol + (i + 1) * ax:.1f} {h - alt - dy * v / enb:.1f}"
        for i, v in enumerate(veri)
    )
    izgara = "".join(
        f'<line class="izgara" x1="{sol}" y1="{h - alt - dy * i / 4:.1f}" x2="988" '
        f'y2="{h - alt - dy * i / 4:.1f}"/><text class="etiket" x="{sol - 6}" '
        f'y="{h - alt - dy * i / 4 + 3:.1f}" text-anchor="end">{enb * i // 4}</text>'
        for i in range(5)
    )
    profil = (
        f'<svg viewBox="0 0 1000 {h}" role="img">{izgara}'
        f'<path fill="var(--seri-1)" fill-opacity=".18" stroke="none" '
        f'd="M {sol} {h - alt} {ust_yol} L {sol + alan:.1f} {h - alt} Z"/>'
        f'<path fill="none" stroke="var(--seri-1)" stroke-width="2" '
        f'stroke-linejoin="round" d="M {sol} {h - alt} {ust_yol}"/>'
        f'<line class="eksen" x1="{sol}" y1="{h - alt}" x2="988" y2="{h - alt}"/></svg>'
    )

    cub = [
        ("15 araç", 17.9, False),
        ("16 araç", 76.1, False),
        ("17 araç", 92.0, True),
        ("18 araç", 92.0, False),
        ("20 araç", 92.0, False),
    ]
    sh, sol2, alan2 = 26, 74, 860
    ch = len(cub) * (sh + 5) + 14
    ex = sol2 + alan2 * 95 / 100
    cparca = [
        f'<line class="eksen" x1="{ex:.1f}" y1="2" x2="{ex:.1f}" y2="{ch - 8}" '
        f'stroke-dasharray="3 3"/><text class="etiket" x="{ex + 4:.1f}" '
        f'y="11">%95 hedef</text>'
    ]
    for i, (ad, v, vurgu) in enumerate(cub):
        y = i * (sh + 5) + 6
        w = max(alan2 * v / 100, 2)
        cparca.append(
            f'<text class="etiket" x="{sol2 - 8}" y="{y + sh * 0.68:.0f}" '
            f'text-anchor="end">{ad}</text>'
            f'<rect class="mark cubuk" x="{sol2}" y="{y}" width="{w:.1f}" '
            f'height="{sh}" fill="var(--seri-1)" fill-opacity="{1 if vurgu else 0.62}"/>'
            f'<text class="etiket" x="{sol2 + w + 6:.1f}" y="{y + sh * 0.68:.0f}">{v}%</text>'
        )
    cubuk = (
        f'<svg viewBox="0 0 1000 {ch}" role="img">'
        + "".join(cparca)
        + f'<line class="eksen" x1="{sol2}" y1="{ch - 6}" x2="934" y2="{ch - 6}"/></svg>'
    )

    return sayfa(
        "grafikler",
        "Grafikler",
        "Charts",
        "İnce işaretler, geri çekilmiş ızgara, doğrudan etiket, tek eksen — "
        "asla çift y-ekseni. Tek seride açıklama kutusu yok, başlık seriyi "
        "adlandırıyor. Her grafiğin bir <em>tablo eşi</em> var: açık temada "
        "bazı seri renkleri 3:1 altında kalıyor ve kabartma kuralı bunu "
        "zorunlu kılıyor.",
        f'<div class="viz"><div class="viz__baslik">'
        f'<span class="viz__ad">Gün boyu eşzamanlı araç ihtiyacı</span>'
        f'<small class="sessiz">basamaklı alan · tepe 17 @ 06:37</small></div>'
        f'{profil}<small class="sessiz">Filo tavanını bu eğrinin tepesi '
        f"belirler — gün içindeki toplam sefer sayısı değil.</small></div>"
        f'<div class="viz"><div class="viz__baslik">'
        f'<span class="viz__ad">Araç sayısı → hizmet düzeyi</span>'
        f'<small class="sessiz">yatay çubuk · eşik çizgili</small></div>{cubuk}'
        f'<small class="sessiz">Koyu çubuk modelin önerdiği filo. Eğri '
        f"düzleşiyorsa araç eklemek hizmet düzeyini artırmıyor demektir.</small></div>",
    )


def harita_bolumu() -> str:
    renkler = ["var(--seri-1)", "var(--seri-2)", "var(--seri-3)"]
    rotalar = [
        ("MIN-01", "22.2", 7, 5, "48.3", 44),
        ("MIN-02", "18.5", 7, 5, "37.8", 44),
        ("MIN-03", "17.3", 6, 6, "44.3", 38),
    ]
    lejant = "".join(
        f'<span class="aciklama__oge"><span class="aciklama__im" '
        f'style="background:{renkler[i]}"></span>{ad} · {d} durak · {km} km</span>'
        for i, (ad, km, y, d, sn, dol) in enumerate(rotalar)
    )
    kartlar = "".join(
        f'<div class="rota-kart" style="--rota-renk:{renkler[i]}">'
        f'<div class="rota-kart__ust"><span class="rota-kart__ad">{ad}</span>'
        f'<span class="rozet">MIN · 16</span></div>'
        f'<div class="rota-kart__deger">{km}<span class="rota-kart__birim">km</span></div>'
        f'<div class="sessiz" style="font-size:var(--olcek-xs)">{y} yolcu · '
        f"{d} durak · {sn} dk · kalkış 15:00</div>"
        f'<div style="margin-top:var(--bosluk-2)">'
        f'<div class="sira" style="gap:var(--bosluk-2);flex-wrap:nowrap">'
        f'<div class="cubuk"><div class="cubuk__ic" style="width:{dol}%"></div></div>'
        f'<small class="mono" style="min-width:34px">{dol}%</small></div></div></div>'
        for i, (ad, km, y, d, sn, dol) in enumerate(rotalar)
    )
    return sayfa(
        "harita",
        "Harita bölümü",
        "Components",
        "Harita <strong>iki katmanlı</strong>: gerçek sokak altlığı (Leaflet + "
        "OpenStreetMap, internet ister) ve bağımlılıksız şematik SVG "
        "(çevrimdışı çalışır). Altlık <strong>temaya uyar</strong> — açık "
        "temada aydınlık, koyu temada karanlık döşeme; aksi hâlde koyu "
        "arayüzün ortasında beyaz bir dikdörtgen kalıyordu. Lejant ve rota "
        "kartları haritadaki çizgilerle <strong>aynı renk kaynağını</strong> "
        "kullanır, böylece renk kayması olmaz.",
        f'<div class="viz viz--harita">'
        f'<div class="viz__baslik"><span class="viz__ad">Sokak haritası</span>'
        f'<small class="sessiz">OpenStreetMap altlığı</small></div>'
        f'<div class="harita-cerceve" style="display:grid;place-items:center;'
        f'height:240px;color:var(--metin-3);font-size:var(--olcek-sm)">'
        f"harita çerçevesi (Leaflet)</div>"
        f'<div class="aciklama">{lejant}'
        f'<span class="aciklama__oge sessiz"><span class="aciklama__im" '
        f'style="background:var(--metin)"></span>tesis</span></div></div>'
        f'<div class="kart"><div class="kart__baslik"><h3>Rotalar</h3>'
        f'<small class="sessiz">kalkış saatine göre</small></div>'
        f'<div class="rota-izgara">{kartlar}</div></div>',
    )


SAYFALAR = {
    "harita.html": harita_bolumu,
    "renkler.html": renkler,
    "tipografi.html": tipografi,
    "kahraman.html": kahraman_ve_gosterge,
    "kutular.html": durum_kutulari,
    "form.html": form_ve_dugme,
    "is-karti.html": is_karti,
    "tablo.html": tablo,
    "gantt.html": gantt,
    "grafikler.html": grafikler,
}


BASLIKLAR = {
    "renkler.html": "Renkler",
    "tipografi.html": "Tipografi",
    "kahraman.html": "Kahraman rakam ve göstergeler",
    "kutular.html": "Durum kutuları",
    "form.html": "Form ve düğmeler",
    "is-karti.html": "İş kartı",
    "tablo.html": "Tablo",
    "gantt.html": "Zaman çizelgesi",
    "grafikler.html": "Grafikler",
    "harita.html": "Harita bölümü",
}


def indeks() -> str:
    """Önizlemeleri tek sayfada toplayan dizin (/tasarim/)."""
    css = STIL.read_text(encoding="utf-8")
    kartlar = "".join(
        f"""<section class="kart">
  <div class="kart__baslik"><h3>{BASLIKLAR[ad]}</h3>
    <small><a href="{ad}">tek başına aç →</a></small></div>
  <iframe src="{ad}" title="{BASLIKLAR[ad]}" loading="lazy"
          style="width:100%;height:340px;border:0;border-radius:var(--yaricap-sm)"></iframe>
</section>"""
        for ad in BASLIKLAR
        if ad in SAYFALAR
    )
    return f"""<!doctype html>
<html lang="tr"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Tasarım sistemi · Servis Rota Optimizasyonu</title>
<style>
{css}
body {{ padding: 28px; background: var(--zemin); max-width: 1100px; margin: 0 auto; }}
.yigin {{ gap: var(--bosluk-5); }}
</style></head><body>
<div class="yigin">
  <div>
    <h1>Tasarım sistemi</h1>
    <p class="sessiz">Bu sayfalar elle yazılmaz: uygulamanın gerçek stil dosyası
      gömülerek üretilir (<code>scripts/tasarim_paketi.py</code>), bu yüzden kılavuz
      ile ürün ayrışamaz. <a href="/">← uygulamaya dön</a></p>
  </div>
  {kartlar}
</div>
</body></html>"""


def main() -> int:
    if not STIL.exists():
        print(f"stil.css yok: {STIL}", file=sys.stderr)
        return 1
    CIKTI.mkdir(parents=True, exist_ok=True)
    for ad, fn in SAYFALAR.items():
        (CIKTI / ad).write_text(fn(), encoding="utf-8")
        print(f"  ✓ {ad}")
    (CIKTI / "index.html").write_text(indeks(), encoding="utf-8")
    print(f"\n{len(SAYFALAR)} önizleme + dizin → {CIKTI}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

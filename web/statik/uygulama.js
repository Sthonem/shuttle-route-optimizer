/* ═══════════════════════════════════════════════════════════════════════
   İstemci katmanı — sunucu HTML parçası döndürür, istemci onu yerine koyar.

   ⚠️ NEDEN HTMX KÜTÜPHANESİ YOK, KENDİ ŞİMİMİZ VAR
   HTMX'in etkileşim modelini aynen kullanıyoruz (sunucu HTML parçası
   üretir, istemci hedefe yerleştirir) ama kütüphanenin kendisini
   getirmiyoruz. Sebep mimari değil, KURULUM:

     • Kurulum internete kapalı olabilir; CDN'den betik çeken bir sayfa
       orada boş açılır.
     • npm/Node derleme adımı istemiyoruz — seçim zaten bunun içindi.
     • İhtiyacımız olan alt küme küçük: gönder, yokla, değiştir.

   Bu dosya o alt kümenin tamamı. Tek üçüncü parti betik Leaflet'tir
   (harita); o da depoda yerel durur ve yalnızca harita olan sayfada yüklenir.

   Öznitelikler:
     data-gonder="/url"        form  — gönderimi yakalar
     data-hedef="#secici"      yanıtın yerleştirileceği öğe
     data-yokla="/url"         öğe  — periyodik olarak kendini yeniler
     data-aralik="900"         yoklama aralığı (ms)
     data-iptal="/url"         düğme — işi iptal eder
     data-gonder-dugme="/url"  düğme — tek tıkla POST
     data-leaflet="/url"       öğe  — altlıklı harita
     data-harita="/url"        öğe  — altlıksız şematik harita
     data-gosterge="#secici"   sürgü — değerini hedefe yazar
     data-kopyala              düğme — sayfa bağlantısını panoya kopyalar
   ═══════════════════════════════════════════════════════════════════════ */

(() => {
  "use strict";

  const $ = (s, k = document) => k.querySelector(s);

  // Metni HTML'e gömmeden önce kaçışla. Sunucudan gelen JSON'daki adlar
  // (durak kodu, tesis adı) senaryo dosyasından gelir; yine de işaretleme
  // olarak yorumlanmamalı.
  const kacis = (m) => String(m).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ── parça getirme ───────────────────────────────────────────────────
  // Sunucu hata durumunda da (422, 404, 503…) gösterilecek bir HTML parçası
  // döndürür; onu olduğu gibi yerleştiririz. Yalnızca gövdesiz ya da HTML
  // olmayan hatalar istisna olur.
  async function getir(url, secenek = {}) {
    const y = await fetch(url, { headers: { "X-Parca": "1" }, ...secenek });
    const tur = y.headers.get("content-type") || "";
    const metin = await y.text();
    if (!y.ok && !(tur.includes("text/html") && metin.trim().startsWith("<div"))) {
      throw new Error(`Sunucu ${y.status} döndürdü`);
    }
    return metin;
  }

  function yerlestir(hedef, html) {
    hedef.innerHTML = html;
    baglaHepsi(hedef);          // yeni gelen parçadaki davranışları bağla
    sonucGeldi(hedef);
  }

  function hataKutusu(hedef, mesaj) {
    hedef.textContent = "";
    const kutu = document.createElement("div");
    kutu.className = "kutu kutu--hata";
    const baslik = document.createElement("span");
    baslik.className = "kutu__baslik";
    baslik.textContent = "Bir şey ters gitti. ";
    const ayrinti = document.createElement("small");
    ayrinti.textContent = mesaj;         // textContent: asla HTML olarak yorumlanmaz
    kutu.append(baslik, ayrinti);
    hedef.append(kutu);
  }

  // Sonuç yerleşince adresi o sonuca işaret edecek şekilde güncelle: bağlantı
  // paylaşılabilir, sayfa yenilenince sonuç kaybolmaz.
  function sonucGeldi(kok) {
    const s = kok.querySelector("[data-sonuc]");
    if (!s || s.dataset.islendi) return;
    s.dataset.islendi = "1";
    const u = new URL(window.location.href);
    if (u.searchParams.get("is") !== s.dataset.sonuc) {
      u.searchParams.set("is", s.dataset.sonuc);
      if (s.dataset.senaryo) u.searchParams.set("senaryo", s.dataset.senaryo);
      history.replaceState(null, "", u.toString());
    }
  }

  // ── form gönderimi ──────────────────────────────────────────────────
  function baglaFormlar(kok) {
    kok.querySelectorAll("form[data-gonder]").forEach((form) => {
      if (form.dataset.bagli) return;
      form.dataset.bagli = "1";
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const hedef = $(form.dataset.hedef);
        if (!hedef) return;
        const dugme = form.querySelector('button[type="submit"]');
        if (dugme) { dugme.disabled = true; dugme.dataset.eski = dugme.textContent;
                     dugme.textContent = "Gönderiliyor…"; }
        try {
          const html = await getir(form.dataset.gonder,
                                   { method: "POST", body: new FormData(form) });
          yerlestir(hedef, html);
          // İlerleme kartı sayfanın altında kalıyordu; kullanıcı hiçbir şey
          // olmadığını sanıyordu.
          hedef.scrollIntoView({ behavior: "smooth", block: "start" });
        } catch (err) {
          hataKutusu(hedef, err.message);
        } finally {
          if (dugme) { dugme.disabled = false;
                       dugme.textContent = dugme.dataset.eski || "Çalıştır"; }
        }
      });
      form.addEventListener("reset", () => setTimeout(() => baglaSurguler(form, true), 0));
    });
  }

  // ── yoklama ─────────────────────────────────────────────────────────
  // İş kartı kendini yokluyor. Kart sonuçla DEĞİŞTİĞİNDE yoklama da
  // ortadan kalkar — ayrıca durdurmak gerekmiyor, DOM'dan çıkıyor.
  // Ağ bir anlığına kesilirse hemen pes edilmez: birkaç kez yeniden denenir.
  function baglaYoklama(kok) {
    kok.querySelectorAll("[data-yokla]").forEach((oge) => {
      if (oge.dataset.bagli) return;
      oge.dataset.bagli = "1";
      const url = oge.dataset.yokla;
      const aralik = parseInt(oge.dataset.aralik || "900", 10);
      const kap = oge.closest("[data-kap]") || oge.parentElement;
      let ustUsteHata = 0;

      const tik = async () => {
        if (!document.body.contains(oge)) return;      // değiştirilmiş
        try {
          const html = await getir(url);
          if (!document.body.contains(oge)) return;
          ustUsteHata = 0;
          yerlestir(kap, html);
        } catch (err) {
          if (++ustUsteHata >= 5) { hataKutusu(kap, err.message); return; }
        }
        if (document.body.contains(oge)) setTimeout(tik, aralik);
      };
      setTimeout(tik, aralik);
    });
  }

  // ── iptal ───────────────────────────────────────────────────────────
  function baglaIptal(kok) {
    kok.querySelectorAll("[data-iptal]").forEach((d) => {
      if (d.dataset.bagli) return;
      d.dataset.bagli = "1";
      d.addEventListener("click", async () => {
        const kap = d.closest("[data-kap]");
        d.disabled = true;
        try {
          yerlestir(kap, await getir(d.dataset.iptal, { method: "POST" }));
        } catch (err) { hataKutusu(kap, err.message); }
      });
    });
  }

  // ── tek düğmeyle POST (plan kaydetme gibi) ──────────────────────────
  function baglaGonderDugme(kok) {
    kok.querySelectorAll("[data-gonder-dugme]").forEach((d) => {
      if (d.dataset.bagli) return;
      d.dataset.bagli = "1";
      d.addEventListener("click", async () => {
        const kap = d.closest("[data-kap]") || d.parentElement;
        const eski = d.textContent;
        d.disabled = true; d.textContent = "Kaydediliyor…";
        try {
          yerlestir(kap, await getir(d.dataset.gonderDugme, { method: "POST" }));
        } catch (err) {
          hataKutusu(kap, err.message);
        } finally { d.disabled = false; d.textContent = eski; }
      });
    });
  }

  // ── sürgü değeri göstergesi ─────────────────────────────────────────
  function baglaSurguler(kok, yenile = false) {
    kok.querySelectorAll("input[data-gosterge]").forEach((s) => {
      const yaz = () => { const h = $(s.dataset.gosterge); if (h) h.textContent = s.value; };
      if (yenile) { yaz(); return; }
      if (s.dataset.bagli) return;
      s.dataset.bagli = "1";
      s.addEventListener("input", yaz);
      yaz();
    });
  }

  // ── bağlantıyı kopyala ──────────────────────────────────────────────
  function baglaKopyala(kok) {
    kok.querySelectorAll("[data-kopyala]").forEach((d) => {
      if (d.dataset.bagli) return;
      d.dataset.bagli = "1";
      d.addEventListener("click", async () => {
        const eski = d.textContent;
        try {
          await navigator.clipboard.writeText(window.location.href);
          d.textContent = "Kopyalandı";
        } catch (_) {
          d.textContent = "Kopyalanamadı — adres çubuğundan alın";
        }
        setTimeout(() => { d.textContent = eski; }, 1800);
      });
    });
  }

  // ── sefer listesi senaryoya bağlı ───────────────────────────────────
  function baglaSenaryo(kok) {
    const sec = kok.querySelector("[data-senaryo-secici]");
    if (!sec || sec.dataset.bagli) return;
    sec.dataset.bagli = "1";
    sec.addEventListener("change", () => {
      const u = new URL(window.location.href);
      u.searchParams.set("senaryo", sec.value);
      u.searchParams.delete("is");          // eski sonuç başka senaryoya ait
      window.location.href = u.toString();
    });
  }

  // ── tema ────────────────────────────────────────────────────────────
  // ⚠️ ETKİN tema, SEÇİLMİŞ temadan farklı olabilir. Kullanıcı hiç seçim
  // yapmadıysa `data-tema` boştur ama sayfa yine de koyu görünebilir — CSS
  // `prefers-color-scheme` ile işletim sisteminden alıyor.
  function etkinTema() {
    const secili = document.documentElement.dataset.tema;
    if (secili === "koyu" || secili === "acik") return secili;
    return window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "koyu" : "acik";
  }

  function baglaTema() {
    const d = $("[data-tema-dugme]");
    if (!d || d.dataset.bagli) return;
    d.dataset.bagli = "1";
    // Etiket temayı ADLANDIRIR ("Açık"/"Koyu"); emoji tek başına hangi
    // duruma geçileceğini söylemiyordu.
    const uygula = (t, kaydet) => {
      document.documentElement.dataset.tema = t;
      if (kaydet) { try { localStorage.setItem("tema", t); } catch (_) { /* gizli sekme */ } }
      d.textContent = t === "koyu" ? "Koyu" : "Açık";
    };
    let kayitli = null;
    try { kayitli = localStorage.getItem("tema"); } catch (_) { /* gizli sekme */ }
    uygula(kayitli || etkinTema(), false);
    d.addEventListener("click", () =>
      uygula(document.documentElement.dataset.tema === "koyu" ? "acik" : "koyu", true));
  }

  // ── dar ekranda menü kapalı başlar ──────────────────────────────────
  // Geniş ekranda düğme gizlidir, menü her zaman açık olmalı; bu yüzden
  // pencere boyutu değişince durum yeniden kurulur (dar başlayıp sonradan
  // genişleyen bir pencerede menü kapalı ve düğmesiz kalıyordu).
  function baglaMenu() {
    const m = $("[data-menu]");
    if (!m) return;
    const dar = window.matchMedia("(max-width: 900px)");
    const uygula = () => { m.open = !dar.matches; };
    uygula();
    dar.addEventListener("change", uygula);
  }

  // ── harita verisi ───────────────────────────────────────────────────
  const haritaVerisi = new Map();        // url -> Promise<veri>
  function haritaGetir(url) {
    if (!haritaVerisi.has(url)) {
      haritaVerisi.set(url, fetch(url).then((y) => {
        if (!y.ok) throw new Error(`Harita verisi alınamadı (${y.status})`);
        return y.json();
      }));
    }
    return haritaVerisi.get(url);
  }

  // ── şematik harita (bağımlılıksız SVG) ──────────────────────────────
  // Altlık yok ama şekil, kesişme ve yayılım görünüyor; ağ olmadan çalışır.
  function semaCiz(kap, v) {
    const nokta = [];
    v.rotalar.forEach((r) => {
      r.cizgi.forEach((p) => nokta.push(p));
      r.duraklar.forEach((d) => nokta.push(d.konum));
    });
    nokta.push(v.tesis);

    const enlem = nokta.map((p) => p[0]), boylam = nokta.map((p) => p[1]);
    const eMin = Math.min(...enlem), eMax = Math.max(...enlem);
    const bMin = Math.min(...boylam), bMax = Math.max(...boylam);
    const G = 1000, Y = 620, P = 26;
    // enlemde daralma: boylam derecesi ekvatordan uzaklaştıkça kısalır
    const k = Math.cos(((eMin + eMax) / 2) * Math.PI / 180);
    const gEn = Math.max((bMax - bMin) * k, 1e-6), gBoy = Math.max(eMax - eMin, 1e-6);
    const ol = Math.min((G - 2 * P) / gEn, (Y - 2 * P) / gBoy);
    const X = (p) => P + ((p[1] - bMin) * k) * ol;
    const Yk = (p) => Y - P - (p[0] - eMin) * ol;

    let svg = `<svg viewBox="0 0 ${G} ${Y}" width="100%" height="100%" role="img"
                    aria-label="Rotaların şematik görünümü"
                    style="background:var(--yuzey-2);border-radius:var(--yaricap)">`;
    v.rotalar.forEach((r) => {
      if (r.cizgi.length > 1) {
        svg += `<polyline fill="none" stroke="${kacis(r.renk)}" stroke-width="2.5"
                 stroke-opacity=".85" stroke-linejoin="round" stroke-linecap="round"
                 points="${r.cizgi.map((p) => `${X(p).toFixed(1)},${Yk(p).toFixed(1)}`).join(" ")}"/>`;
      }
      r.duraklar.forEach((d) => {
        svg += `<circle cx="${X(d.konum).toFixed(1)}" cy="${Yk(d.konum).toFixed(1)}"
                 r="${(3 + d.yolcu * 0.5).toFixed(1)}" fill="${kacis(r.renk)}"
                 fill-opacity=".9" stroke="var(--yuzey)" stroke-width="1">
                 <title>${kacis(d.kod)} · ${d.sira}. durak · ${d.yolcu} kişi · ${kacis(r.arac)}</title>
                 </circle>`;
      });
    });
    svg += `<g><rect x="${(X(v.tesis) - 7).toFixed(1)}" y="${(Yk(v.tesis) - 7).toFixed(1)}"
             width="14" height="14" rx="3" fill="var(--metin)"
             stroke="var(--yuzey)" stroke-width="2"><title>${kacis(v.tesis_ad)}</title></rect></g>`;
    svg += "</svg>";
    kap.innerHTML = svg;
  }

  function baglaSema(kok) {
    kok.querySelectorAll("[data-harita]").forEach((k) => {
      if (k.dataset.bagli) return;
      k.dataset.bagli = "1";
      haritaGetir(k.dataset.harita)
        .then((v) => semaCiz(k, v))
        .catch((err) => hataKutusu(k, err.message));
    });
  }

  // ── altlıklı harita (Leaflet + OpenStreetMap) ───────────────────────
  // Leaflet yalnızca harita olan bir sayfada, ilk ihtiyaçta yüklenir.
  let leafletSozu = null;
  function leafletYukle() {
    if (window.L) return Promise.resolve(window.L);
    if (!leafletSozu) {
      leafletSozu = new Promise((tamam, hata) => {
        const stil = document.createElement("link");
        stil.rel = "stylesheet";
        stil.href = "/statik/vendor/leaflet/leaflet.css";
        document.head.append(stil);
        const betik = document.createElement("script");
        betik.src = "/statik/vendor/leaflet/leaflet.js";
        betik.onload = () => tamam(window.L);
        betik.onerror = () => hata(new Error("Leaflet yüklenemedi"));
        document.head.append(betik);
      });
    }
    return leafletSozu;
  }

  function leafletCiz(kap, v, L) {
    kap.textContent = "";
    const m = L.map(kap, { scrollWheelZoom: false });
    // Atıf öneki yalın bağlantı: Leaflet'in varsayılanı önüne bir simge koyar.
    m.attributionControl.setPrefix(
      '<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>');
    const altlik = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> katkıcıları',
    }).addTo(m);

    // Altlık hiç yüklenemiyorsa (ağ yok) şematik çizime düş: harita boş
    // gri bir kutu olarak kalmasın.
    let karoGeldi = false, karoHatasi = 0;
    altlik.on("tileload", () => { karoGeldi = true; });
    altlik.on("tileerror", () => {
      if (!karoGeldi && ++karoHatasi >= 4) { m.remove(); kap.textContent = ""; semaCiz(kap, v); }
    });

    const sinir = [];
    v.rotalar.forEach((r) => {
      if (r.cizgi.length > 1) {
        L.polyline(r.cizgi, { color: r.renk, weight: 4, opacity: 0.85 })
          .bindTooltip(kacis(`${r.arac} · ${r.yolcu} yolcu · ${r.sure_dk} dk · ${r.km} km`),
                       { sticky: true })
          .addTo(m);
        r.cizgi.forEach((p) => sinir.push(p));
      }
      r.duraklar.forEach((d) => {
        L.circleMarker(d.konum, { radius: 4 + d.yolcu * 0.5, color: "#fff", weight: 1,
                                  fillColor: r.renk, fillOpacity: 0.95 })
          .bindTooltip(kacis(`${d.kod} · ${d.sira}. durak · ${d.yolcu} kişi · ${r.arac}`))
          .addTo(m);
        sinir.push(d.konum);
      });
    });
    L.marker(v.tesis, {
      icon: L.divIcon({ className: "harita__tesis", iconSize: [16, 16] }),
      keyboard: false,
    }).bindTooltip(kacis(v.tesis_ad)).addTo(m);
    sinir.push(v.tesis);
    m.fitBounds(sinir, { padding: [24, 24] });
  }

  function baglaLeaflet(kok) {
    kok.querySelectorAll("[data-leaflet]").forEach((k) => {
      if (k.dataset.bagli) return;
      k.dataset.bagli = "1";
      haritaGetir(k.dataset.leaflet).then((v) =>
        leafletYukle().then((L) => leafletCiz(k, v, L)).catch(() => semaCiz(k, v))
      ).catch((err) => hataKutusu(k, err.message));
    });
  }

  // ── hepsini bağla ───────────────────────────────────────────────────
  function baglaHepsi(kok = document) {
    baglaFormlar(kok); baglaYoklama(kok); baglaIptal(kok);
    baglaSenaryo(kok); baglaSema(kok); baglaLeaflet(kok);
    baglaGonderDugme(kok); baglaSurguler(kok); baglaKopyala(kok);
  }

  document.addEventListener("DOMContentLoaded", () => {
    baglaTema(); baglaMenu(); baglaHepsi(); sonucGeldi(document);
  });
})();

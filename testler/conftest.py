"""Test ortamı: ağ yok, depo kirlenmez.

Bu dosya test modüllerinden ÖNCE içe aktarılır; ortam değişkenleri de web
uygulaması yüklenmeden önce ayarlanmış olur.

  • SERVIS_OSRM=kapali — testler hiçbir dış sunucuya istek atmaz. Gerçek yol
    ağı gereken testler depodaki kayıtlı matrisi kullanır.
  • Çıktı ve plan dizinleri geçici bir klasöre yönlenir; test koşmak depoya
    `cikti/` ya da `planlar/` yazmaz.
"""

import os
import tempfile

_GECICI = tempfile.mkdtemp(prefix="servis-test-")

os.environ.setdefault("SERVIS_OSRM", "kapali")
os.environ.setdefault("SERVIS_CIKTI_DIZINI", os.path.join(_GECICI, "cikti"))
os.environ.setdefault("SERVIS_PLAN_DIZINI", os.path.join(_GECICI, "planlar"))

#!/usr/bin/env python3
"""Web uygulamasını başlatır.

    python web_calistir.py                          # http://127.0.0.1:8600
    python web_calistir.py --port 9000 --host 0.0.0.0
    PORT=7860 python web_calistir.py --host 0.0.0.0   # barındırma ortamları

⚠️ Varsayılan olarak YALNIZ bu makineden erişilir (127.0.0.1). Ağa açmak
   bilinçli bir karardır: uygulama kimlik doğrulama İÇERMEZ. Herkese açık bir
   kurulumda `SERVIS_DEMO=1` kullanın (bkz. servis/ayarlar.py) ve gerçek
   çalışan verisiyle çalıştırmadan önce erişimi bir ters vekil ile sınırlayın.

⚠️ Uygulama TEK SÜREÇ olarak koşar. İş kuyruğu ve sonuçlar süreç belleğinde
   durur; birden fazla işçi süreci (uvicorn --workers N) işleri birbirinden
   göremez. Yük artarsa ölçekleme yolu daha çok süreç değil, kuyruğu dışarı
   almaktır (bkz. web/isler.py).
"""

import argparse
import os
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parent
sys.path.insert(0, str(KOK))


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8600")))
    # ⚠️ Yeniden yükleme İSTEĞE BAĞLI ve varsayılan KAPALI.
    # Uvicorn reload süreci yeniden başlatır; iş kuyruğu süreç içi olduğu
    # için KOŞAN İŞLER SİLİNİR ve istemci "bu sonuç artık sunucuda değil"
    # görür. Geliştirirken açın, uzun hesap koştururken açmayın.
    p.add_argument(
        "--gelistirme",
        action="store_true",
        help="dosya değişince yeniden yükle (DİKKAT: koşan işleri siler)",
    )
    a = p.parse_args()

    import uvicorn

    # ⚠️ Çalışma dizinini PROJEYE sabitle.
    # Uvicorn'un yeniden yükleyicisi varsayılan olarak SÜRECİN cwd'sini izler.
    # Betik başka bir dizinden başlatılınca (IDE, launcher, systemd) izleyici
    # yanlış klasörü izliyor: `--gelistirme` açık görünüyor ama hiçbir
    # değişikliği görmüyor.
    os.chdir(KOK)

    print(f"→ http://{a.host}:{a.port}")
    uvicorn.run(
        "web.api:uygulama",
        host=a.host,
        port=a.port,
        reload=a.gelistirme,
        reload_dirs=[str(KOK)],
        log_level="info",
        # Barındırma ortamlarında istek bir ters vekilden geçer;
        # istemci adresi ve şema oradan gelen başlıklardan okunur.
        proxy_headers=True,
        forwarded_allow_ips="*",
    )


if __name__ == "__main__":
    main()

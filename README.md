# Sunucu Envanter & Sağlık Paneli

Birden fazla Linux ve Windows Server sunucusunu, içlerine ajan kurmadan (agentless) sadece SSH üzerinden tarayıp tek ekranda izlemek için geliştirdiğim hafif envanter ve kaynak izleme paneli.

**Canlı Demo (GitHub Pages):** https://ferdikocaa.github.io/sunucu-envanter/

## Neler Sunar?
- **Sıfır Bağımlılık & Kapalı Ağ Uyumlu:** Ek Python paketi veya harici CDN kullanmaz; sadece Python 3 standart kütüphanesi, SQLite ve yerleşik `ssh` ile çalışır.
- **Canlı Kaynak Tüketimi:** Aktif CPU %, Load Average, RAM (GB/%), Disk (GB/%), son ölçümlerin SVG trend grafiği ve en çok kaynak tüketen ilk 5 işlem (Top Processes).
- **Ağ & Güvenlik Görünürlüğü:** Açık dinleyen portlar, çalışan kritik servisler (`nginx`, `apache2`, `docker`, `postgresql`, `mysql`, `redis`, `IIS`, `MSSQL`), bekleyen güncelleme sayısı.
- **Otomatik Zamanlayıcı & Alarmlar:** Belirlenen dakikada bir tüm sunucuları paralel tarar; Disk/RAM eşik aşımı veya erişim kesintisinde uyarı üretir.
- **Toplu İçe Aktarma & CSV Rapor:** IP listesini yapıştırıp toplu sunucu ekleme ve tek tıkla CSV envanter raporu indirme.

## Kurulum ve Çalıştırma

```bash
git clone https://github.com/ferdikocaa/sunucu-envanter.git
cd sunucu-envanter
PYTHONPATH=. python3 app/server.py
```

Tarayıcıda açın: `http://127.0.0.1:8090`

## Geri Bildirim
Öneri ve hata bildirimleri için [Issues](https://github.com/ferdikocaa/sunucu-envanter/issues) veya Discussions bölümünü kullanabilirsiniz.

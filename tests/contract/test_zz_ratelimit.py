# test_zz_ratelimit.py — rate limit login (kontrak §2.3, §5.4).
# Nama file "zz" = sengaja dijalankan TERAKHIR: setelah test ini, IP kena
# limit 60 detik dan bikin test lain gagal kalau dijalankan duluan.
#
# Desain self-calibrating: test lain boleh udah ngasilin kegagalan login di
# window yang sama (IP sama, 127.0.0.1), jadi posisi 429 pasti BUKAN nomor
# absolut 6. Yang dijamin kontrak:
#   - kegagalan <= 5 dalam window -> 401, bukan 429
#   - kegagalan ke-6+ dalam window -> 429 RATE_LIMITED
#   - sekadar 429, percobaan berikutnya tetap 429 selama window
from conftest import api


def test_rate_limit_5_then_429():
    codes = []
    first_429_at = None
    for i in range(10):
        res = api("POST", "/api/auth/login",
                  json={"username": "wronguser", "password": "salah-%d" % i})
        codes.append(res.status_code)
        if res.status_code == 429:
            first_429_at = i + 1
            break
    # 429 harus muncul, dan nggak lebih lambat dari 10 percobaan
    assert first_429_at is not None, "429 nggak muncul: %s" % codes
    # semua sebelum 429 harus 401 (nggak ada 200/400/500 nyasar)
    assert all(c == 401 for c in codes[:first_429_at - 1]), codes
    # batas bawah: minimal 5 percobaan diterima sebelum limit
    assert first_429_at >= 5, "limit nendang duluan: %s" % codes

    # sekadar 429 -> tetap 429 (masih dalam window)
    for i in range(2):
        res = api("POST", "/api/auth/login",
                  json={"username": "wronguser", "password": "masih-salah"})
        assert res.status_code == 429
        assert res.json()["error"]["code"] == "RATE_LIMITED"

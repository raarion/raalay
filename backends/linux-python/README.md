# RaaLay — Backend Linux (Python 3)

Implementasi kontrak `docs/api-contract.md` di Linux pakai stdlib Python 3
(Tanpa dependency eksternal — `ThreadingHTTPServer`).

## Jalan cepat (dari root repo)

```bash
cd backends/linux-python
python3 raalay.py                     # default port 8080, transfer root ~/RaaLay
python3 raalay.py --port 9000 --dir ~/transfer --no-browser
```

Startup nge-print password host (acak 8 karakter) + URL UI host
(`?host_token=...` untuk auto-login). Browser kebuka otomatis kecuali
`--no-browser`.

## Install

```bash
./install.sh    # copy ke ~/.local/share/raalay + launcher ~/.local/bin/raalay
```

## Opsi

| Opsi           | Default       | Catatan                                   |
|----------------|---------------|-------------------------------------------|
| `--port`       | 8080          | Kepakai → cari kosong berikutnya 8080–8180 |
| `--dir`        | `~/RaaLay`    | Transfer root; dibikin kalau belum ada     |
| `--password`   | acak          | Password guest (`RAALAY_PASSWORD` env)     |
| `--frontend`   | repo frontend | Override lokasi folder frontend            |

## Uji kontrak

```bash
# dari root repo, server jalan di 8080:
RAALAY_BASE_URL=http://127.0.0.1:8080 pytest tests/contract/ -v
```

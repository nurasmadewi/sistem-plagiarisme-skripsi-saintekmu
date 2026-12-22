# Sistem Pendeteksi Plagiarisme Tugas Akhir (Rabin-Karp)

Aplikasi web untuk mendeteksi kemiripan dokumen tugas akhir (`.docx` / `.pdf`) menggunakan algoritma **Rabin-Karp**, dibuat untuk Universitas Saintek Muhammadiyah. Dokumen yang diunggah dibandingkan dengan seluruh arsip skripsi di database, lalu hasilnya ditampilkan per bab dengan bagian yang mirip ditandai kuning dan dapat diunduh sebagai laporan PDF.

Skripsi: *Sistem Pendeteksi Dokumen Menggunakan Algoritma Rabin-Karp untuk Mendeteksi Plagiarisme Tugas Akhir di Universitas Saintek Muhammadiyah* (Buyung Jayeng Abi Wicaksono, NIM 2201030001).

## Fitur

- **Mahasiswa**: login dengan NIM, unggah dokumen, lihat hasil per bab, unduh laporan PDF, riwayat pemeriksaan.
- **Kaprodi** (satu per program studi): memantau mahasiswa prodinya per angkatan, melihat hasil per bab, dan mengunduh laporan PDF. Kaprodi tidak mengatur batas kemiripan.
- **Admin**: kelola arsip skripsi pembanding, daftar mahasiswa (termasuk impor Excel), akun kaprodi/admin, dan pengaturan batas kemiripan serta panjang potongan kata.
- Bagian yang tidak diperiksa (sampul, kata pengantar, daftar isi, dst.) otomatis dikecualikan; bab diproses terpisah.
- Dokumen selalu dibandingkan dengan **semua** dokumen di database, lintas program studi.

## Cara kerja singkat

1. Teks dinormalisasi: huruf kecil, hapus tanda baca dan stopword, stemming bahasa Indonesia (PySastrawi).
2. Teks dipotong menjadi rangkaian **k kata** (bawaan k = 3), tiap potongan di-hash dengan Rabin-Karp (rolling hash), lalu dicocokkan dan diverifikasi.
3. Kemiripan `P = S / T × 100` (S = potongan yang sama, T = seluruh potongan).
4. Kategori bawaan: **Diterima** ≤ 20%, **Perlu revisi** 20–50%, **Plagiarisme** > 50%. Batas dapat diubah oleh admin.

## Teknologi

Python 3 · Flask · **SQLite** (satu file, tanpa server database terpisah, tanpa MySQL) · PySastrawi · pdfplumber · python-docx · openpyxl · PyMuPDF

## Instalasi

Butuh **Python 3.10+** dan **Git**.

```bash
git clone https://github.com/nurasmadewi/sistem-plagiarisme-skripsi-saintekmu.git
cd sistem-plagiarisme-skripsi-saintekmu/app

python -m venv venv
venv\Scripts\activate            # Linux/macOS: source venv/bin/activate

pip install -r requirements.txt
python app.py
```

Buka <http://127.0.0.1:5000> lalu masuk sebagai admin awal:

| Email | Password |
|---|---|
| `admin@saintekmu.ac.id` | `admin123` |

Setelah login, pengguna langsung masuk ke halamannya. Password dapat diganti kapan saja lewat menu **Profil** > **Reset Password** (berlaku untuk admin, kaprodi, dan mahasiswa).

## Database

- Memakai **SQLite**. File `app/plagiasi.db` dibuat otomatis saat aplikasi pertama dijalankan (tidak ikut di repo).
- Skema dan data awal ada di [`database/plagiasi.sql`](database/plagiasi.sql). Untuk membuat database manual:
  ```bash
  sqlite3 app/plagiasi.db < database/plagiasi.sql
  ```
- Untuk melihat isinya, buka `app/plagiasi.db` dengan [DB Browser for SQLite](https://sqlitebrowser.org/dl/).
- Tabel: `users`, `docs`, `results`, `settings`.

## Konfigurasi (opsional)

| Variabel lingkungan | Fungsi | Bawaan |
|---|---|---|
| `SECRET_KEY` | kunci sesi login; isi teks acak panjang agar login tidak hilang saat restart | acak tiap start |
| `DB_PATH` | lokasi file database | `app/plagiasi.db` |

Agar bisa diakses dari komputer lain di jaringan: `python -m flask --app app run --host 0.0.0.0 --port 5000`.

## Pengujian

```bash
cd app
python -m pytest -q
```

## Struktur

```
app/
  app.py            aplikasi Flask (halaman, login, hasil, PDF)
  detector.py       algoritma Rabin-Karp dan pengolahan teks
  templates/        halaman HTML
  static/           CSS, font, logo
  test_*.py         tes otomatis
  requirements.txt  daftar pustaka
database/
  plagiasi.sql      skema dan data awal
```

## Catatan

- Server bawaan Flask hanya untuk pengembangan dan skala kecil. Belum ada HTTPS dan token CSRF, jadi pakai di jaringan internal.
- PDF hasil pindai (gambar) tidak dapat dibaca; dokumen harus berisi teks.
- PyMuPDF berlisensi AGPL-3.0 (atau lisensi komersial).

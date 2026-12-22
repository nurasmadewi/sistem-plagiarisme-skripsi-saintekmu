-- =====================================================================
-- Database  : Sistem Pendeteksi Dokumen Plagiarisme (Rabin-Karp)
-- Universitas Saintek Muhammadiyah
-- DBMS      : SQLite 3  (file basis data: app/plagiasi.db)
-- Cara pakai: sqlite3 plagiasi.db < plagiasi.sql   (atau jalankan di DB Browser for SQLite)
--
-- Catatan   : aplikasi membuat database ini sendiri saat pertama dijalankan,
--             file ini untuk dokumentasi, pembuatan manual, atau pemulihan.
-- Akun awal : email admin@saintekmu.ac.id, password admin123 (wajib diganti saat login pertama)
-- =====================================================================

PRAGMA foreign_keys = OFF;

-- ---------------------------------------------------------------------
-- 1. users : seluruh akun (admin, kaprodi, mahasiswa)
--    admin     : login dengan email, prodi kosong
--    kaprodi   : login dengan email, prodi = program studi yang dipimpin
--    mahasiswa : login dengan NIM (username = NIM), password awal = tanggal lahir DDMMYYYY
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id        INTEGER PRIMARY KEY,
    username  TEXT UNIQUE,            -- NIM untuk mahasiswa; nama pengguna otomatis untuk admin/kaprodi
    pw        TEXT,                   -- hash password (bukan teks asli)
    role      TEXT,                   -- 'admin' | 'kaprodi' | 'mahasiswa'
    nama      TEXT,
    email     TEXT,                   -- dipakai login admin/kaprodi, harus unik
    lahir     TEXT,                   -- tanggal lahir (YYYY-MM-DD), khusus mahasiswa
    prodi     TEXT,                   -- Teknik Informatika | Sistem Informasi | Sains Data
    fakultas  TEXT,                   -- Fakultas Ilmu Komputer
    angkatan  TEXT                    -- tahun masuk, mis. 2022 (khusus mahasiswa)
);

-- ---------------------------------------------------------------------
-- 2. docs : dokumen yang diperiksa mahasiswa dan arsip skripsi pembanding
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS docs (
    id       INTEGER PRIMARY KEY,
    owner    INTEGER,                 -- users.id pengunggah
    title    TEXT,                    -- judul (dibaca dari halaman sampul, bila tidak ada: nama file)
    norm     TEXT,                    -- teks hasil normalisasi (lowercase, tanpa stopword, stemming)
    created  TEXT DEFAULT CURRENT_TIMESTAMP,
    secs     REAL,                    -- waktu proses (detik)
    nilai    TEXT,                    -- tidak dipakai lagi (penilaian dosen dihapus), dipertahankan agar data lama aman
    catatan  TEXT,                    -- tidak dipakai lagi
    jenis    TEXT DEFAULT 'periksa',  -- 'periksa' (unggahan mahasiswa) | 'arsip' (pembanding dari admin)
    penulis  TEXT,                    -- khusus arsip
    tahun    TEXT,                    -- khusus arsip
    prodi    TEXT,                    -- khusus arsip
    nim      TEXT,                    -- khusus arsip
    skip     TEXT,                    -- JSON: bagian yang tidak diperiksa (sampul, daftar isi, dst.)
    teks     TEXT                     -- teks asli dokumen untuk tampilan hasil per bab dan PDF
);

-- ---------------------------------------------------------------------
-- 3. results : hasil perbandingan satu dokumen dengan tiap dokumen lain
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS results (
    doc      INTEGER,                 -- docs.id yang diperiksa
    other    INTEGER,                 -- docs.id pembanding
    percent  REAL,                    -- kemiripan P = S / T x 100
    matched  TEXT                     -- potongan kata yang sama, satu per baris
);

-- ---------------------------------------------------------------------
-- 4. settings : pengaturan sistem
--    k = 'ok' | 'plag' | 'k'                  -> bawaan admin
--    k = 'ok:<prodi>' | 'plag:<prodi>'        -> batas khusus prodi, ditetapkan kaprodi
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS settings (
    k  TEXT PRIMARY KEY,
    v  TEXT
);

-- ---------------------------------------------------------------------
-- 5. logs : catatan aktivitas (login, tambah/hapus data, dst.)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS logs (
    id    INTEGER PRIMARY KEY,
    at    TEXT DEFAULT CURRENT_TIMESTAMP,
    who   TEXT,
    what  TEXT
);

-- ---------------------------------------------------------------------
-- Data awal
-- ---------------------------------------------------------------------
-- Batas bawaan: Diterima 0-20%, Perlu revisi 20-50%, Plagiarisme di atas 50%; potongan 3 kata
INSERT OR IGNORE INTO settings (k, v) VALUES ('ok', '20'), ('plag', '50'), ('k', '3');

-- Akun admin awal (password admin123, hash di bawah). Wajib diganti saat login pertama.
INSERT OR IGNORE INTO users (username, pw, role, nama, email)
VALUES ('admin', 'scrypt:32768:8:1$HFmDHS042dgB3GV5$1f342fe811c7c41f019bd5cfef52fc2c231558e16822e5a44b261cf4fb78bc9d4f53fca978f1475b0b298c33b06dfa80211d4f00030425d0e8677d4d565030e5', 'admin', 'Administrator', 'admin@saintekmu.ac.id');

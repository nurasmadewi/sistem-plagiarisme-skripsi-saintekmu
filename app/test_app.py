import io, os, tempfile
import docx

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
import app as A


def mk(text):
    d = docx.Document(); d.add_paragraph(text); b = io.BytesIO(); d.save(b); b.seek(0); return b


def login(c, u, p):
    return c.post("/login", data=dict(username=u, password=p), follow_redirects=True)


def daftar_mhs(adm, nim, nama="Mahasiswa Uji", lahir="17-08-2003"):
    adm.post("/mahasiswa", data=dict(aksi="tambah", nim=nim, nama=nama, lahir=lahir, prodi="Teknik Informatika"))


def test_alur_lengkap():
    c = A.app.test_client()
    login(c, "admin@saintekmu.ac.id", "admin123")
    c.post("/mahasiswa", data=dict(aksi="tambah", nim="2201030011", nama="Mhs Uji", lahir="2003-08-17", prodi="Teknik Informatika"))
    c.post("/mahasiswa", data=dict(aksi="tambah", nim="2201030012", nama="Mhs Lain Prodi", lahir="2003-08-17", prodi="Sains Data"))
    assert b"Login dengan email: kti@kampus.id" in c.post("/users", data=dict(nama="Kaprodi TI", email="kti@kampus.id", password="rahasia1", role="kaprodi", prodi="Teknik Informatika"), follow_redirects=True).data
    assert b"harus punya program studi" in c.post("/users", data=dict(nama="Kaprodi X", email="kx@kampus.id", password="rahasia1", role="kaprodi", prodi=""), follow_redirects=True).data
    c.post("/users", data=dict(nama="Kaprodi SD", email="ksd@kampus.id", password="rahasia1", role="kaprodi", prodi="Sains Data"))
    teks = "Sistem pendeteksi plagiarisme menggunakan algoritma Rabin-Karp untuk dokumen tugas akhir mahasiswa universitas"
    c.post("/arsip", data=dict(files=(mk(teks), "korpus.docx"), penulis="Andi", tahun="2020"))  # korpus oleh admin
    c.get("/logout")

    login(c, "2201030011", "17082003")
    r = c.post("/upload", data=dict(file=(mk(teks), "skripsi.docx")), follow_redirects=True)
    assert b"100.00%" in r.data and b"korpus.docx" in r.data
    assert c.get("/users").status_code == 403 and c.get("/prodi").status_code == 403
    assert b"Gagal membaca file: Format harus" in c.post("/upload", data=dict(file=(io.BytesIO(b"x"), "a.txt")), follow_redirects=True).data
    c.get("/logout")

    # mahasiswa prodi lain memeriksa dokumen yang sama: dibandingkan dengan SEMUA dokumen di database (lintas prodi)
    login(c, "2201030012", "17082003")
    r = c.post("/upload", data=dict(file=(mk(teks), "skripsi2.docx")), follow_redirects=True).data
    assert b"skripsi.docx" in r and b"korpus.docx" in r
    c.get("/logout")

    # kaprodi TI: hanya melihat mahasiswa & hasil prodinya
    login(c, "kti@kampus.id", "rahasia1")
    r = c.get("/prodi/2022").data
    assert b"Mhs Uji" in r and b"Mhs Lain Prodi" not in r and b"Plagiarisme" in r
    assert c.get("/dashboard").status_code == 200 and c.get("/doc/2").status_code == 200 and c.get("/doc/2/pdf").status_code == 200
    assert c.get("/doc/3").status_code == 404 and c.get("/doc/3/pdf").status_code == 404  # dokumen mahasiswa prodi lain
    assert c.get("/doc/1").status_code == 404  # arsip
    assert all(c.get(p).status_code == 403 for p in ("/dokumen", "/users", "/mahasiswa")) and c.post("/arsip").status_code == 403
    assert b"Penilaian dosen" not in c.get("/doc/2").data
    # kaprodi hanya melihat hasil: tidak ada menu/halaman Pengaturan, tidak ada kalimat keputusan akhir
    assert c.get("/pengaturan").status_code == 403 and c.post("/pengaturan", data=dict(ok="95", plag="99")).status_code == 403
    assert b'href="/pengaturan"' not in c.get("/dashboard").data and b"Keputusan akhir" not in c.get("/dashboard").data
    import pymupdf
    teks = " ".join(pg.get_text() for pg in pymupdf.open("pdf", c.get("/doc/2/pdf").data)).replace("\n", " ")
    assert "keputusan akhir" not in teks.lower() and "alat bantu untuk melihat hasil pemeriksaan" in teks
    # batas khusus prodi lama (diset kaprodi) tidak dipakai; semua prodi memakai batas admin
    con = A.sqlite3.connect(A.DB); con.executemany("INSERT OR REPLACE INTO settings VALUES(?,?)", [("ok:Teknik Informatika", "95"), ("plag:Teknik Informatika", "99")]); con.commit(); con.close()
    assert b"kemiripan &gt; 20%" in c.get("/dashboard").data and b"kemiripan &gt; 95%" not in c.get("/dashboard").data
    c.get("/logout")
    login(c, "2201030011", "17082003")  # mahasiswa TI memakai batas admin
    assert b"0&ndash;20%" in c.get("/dashboard").data and b"Keputusan akhir" not in c.get("/dashboard").data
    c.get("/logout")
    login(c, "ksd@kampus.id", "rahasia1")
    assert b"kemiripan &gt; 20%" in c.get("/dashboard").data and b"Mhs Uji" not in c.get("/prodi/2022").data
    assert b"Plagiarisme" in c.get("/prodi/2022").data
    assert c.get("/pengaturan").status_code == 403


def test_mahasiswa_didaftarkan_admin():
    c = A.app.test_client()
    assert c.get("/").headers["Location"].endswith("/login")
    assert c.get("/daftar").status_code == 404  # form daftar mandiri dihapus
    adm = A.app.test_client(); login(adm, "admin@saintekmu.ac.id", "admin123")
    assert b"Mahasiswa didaftarkan" in adm.post("/mahasiswa", data=dict(aksi="tambah", nim="2201030099", nama="Budi Santoso", lahir="17-08-2003", prodi="Teknik Informatika"), follow_redirects=True).data
    assert b"sudah terdaftar" in adm.post("/mahasiswa", data=dict(aksi="tambah", nim="2201030099", nama="Budi", lahir="17-08-2003", prodi="Sains Data"), follow_redirects=True).data
    assert b"NIM harus" in adm.post("/mahasiswa", data=dict(aksi="tambah", nim="abc", nama="Budi", lahir="17-08-2003", prodi="Sains Data"), follow_redirects=True).data
    assert b"Tanggal lahir tidak valid" in adm.post("/mahasiswa", data=dict(aksi="tambah", nim="2201030088", nama="Budi", lahir="31-02-2003", prodi="Sains Data"), follow_redirects=True).data
    # impor Excel: judul kolom urutan bebas, NIM numerik, tanggal sebagai sel tanggal / teks; 1 baris salah
    import datetime, openpyxl
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(["Nama", "NIM", "Tanggal Lahir", "Program Studi"])
    ws.append(["Siti A", 2201030077, datetime.datetime(2002, 1, 1), "Sistem Informasi"])
    ws.append(["Rani B", "2201030078", "31-12-2001", "S1 Sains Data"])
    ws.append(["Dewi", "2201030079", "bukan-tanggal", "Sistem Informasi"])
    ws.append(["Eko", "2201030080", "01-01-2002", "Ilmu Hukum"])
    buf = io.BytesIO(); wb.save(buf); buf.seek(0)
    r = adm.post("/mahasiswa", data=dict(aksi="impor", file=(buf, "mhs.xlsx")), follow_redirects=True)
    assert b"2 mahasiswa didaftarkan" in r.data and b"2 dilewati" in r.data and b"baris 4" in r.data and b"Program studi harus" in r.data
    assert b"tidak bisa dibaca" in adm.post("/mahasiswa", data=dict(aksi="impor", file=(io.BytesIO(b"bukan excel"), "x.xlsx")), follow_redirects=True).data
    assert adm.get("/mahasiswa/template.xlsx").data[:2] == b"PK"  # berkas xlsx (zip)
    # login pakai NIM + tanggal lahir (DDMMYYYY); password salah ditolak
    c.post("/login", data=dict(username="2201030099", password="17082003"))
    assert b"Budi Santoso" in c.get("/dashboard").data
    c.get("/logout")
    assert b"salah" in c.post("/login", data=dict(username="2201030099", password="123456"), follow_redirects=True).data
    # ubah + reset password ke tanggal lahir baru
    uid = A.sqlite3.connect(A.DB).execute("SELECT id FROM users WHERE username='2201030099'").fetchone()[0]
    assert b"Data mahasiswa disimpan" in adm.post("/mahasiswa", data=dict(aksi="ubah", id=uid, nama="Budi S", lahir="2003-09-18", prodi="Sistem Informasi", reset="1"), follow_redirects=True).data
    c.post("/login", data=dict(username="2201030099", password="18092003"))
    assert b"Budi S" in c.get("/dashboard").data
    assert c.get("/users").status_code == 403 and c.get("/mahasiswa").status_code == 403
    # mahasiswa tidak muncul di halaman Pengguna staf
    assert b"2201030099" not in adm.get("/users").data and b"2201030099" in adm.get("/mahasiswa").data
    assert b"dihapus" in adm.post("/mahasiswa", data=dict(aksi="hapus", id=uid), follow_redirects=True).data


def test_fitur_admin():
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123")
    for p in ("/dashboard", "/dokumen", "/mahasiswa", "/users", "/pengaturan", "/profil"):
        assert c.get(p).status_code == 200, p
    # pengguna: tambah, kelola, hapus
    assert b"Login dengan email: d2@k.id" in c.post("/users", data=dict(nama="D Dua", email="d2@k.id", password="rahasia1", role="kaprodi", prodi="Teknik Informatika"), follow_redirects=True).data
    uid = A.sqlite3.connect(A.DB).execute("SELECT id FROM users WHERE username='d.dua'").fetchone()[0]
    assert b"Perubahan disimpan" in c.post(f"/users/{uid}", data=dict(nama="Baru Dua", email="d2@k.id", prodi="Sistem Informasi", password="passbaru1"), follow_redirects=True).data
    assert b"dihapus" in c.post(f"/users/{uid}/hapus", follow_redirects=True).data
    assert b"Tidak bisa menghapus akun" in c.post("/users/1/hapus", follow_redirects=True).data  # diri sendiri
    # pengaturan: ambang diubah mempengaruhi label
    assert b"harus lebih kecil" in c.post("/pengaturan", data=dict(ok=60, plag=50, k=3), follow_redirects=True).data
    assert b"Pengaturan disimpan" in c.post("/pengaturan", data=dict(ok=30, plag=60, k=3), follow_redirects=True).data
    assert b'value="30"' in c.get("/pengaturan").data
    assert b"dikembalikan ke bawaan" in c.post("/pengaturan", data=dict(reset="1"), follow_redirects=True).data
    assert b'value="20"' in c.get("/pengaturan").data
    # profil: ganti password
    assert b"Password lama salah" in c.post("/profil", data=dict(aksi="password", lama="x", baru="abcdef", baru2="abcdef"), follow_redirects=True).data
    # hapus dokumen
    c.post("/arsip", data=dict(files=(mk("kalimat uji coba hapus dokumen dari database pembanding sistem"), "hapus.docx")))
    assert b"sudah ada" in c.post("/arsip", data=dict(files=(mk("kalimat uji coba hapus dokumen dari database pembanding sistem"), "lagi.docx")), follow_redirects=True).data
    did = A.sqlite3.connect(A.DB).execute("SELECT id FROM docs WHERE title='hapus.docx' AND jenis='arsip'").fetchone()[0]
    assert b"Data dokumen disimpan" in c.post(f"/doc/{did}/edit", data=dict(title="hapus2.docx", prodi="TI", penulis="X", nim="123456", tahun="2021"), follow_redirects=True).data
    assert b"Dokumen dihapus" in c.post(f"/doc/{did}/hapus", follow_redirects=True).data
    assert b"hapus2.docx" not in c.get("/dokumen").data
    assert c.get("/pengaturan/backup").status_code == 404  # fitur backup dihapus
    c.get("/logout")
    m = A.app.test_client(); login(m, "2201030011", "17082003")
    assert all(m.get(p).status_code == 403 for p in ("/users", "/mahasiswa", "/pengaturan"))


def test_gabungan():
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123")
    a = "pengujian sistem deteksi plagiarisme dokumen skripsi mahasiswa universitas saintek"
    b = "penerapan algoritma rabin karp untuk mencari kesamaan teks tugas akhir kampus"
    c.post("/arsip", data=dict(files=[(mk(a), "a.docx"), (mk(b), "b.docx")]))
    daftar_mhs(c, "2201030055"); c.get("/logout")
    login(c, "2201030055", "17082003")
    r = c.post("/upload", data=dict(file=(mk(a + " " + b), "gabung.docx")), follow_redirects=True)
    import re
    gab = float(re.search(rb"<b>([\d.]+)%</b><small>Kemiripan gabungan", r.data).group(1))
    top = float(re.search(rb"Kemiripan tertinggi.*?([\d.]+)%", r.data, re.S).group(1))
    assert gab > top > 0  # tiap arsip hanya ~50%, gabungan lebih besar


def test_pagination():
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123")
    for n in range(25):
        daftar_mhs(c, f"77000{n:02d}", nama=f"Mhs Page {n:02d}")
    p1, p3 = c.get("/mahasiswa").data, c.get("/mahasiswa?page=3").data
    assert b"Menampilkan 1&ndash;10 dari" in p1 and b"7700000" in p1 and b"7700010" not in p1
    assert b"7700024" in c.get("/mahasiswa?page=999").data  # halaman melebihi batas -> halaman terakhir
    assert b"page=2" in p1 and b"aria-current" in p3
    assert b"q=Page" in c.get("/mahasiswa?q=Page&page=2").data  # pencarian terbawa saat pindah halaman
    assert c.get("/mahasiswa?page=abc").status_code == 200


def test_filter_prodi():
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123")
    c.post("/mahasiswa", data=dict(aksi="tambah", nim="8800001", nama="Anak Sains", lahir="01-01-2005", prodi="Sains Data"))
    c.post("/mahasiswa", data=dict(aksi="tambah", nim="8800002", nama="Anak Info", lahir="01-01-2005", prodi="Teknik Informatika"))
    r = c.get("/mahasiswa?prodi=Sains+Data").data
    assert b"Anak Sains" in r and b"Anak Info" not in r
    assert b"Anak Info" in c.get("/mahasiswa?prodi=Teknik+Informatika&q=Anak").data
    assert c.get("/dokumen?prodi=Sains+Data").status_code == 200


def test_halaman_pengguna():
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123")
    daftar_mhs(c, "6600001", nama="Mhs Tersembunyi")
    c.post("/users", data=dict(nama="Dosen Sembilan", email="d9@k.id", password="rahasia1", role="kaprodi", prodi="Teknik Informatika"))
    r = c.get("/users").data
    assert b"d9@k.id" in r and b"Mhs Tersembunyi" not in r and b"6600001" not in r  # mahasiswa tidak tampil
    assert b"d9@k.id" in c.get("/users?role=kaprodi").data and b"d9@k.id" not in c.get("/users?role=admin").data
    assert b"d9@k.id" in c.get("/users?q=Sembilan").data
    assert b"role harus admin atau kaprodi" in c.post("/users", data=dict(nama="Nama Valid", email="v@k.id", password="rahasia1", role="mahasiswa"), follow_redirects=True).data
    # ubah akun sendiri tanpa field role (select terkunci di popup)
    assert b"Perubahan disimpan" in c.post("/users/1", data=dict(nama="Admin Utama", email="admin@saintekmu.ac.id"), follow_redirects=True).data
    assert c.get("/users/1").status_code == 302  # GET lama diarahkan ke daftar


def test_log_aktivitas_dihapus():
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123")
    assert c.get("/log").status_code == 404 and b"Log Aktivitas" not in c.get("/dashboard").data


def test_profil():
    adm = A.app.test_client(); login(adm, "admin@saintekmu.ac.id", "admin123")
    daftar_mhs(adm, "5500001", nama="Nama Asli")
    m = A.app.test_client(); login(m, "5500001", "17082003")
    r = m.get("/profil").data
    assert b"masih password awal" in r and b"Teknik Informatika" in r and b"17-08-2003" in r and b"Reset Password" in r
    m.post("/profil", data=dict(aksi="data", nama="Nama Diubah"))
    r = m.get("/profil").data
    assert b"Nama Asli" in r and b"Nama Diubah" not in r   # mahasiswa tidak bisa mengubah data
    assert b"Email" not in r and b"Edit Profil" not in r and b"dlg-edit" not in r
    assert b"Password baru harus berbeda" in m.post("/profil", data=dict(aksi="password", lama="17082003", baru="17082003", baru2="17082003"), follow_redirects=True).data
    assert b"Konfirmasi password" in m.post("/profil", data=dict(aksi="password", lama="17082003", baru="abcdef", baru2="abcdeg"), follow_redirects=True).data
    assert b"Password diganti" in m.post("/profil", data=dict(aksi="password", lama="17082003", baru="rahasiabaru", baru2="rahasiabaru"), follow_redirects=True).data
    assert b"masih password awal" not in m.get("/profil").data
    assert b'name="nama"' in adm.get("/profil").data  # admin/dosen boleh ubah nama


def test_bagian_dikecualikan():
    adm = A.app.test_client(); login(adm, "admin@saintekmu.ac.id", "admin123")
    daftar_mhs(adm, "5500002")
    m = A.app.test_client(); login(m, "5500002", "17082003")

    def berkas():
        d = docx.Document()
        for p in ["UNIVERSITAS CONTOH", "JUDUL SKRIPSI UJI", "LEMBAR PERSETUJUAN", "kalimat persetujuan pembimbing rahasia", "BAB I", "PENDAHULUAN",
                  "isi pendahuluan tentang pendeteksi dokumen plagiarisme"]:
            d.add_paragraph(p)
        b = io.BytesIO(); d.save(b); b.seek(0); return b
    norm = lambda: A.sqlite3.connect(A.DB).execute("SELECT norm FROM docs ORDER BY id DESC LIMIT 1").fetchone()[0]
    # popup: daftar bagian yang bisa dicentang
    j = m.post("/upload/bagian", data=dict(file=(berkas(), "uji.docx"))).get_json()
    assert [b["label"] for b in j["bagian"]] == ["Halaman sampul", "Lembar Persetujuan"]
    # teks sebelum Bab I (sampul, persetujuan) otomatis tidak diperiksa walau tidak dicentang, dan dicatat
    r = m.post("/upload", data=dict(file=(berkas(), "uji.docx")), follow_redirects=True).data
    assert b"Teks sebelum Bab I" in r and "rahasia" not in norm() and "deteksi" in norm()
    # yang dicentang tetap tercatat dengan namanya
    ids = [str(j["bagian"][1]["id"])]
    r = m.post("/upload", data=dict(file=(berkas(), "uji.docx"), skip=ids), follow_redirects=True).data
    assert b"Lembar Persetujuan" in r and "rahasia" not in norm()
    # dokumen tanpa judul bab dikenali: tidak ada daftar
    assert m.post("/upload/bagian", data=dict(file=(mk("teks biasa tanpa bab apa pun"), "b.docx"))).get_json()["bagian"] == []


def test_hasil_per_bab_dan_pdf():
    import re
    adm = A.app.test_client(); login(adm, "admin@saintekmu.ac.id", "admin123")
    arsip = "BAB I\nPENDAHULUAN\nsistem pendeteksi dokumen plagiarisme menggunakan algoritma rabin karp untuk tugas akhir mahasiswa kampus"
    adm.post("/arsip", data=dict(files=[(mk(arsip.replace("\n", " ")), "arsip.docx")]))
    daftar_mhs(adm, "5500003")
    m = A.app.test_client(); login(m, "5500003", "17082003")
    d = docx.Document()
    for p in ["JUDUL UJI", "ABSTRAK", "ringkasan penelitian singkat", "BAB I", "PENDAHULUAN",
              "sistem pendeteksi dokumen plagiarisme menggunakan algoritma rabin karp untuk tugas akhir mahasiswa kampus",
              "BAB II", "LANDASAN TEORI", "kalimat lain yang sama sekali berbeda dengan arsip manapun juga"]:
        d.add_paragraph(p)
    b = io.BytesIO(); d.save(b); b.seek(0)
    r = m.post("/upload", data=dict(file=(b, "uji.docx")), follow_redirects=True)
    h = r.data.decode()
    assert "Hasil pemeriksaan per bab" in h and "Bab I" in h and "Bab II" in h and "Abstrak" in h and "Awal dokumen" not in h
    assert '<mark class="hl"' in h and "Unduh PDF" in h
    did = int(re.search(r'href="/doc/(\d+)/pdf"', h).group(1))
    p = m.get(f"/doc/{did}/pdf")
    assert p.status_code == 200 and p.mimetype == "application/pdf" and p.data[:4] == b"%PDF"
    import pymupdf
    teks = "".join(pg.get_text() for pg in pymupdf.open("pdf", p.data))
    assert "Laporan Hasil Pemeriksaan" in teks and "Tanggal pemeriksaan" in teks and "Bab I" in teks and "5500003" in teks
    # mahasiswa lain tidak boleh mengunduh
    daftar_mhs(adm, "5500004"); o = A.app.test_client(); login(o, "5500004", "17082003")
    assert o.get(f"/doc/{did}/pdf").status_code == 404


def test_judul_dari_sampul():
    adm = A.app.test_client(); login(adm, "admin@saintekmu.ac.id", "admin123")
    daftar_mhs(adm, "5500005")
    m = A.app.test_client(); login(m, "5500005", "17082003")
    d = docx.Document()
    for p in ["SISTEM PENDETEKSI DOKUMEN MENGGUNAKAN ALGORITMA RABIN KARP", "SKRIPSI", "Oleh:", "Budi Santoso", "NIM 5500005", "BAB I", "PENDAHULUAN", "isi bab satu"]:
        d.add_paragraph(p)
    b = io.BytesIO(); d.save(b); b.seek(0)
    r = m.post("/upload", data=dict(file=(b, "file_asal_asalan.docx")), follow_redirects=True).data
    assert b"Sistem Pendeteksi Dokumen Menggunakan Algoritma Rabin Karp" in r and b"file_asal_asalan" not in r
    # tanpa sampul yang terbaca: pakai nama file
    assert b"polos.docx" in m.post("/upload", data=dict(file=(mk("teks biasa saja"), "polos.docx")), follow_redirects=True).data


def test_pdf_dokumen_lama_tanpa_teks():
    adm = A.app.test_client(); login(adm, "admin@saintekmu.ac.id", "admin123")
    daftar_mhs(adm, "5500006")
    m = A.app.test_client(); login(m, "5500006", "17082003")
    m.post("/upload", data=dict(file=(mk("teks biasa saja"), "lama.docx")))
    con = A.sqlite3.connect(A.DB); did = con.execute("SELECT MAX(id) FROM docs").fetchone()[0]
    con.execute("UPDATE docs SET teks=NULL WHERE id=?", (did,)); con.commit()
    h = m.get(f"/doc/{did}").data
    assert b"Unduh PDF" in h and b"Periksa ulang dokumen" in h and b"sebelum teks asli ikut disimpan" in h
    p = m.get(f"/doc/{did}/pdf"); assert p.status_code == 200 and p.data[:4] == b"%PDF"


def test_email_login_dosen():
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123")
    assert b"Login dengan email: siti@k.id" in c.post("/users", data=dict(nama="Siti Nur", email="Siti@K.id", password="rahasia1", role="kaprodi", prodi="Teknik Informatika"), follow_redirects=True).data
    assert b"Email tidak valid atau sudah dipakai" in c.post("/users", data=dict(nama="Siti Lain", email="siti@k.id", password="rahasia1", role="kaprodi", prodi="Teknik Informatika"), follow_redirects=True).data  # email unik
    assert b"Email tidak valid" in c.post("/users", data=dict(nama="Tanpa Email", email="bukan-email", password="rahasia1", role="kaprodi", prodi="Teknik Informatika"), follow_redirects=True).data
    r = c.get("/users").data
    assert b"siti@k.id" in r and b'name="username"' not in r  # tanpa isian username; username dibuat otomatis
    for ident in ("siti@k.id", "SITI@k.id"):  # email (tidak peka huruf besar) atau username otomatis
        d = A.app.test_client(); login(d, ident, "rahasia1"); assert d.get("/dashboard").status_code == 200, ident
    # dua nama sama: username otomatis diberi angka
    c.post("/users", data=dict(nama="Siti Nur", email="siti2@k.id", password="rahasia1", role="kaprodi", prodi="Teknik Informatika"))
    assert A.sqlite3.connect(A.DB).execute("SELECT username FROM users WHERE email='siti2@k.id'").fetchone()[0] == "siti.nur2"
    # profil staf: ubah nama dan email
    d = A.app.test_client(); login(d, "siti@k.id", "rahasia1")
    assert b"Profil disimpan" in d.post("/profil", data=dict(aksi="data", nama="Siti Nurhaliza", email="siti.baru@k.id"), follow_redirects=True).data
    e = A.app.test_client(); login(e, "siti.baru@k.id", "rahasia1"); assert e.get("/dashboard").status_code == 200


def test_staf_login_email_saja():
    c = A.app.test_client()
    login(c, "admin", "admin123"); assert c.get("/dashboard").status_code == 302  # username admin ditolak
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123"); assert c.get("/dashboard").status_code == 200


def test_staf_wajib_punya_email():
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123")
    assert b"Email tidak valid" in c.post("/users/1", data=dict(nama="Admin Utama", email=""), follow_redirects=True).data
    assert b"Email tidak valid" in c.post("/profil", data=dict(aksi="data", nama="Admin", email=""), follow_redirects=True).data
    d = A.app.test_client(); login(d, "admin@saintekmu.ac.id", "admin123"); assert d.get("/dashboard").status_code == 200


def test_angkatan():
    c = A.app.test_client(); login(c, "admin@saintekmu.ac.id", "admin123")
    assert A.angkatan_dari("2201030001") == "2022" and A.angkatan_dari("ab123") is None and A.cek_angkatan("2021", "2201030001") == "2021" and A.cek_angkatan("21", "x") is None
    c.post("/mahasiswa", data=dict(aksi="tambah", nim="2301030055", nama="Mhs Angkatan Otomatis", lahir="2004-01-02", prodi="Sains Data"))  # kosong: dari NIM
    c.post("/mahasiswa", data=dict(aksi="tambah", nim="9901030056", nama="Mhs Angkatan Isi", lahir="2004-01-02", prodi="Sains Data", angkatan="2021"))  # NIM tak bisa ditebak, diisi manual
    assert b"Angkatan harus tahun 4 digit" in c.post("/mahasiswa", data=dict(aksi="tambah", nim="9901030057", nama="Angkatan Salah", lahir="2004-01-02", prodi="Sains Data", angkatan="21"), follow_redirects=True).data
    r = c.get("/mahasiswa?angkatan=2023").data
    assert b"Mhs Angkatan Otomatis" in r and b"Mhs Angkatan Isi" not in r
    uid = A.sqlite3.connect(A.DB).execute("SELECT id FROM users WHERE username='9901030056'").fetchone()[0]
    c.post("/mahasiswa", data=dict(aksi="ubah", id=uid, nama="Mhs Angkatan Isi", lahir="2004-01-02", prodi="Sains Data", angkatan="2020"))
    assert A.sqlite3.connect(A.DB).execute("SELECT angkatan FROM users WHERE id=?", (uid,)).fetchone()[0] == "2020"
    c.post("/users", data=dict(nama="Kaprodi SD2", email="ksd2@k.id", password="rahasia1", role="kaprodi", prodi="Sains Data"))
    k = A.app.test_client(); login(k, "ksd2@k.id", "rahasia1")
    r = k.get("/prodi").data  # ringkasan per angkatan dulu, belum ada nama mahasiswa
    assert b"/prodi/2020" in r and b"/prodi/2023" in r and b"Mhs Angkatan Isi" not in r
    r = k.get("/prodi/2020").data  # lalu masuk ke mahasiswa angkatan itu
    assert b"Mhs Angkatan Isi" in r and b"Mhs Angkatan Otomatis" not in r and k.get("/prodi/1999").status_code == 404
    assert b"Belum memeriksa dokumen" in k.get("/dashboard").data and b"<h3>Belum memeriksa dokumen</h3>" not in k.get("/dashboard").data
    m = A.app.test_client(); login(m, "2301030055", "02012004"); assert b"2023" in m.get("/profil").data


def test_login_langsung_masuk_ganti_password_di_profil():
    # login berhasil langsung ke dashboard, walau masih password bawaan; tidak ada paksaan ganti password
    adm = A.app.test_client(); r = login(adm, "admin@saintekmu.ac.id", "admin123")
    assert b"Dashboard" in r.data and adm.get("/dashboard").status_code == 200 and adm.get("/users").status_code == 200
    adm.post("/mahasiswa", data=dict(aksi="tambah", nim="2201030191", nama="Mhs Langsung", lahir="2003-08-17", prodi="Sistem Informasi"))
    adm.post("/users", data=dict(nama="Kaprodi W", email="kw@k.id", password="rahasia1", role="kaprodi", prodi="Sistem Informasi"))
    for ident, lama, baru, hal in (("2201030191", "17082003", "rahasia77", "/dokumen"), ("kw@k.id", "rahasia1", "rahasia88", "/dashboard")):
        c = A.app.test_client(); login(c, ident, lama)
        assert c.get(hal).status_code == 200 and c.get("/dashboard").status_code == 200  # tidak diarahkan ke profil
        assert b"Ganti password dulu" not in c.get("/profil").data and b"Reset Password" in c.get("/profil").data
        assert b"Password diganti" in c.post("/profil", data=dict(aksi="password", lama=lama, baru=baru, baru2=baru), follow_redirects=True).data
        c2 = A.app.test_client(); assert b"salah" in login(c2, ident, lama).data  # password lama tidak berlaku lagi
        login(c2, ident, baru); assert c2.get("/dashboard").status_code == 200
    # admin juga ganti password lewat profil
    assert b"Password diganti" in adm.post("/profil", data=dict(aksi="password", lama="admin123", baru="passbaru9", baru2="passbaru9"), follow_redirects=True).data
    assert b"salah" in login(A.app.test_client(), "admin@saintekmu.ac.id", "admin123").data

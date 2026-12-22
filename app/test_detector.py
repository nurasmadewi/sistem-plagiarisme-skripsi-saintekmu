from detector import metadata, normalize, similarity, rk_hash, category

A = "Sistem pendeteksi plagiarisme menggunakan algoritma Rabin-Karp berbasis teks"
B = "Algoritma Rabin-Karp digunakan dalam sistem pendeteksi plagiarisme dokumen berbasis teks"


def test_contoh_proposal_tabel_3_x():
    a, b = normalize(A, False), normalize(B, False)
    assert a[5] == "rabinkarp"
    p, matched = similarity(a, b, q=101)  # q=101 bikin collision; verifikasi isi harus membuangnya
    assert matched == ["sistem pendeteksi plagiarisme"]
    assert round(p, 2) == 16.67
    assert category(p).startswith("Diterima")
    assert [category(x) for x in (20, 20.01, 50, 50.01)] == ["Diterima (kemiripan wajar, maks. 20%)", "Perlu revisi", "Perlu revisi", "Plagiarisme"]


def test_identik_100_dan_beda_0():
    w = normalize(A)
    assert similarity(w, w)[0] == 100
    assert similarity(w, normalize("kucing makan ikan segar setiap pagi hari"))[0] == 0


def test_hash_stabil():
    assert rk_hash("a b") == rk_hash("ab")


def test_metadata_sampul():
    cover = "SISTEM PENDETEKSI DOKUMEN MENGGUNAKAN ALGORITMA RABIN KARP\nUNTUK MENDETEKSI PLAGIARISME\nSKRIPSI\nDiajukan untuk memenuhi syarat\nOleh:\nBUYUNG JAYENG ABI WICAKSONO\nNIM 2201030001\nPROGRAM STUDI TEKNIK INFORMATIKA\nUNIVERSITAS SAINTEK MUHAMMADIYAH\nJAKARTA\n2025\nBab I pendahuluan 2019"
    m = metadata(cover)
    assert m["judul"].startswith("Sistem Pendeteksi") and m["penulis"] == "Buyung Jayeng Abi Wicaksono"
    assert (m["nim"], m["prodi"], m["tahun"]) == ("2201030001", "Teknik Informatika", "2025")
    assert set(metadata("teks biasa tanpa sampul").values()) == {None}


def test_metadata_sampul_nyata():
    # format sampul kampus: "Ditulis oleh:", nama, lalu NIM polos di baris sendiri
    cover = "SISTEM PEMBELAJARAN BAHASA INGGRIS MENGGUNAKAN METODE CTL\nSKRIPSI\nDiajukan Untuk Memenuhi Tugas\nDitulis oleh:\nREYHAN RAMDHANI PUTRA\n21100003\nPROGRAM STUDI SISTEM INFORMASI\nFAKULTAS ILMU KOMPUTER\nUNIVERSITAS SAINTEK MUHAMMADIYAH\n2026\nLEMBAR PERSETUJUAN"
    m = metadata(cover)
    assert (m["penulis"], m["nim"], m["prodi"], m["tahun"]) == ("Reyhan Ramdhani Putra", "21100003", "Sistem Informasi", "2026")
    assert metadata("Judul Skripsi Contoh Panjang\nSKRIPSI\nOleh :\nCUCU S\nNIM. 2201030007\n2026")["nim"] == "2201030007"


def test_judul_singkatan():
    j = metadata("PENENTUAN SISWA TERBAIK DI SMKN 1 MAJA DAN MTS\nSKRIPSI\nOleh:\nANDI\n2026")["judul"]
    assert j == "Penentuan Siswa Terbaik di SMKN 1 Maja dan MTS"


def test_pisah_bagian():
    from detector import pisah
    t = "UNIVERSITAS X\nJUDUL\nOleh: Budi\nLEMBAR PERSETUJUAN\nsetuju oleh dosen\nDAFTAR ISI\nBAB I PENDAHULUAN 1\nABSTRAK\nisi abstrak\nBAB I\nPENDAHULUAN\nisi bab satu\nDAFTAR PUSTAKA\nAndi 2020"
    isi, skip = pisah(t)
    assert [s["label"] for s in skip] == ["Halaman sampul", "Lembar Persetujuan", "Daftar Isi", "Daftar Pustaka"]
    assert "isi abstrak" in isi and "isi bab satu" in isi and "setuju" not in isi and "Andi" not in isi
    assert pisah("teks biasa tanpa bab") == ("teks biasa tanpa bab", [])
    # PDF: nomor halaman
    _, sk = pisah("SAMPUL\n\f\nLEMBAR PENGESAHAN\nttd\n\f\nBAB I\nisi")
    assert (sk[0]["label"], sk[0]["p1"]) == ("Halaman sampul", 1) and (sk[1]["label"], sk[1]["p1"]) == ("Lembar Pengesahan", 2)


def test_pisah_entri_daftar_isi():
    from detector import pisah, bab
    t = "SAMPUL\nKATA PENGANTAR\nterima kasih\nDAFTAR ISI\nBAB I PENDAHULUAN\n1.1 Latar belakang\nBAB II LANDASAN TEORI\n2.1 Teori\nBAB I PENDAHULUAN\nisi satu yang asli\nBAB II LANDASAN TEORI\nisi dua yang asli"
    isi, sk = pisah(t)
    assert "Latar belakang" not in isi and "isi satu yang asli" in isi
    assert [b["label"] for b in bab(isi)] == ["Bab I", "Bab II"]
    # bab pertama yang tidak muncul lagi tetap dianggap isi (bukan entri daftar isi)
    assert "isi tunggal" in pisah("SAMPUL\nDAFTAR ISI\nBAB I PENDAHULUAN\nisi tunggal")[0]


def test_bab_sistematika_tidak_memecah_bab():
    from detector import bab
    t = "BAB I\nPENDAHULUAN\n" + "isi bab satu yang panjang sekali " * 10 + "\nBAB I PENDAHULUAN\nuraian singkat\nBAB II LANDASAN\nuraian dua\nBAB II\nLANDASAN TEORI\n" + "isi bab dua yang asli " * 10
    hasil = bab(t)
    assert [b["label"] for b in hasil] == ["Bab I", "Bab II"]
    assert "uraian dua" in hasil[0]["teks"] and "isi bab dua yang asli" in hasil[1]["teks"]


def test_bab_tanpa_awal_dokumen():
    from detector import bab
    t = "UNIVERSITAS X\nJUDUL\nABSTRAK\nisi abstrak\nBAB I\nPENDAHULUAN\nisi bab satu"
    assert [b["label"] for b in bab(t)] == ["Abstrak", "Bab I"]
    assert "UNIVERSITAS" not in bab(t)[0]["teks"]
    assert [b["label"] for b in bab("SAMPUL SAJA\nBAB I\nisi")] == ["Bab I"]  # tanpa abstrak, teks sebelum bab dibuang


def test_potong_awal():
    from detector import potong_awal
    t = "UNIVERSITAS X\nJUDUL\nABSTRAK\nisi abstrak\nBAB I\nPENDAHULUAN\nisi bab satu"
    isi, n = potong_awal(t)
    assert isi.startswith("ABSTRAK") and n == 3 and "UNIVERSITAS" not in isi and "BAB I" in isi
    assert potong_awal("SAMPUL\nBAB I\nisi")[0].startswith("BAB I")
    assert potong_awal("teks biasa tanpa bab") == ("teks biasa tanpa bab", 0)

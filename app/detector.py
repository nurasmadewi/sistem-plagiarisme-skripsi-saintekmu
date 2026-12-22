"""Inti deteksi plagiarisme: normalisasi -> k-kata substring -> hash Rabin Karp -> verifikasi -> persen."""
import re
from functools import lru_cache

import docx
import pdfplumber
from Sastrawi.StopWordRemover.StopWordRemoverFactory import StopWordRemoverFactory
from Sastrawi.Stemmer.StemmerFactory import StemmerFactory

D, Q, K = 256, 1_000_000_007, 3  # basis, modulus prima besar (proposal: 101), panjang substring (kata)
STOP = set(StopWordRemoverFactory().get_stop_words())
_stem = lru_cache(maxsize=None)(StemmerFactory().create_stemmer().stem)  # cache: Sastrawi lambat


def extract_text(stream, filename):
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext == "docx":
        text = "\n".join(p.text for p in docx.Document(stream).paragraphs)
    elif ext == "pdf":
        with pdfplumber.open(stream) as pdf:
            text = "\n\f\n".join(page.extract_text() or "" for page in pdf.pages)  # \f = batas halaman
    else:
        raise ValueError("Format harus .docx atau .pdf")
    if not text.strip():
        raise ValueError("Tidak ada teks (PDF hasil scan tidak didukung)")
    return text


_SKIP = re.compile(r"^(lembar\s+(persetujuan|pengesahan|pernyataan|persembahan)|halaman\s+(judul|persetujuan|pengesahan|pernyataan|persembahan)|surat\s+pernyataan|"
                   r"pernyataan(\s+keaslian)?|persetujuan|pengesahan|persembahan|motto|kata\s+pengantar|prakata|"
                   r"daftar\s+(isi|tabel|gambar|lampiran|singkatan|simbol|istilah|pustaka|referensi)|referensi|lampiran(\s+[\w.]+)?|riwayat\s+hidup)$")
_KEEP = re.compile(r"^(abstrak|abstract|pendahuluan|bab\s+([ivxl]+|\d+)(\s*[.:\-]?\s*[a-z][a-z \-/&,]{0,70})?)$")


def bagian(text):
    """Kenali bagian bukan isi (sampul, persetujuan, kata pengantar, daftar isi, daftar pustaka, lampiran).
    Kembalikan (segmen, tag, baris): tag[i] = nomor segmen milik baris i, atau None bila baris itu isi.
    Tanpa judul bab yang dikenali, tidak ada segmen (semua dianggap isi). p1/p2 (halaman) hanya untuk PDF."""
    paged, page, mode, cur, found = "\f" in text, 1, "skip", None, False
    segs, tag, baris = [], [], text.split("\n")
    judul = lambda r: re.sub(r"\s*[.:]+$", "", re.sub(r"[\s\f]+", " ", r).strip()).lower()
    hc = {}  # berapa kali tiap judul bab muncul: entri daftar isi muncul dua kali (di daftar isi dan di isi)
    for raw in baris:
        if raw.strip()[:1].isupper() and _KEEP.match(judul(raw)):
            hc[judul(raw)] = hc.get(judul(raw), 0) + 1
    seen = {}
    for raw in baris:
        page += raw.count("\f")
        x = re.sub(r"[\s\f]+", " ", raw).strip()
        h = re.sub(r"\s*[.:]+$", "", x).lower()
        cap = x[:1].isupper()  # judul bagian diawali huruf kapital; potongan kalimat huruf kecil bukan judul
        if cap and _SKIP.match(h):
            mode = "skip"; segs.append(dict(label=x.rstrip(".: ").title(), p1=page, p2=page, kata=0)); cur = len(segs) - 1
            tag.append(cur); continue
        if cap and _KEEP.match(h):
            seen[h] = seen.get(h, 0) + 1
            if mode == "skip" and cur is not None and segs[cur]["label"].startswith("Daftar") and hc[h] > 1 and seen[h] == 1:
                pass  # entri daftar isi (judul bab yang muncul lagi di isi), tetap dikecualikan
            else:
                mode, found = "keep", True
        if mode == "skip":
            if cur is None:
                segs.append(dict(label="Halaman sampul", p1=1, p2=1, kata=0)); cur = 0
            if x:
                segs[cur]["p2"] = page; segs[cur]["kata"] += len(x.split())
            tag.append(cur)
        else:
            tag.append(None)
    if not found:
        return [], [None] * len(baris), baris
    for i, s in enumerate(segs):
        s["id"] = i
        if not paged: s["p1"] = s["p2"] = None
    return segs, tag, baris


def daftar_bagian(text):
    """Bagian yang bisa dikecualikan (punya isi), untuk daftar centang saat unggah."""
    return [s for s in bagian(text)[0] if s["kata"]]


def pisah(text, pilih=None):
    """Buang bagian bernomor `pilih` (set id dari daftar_bagian; None = semua). Kembalikan (isi, bagian yang dibuang)."""
    segs, tag, baris = bagian(text)
    if not segs:
        return text, []
    buang = {s["id"] for s in segs} if pilih is None else set(pilih)
    isi = "\n".join(l for l, t in zip(baris, tag) if t is None or t not in buang)
    return isi, [s for s in segs if s["id"] in buang and s["kata"]]


def rapikan(text):
    """Teks untuk ditampilkan: buang penanda halaman dan baris kosong; di PDF, gabungkan baris yang terpotong di tengah kalimat."""
    paged, out = "\f" in text, []
    for raw in text.split("\n"):
        x = re.sub(r"[\s\f]+", " ", raw).strip()
        if not x:
            continue
        if paged and out and len(out[-1]) > 60 and not re.search(r"[.!?:;]$", out[-1]) and not (x[:1].isupper() and _KEEP.match(x.lower())):
            out[-1] += " " + x  # ponytail: heuristik panjang baris; PDF dua kolom bisa salah gabung
        else:
            out.append(x)
    return "\n".join(out)


_BAB = re.compile(r"^bab\s+([ivxl]+|\d+)\b[\s.:\-]*(.*)$", re.I)


def bab(text):
    """Pecah teks (hasil rapikan) per bab: [dict(label, judul, teks)]. Teks sebelum Bab I dipisah (Abstrak / Awal dokumen)."""
    baris, secs, i = text.split("\n"), [dict(label="", judul="", b=[])], 0
    while i < len(baris):
        x = baris[i].strip(); i += 1
        m = _BAB.match(x) if x[:1].isupper() and _KEEP.match(x.lower()) else None
        if m:
            judul = m.group(2).strip()
            nxt = baris[i].strip() if i < len(baris) else ""
            if not judul and nxt.isupper() and len(nxt.split()) <= 10 and not _BAB.match(nxt):
                judul, i = nxt, i + 1
            secs.append(dict(label="Bab " + m.group(1).upper(), judul=judul.title(), b=[]))
        elif x:
            secs[-1]["b"].append(x)
    # judul bab yang muncul berulang (mis. "Sistematika penulisan" yang menyebut BAB I..V): yang terpanjang adalah bab asli,
    # sisanya dikembalikan sebagai teks bab sebelumnya
    kata = lambda s: sum(len(x.split()) for x in s["b"])
    best = {}
    for n, s in enumerate(secs):
        if s["label"] and (s["label"] not in best or kata(s) > kata(secs[best[s["label"]]])):
            best[s["label"]] = n
    gab = []
    for n, s in enumerate(secs):
        if s["label"] and best[s["label"]] != n and gab:
            gab[-1]["b"] += [(s["label"].upper() + " " + s["judul"]).strip()] + s["b"]
        else:
            gab.append(s)
    secs = gab
    if len(secs) == 1:
        secs[0]["label"] = "Isi dokumen"
    else:  # teks sebelum Bab I: hanya Abstrak yang ditampilkan, selebihnya (sampul dll) bukan bab dan dibuang dari tampilan
        ab = next((i for i, x in enumerate(secs[0]["b"]) if x[:1].isupper() and re.fullmatch(r"abstrak|abstract", x.lower().strip(" .:"))), None)
        secs[0]["label"], secs[0]["b"] = ("Abstrak", secs[0]["b"][ab:]) if ab is not None else ("", [])
    return [dict(label=s["label"], judul=s["judul"], teks="\n".join(s["b"])) for s in secs if s["b"]]


def potong_awal(text):
    """Buang teks sebelum Bab I yang bukan bab dan bukan Abstrak (sampul, persetujuan, dst.). Tanpa judul BAB, teks utuh.
    Kembalikan (teks, jumlah kata yang dibuang)."""
    baris = text.split("\n")
    judul = next((i for i, x in enumerate(baris) if x[:1].isupper() and _KEEP.match(x.lower().strip(" .:")) and _BAB.match(x.strip())), None)
    if judul is None:
        return text, 0
    ab = next((i for i, x in enumerate(baris[:judul]) if x[:1].isupper() and re.fullmatch(r"abstrak|abstract", x.lower().strip(" .:"))), None)
    mulai = judul if ab is None else ab
    return "\n".join(baris[mulai:]), sum(len(x.split()) for x in baris[:mulai])


def peta(text, sumber, k=K):
    """Tandai bagian `text` yang potongan k-katanya ada di salah satu himpunan `sumber` (urut prioritas).
    Kembalikan (paragraf, persen); paragraf = [[[kata, no_sumber]]] dengan no_sumber 1.. (0 = tidak mirip)."""
    chunks, nw, nmap = [], [], []
    for pi, line in enumerate(text.split("\n")):
        for tok in line.split():
            chunks.append((pi, tok))
            for w in re.sub(r"[^\w\s]", " ", tok.lower().replace("-", "")).split():  # sama dengan normalize()
                if w not in STOP:
                    nw.append(_stem(w)); nmap.append(len(chunks) - 1)
    mark, tot, hit = [0] * len(chunks), 0, 0
    for i in range(len(nw) - k + 1):
        tot += 1
        s = " ".join(nw[i:i + k])
        j = next((j for j, S in enumerate(sumber) if s in S), None)
        if j is not None:
            hit += 1
            for t in range(nmap[i], nmap[i + k - 1] + 1):
                mark[t] = mark[t] or j + 1
    out, cur = [], -1
    for (pi, tok), m in zip(chunks, mark):
        if pi != cur:
            out.append([]); cur = pi
        if out[-1] and out[-1][-1][1] == m:
            out[-1][-1][0] += " " + tok
        else:
            out[-1].append([tok, m])
    return out, (100 * hit / tot if tot else 0.0)


_MARK = re.compile(r"^(proposal|skripsi|tugas akhir|diajukan|disusun|oleh|karya|laporan|program studi|fakultas)\b", re.I)


def metadata(text, filename=""):
    """Tebak data sampul: dict judul, prodi, penulis, nim, tahun (nilai bisa None). Heuristik."""
    L = [re.sub(r"\s+", " ", x).strip() for x in text.split("\n")[:80]]
    L = [x for x in L if x]
    L = L[:next((k for k, x in enumerate(L) if k > 2 and re.match(r"^(bab\b|kata pengantar|daftar isi|abstrak|abstract|lembar)", x, re.I)), len(L))]
    # judul: baris sebelum penanda "SKRIPSI / Diajukan / Oleh ..." (penanda di awal, mis. "PROPOSAL SKRIPSI", diabaikan)
    i = next((k for k, x in enumerate(L) if k and _MARK.match(x) and not _MARK.match(L[k - 1])), len(L))
    judul = " ".join(L[:i]) if i < len(L) else ""
    if not 8 <= len(judul) <= 250:
        judul = ""
    if judul.isupper():  # huruf judul; singkatan (tanpa vokal: SMKN, MTS) tetap kapital, kata sambung kecil
        kecil = {"di", "dan", "untuk", "pada", "yang", "dengan", "dari", "ke", "serta", "atau", "dalam"}
        judul = " ".join(w if not re.search(r"[AIUEO]", w) or any(c.isdigit() for c in w) else (w.lower() if w.lower() in kecil and k else w.capitalize())
                         for k, w in enumerate(judul.split()))
    # nim
    nim = next((m.group(1) for x in L if (m := re.search(r"\b(?:nim|npm)\s*[:.]?\s*(\d{6,15})", x, re.I))), None) \
        or next((x for x in L if re.fullmatch(r"\d{6,15}", x)), None)  # NIM polos di baris sendiri
    # penulis: baris setelah "Oleh", atau baris sebelum NIM
    penulis = None
    for k, x in enumerate(L):
        m = re.match(r"^(?:ditulis oleh|disusun oleh|oleh|penulis)\s*:?\s*(.*)$", x, re.I)
        if m:
            cand = m.group(1) or (L[k + 1] if k + 1 < len(L) else "")
            penulis = re.sub(r"\s*[\(,]?\s*(nim|npm)\b.*$", "", cand, flags=re.I).strip(" :-")
            break
    if not penulis:
        for k, x in enumerate(L):
            if k and re.match(r"^((nim|npm)\s*[:.]?\s*)?\d{6,15}$", x, re.I):
                penulis = L[k - 1]; break
    if penulis and not (3 <= len(penulis) <= 60 and not re.search(r"\d", penulis)):
        penulis = None
    if penulis and penulis.isupper():
        penulis = penulis.title()
    # program studi: "Program Studi Teknik Informatika" / "Prodi: ..." (nilai bisa di baris berikutnya)
    prodi = None
    for k, x in enumerate(L):
        m = re.match(r"^(?:program studi|prodi)\s*:?\s*(.*)$", x, re.I)
        if m:
            cand = m.group(1) or (L[k + 1] if k + 1 < len(L) else "")
            cand = re.sub(r"\b(fakultas|universitas)\b.*$", "", cand, flags=re.I).strip(" :-")
            if 3 <= len(cand) <= 80:
                prodi = cand.title() if cand.isupper() else cand
            break
    tahun = next((m for x in reversed(L) for m in re.findall(r"\b((?:19|20)\d\d)\b", x)[::-1]), None)
    return dict(judul=judul or None, prodi=prodi, penulis=penulis, nim=nim, tahun=tahun)


def normalize(text, filter_words=True):
    """huruf kecil, hapus tanda baca ('rabin-karp' -> 'rabinkarp'), stopword, stemming."""
    words = re.sub(r"[^\w\s]", " ", text.lower().replace("-", "")).split()
    if filter_words:
        words = [_stem(w) for w in words if w not in STOP]
    return words


def rk_hash(s):
    """Hash Rabin Karp; spasi tidak dihitung (sesuai proposal)."""
    h = 0
    for c in s.replace(" ", ""):
        h = (h * D + ord(c)) % Q
    return h


def substrings(words, k=K):
    return [" ".join(words[i:i + k]) for i in range(len(words) - k + 1)]


def similarity(a_words, b_words, k=K, q=None):
    """P = S/T*100: porsi substring A yang ada di B. Hash sama -> cek isi (buang collision)."""
    global Q
    old, Q = Q, q or Q
    try:
        a, b = substrings(a_words, k), substrings(b_words, k)
        index = {}
        for s in b:
            index.setdefault(rk_hash(s), set()).add(s)
        matched = [s for s in a if s in index.get(rk_hash(s), ())]
    finally:
        Q = old
    return (100 * len(matched) / len(a) if a else 0.0), matched


def category(p, ok=20, plag=50):
    if p == 0: return "Tidak ada kesamaan"
    if p >= 100: return "Plagiarisme (kesamaan mutlak)"
    if p > plag: return "Plagiarisme"
    if p > ok: return "Perlu revisi"
    return f"Diterima (kemiripan wajar, maks. {ok}%)"

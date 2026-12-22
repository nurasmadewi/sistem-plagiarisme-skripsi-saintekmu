import csv, html, io, json, os, re, sqlite3, time, unicodedata
import openpyxl
from datetime import date, datetime, timedelta
from functools import wraps

from flask import Flask, Response, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import detector

app = Flask(__name__)
# ponytail: tanpa CSRF token, aplikasi internal/offline; tambah Flask-WTF jika dipublikasikan
# tanpa SECRET_KEY, kunci acak dibuat tiap start (pengguna harus login ulang setelah restart)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32).hex()
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.permanent_session_lifetime = timedelta(days=14)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024
DB = os.environ.get("DB_PATH", os.path.join(os.path.dirname(__file__), "plagiasi.db"))
PRODI = ("Teknik Informatika", "Sistem Informasi", "Sains Data")
FAKULTAS = "Fakultas Ilmu Komputer"  # satu fakultas saja

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE, pw TEXT, role TEXT, nama TEXT, email TEXT, prodi TEXT, fakultas TEXT, lahir TEXT);
CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, owner INTEGER, title TEXT, norm TEXT,
  created TEXT DEFAULT CURRENT_TIMESTAMP, secs REAL, nilai TEXT, catatan TEXT,
  jenis TEXT DEFAULT 'periksa', penulis TEXT, tahun TEXT, prodi TEXT, nim TEXT);
CREATE TABLE IF NOT EXISTS results(doc INTEGER, other INTEGER, percent REAL, matched TEXT);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY, at TEXT DEFAULT CURRENT_TIMESTAMP, who TEXT, what TEXT);
"""


def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_):
    if "db" in g:
        g.db.close()


def init_db():
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
    for c in ({"nama", "email", "prodi", "fakultas", "lahir", "angkatan"} - cols):  # migrasi DB lama
        con.execute(f"ALTER TABLE users ADD COLUMN {c} TEXT")
    dcols = {r[1] for r in con.execute("PRAGMA table_info(docs)")}
    for c, ddl in (("jenis", "TEXT DEFAULT 'periksa'"), ("penulis", "TEXT"), ("tahun", "TEXT"), ("prodi", "TEXT"), ("nim", "TEXT"), ("skip", "TEXT"), ("teks", "TEXT")):
        if c not in dcols:
            con.execute(f"ALTER TABLE docs ADD COLUMN {c} {ddl}")
    if not con.execute("SELECT 1 FROM users").fetchone():  # akun awal, WAJIB diganti
        con.execute("INSERT INTO users(username,pw,role) VALUES('admin',?, 'admin')",
                    (generate_password_hash("admin123"),))
    for i, n in con.execute("SELECT id,username FROM users WHERE role='mahasiswa' AND angkatan IS NULL").fetchall():
        if angkatan_dari(n): con.execute("UPDATE users SET angkatan=? WHERE id=?", (angkatan_dari(n), i))
    con.execute("UPDATE users SET role='admin' WHERE role='dosen'")  # role dosen dihapus: tersisa admin (kaprodi) dan mahasiswa
    con.execute("UPDATE users SET email='admin@saintekmu.ac.id' WHERE username='admin' AND role='admin' AND (email IS NULL OR email='')")  # admin login dengan email
    con.commit(); con.close()


def log(what):
    db().execute("INSERT INTO logs(who,what) VALUES(?,?)", (session.get("user", "-"), what))


WAJIB_GANTI_PW = os.environ.get("WAJIB_GANTI_PW", "1") != "0"  # tes otomatis mematikannya


@app.before_request
def paksa_ganti_password():
    if session.get("wajib") and request.endpoint not in ("profil", "logout", "static"):
        return redirect(url_for("profil"))


def login_required(*roles):
    def deco(f):
        @wraps(f)
        def wrap(*a, **kw):
            if "uid" not in session:
                return redirect(url_for("login"))
            if roles and session["role"] not in roles:
                abort(403)
            return f(*a, **kw)
        return wrap
    return deco


DEF = {"ok": 20, "plag": 50, "k": 3}
MENU = {
    "admin": [("dashboard", "Dashboard", "home"), ("index", "Kelola Dokumen", "file"), ("mahasiswa", "Daftar Mahasiswa", "id"),
              ("pengaturan", "Pengaturan", "sliders"), ("users", "Pengguna", "users"),
              ("profil", "Profil", "user")],
    "kaprodi": [("dashboard", "Dashboard", "home"), ("prodi", "Mahasiswa", "id"), ("pengaturan", "Pengaturan", "sliders"), ("profil", "Profil", "user")],
    "mahasiswa": [("dashboard", "Dashboard", "home"), ("index", "Dokumen Saya", "file"), ("profil", "Profil", "user")],
}
ACTIVE = {"doc": "index", "doc_edit": "index", "prodi_angkatan": "prodi"}  # untuk kaprodi, halaman dokumen menyala di menu Mahasiswa (lihat ctx)
ICONS = {
    "home": '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/>',
    "file": '<path d="M14 3H6a2 2 0 00-2 2v14a2 2 0 002 2h12a2 2 0 002-2V9z"/><path d="M14 3v6h6"/>',
    "id": '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="11" r="2"/><path d="M6 16c.6-1.6 2-2 3-2s2.4.4 3 2M14 10h4M14 14h4"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-3.5 3.3-5 6.5-5s5.9 1.5 6.5 5"/><path d="M16 4.5a3.5 3.5 0 010 7M18 15c2 .5 3.2 2 3.5 5"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    "sliders": '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21c.8-4 4-6 8-6s7.2 2 8 6"/>',
    "logout": '<path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9"/>',
    "alert": '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18h.01"/>',
    "trash": '<path d="M4 7h16M9 7V4.5h6V7M6.5 7l.8 12.5h9.4L17.5 7M10 11v5M14 11v5"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16v4zM13.5 6.5l4 4"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l3 3 5-6"/>',
}


def cfg(prodi=None):
    """Batas kemiripan: bawaan admin, ditimpa batas yang ditetapkan kaprodi untuk prodinya (kunci 'ok:<prodi>').
    Tanpa argumen = prodi dokumen yang sedang dibuka / prodi pengguna. cfg("") = bawaan saja."""
    if prodi is None:
        prodi = g.get("prodi") or session.get("prodi") or ""
    cache = g.__dict__.setdefault("cfgs", {})
    if prodi not in cache:
        c, rows = dict(DEF), db().execute("SELECT k,v FROM settings").fetchall()
        for r in rows:
            if ":" not in r["k"]: c[r["k"]] = int(r["v"])
        for r in rows:
            a, _, p = r["k"].partition(":")
            if p and p == prodi: c[a] = int(r["v"])
        cache[prodi] = c
    return cache[prodi]


@app.context_processor
def ctx():
    c = cfg()
    lv = lambda p: "" if p is None or p <= c["ok"] else ("tinggi" if p > c["plag"] else "sedang")
    role = session.get("role")
    ep = ACTIVE.get(request.endpoint, request.endpoint)
    if role == "kaprodi" and ep == "index": ep = "prodi"
    return dict(category=lambda p: detector.category(p, c["ok"], c["plag"]), level=lv, cfg=c, session=session,
                menu=MENU.get(role, []), active=ep, icons=ICONS,
                campus=os.path.exists(os.path.join(app.static_folder, "campus.jpg")))


def one(sql, args=()):
    return db().execute(sql, args).fetchone()[0]


def doc_rows(where="", args=()):
    return db().execute(
        "SELECT d.id,d.title,datetime(d.created,'localtime') AS created,d.secs,d.nilai,d.catatan,d.owner,d.jenis,d.penulis,d.tahun,d.prodi,d.nim,u.username,u.nama AS pnama,u.prodi AS uprodi,"
        "(SELECT MAX(percent) FROM results WHERE doc=d.id) AS maxp "
        "FROM docs d JOIN users u ON u.id=d.owner " + where + " ORDER BY d.id DESC", args).fetchall()


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        ident = request.form["username"].strip()  # NIM mahasiswa (= username), atau email admin/kaprodi (admin/kaprodi tidak login dengan username)
        u = db().execute("SELECT * FROM users WHERE lower(email)=lower(?) OR (username=? AND role='mahasiswa')", (ident, ident)).fetchone()
        if u and check_password_hash(u["pw"], request.form["password"]):
            session.clear()
            session.update(uid=u["id"], user=u["username"], nama=u["nama"], role=u["role"], prodi=u["prodi"])
            if WAJIB_GANTI_PW and (u["role"] == "admin" and check_password_hash(u["pw"], "admin123")
                                   or u["role"] == "mahasiswa" and u["lahir"] and check_password_hash(u["pw"], pw_lahir(u["lahir"]))):
                session["wajib"] = True  # masih password bawaan: harus diganti dulu
            session.permanent = bool(request.form.get("remember"))  # tanpa centang: berakhir saat browser ditutup
            log("login"); db().commit()
            return redirect(url_for("dashboard"))
        flash("NIM/email atau password salah")
    elif "uid" in session:
        return redirect(url_for("dashboard"))
    return render_template("auth.html", mode="login")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
def home():
    return redirect(url_for("dashboard" if "uid" in session else "login"))


HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
BULAN = ["", "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]


def angkatan_ada(prodi=None):
    """Daftar angkatan yang ada (terbaru dulu), untuk pilihan filter."""
    r = db().execute("SELECT DISTINCT angkatan FROM users WHERE role='mahasiswa' AND angkatan IS NOT NULL AND (? IS NULL OR prodi=?) ORDER BY angkatan DESC", (prodi, prodi))
    return [x[0] for x in r]


def mhs_prodi(prodi):
    """Mahasiswa satu prodi beserta pemeriksaan terakhirnya: [dict(id, nim, nama, d=dokumen terakhir atau None, n=jumlah)]."""
    terakhir, n = {}, {}
    for r in doc_rows("WHERE d.jenis='periksa' AND u.prodi=?", (prodi,)):  # terbaru lebih dulu
        terakhir.setdefault(r["owner"], r); n[r["owner"]] = n.get(r["owner"], 0) + 1
    return [dict(id=m["id"], nim=m["username"], nama=m["nama"], angkatan=m["angkatan"], d=terakhir.get(m["id"]), n=n.get(m["id"], 0))
            for m in db().execute("SELECT id,username,nama,angkatan FROM users WHERE role='mahasiswa' AND prodi=? ORDER BY username", (prodi,))]


@app.route("/dashboard")
@login_required()
def dashboard():
    role, c = session["role"], cfg()
    st, recent, acts, extra = {}, [], [], {}
    if role == "mahasiswa":
        rows = doc_rows("WHERE d.owner=?", (session["uid"],))
        st = dict(total=len(rows), maxp=max([r["maxp"] or 0 for r in rows], default=None),
                  ok=sum(1 for r in rows if (r["maxp"] or 0) <= c["ok"]))
        recent = rows[:5]
    elif role == "kaprodi":
        ms = mhs_prodi(session["prodi"])
        mp = [m["d"]["maxp"] or 0 for m in ms if m["d"]]
        st = dict(total=len(ms), sudah=len(mp), belum=len(ms) - len(mp), perhatian=sum(p > c["ok"] for p in mp),
                  dist=dict(ok=sum(p <= c["ok"] for p in mp), sedang=sum(c["ok"] < p <= c["plag"] for p in mp), tinggi=sum(p > c["plag"] for p in mp)))
    else:
        n_arsip = one("SELECT COUNT(*) FROM docs WHERE jenis='arsip'")
        rows = doc_rows("WHERE d.jenis='periksa'")
        mp = [r["maxp"] or 0 for r in rows]
        cs = [cfg(r["uprodi"] or "") for r in rows]  # tiap dokumen dinilai dengan batas prodi pemiliknya (ditetapkan kaprodi)
        st = dict(total=len(rows), arsip=n_arsip, mhs=one("SELECT COUNT(*) FROM users WHERE role='mahasiswa'"), perhatian=sum(p > k["ok"] for p, k in zip(mp, cs)),
                  dist=dict(ok=sum(p <= k["ok"] for p, k in zip(mp, cs)), sedang=sum(k["ok"] < p <= k["plag"] for p, k in zip(mp, cs)), tinggi=sum(p > k["plag"] for p, k in zip(mp, cs))),
                  avg=(sum(r["secs"] or 0 for r in rows) / len(rows)) if rows else 0)
        cmp_ = [r["maxp"] for r in rows if r["maxp"] is not None]  # hanya dokumen yang punya pembanding
        st.update(avgp=(sum(cmp_) / len(cmp_)) if cmp_ else None)
        cnt = dict(db().execute("SELECT date(created,'localtime'), COUNT(*) FROM docs GROUP BY 1").fetchall())
        days = [date.today() - timedelta(days=i) for i in range(6, -1, -1)]
        week = [(HARI[d.weekday()][:3], cnt.get(d.isoformat(), 0)) for d in days]
        extra = dict(week=week, wmax=max([n for _, n in week] + [1]), wtotal=sum(n for _, n in week))
    t = date.today()
    return render_template("dashboard.html", st=st, recent=recent, acts=acts, tanggal=f"{HARI[t.weekday()]}, {t.day} {BULAN[t.month]} {t.year}", **extra)


@app.route("/prodi")
@login_required("kaprodi")
def prodi():
    """Mahasiswa prodi dikelompokkan per angkatan; klik angkatan untuk melihat mahasiswanya."""
    c, grup = cfg(), {}
    for m in mhs_prodi(session["prodi"]):
        g_ = grup.setdefault(m["angkatan"] or "-", dict(angkatan=m["angkatan"] or "-", total=0, sudah=0, perhatian=0))
        g_["total"] += 1
        if m["d"]:
            g_["sudah"] += 1
            g_["perhatian"] += (m["d"]["maxp"] or 0) > c["ok"]
    return render_template("prodi.html", grup=sorted(grup.values(), key=lambda x: x["angkatan"], reverse=True))


@app.route("/prodi/<angk>")
@login_required("kaprodi")
def prodi_angkatan(angk):
    q, f, c = request.args.get("q", "").strip().lower(), request.args.get("f", ""), cfg()
    ms = [m for m in mhs_prodi(session["prodi"]) if (m["angkatan"] or "-") == angk]
    if not ms: abort(404)
    n = dict(semua=len(ms), sudah=sum(1 for m in ms if m["d"]))
    if q:
        ms = [m for m in ms if q in m["nim"] or q in (m["nama"] or "").lower()]
    if f == "sudah":
        ms = [m for m in ms if m["d"]]
    elif f == "belum":
        ms = [m for m in ms if not m["d"]]
    elif f == "perhatian":
        ms = [m for m in ms if m["d"] and (m["d"]["maxp"] or 0) > c["ok"]]
    ms, pg = paginate(ms)
    return render_template("prodi_angkatan.html", ms=ms, q=q, f=f, n=n, pg=pg, angk=angk)


@app.route("/dokumen")
@login_required("admin", "mahasiswa")
def index():
    q, f, c, role = request.args.get("q", "").strip().lower(), request.args.get("f", ""), cfg(), session["role"]
    if role == "mahasiswa":
        rows = doc_rows("WHERE d.owner=?", (session["uid"],))
    else:
        rows = doc_rows()
    if q:
        rows = [r for r in rows if q in r["title"].lower() or q in (r["username"] or "").lower()
                or q in (r["pnama"] or "").lower() or q in (r["penulis"] or "").lower() or q in (r["nim"] or "")]
    prodi = request.args.get("prodi", "")
    if prodi:
        rows = [r for r in rows if r["prodi"] == prodi]
    if f == "perhatian":
        rows = [r for r in rows if (r["maxp"] or 0) > c["ok"]]
    elif f in ("arsip", "periksa"):
        rows = [r for r in rows if r["jenis"] == f]
    rows, pg = paginate(rows)
    return render_template("index.html", rows=rows, q=q, f=f, prodi=prodi, prodis=PRODI, pg=pg)


@app.route("/upload", methods=["POST"])
@login_required("mahasiswa")
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        flash("Pilih file .docx atau .pdf"); return redirect(url_for("index"))
    try:
        text = detector.extract_text(f.stream, f.filename)
    except Exception as e:  # file rusak / bukan teks
        flash(f"Gagal membaca file: {e}"); return redirect(url_for("index"))
    t0 = time.perf_counter()
    judul = detector.metadata(text, f.filename)["judul"] or f.filename  # judul dari sampul, nama file bila tidak terbaca
    pilih = {int(x) for x in request.form.getlist("skip") if x.isdigit()}  # bagian yang dicentang mahasiswa
    isi, skip = detector.pisah(text, pilih)
    isi, buang = detector.potong_awal(detector.rapikan(isi))  # sampul dkk. sebelum Bab I otomatis tidak diperiksa
    if buang:
        skip.append(dict(label="Teks sebelum Bab I (bukan bab/abstrak)", p1=None, p2=None, kata=buang))
    words, k = detector.normalize(isi), cfg()["k"]
    con = db()
    others = con.execute("SELECT id,norm FROM docs").fetchall()
    # ponytail: bandingkan ke semua dokumen satu per satu; beri indeks hash global jika korpus > ribuan
    res = []
    for o in others:
        p, matched = detector.similarity(words, o["norm"].split(), k=k)
        res.append((o["id"], p, "\n".join(dict.fromkeys(matched))))
    secs = time.perf_counter() - t0
    cur = con.execute("INSERT INTO docs(owner,title,norm,secs,skip,teks) VALUES(?,?,?,?,?,?)",
                      (session["uid"], judul, " ".join(words), secs, json.dumps(skip), isi))
    con.executemany("INSERT INTO results VALUES(?,?,?,?)", [(cur.lastrowid, *r) for r in res])
    log(f"unggah {judul}"); con.commit()
    return redirect(url_for("doc", id=cur.lastrowid))


@app.route("/upload/bagian", methods=["POST"])
@login_required("mahasiswa")
def upload_bagian():
    """Dipanggil popup unggah saat file dipilih: daftar bagian (sampul, persetujuan, dst.) yang bisa dicentang untuk dikecualikan."""
    f = request.files.get("file")
    try:
        return {"bagian": detector.daftar_bagian(detector.extract_text(f.stream, f.filename))}
    except Exception as e:
        return {"error": str(e)}, 400


@app.route("/arsip/baca", methods=["POST"])
@login_required("admin")
def arsip_baca():
    """Dipanggil form saat file dipilih: tebak data sampul untuk mengisi isian otomatis."""
    f = request.files.get("file")
    try:
        m = detector.metadata(detector.extract_text(f.stream, f.filename), f.filename)
    except Exception as e:
        return {"error": str(e)}, 400
    m["judul"] = m["judul"] or f.filename.rsplit(".", 1)[0]
    return m


@app.route("/arsip", methods=["POST"])
@login_required("admin")
def arsip():
    """Admin menambah skripsi ke korpus pembanding. Tidak diperiksa, hanya diarsipkan."""
    files = [f for f in request.files.getlist("files") if f.filename]
    if not files:
        flash("Pilih satu atau beberapa file .docx / .pdf"); return redirect(url_for("index"))
    man = {k: request.form.get(k, "").strip() for k in ("judul", "prodi", "penulis", "nim", "tahun")} if len(files) == 1 else {}
    ok, dup, gagal = 0, 0, []
    for f in files:
        try:
            raw = detector.extract_text(f.stream, f.filename)
            isi, skip = detector.pisah(raw)
            isi, _ = detector.potong_awal(detector.rapikan(isi))
            words = detector.normalize(isi)
        except Exception as e:
            gagal.append(f"{f.filename} ({e})"); continue
        norm = " ".join(words)
        if db().execute("SELECT 1 FROM docs WHERE norm=?", (norm,)).fetchone():
            dup += 1; continue
        m = detector.metadata(raw, f.filename)  # isian form (1 file) menang; selebihnya dari sampul
        v = {k: man.get(k) or m[k] for k in m}
        db().execute("INSERT INTO docs(owner,title,norm,secs,jenis,penulis,tahun,prodi,nim,skip) VALUES(?,?,?,0,'arsip',?,?,?,?,?)",
                     (session["uid"], v["judul"] or f.filename, norm, v["penulis"], v["tahun"], v["prodi"], v["nim"], json.dumps(skip)))
        ok += 1
    log(f"tambah {ok} dokumen arsip"); db().commit()
    if ok: flash(f"{ok} dokumen ditambahkan ke arsip" + (f", {dup} dilewati karena isinya sudah ada" if dup else ""), "ok")
    elif dup: flash(f"{dup} dokumen dilewati karena isinya sudah ada di arsip")
    if gagal: flash("Gagal dibaca: " + "; ".join(gagal))
    return redirect(url_for("index"))


@app.route("/doc/<int:id>/edit", methods=["GET", "POST"])
@login_required("admin")
def doc_edit(id):
    d = db().execute("SELECT * FROM docs WHERE id=?", (id,)).fetchone()
    if not d: abort(404)
    if request.method == "POST":
        judul = request.form["title"].strip()
        if not judul:
            flash("Judul tidak boleh kosong")
        else:
            db().execute("UPDATE docs SET title=?,prodi=?,penulis=?,nim=?,tahun=? WHERE id=?",
                         (judul, *(request.form[k].strip() or None for k in ("prodi", "penulis", "nim", "tahun")), id))
            log(f"ubah dokumen {id}"); db().commit(); flash("Data dokumen disimpan", "ok")
            return redirect(url_for("index"))
    return render_template("doc_edit.html", d=d)


def olah(d, rs):
    """Hasil per bab: (sumber yang mirip, [dict(label, judul, persen, para)]) dengan bagian mirip ditandai. babs None bila teks tidak tersimpan."""
    sumber = [r for r in rs if r["percent"] > 0]
    if not d["teks"]:
        return sumber, None
    sets = [set((r["matched"] or "").split("\n")) - {""} for r in sumber]
    k = len(next(iter(sets[0])).split()) if sets and sets[0] else cfg()["k"]
    babs = []
    for b in detector.bab(d["teks"]):
        para, persen = detector.peta(b["teks"], sets, k)
        # baris pendek tanpa tanda baca akhir = judul/subjudul (mis. "ABSTRAK", "2.1 Tinjauan Pustaka")
        jd = []
        for p in para:
            t = " ".join(w for w, _ in p)
            jd.append(len(t.split()) <= 12 and not re.search(r"[.!?:;,]$", t) and t[:1].isalnum())
        babs.append(dict(b, para=para, jd=jd, persen=persen))
    return sumber, babs


def akses(d):
    """Mahasiswa hanya dokumennya sendiri; kaprodi hanya hasil pemeriksaan mahasiswa prodinya. Batas kemiripan mengikuti prodi pemilik."""
    r = session["role"]
    if not d or (r == "mahasiswa" and d["owner"] != session["uid"]) or (r == "kaprodi" and (d["jenis"] != "periksa" or d["uprodi"] != session["prodi"])):
        abort(404)
    g.prodi = d["uprodi"] or ""


@app.route("/doc/<int:id>")
@login_required()
def doc(id):
    d = db().execute("SELECT d.*,datetime(d.created,'localtime') AS created,u.username,u.nama AS pnama,u.prodi AS uprodi FROM docs d JOIN users u ON u.id=d.owner WHERE d.id=?", (id,)).fetchone()
    akses(d)
    rs = db().execute("SELECT r.*,d.title FROM results r JOIN docs d ON d.id=r.other "
                      "WHERE r.doc=? ORDER BY r.percent DESC", (id,)).fetchall()
    # gabungan: porsi potongan dokumen ini yang ada di SALAH SATU dokumen lain (irisan tidak dihitung ganda)
    union = {m for r in rs for m in (r["matched"] or "").split("\n") if m}
    gab = None
    if d["jenis"] == "periksa" and rs:
        k = len(next(iter(union)).split()) if union else cfg()["k"]
        a = detector.substrings(d["norm"].split(), k)
        gab = 100 * sum(x in union for x in a) / len(a) if a else 0.0
    sumber, babs = olah(d, rs)
    return render_template("doc.html", d=d, rs=rs, maxp=rs[0]["percent"] if rs else None, gab=gab, skip=json.loads(d["skip"] or "[]"), sumber=sumber, babs=babs)


def _kls(p, c):
    return "Diterima" if p <= c["ok"] else ("Plagiarisme" if p > c["plag"] else "Perlu revisi")


@app.route("/doc/<int:id>/pdf")
@login_required()
def doc_pdf(id):
    """Laporan hasil pemeriksaan (ringkasan + teks per bab dengan bagian mirip distabilo kuning) dalam PDF."""
    import pymupdf
    d = db().execute("SELECT d.*,datetime(d.created,'localtime') AS created,u.username,u.nama AS pnama,u.prodi AS uprodi FROM docs d JOIN users u ON u.id=d.owner WHERE d.id=?", (id,)).fetchone()
    akses(d)
    if d["jenis"] != "periksa":
        abort(404)
    rs = db().execute("SELECT r.*,d.title FROM results r JOIN docs d ON d.id=r.other WHERE r.doc=? ORDER BY r.percent DESC", (id,)).fetchall()
    sumber, babs = olah(d, rs)
    babs = babs or []  # dokumen lama (sebelum teks disimpan): laporan ringkasan saja
    c, e = cfg(), html.escape
    maxp = rs[0]["percent"] if rs else None
    union = {m for r in sumber for m in (r["matched"] or "").split("\n") if m}
    k = len(next(iter(union)).split()) if union else c["k"]
    a = detector.substrings(d["norm"].split(), k)
    gab = 100 * sum(x in union for x in a) / len(a) if a else 0.0
    t = datetime.strptime(d["created"], "%Y-%m-%d %H:%M:%S")
    tgl = f"{t.day} {BULAN[t.month]} {t.year}, pukul {t:%H:%M}"
    row = lambda k_, v: f"<p class='f'><span class='k'>{k_}</span><br>{v}</p>"
    info = "".join([
        row("Judul dokumen", e(d["title"])),
        row("Pemilik", e(d["pnama"] or d["username"]) + f" (NIM {e(d['username'])})" + (f", {e(d['uprodi'])}" if d["uprodi"] else "")),
        row("Tanggal pemeriksaan", tgl),
        row("Waktu proses", f"{d['secs'] or 0:.2f} detik"),
        row("Metode", f"Rabin-Karp, potongan {k} kata, dibandingkan dengan {len(rs)} dokumen di database"),
        row("Kemiripan tertinggi", f"<b>{maxp:.2f}%</b> ({_kls(maxp, c)})" if maxp is not None else "Belum ada dokumen pembanding"),
        row("Kemiripan gabungan", f"<b>{gab:.2f}%</b> (porsi isi yang ditemukan di salah satu dokumen lain)" if rs else "-"),
        row("Batas penilaian", f"Diterima sampai {c['ok']}%, Perlu revisi sampai {c['plag']}%, Plagiarisme di atas {c['plag']}%"),
    ])
    sk = json.loads(d["skip"] or "[]")
    skip = "".join(f"<li>{e(s['label'])}{' (hal. %s%s)' % (s['p1'], '' if s['p2'] == s['p1'] else '-%s' % s['p2']) if s['p1'] else ''}, {s['kata']} kata</li>" for s in sk)
    src = "".join(f"<tr><td class='n'>{i}</td><td>{e(r['title'])}</td><td class='r'>{r['percent']:.2f}%</td></tr>" for i, r in enumerate(sumber, 1))
    ring = "".join(f"<tr><td>{e(b['label'])}{' ' + e(b['judul']) if b['judul'] else ''}</td><td class='r'>{b['persen']:.2f}%</td></tr>" for b in babs)
    isi = ""
    for b in babs:
        isi += f"<h2 class='bab'>{e(b['label'])}{' ' + e(b['judul']) if b['judul'] else ''} <span class='pb'>kemiripan {b['persen']:.2f}%</span></h2>"
        for p, jd in zip(b["para"], b["jd"]):
            kal = "".join(f"<span class='hl'>{e(w)}</span><sup>{m}</sup> " if m else e(w) + " " for w, m in p)
            isi += f"<p><b>{kal}</b></p>" if jd else f"<p>{kal}</p>"
    doc_html = f"""<h1>Laporan Hasil Pemeriksaan Kemiripan</h1><p class='sub'>Sistem Pendeteksi Dokumen, Universitas Saintek Muhammadiyah</p>
{info}
<h3>Sumber kemiripan</h3>{('<table class="src">' + src + '</table>') if src else '<p>Tidak ada kesamaan dengan dokumen lain.</p>'}
{('<h3>Ringkasan per bab</h3><table class="src">' + ring + '</table>') if babs else '<p class="cat">Teks dokumen ini tidak tersimpan (diperiksa sebelum fitur teks per bab ada), jadi laporan ini tanpa teks bertanda. Periksa ulang dokumen untuk mendapatkannya.</p>'}
{'<h3>Bagian yang tidak diperiksa</h3><ul>' + skip + '</ul>' if skip else ''}
<p class='cat'>Catatan: teks yang <span class='hl'>distabilo kuning</span> memiliki potongan {k} kata yang sama dengan dokumen sumber; angka kecil di sebelahnya adalah nomor sumber di atas.
Hasil ini alat bantu, keputusan akhir ada di kaprodi.</p>
"""
    css = """body{font-family:sans-serif;font-size:10pt;line-height:1.45}h1{font-size:18pt;color:#4d38a6;margin:0}h2.bab{font-size:13pt;color:#4d38a6;margin:18pt 0 6pt}
h3{font-size:11.5pt;color:#4d38a6;margin:14pt 0 4pt}.sub{color:#666;margin:2pt 0 12pt}.pb{font-size:9pt;color:#777;font-weight:normal}
table{width:100%}td{padding:3pt 4pt;vertical-align:top}p.f{margin:0 0 7pt}span.k{font-size:8.5pt;color:#777}td.r{text-align:right;width:15%}td.n{width:6%}.hl{background-color:#ffee58}
sup{font-size:7pt;color:#9a6b00}.cat{margin-top:12pt;font-size:9pt;color:#555}p{margin:0 0 6pt;text-align:justify}"""
    buf = io.BytesIO(); w = pymupdf.DocumentWriter(buf)
    for bagian_html in ((doc_html, isi) if isi else (doc_html,)):  # ringkasan dan isi masing-masing mulai di halaman baru
        story, more, n = pymupdf.Story(html=bagian_html, user_css=css), 1, 0
        while more and n < 2000:  # batas pengaman
            dev = w.begin_page(pymupdf.paper_rect("a4")); more, _ = story.place(pymupdf.Rect(54, 54, 541, 785)); story.draw(dev); w.end_page(); n += 1
    w.close()
    pdf = pymupdf.open("pdf", buf.getvalue())
    ft = re.sub(r"[^\x20-\x7e]", "", d["title"])[:60]
    for i, pg in enumerate(pdf, 1):
        pg.insert_text((54, 818), f"Hasil pemeriksaan: {ft}", fontsize=8, color=(.45, .45, .45))
        pg.insert_text((470, 818), f"Halaman {i} dari {len(pdf)}", fontsize=8, color=(.45, .45, .45))
    log(f"unduh pdf {id}"); db().commit()
    nama = re.sub(r"[^\w.-]+", "_", d["title"].rsplit(".", 1)[0])[:60] or "dokumen"
    return Response(pdf.tobytes(), mimetype="application/pdf", headers={"Content-Disposition": f'attachment; filename="Hasil-Pemeriksaan-{nama}.pdf"'})


@app.route("/doc/<int:id>/hapus", methods=["POST"])
@login_required("admin")
def hapus_doc(id):
    db().execute("DELETE FROM results WHERE doc=? OR other=?", (id, id))
    db().execute("DELETE FROM docs WHERE id=?", (id,))
    log(f"hapus dokumen {id}"); db().commit()
    flash("Dokumen dihapus dari database dan korpus pembanding", "ok")
    return redirect(url_for("index"))


def paginate(rows, per=10):
    """Potong daftar sesuai ?page=N. Return (baris halaman ini, info untuk macro pager)."""
    total = len(rows)
    pages = max(1, -(-total // per))
    page = min(max(request.args.get("page", 1, type=int), 1), pages)
    a = (page - 1) * per
    return rows[a:a + per], dict(page=page, pages=pages, total=total, start=a + 1 if total else 0, end=min(a + per, total))


def valid_email(e):
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e))


def email_dipakai(email, kecuali=0):
    return bool(db().execute("SELECT 1 FROM users WHERE lower(email)=? AND id<>?", (email, kecuali)).fetchone())


def buat_username(nama):
    """Username otomatis dari nama lengkap: 'Budi Santoso' -> budi.santoso (diberi angka bila sudah dipakai)."""
    dasar = re.sub(r"[^a-z0-9]+", ".", unicodedata.normalize("NFKD", nama).encode("ascii", "ignore").decode().lower()).strip(".")[:30] or "pengguna"
    u, n = dasar, 1
    while db().execute("SELECT 1 FROM users WHERE username=?", (u,)).fetchone():
        n += 1; u = f"{dasar}{n}"
    return u


@app.route("/users", methods=["GET", "POST"])
@login_required("admin")
def users():
    if request.method == "POST":
        f = request.form
        nama, email, role, pr = f["nama"].strip(), f["email"].strip().lower(), f.get("role", ""), f.get("prodi", "")
        if len(nama) < 3 or len(f["password"]) < 6 or role not in ("admin", "kaprodi"):
            flash("Nama lengkap minimal 3 karakter, password minimal 6 karakter, role harus admin atau kaprodi")
        elif role == "kaprodi" and pr not in PRODI:
            flash("Kaprodi harus punya program studi")
        elif not valid_email(email) or email_dipakai(email):
            flash("Email tidak valid atau sudah dipakai")
        else:
            u = buat_username(nama)
            db().execute("INSERT INTO users(username,pw,role,nama,email,prodi,fakultas) VALUES(?,?,?,?,?,?,?)",
                         (u, generate_password_hash(f["password"]), role, nama, email, pr if role == "kaprodi" else None, FAKULTAS if role == "kaprodi" else None))
            log(f"tambah {role} {u}"); db().commit()
            flash(f"Akun {nama} dibuat. Login dengan email: {email}", "ok")
        return redirect(url_for("users"))
    q, role = request.args.get("q", "").strip(), request.args.get("role", "")
    rows = db().execute("SELECT * FROM users WHERE role IN ('admin','kaprodi') AND (username LIKE ? OR nama LIKE ? OR email LIKE ?) AND (?='' OR role=?) "
                        "ORDER BY CASE role WHEN 'admin' THEN 0 ELSE 1 END, prodi, username", (f"%{q}%",) * 3 + (role, role)).fetchall()
    rows, pg = paginate(rows)
    return render_template("users.html", rows=rows, q=q, role=role, pg=pg, roles=("admin", "kaprodi"), prodis=PRODI)


@app.route("/users/<int:id>", methods=["GET", "POST"])
@login_required("admin")
def users_edit(id):
    u = db().execute("SELECT u.*,(SELECT COUNT(*) FROM docs WHERE owner=u.id) AS ndoc FROM users u WHERE id=?", (id,)).fetchone()
    if not u: abort(404)
    if u["role"] == "mahasiswa":
        return redirect(url_for("mahasiswa"))
    if request.method == "GET":
        return redirect(url_for("users"))  # pengubahan lewat popup di halaman Pengguna
    if request.method == "POST":
        f = request.form
        nama, email, pw, pr = f["nama"].strip(), f.get("email", "").strip().lower(), f.get("password", ""), f.get("prodi", "")
        if u["role"] == "kaprodi" and pr not in PRODI:
            flash("Kaprodi harus punya program studi")
        elif len(nama) < 3:
            flash("Nama lengkap minimal 3 karakter")
        elif not valid_email(email) or email_dipakai(email, id):  # staf login dengan email, wajib ada
            flash("Email tidak valid atau sudah dipakai")
        elif pw and len(pw) < 6:
            flash("Password baru minimal 6 karakter")
        else:
            db().execute("UPDATE users SET nama=?,email=?,prodi=COALESCE(?,prodi) WHERE id=?", (nama, email, pr if u["role"] == "kaprodi" else None, id))
            if pw:
                db().execute("UPDATE users SET pw=? WHERE id=?", (generate_password_hash(pw), id))
            log(f"ubah user {u['username']}" + (" + reset password" if pw else "")); db().commit()
            flash("Perubahan disimpan", "ok")
    return redirect(url_for("users"))


@app.route("/users/<int:id>/hapus", methods=["POST"])
@login_required("admin")
def users_hapus(id, kembali="users"):
    u = db().execute("SELECT username,(SELECT COUNT(*) FROM docs WHERE owner=users.id) AS n FROM users WHERE id=?", (id,)).fetchone()
    if not u: abort(404)
    if id == session["uid"]:
        flash("Tidak bisa menghapus akun yang sedang dipakai")
    elif u["n"]:
        flash(f"{u['username']} punya {u['n']} dokumen. Hapus dokumennya dulu.")
    else:
        db().execute("DELETE FROM users WHERE id=?", (id,)); log(f"hapus user {u['username']}"); db().commit()
        flash(f"Pengguna {u['username']} dihapus", "ok")
    return redirect(url_for(kembali))


def parse_lahir(t):
    """Tanggal lahir 17-08-2003 / 17/08/2003 / 2003-08-17 -> ISO. None jika tidak valid."""
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(t.strip(), fmt).date()
            return d.isoformat() if 1950 <= d.year <= date.today().year else None
        except ValueError:
            pass
    return None


def pw_lahir(iso):
    """Password awal mahasiswa = tanggal lahir DDMMYYYY (mis. 17082003)."""
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%d%m%Y")


def cocok_prodi(t):
    """'teknik informatika', 'S1 Teknik Informatika', 'PROGRAM STUDI SAINS DATA' -> nama baku, atau None."""
    t = re.sub(r"^(program studi|prodi|s-?1)\s+", "", re.sub(r"\s+", " ", t.strip().lower()))
    return next((p for p in PRODI if p.lower() == t), None)


def angkatan_dari(nim):
    """Dua digit pertama NIM = tahun masuk (2201030001 -> 2022). None bila tidak masuk akal."""
    y = 2000 + int(nim[:2]) if nim[:2].isdigit() else 0
    return str(y) if 2000 <= y <= date.today().year else None


def cek_angkatan(txt, nim):
    """Angkatan dari isian (tahun 4 digit) atau, bila kosong, dari NIM. None bila tidak valid."""
    txt = (txt or "").strip()
    if not txt: return angkatan_dari(nim)
    return txt if re.fullmatch(r"\d{4}", txt) and 2000 <= int(txt) <= date.today().year else None


def tambah_mhs(nim, nama, lahir_txt, prodi, fakultas=None, angkatan=""):
    """Buat akun mahasiswa. Return pesan galat atau None bila berhasil."""
    lahir, prodi = parse_lahir(lahir_txt), cocok_prodi(prodi)
    if not prodi: return "Program studi harus salah satu: " + ", ".join(PRODI)
    if not re.fullmatch(r"\d{5,20}", nim): return "NIM harus angka 5-20 digit"
    if len(nama) < 3: return "Nama minimal 3 karakter"
    if not lahir: return "Tanggal lahir tidak valid (contoh 17-08-2003)"
    angk = cek_angkatan(angkatan, nim)
    if not angk and angkatan.strip(): return "Angkatan harus tahun 4 digit, contoh 2022"
    try:
        db().execute("INSERT INTO users(username,pw,role,nama,prodi,fakultas,lahir,angkatan) VALUES(?,?,?,?,?,?,?,?)",
                     (nim, generate_password_hash(pw_lahir(lahir)), "mahasiswa", nama, prodi, FAKULTAS, lahir, angk))
    except sqlite3.IntegrityError:
        return "NIM sudah terdaftar"


KOLOM = {"nim": ("nim", "npm"), "nama": ("nama", "nama lengkap", "nama mahasiswa"), "lahir": ("tanggal lahir", "tgl lahir", "lahir"),
         "prodi": ("program studi", "prodi"), "fakultas": ("fakultas",), "angkatan": ("angkatan", "tahun masuk")}


def baca_excel(stream):
    """Baca .xlsx -> [(nomor baris, (nim, nama, lahir, prodi, fakultas, angkatan))]. Baris pertama = judul kolom (urutan bebas);
    tanpa judul, kolom dibaca berurutan."""
    ws = openpyxl.load_workbook(stream, read_only=True, data_only=True).active
    def teks(v):
        if v is None: return ""
        if isinstance(v, datetime): return v.date().isoformat()
        if isinstance(v, date): return v.isoformat()
        if isinstance(v, float) and v.is_integer(): v = int(v)  # NIM numerik di Excel
        return str(v).strip()
    data = [[teks(c) for c in r] for r in ws.iter_rows(values_only=True)]
    head = [h.lower() for h in data[0]] if data else []
    idx = {k: next((head.index(n) for n in names if n in head), None) for k, names in KOLOM.items()}
    mulai = 1 if idx["nim"] is not None else 0
    if mulai == 0: idx = dict(zip(KOLOM, range(len(KOLOM))))
    out = []
    for n, r in enumerate(data[mulai:], mulai + 1):
        if not any(r): continue
        out.append((n, tuple(r[idx[k]] if idx[k] is not None and idx[k] < len(r) else "" for k in KOLOM)))
    return out


@app.route("/mahasiswa/template.xlsx")
@login_required("admin")
def mahasiswa_template():
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Mahasiswa"
    ws.append(["NIM", "Nama", "Tanggal Lahir", "Program Studi", "Angkatan"])
    ws.append(["2201030001", "Nama Mahasiswa", "17-08-2003", "Teknik Informatika", "2022"])
    ws.append(["", "", "", "Pilihan program studi: " + ", ".join(PRODI), "Boleh dikosongkan (diambil dari NIM)"])
    for col, w in zip("ABCDE", (16, 32, 16, 26, 20)): ws.column_dimensions[col].width = w
    for c in ws["A"]: c.number_format = "@"  # NIM sebagai teks supaya angka 0 di depan tidak hilang
    buf = io.BytesIO(); wb.save(buf)
    return Response(buf.getvalue(), mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": "attachment; filename=template_mahasiswa.xlsx"})


@app.route("/mahasiswa", methods=["GET", "POST"])
@login_required("admin")
def mahasiswa():
    if request.method == "POST":
        f, aksi = request.form, request.form.get("aksi")
        if aksi == "tambah":
            err = tambah_mhs(f["nim"].strip(), f["nama"].strip(), f["lahir"], f["prodi"], angkatan=f.get("angkatan", ""))
            if err: flash(err)
            else: log(f"daftarkan mahasiswa {f['nim'].strip()}"); flash("Mahasiswa didaftarkan. Password awal: tanggal lahir (DDMMYYYY)", "ok")
        elif aksi == "impor":  # file Excel: kolom NIM, Nama, Tanggal Lahir, Program Studi, Fakultas
            fl = request.files.get("file")
            try:
                rows = baca_excel(fl.stream)
            except Exception:
                flash("File tidak bisa dibaca. Gunakan file Excel (.xlsx), sebaiknya dari template."); return redirect(url_for("mahasiswa"))
            ok, gagal = 0, []
            for i, p in rows:
                err = tambah_mhs(*p)
                if err: gagal.append(f"baris {i}: {err}")
                else: ok += 1
            log(f"impor {ok} mahasiswa dari {fl.filename}")
            flash(f"{ok} mahasiswa didaftarkan" + (f". {len(gagal)} dilewati: " + "; ".join(gagal[:5]) + ("..." if len(gagal) > 5 else "") if gagal else ""), "ok" if ok else "")
        elif aksi == "ubah":
            u = db().execute("SELECT id,username FROM users WHERE id=? AND role='mahasiswa'", (f["id"],)).fetchone()
            if not u: abort(404)
            lahir, prodi, angk = parse_lahir(f["lahir"]), cocok_prodi(f["prodi"]), cek_angkatan(f.get("angkatan"), u["username"])
            if len(f["nama"].strip()) < 3 or not lahir or not prodi or (not angk and f.get("angkatan", "").strip()):
                flash("Nama minimal 3 karakter, tanggal lahir, program studi, dan angkatan (tahun 4 digit) harus valid")
            else:
                db().execute("UPDATE users SET nama=?,lahir=?,prodi=?,fakultas=?,angkatan=? WHERE id=?",
                             (f["nama"].strip(), lahir, prodi, FAKULTAS, angk, u["id"]))
                if f.get("reset"):
                    db().execute("UPDATE users SET pw=? WHERE id=?", (generate_password_hash(pw_lahir(lahir)), u["id"]))
                log(f"ubah mahasiswa {u['username']}" + (" + reset password" if f.get("reset") else "")); flash("Data mahasiswa disimpan", "ok")
        elif aksi == "hapus":
            return users_hapus(int(f["id"]), kembali="mahasiswa")
        db().commit()
        return redirect(url_for("mahasiswa"))
    q, prodi, angk = request.args.get("q", "").strip(), request.args.get("prodi", ""), request.args.get("angkatan", "")
    rows = db().execute("SELECT u.*,(SELECT COUNT(*) FROM docs WHERE owner=u.id) AS ndoc FROM users u WHERE role='mahasiswa' "
                        "AND (username LIKE ? OR nama LIKE ? OR prodi LIKE ?) AND (?='' OR prodi=?) AND (?='' OR angkatan=?) ORDER BY username",
                        (f"%{q}%",) * 3 + (prodi, prodi, angk, angk)).fetchall()
    rows, pg = paginate(rows)
    return render_template("mahasiswa.html", rows=rows, q=q, prodi=prodi, angk=angk, pg=pg, prodis=PRODI, fakultas=FAKULTAS, angkatans=angkatan_ada())


@app.route("/pengaturan", methods=["GET", "POST"])
@login_required("admin", "kaprodi")
def pengaturan():
    prodi = session["prodi"] if session["role"] == "kaprodi" else ""  # kaprodi mengatur batas prodinya sendiri; admin mengatur bawaan + panjang potongan
    sfx = f":{prodi}" if prodi else ""
    if request.method == "POST":
        if request.form.get("reset"):
            if prodi:
                db().execute("DELETE FROM settings WHERE k IN (?,?)", ("ok" + sfx, "plag" + sfx))
            else:
                db().executemany("INSERT OR REPLACE INTO settings VALUES(?,?)", list(DEF.items()))
            log("pengaturan dikembalikan ke bawaan"); db().commit()
            flash("Pengaturan dikembalikan ke bawaan", "ok")
            return redirect(url_for("pengaturan"))
        try:
            ok, plag = int(request.form["ok"]), int(request.form["plag"])
            k = None if prodi else int(request.form["k"])
            if not (1 <= ok < plag <= 99 and (k is None or 2 <= k <= 10)): raise ValueError
        except (ValueError, KeyError):
            flash("Batas Diterima harus lebih kecil dari batas Perlu revisi (angka 1-99), panjang potongan 2-10 kata")
        else:
            db().executemany("INSERT OR REPLACE INTO settings VALUES(?,?)", [("ok" + sfx, ok), ("plag" + sfx, plag)] + ([("k", k)] if k else []))
            log(f"ubah pengaturan{' ' + prodi if prodi else ''} ok={ok} plag={plag}" + (f" k={k}" if k else "")); db().commit()
            flash("Pengaturan disimpan", "ok")
        return redirect(url_for("pengaturan"))
    return render_template("pengaturan.html", default=cfg(""))


@app.route("/profil", methods=["GET", "POST"])
@login_required()
def profil():
    u = db().execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
    mhs = u["role"] == "mahasiswa"
    if request.method == "POST":
        f = request.form
        if f["aksi"] == "data":
            if mhs:  # data mahasiswa diatur admin; tidak ada yang bisa diubah sendiri
                return redirect(url_for("profil"))
            nama, email = f["nama"].strip() or None, f["email"].strip().lower()
            if not valid_email(email) or email_dipakai(email, u["id"]):
                flash("Email tidak valid atau sudah dipakai")
            else:
                db().execute("UPDATE users SET nama=?,email=? WHERE id=?", (nama, email, u["id"]))
                session["nama"] = nama
                log("ubah profil"); db().commit(); flash("Profil disimpan", "ok")
        else:
            if not check_password_hash(u["pw"], f["lama"]):
                flash("Password lama salah")
            elif len(f["baru"]) < 6:
                flash("Password baru minimal 6 karakter")
            elif f["baru"] != f["baru2"]:
                flash("Konfirmasi password baru tidak sama")
            elif f["baru"] == f["lama"]:
                flash("Password baru harus berbeda dari password lama")
            else:
                db().execute("UPDATE users SET pw=? WHERE id=?", (generate_password_hash(f["baru"]), u["id"]))
                session.pop("wajib", None)
                log("ganti password"); db().commit(); flash("Password diganti", "ok")
        return redirect(url_for("profil"))
    awal = bool(mhs and u["lahir"] and check_password_hash(u["pw"], pw_lahir(u["lahir"])))  # masih password bawaan (tanggal lahir)
    return render_template("profil.html", u=u, mhs=mhs, awal=awal, wajib=session.get("wajib"))


init_db()
if __name__ == "__main__":
    app.run(debug=False)

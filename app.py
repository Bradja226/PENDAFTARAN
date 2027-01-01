"""Formulir Rasionalisasi & Pemetaan Peluang SNBP 2027 (pengganti Google Form).
Jalankan:  streamlit run app.py
Pengaturan (environment variable atau .streamlit/secrets.toml):
  ADMIN_PASSWORD  password halaman admin (kosong = halaman admin nonaktif)
"""
import base64
import json
import os
import re
import sqlite3
import urllib.request
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

import pandas as pd
import streamlit as st

BASE = Path(__file__).parent
DB = BASE / "pendaftaran.db"
UPLOADS = BASE / "uploads"
JUDUL = "Formulir Rasionalisasi & Pemetaan Peluang SNBP 2027"

# Paket -> jumlah prodi yang diisi. Paket Rp50.000 ("semua request") diisi sampai 3 prodi; ubah jika perlu.
PAKET = {
    "Rp10.000: 1 prodi + rekomendasi prodi lain di PTN yang sama": 1,
    "Rp20.000: 2 prodi + rekomendasi prodi lain di 2 PTN yang sama": 2,
    "Rp25.000: 3 prodi + rekomendasi prodi lain di 3 PTN yang sama": 3,
    "Rp35.000: Semua request sampai hari SNBP": 3,
    "Gratis Bersyarat (Paket 10k)": 1,
}
LINK_TEMPLATE = "https://docs.google.com/spreadsheets/d/1-Y03kdq5HnNuDlo3nREDBIBJsATiOEu9zAmiyq1bdZ0/edit?usp=sharing"
LINK_IG = "https://www.instagram.com/bradjaputra.j"
LINK_POST = "https://www.instagram.com/p/Dhj4QXQj9Dn/?gwpx=MTNyOWluN2s1MnM3eA=="
MAKS_BERKAS = 5
LINK_TIKTOK = "https://www.tiktok.com/@jajaaa226?_r=1&_t=ZS-9BxsmI1aATt"
KET_TEMPLATE = f"Jika belum menghitung, bisa menggunakan [template ini]({LINK_TEMPLATE})."
LINK_GRUP = "https://chat.whatsapp.com/DcEPo4kB6fkFysqqwxJbW2?s=cl&p=a&iam=2"
GRATIS = "Gratis Bersyarat (Paket 10k)"
SYARAT_GRATIS = ("Syarat paket gratis (unggah satu foto/tangkapan layar untuk tiap syarat): "
                 f"(1) follow [Instagram]({LINK_IG}), (2) follow [TikTok]({LINK_TIKTOK}), "
                 f"(3) komen dan tag 3 teman kamu di [postingan ini]({LINK_POST}), "
                 f"(4) bagikan [postingan ini]({LINK_POST}) ke Instagram Story kamu.")
SYARAT_LABEL = [("ig", "1. Bukti follow Instagram"), ("tiktok", "2. Bukti follow TikTok"),
                ("komentar", "3. Bukti komen dan tag 3 teman di postingan Instagram"),
                ("story", "4. Bukti share postingan ke Instagram Story")]
MAPEL_COLS = ["Mapel Pendukung 1", "Mapel Pendukung 2", "Mapel Pendukung 3"]


def setting(nama, default=""):
    try:
        if nama in st.secrets:
            return str(st.secrets[nama])
    except Exception:  # noqa: BLE001
        pass
    return os.environ.get(nama, default)


@st.cache_data
def load():
    return pd.read_csv(BASE / "kampus.csv"), pd.read_csv(BASE / "data_prodi.csv")


SNPMB_DETAIL = "https://snpmb.id/ajax/id:{npsn}/master:3"


@st.cache_data(ttl=3600, show_spinner=False)
def cari_sekolah(npsn: str):
    """Ambil data kuota sekolah langsung dari SNPMB berdasarkan NPSN. Mengembalikan dict atau None."""
    req = urllib.request.Request(SNPMB_DETAIL.format(npsn=npsn), headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        teks = r.read().decode("utf-8", "ignore").strip().strip('"')
    try:
        data = json.loads(base64.b64decode(teks).decode("utf-8"))
    except Exception:  # noqa: BLE001
        data = json.loads(teks)
    if not data.get("npsn"):
        return None
    def per_jurusan(k):
        """Nilai per jurusan: SMA/umum -> {'Umum': n}; SMK -> {nama jurusan: n, ...}."""
        v = data.get(k)
        if isinstance(v, dict):
            return {str(a): int(re.sub(r"\D", "", str(b)) or 0) for a, b in v.items()}
        return {"Umum": int(re.sub(r"\D", "", str(v or "")) or 0)}

    siswa_per, kuota_per = per_jurusan("jumlah total siswa"), per_jurusan("kuota siswa")
    return {"nama": data.get("nama sekolah", ""), "npsn": data["npsn"], "akreditasi": data.get("akreditasi", ""),
            "persen": data.get("persen kuota", ""), "siswa_per": siswa_per, "kuota_per": kuota_per, "mentah": data}


def db():
    con = sqlite3.connect(DB)
    con.executescript("""
    CREATE TABLE IF NOT EXISTS pendaftar(
        id INTEGER PRIMARY KEY AUTOINCREMENT, waktu TEXT, email TEXT, nama TEXT, wa TEXT, paket TEXT,
        bukti TEXT, rapor REAL, jumlah_siswa INTEGER, status_eligible TEXT, peringkat INTEGER, status TEXT DEFAULT 'Baru');
    CREATE TABLE IF NOT EXISTS pilihan(
        id INTEGER PRIMARY KEY AUTOINCREMENT, pendaftar_id INTEGER, urutan INTEGER, ptn TEXT, prodi TEXT, jenjang TEXT,
        mapel1 TEXT, nilai1 REAL, mapel2 TEXT, nilai2 REAL, mapel3 TEXT, nilai3 REAL,
        alumni_ptn INTEGER, alumni_jurusan INTEGER, keketatan_prodi REAL, keketatan_kampus REAL);
    """)
    for kol, tipe in (("npsn", "TEXT"), ("nama_sekolah", "TEXT"), ("kuota_eligible", "INTEGER"), ("jurusan_sekolah", "TEXT")):
        try:
            con.execute(f"ALTER TABLE pendaftar ADD COLUMN {kol} {tipe}")
        except sqlite3.OperationalError:
            pass
    return con


def blok_prodi(n, kampus, prodi):
    """Satu blok isian PTN/prodi. Mapel pendukung otomatis jadi 1-3 sel sesuai data prodi."""
    st.markdown(f"#### Pilihan {n}")
    ptn = st.selectbox("Nama PTN", sorted(kampus["ptn"]), key=f"ptn{n}")
    sub = prodi[prodi["PTN"] == ptn].reset_index(drop=True)
    labels = (sub["Program Studi"] + " (" + sub["Jenjang"] + ")").tolist()
    pilih = st.selectbox("Pilihan program studi", labels, key=f"pr{n}_{ptn}")
    row = sub.iloc[labels.index(pilih)]

    mapel = [str(row[c]) for c in MAPEL_COLS if pd.notna(row[c])]
    kk = float(kampus.loc[kampus["ptn"] == ptn, "keketatan_kampus"].iloc[0])
    kp = row["Keketatan 2025 (%)"]
    info = f"Daya tampung 2026: {int(row['Daya Tampung 2026'])}"
    if pd.notna(kp):
        info += f" · Keketatan prodi 2025: {kp:.2f}%"
    st.caption(info + f" · Keketatan kampus: {kk:.2f}%")

    if mapel:
        st.info(f"Prodi ini memakai **{len(mapel)} mapel pendukung**: " + ", ".join(mapel)
                + ". Isi nilai rata-rata rapor tiap mapel (0-100). " + KET_TEMPLATE
                + "\n\n**Jika ada salah satu atau dua mapel yang tidak kamu punya, isi dengan 0. "
                "Minimal harus ada 1 mapel yang kamu punya (nilainya bukan 0).**")
    nilai = []
    kolom = st.columns(max(1, len(mapel)))
    for i, m in enumerate(mapel):
        nilai.append(kolom[i].number_input(f"Nilai {m}", 0.0, 100.0, value=None, step=0.01, placeholder="mis. 90.5",
                                           key=f"nm{n}_{ptn}_{pilih}_{i}"))
    c1, c2 = st.columns(2)
    a1 = c1.number_input("Banyak alumni PTN tahun lalu (semua jalur, semua jurusan)", 0, 100000, value=None,
                         key=f"ap{n}_{ptn}", placeholder="mis. 25")
    a2 = c2.number_input("Banyak alumni jurusan di PTN tahun lalu (semua jalur)", 0, 100000, value=None,
                         key=f"aj{n}_{ptn}_{pilih}", placeholder="mis. 2")
    return {"ptn": ptn, "prodi": row["Program Studi"], "jenjang": row["Jenjang"], "mapel": mapel, "nilai": nilai,
            "alumni_ptn": a1, "alumni_jur": a2, "kp": None if pd.isna(kp) else float(kp), "kk": kk}


def simpan(data, pilihan, bukti):
    UPLOADS.mkdir(exist_ok=True)
    nama = []
    for i, (lab, b) in enumerate(bukti or [], 1):
        f = f"{datetime.now(WIB):%Y%m%d%H%M%S}_{i}_{lab}_{re.sub(r'[^A-Za-z0-9._-]', '_', b.name)}"
        (UPLOADS / f).write_bytes(b.getbuffer())
        nama.append(f)
    nama_file = "|".join(nama)   # beberapa berkas dipisah tanda |
    with db() as con:
        cur = con.execute("""INSERT INTO pendaftar(waktu,email,nama,wa,paket,bukti,rapor,jumlah_siswa,status_eligible,peringkat,
            npsn,nama_sekolah,kuota_eligible,jurusan_sekolah) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                          (datetime.now(WIB).strftime("%Y-%m-%d %H:%M"), data["email"], data["nama"],
                           data["wa"], data["paket"], nama_file, data["rapor"], data["jumlah_siswa"],
                           data["status_eligible"], data["peringkat"], data.get("npsn"), data.get("nama_sekolah"),
                           data.get("kuota_eligible"), data.get("jurusan_sekolah")))
        pid = cur.lastrowid
        for i, p in enumerate(pilihan, 1):
            m = p["mapel"] + [None] * 3
            v = p["nilai"] + [None] * 3
            con.execute("""INSERT INTO pilihan(pendaftar_id,urutan,ptn,prodi,jenjang,mapel1,nilai1,mapel2,nilai2,mapel3,nilai3,
                alumni_ptn,alumni_jurusan,keketatan_prodi,keketatan_kampus) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (pid, i, p["ptn"], p["prodi"], p["jenjang"], m[0], v[0], m[1], v[1], m[2], v[2],
                         p["alumni_ptn"], p["alumni_jur"], p["kp"], p["kk"]))
    return pid


def contoh_hasil():
    """Contoh hasil rasionalisasi (data contoh/fiktif) agar calon pendaftar tahu apa yang akan diterima."""
    f = Path(__file__).parent / "contoh_hasil.json"
    if not f.exists():
        return
    d = json.loads(f.read_text(encoding="utf-8"))
    with st.expander("👀 Lihat contoh hasil rasionalisasi", expanded=False):
        st.caption(f"Contoh dengan data fiktif (nilai komposit {d['komposit']:.2f}). Peluang dihitung dari model statistik "
                   "berdasarkan data historis SNBP, bukan jaminan diterima.")
        st.markdown("**1. Peluang untuk pilihan prodi kamu**")
        st.dataframe(pd.DataFrame([{"Pilihan": p["urutan"], "PTN": p["ptn"], "Prodi": f"{p['prodi']} ({p['jenjang']})",
                                    "Keketatan prodi (%)": p["keketatan_prodi"], "Peluang jika Pilihan 1 (%)": p["p1"],
                                    "Zona": p["zona1"], "Peluang jika Pilihan 2 (%)": p["p2"], "Zona P2": p["zona2"]}
                                   for p in d["pilihan"]]), hide_index=True, use_container_width=True)
        st.markdown("**2. Rekomendasi prodi lain di PTN yang sama (sesuai mapel pendukungmu, semua zona peluang)**")
        for p in d["pilihan"]:
            with st.expander(f"Untuk pilihan {p['urutan']}: {p['prodi']} - {p['ptn']}"):
                if not p["rekomendasi"]:
                    st.write("Tidak ada prodi lain di PTN ini yang cocok dengan mapel pendukungmu.")
                    continue
                t = pd.DataFrame(p["rekomendasi"])
                for kel, g in t.groupby("kelompok", sort=False):
                    st.markdown(f"*Kelompok mapel: {kel}*")
                    st.dataframe(g[["prodi", "jenjang", "p1", "zona"]].rename(columns={
                        "prodi": "Prodi", "jenjang": "Jenjang", "p1": "Peluang jika Pilihan 1 (%)", "zona": "Zona"}),
                        hide_index=True, use_container_width=True)
        st.caption("Hasil asli kamu diberikan lewat tautan pribadi setelah pembayaran dikonfirmasi.")


def halaman_daftar():
    kampus, prodi = load()
    st.title(JUDUL)
    st.caption("Isi data jujur sesuai dokumen resmi (rapor dan data sekolah). Hasil berupa proyeksi berdasarkan data historis, "
               "bukan jaminan diterima. Analisis maksimal 1x24 jam setelah pembayaran dikonfirmasi.")
    contoh_hasil()

    st.subheader("Data diri dan paket")
    c1, c2, c3 = st.columns(3)
    email = c1.text_input("Email")
    nama = c2.text_input("Nama")
    wa = c3.text_input("Nomor WhatsApp", placeholder="08xxxxxxxxxx")
    paket = st.radio("Paket", list(PAKET), key="paket")
    jumlah = PAKET[paket]
    if paket.startswith("Rp50.000"):
        st.info("Paket ini **tidak ada batasan pilihan prodi** dan kamu bisa **request terus sampai hari H SNBP**. "
                "Isi 3 pilihan awal di bawah, request berikutnya bisa disampaikan setelahnya.")
    if paket == GRATIS:
        st.info(SYARAT_GRATIS)
        st.warning("⚠️ **Pengingat:** setiap syarat akan **diperiksa satu per satu**. Kalau ada syarat yang tidak dilaksanakan "
                   "sesuai ketentuan, datamu **tidak akan dirasionalisasi**. Pastikan keempat bukti jelas dan benar sebelum mengirim.")
    else:
        nominal = paket.split(":")[0]
        q1, q2 = st.columns([1, 2])
        q1.image(str(BASE / "qris.jpg"), caption="QRIS a.n. BRADJA PUTRA JAJULI")
        q2.markdown(f"#### Pembayaran lewat QRIS\nTotal yang dibayar: **{nominal}**\n\n"
                    "1. Buka aplikasi e-wallet atau mobile banking, lalu pilih **Scan/QRIS**.\n"
                    "2. Scan kode di samping dan masukkan nominal sesuai paket.\n"
                    "3. Simpan tangkapan layar bukti pembayaran, lalu unggah di kolom bawah.")
    TIPE_FOTO = ["png", "jpg", "jpeg", "webp"]
    if paket == GRATIS:
        bukti = []
        kosong = []
        for kode, label in SYARAT_LABEL:
            f = st.file_uploader(label, type=TIPE_FOTO, accept_multiple_files=False, key=f"syarat_{kode}",
                                 help="Wajib berupa foto/tangkapan layar (PNG, JPG, JPEG, WEBP).")
            if f is None:
                kosong.append(label)
            else:
                bukti.append((kode, f))
    else:
        kosong = []
        fs = st.file_uploader("Bukti pembayaran", type=TIPE_FOTO, accept_multiple_files=True,
                              help=f"Wajib berupa foto/tangkapan layar (PNG, JPG, JPEG, WEBP). Maksimal {MAKS_BERKAS} foto.")
        st.caption(f"Unggah foto atau tangkapan layar (bukan PDF), maksimal {MAKS_BERKAS} foto.")
        if len(fs) > MAKS_BERKAS:
            st.error(f"Maksimal {MAKS_BERKAS} foto. Hapus {len(fs) - MAKS_BERKAS} foto agar bisa mengirim.")
        bukti = [("bayar", f) for f in fs]

    st.subheader("Data sekolah")
    n1, n2 = st.columns([3, 1])
    npsn = n1.text_input("NPSN sekolah", placeholder="mis. 10648868", help="Isi NPSN lalu klik Cari. Data kuota diambil dari SNPMB.")
    n2.write("")
    n2.write("")
    if n2.button("Cari sekolah"):
        try:
            hasil = cari_sekolah(re.sub(r"\D", "", npsn))
            if hasil:
                st.session_state["sekolah"] = hasil
            else:
                st.session_state.pop("sekolah", None)
                st.warning("NPSN tidak ditemukan. Periksa kembali NPSN sekolahmu.")
        except Exception as e:  # noqa: BLE001
            st.session_state.pop("sekolah", None)
            st.warning(f"Data SNPMB tidak dapat diambil ({type(e).__name__}). Coba lagi sebentar lagi atau hubungi admin.")
    sk = st.session_state.get("sekolah")
    jurusan, siswa_sk, kuota_sk = None, None, None
    if sk:
        st.success(f"{sk['nama']} · NPSN {sk['npsn']} · Akreditasi {sk['akreditasi']} · Kuota eligible ({sk['persen']})")
        opsi = list(sk["siswa_per"])
        if len(opsi) > 1 or opsi[0] != "Umum":
            jurusan = st.selectbox("Jurusan kamu", opsi, key="jurusan_sk",
                                   format_func=lambda j: f"{j} ({sk['siswa_per'][j]} siswa)",
                                   help="Sekolah ini punya beberapa jurusan. Yang dipakai adalah jumlah siswa di jurusanmu.")
        else:
            jurusan = opsi[0]
        siswa_sk = sk["siswa_per"].get(jurusan)
        kuota_sk = sk["kuota_per"].get(jurusan)
        if kuota_sk is None and len(sk["kuota_per"]) == 1:
            kuota_sk = next(iter(sk["kuota_per"].values()))
        with st.expander("Data mentah dari SNPMB (untuk pengecekan)"):
            st.json(sk["mentah"])
    d1, d2, d3, d4 = st.columns(4)
    rapor = d1.number_input("Nilai rata-rata rapor", 0.0, 100.0, value=None, step=0.01, placeholder="mis. 86.5")
    siswa = d2.number_input("Banyak siswa sekolah", 0, 100000, value=siswa_sk, disabled=True,
                            placeholder="Cari NPSN dulu", help="Terisi otomatis dari SNPMB (jumlah siswa jurusanmu). Tidak bisa diubah.")
    status_el = d3.selectbox("Status eligible sekolah", ["Sudah ada (sampai semester 4)", "Belum ada"])
    peringkat = d4.number_input("Peringkat eligible", 1, 100000, value=None,
                                help="Jika belum ada, isi perkiraan.", placeholder="mis. 12")
    st.caption("Nilai rata-rata rapor: "+KET_TEMPLATE)

    st.subheader(f"Pilihan program studi ({jumlah} prodi)")
    kolom = st.columns(jumlah)
    pilihan = []
    for i in range(jumlah):
        with kolom[i]:
            pilihan.append(blok_prodi(i + 1, kampus, prodi))

    if paket == GRATIS:
        st.caption("⚠️ Syarat diperiksa satu per satu. Syarat yang tidak dilaksanakan sesuai ketentuan = tidak dirasionalisasi.")
    if st.button("Kirim pendaftaran", type="primary"):
        wa_bersih = "".join(ch for ch in wa if ch.isdigit())
        salah = []
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email.strip()):
            salah.append("Email tidak valid.")
        if not nama.strip():
            salah.append("Nama wajib diisi.")
        if len(wa_bersih) < 9:
            salah.append("Nomor WhatsApp tidak valid.")
        if paket == GRATIS and kosong:
            salah.append("Semua bukti syarat wajib diunggah. Belum diisi: " + "; ".join(kosong) + ".")
        elif not bukti:
            salah.append("Bukti wajib diunggah (minimal 1 foto).")
        elif len(bukti) > MAKS_BERKAS:
            salah.append(f"Bukti maksimal {MAKS_BERKAS} foto.")
        if sk is None or not siswa_sk:
            salah.append("Cari sekolah dengan NPSN dulu agar jumlah siswa terisi (dan pilih jurusan bila ada).")
        elif rapor is None or peringkat is None:
            salah.append("Nilai rapor dan peringkat eligible wajib diisi.")
        elif peringkat > siswa_sk:
            salah.append("Peringkat tidak boleh lebih besar dari banyak siswa.")
        for i, p in enumerate(pilihan, 1):
            if any(v is None for v in p["nilai"]) or p["alumni_ptn"] is None or p["alumni_jur"] is None:
                salah.append(f"Pilihan {i}: semua nilai mapel pendukung dan data alumni wajib diisi.")
            elif p["nilai"] and all(v == 0 for v in p["nilai"]):
                salah.append(f"Pilihan {i}: minimal 1 mapel pendukung harus punya nilai (bukan 0).")
        if salah:
            for s in salah:
                st.error(s)
        else:
            pid = simpan({"email": email.strip(), "nama": nama.strip(), "wa": wa_bersih, "paket": paket,
                          "rapor": float(rapor), "jumlah_siswa": int(siswa_sk), "status_eligible": status_el,
                          "peringkat": int(peringkat), "npsn": (sk or {}).get("npsn"),
                          "nama_sekolah": (sk or {}).get("nama"), "kuota_eligible": kuota_sk,
                          "jurusan_sekolah": jurusan}, pilihan, bukti)
            st.session_state["terkirim"] = pid
            st.success(f"Pendaftaran terkirim (No. {pid}). Terima kasih! Gabung grup WhatsApp di bawah untuk info selanjutnya.")
    if st.session_state.get("terkirim"):
        st.link_button("Gabung grup WhatsApp", LINK_GRUP, type="primary")


WIB = ZoneInfo("Asia/Jakarta")   # waktu pendaftaran dicatat dalam WIB

REKAP_SQL = """
SELECT p.id AS pendaftar_id, p.waktu, p.nama, p.email, p.wa, p.paket, p.status,
       p.npsn, p.nama_sekolah, p.jurusan_sekolah, p.kuota_eligible, p.rapor, p.jumlah_siswa, p.status_eligible, p.peringkat, p.bukti,
       l.urutan, l.ptn, l.prodi, l.jenjang, l.mapel1, l.nilai1, l.mapel2, l.nilai2, l.mapel3, l.nilai3,
       l.alumni_ptn, l.alumni_jurusan, l.keketatan_prodi, l.keketatan_kampus
FROM pendaftar p LEFT JOIN pilihan l ON l.pendaftar_id = p.id
ORDER BY p.id DESC, l.urutan"""


def halaman_admin():
    st.title("Admin pendaftar")
    pw = setting("ADMIN_PASSWORD")
    if not pw:
        st.info("Halaman admin nonaktif. Atur ADMIN_PASSWORD terlebih dahulu.")
        return
    if st.text_input("Password", type="password") != pw:
        return
    with db() as con:
        rekap = pd.read_sql(REKAP_SQL, con)
    rekap["_tgl"] = pd.to_datetime(rekap["waktu"], errors="coerce").dt.date
    hari_ini = datetime.now(WIB).date()
    st.subheader("Batch (rentang tanggal)")
    pilih = st.radio("Rentang", ["Semua", "7 hari terakhir", "Minggu ini (Senin–hari ini)", "Pilih tanggal"],
                     horizontal=True, label_visibility="collapsed")
    awal_data = rekap["_tgl"].min() if rekap["_tgl"].notna().any() else hari_ini
    if pilih == "7 hari terakhir":
        dari, sampai = hari_ini - timedelta(days=6), hari_ini
    elif pilih.startswith("Minggu ini"):
        dari, sampai = hari_ini - timedelta(days=hari_ini.weekday()), hari_ini
    elif pilih == "Pilih tanggal":
        t = st.date_input("Dari tanggal – sampai tanggal", value=(max(awal_data, hari_ini - timedelta(days=6)), hari_ini))
        if isinstance(t, (tuple, list)) and len(t) == 2:
            dari, sampai = t
        else:
            st.info("Pilih tanggal akhir.")
            return
    else:
        dari, sampai = None, None
    status_pil = st.multiselect("Status", ["Baru", "Dibayar", "Diproses", "Selesai"], default=[],
                                placeholder="Semua status")
    if dari:
        rekap = rekap[(rekap["_tgl"] >= dari) & (rekap["_tgl"] <= sampai)]
        st.caption(f"Menampilkan pendaftar {dari:%d %b %Y} sampai {sampai:%d %b %Y}.")
    if status_pil:
        rekap = rekap[rekap["status"].isin(status_pil)]
    rekap = rekap.drop(columns="_tgl")
    nama_batch = f"{dari:%Y%m%d}-{sampai:%Y%m%d}" if dari else "semua"
    daftar = rekap.drop_duplicates("pendaftar_id")
    c1, c2 = st.columns(2)
    c1.metric("Total pendaftar", len(daftar))
    c2.metric("Total pilihan prodi", int(rekap["urutan"].notna().sum()))

    st.subheader("Rekap lengkap (data diri, sekolah, dan pilihan prodi)")
    st.caption("Satu baris = satu pilihan prodi. Data diri dan sekolah pendaftar diulang di setiap barisnya.")
    st.dataframe(rekap, hide_index=True, use_container_width=True)
    st.download_button("Unduh rekap lengkap (CSV)", rekap.to_csv(index=False).encode("utf-8-sig"),
                       f"rekap_pendaftar_{nama_batch}.csv", "text/csv", type="primary")

    st.subheader("Status pendaftar")
    tabel = daftar[["pendaftar_id", "nama", "paket", "status"]]
    editan = st.data_editor(tabel, hide_index=True, use_container_width=True,
                            disabled=["pendaftar_id", "nama", "paket"],
                            column_config={"status": st.column_config.SelectboxColumn(
                                options=["Baru", "Dibayar", "Diproses", "Selesai"])})
    if st.button("Simpan status"):
        with db() as con:
            for _, r in editan.iterrows():
                con.execute("UPDATE pendaftar SET status=? WHERE id=?", (r["status"], int(r["pendaftar_id"])))
        st.success("Status disimpan.")

    if len(daftar):
        pid = st.selectbox("Lihat bukti pendaftar No.", daftar["pendaftar_id"])
        f = daftar.loc[daftar["pendaftar_id"] == pid, "bukti"].iloc[0]
        for nama_f in [x for x in str(f or "").split("|") if x]:
            p = UPLOADS / nama_f
            if not p.exists():
                st.caption(f"{nama_f} (berkas tidak ditemukan)")
            elif p.suffix.lower() == ".pdf":
                st.download_button(f"Unduh {p.name}", p.read_bytes(), p.name, key=f"dl_{pid}_{nama_f}")
            else:
                st.image(str(p), caption=p.name)


def main():
    st.set_page_config(page_title="Rasionalisasi SNBP 2027", layout="wide")
    st.sidebar.radio("Halaman", ["Pendaftaran", "Admin"], key="hal")
    (halaman_daftar if st.session_state.get("hal", "Pendaftaran") == "Pendaftaran" else halaman_admin)()


if __name__ == "__main__":
    main()

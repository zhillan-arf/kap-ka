# Katalog Jurnal Indonesia: Ringkasan

Isi zip ini:

- `JOURNAL_CATALOG.csv`: daftar lengkap 19.507 jurnal. Bisa langsung dibuka di Excel atau Google Sheets.
- `JOURNAL_CATALOG.txt`: daftar yang sama dalam bentuk teks.
- `SCRAPING_SUMMARY.md`: file ini.

## Jumlah jurnal

| Kelompok | Jumlah jurnal |
|---|---:|
| SINTA 1 | 265 |
| SINTA 2 | 1.622 |
| SINTA 3 | 3.306 |
| SINTA 4 | 5.874 |
| SINTA 5 | 5.390 |
| SINTA 6 | 304 |
| Jurnal open access dan internasional yang terkait Indonesia | 2.746 |
| **Total** | **19.507** |

Ini daftar semua jurnal yang menjadi target, jadi belum semuanya terkumpul. Sejauh ini minimal 6.600 dari 16.761 jurnal SINTA sudah ada PDF-nya. Jumlah PDF tiap jurnal bisa dilihat di kolom `pdf_count`.

## PDF yang sudah terkumpul

Sekitar **1,5 juta PDF** tanpa duplikat, hampir 1 TB, dari 3.200 lebih situs. Angka ini per 28 Desember 2026 dan masih terus naik.

| Sumber | Jumlah PDF |
|---|---:|
| Jurnal SINTA 1–6 | 1,32 juta |
| Jurnal Indonesia di luar SINTA | 69 ribu |
| Jurnal Indonesia di DOAJ | 59 ribu |
| Repositori kampus | 51 ribu |
| Lainnya | 6 ribu |

Selain PDF, ada sekitar 29 ribu artikel dari Europe PMC dalam format XML, yaitu teks yang sudah tersusun rapi per bagian.

File PDF dan XML-nya **tidak ada di zip ini** karena terlalu besar (PDF-nya saja hampir 1 TB). Isi zip ini hanya daftar jurnal dan ringkasannya.

## Cara mengumpulkannya

1. **Gabungkan daftar jurnal.** Daftar SINTA 1–6 digabung dengan DOAJ (direktori jurnal open access). Jurnal yang dobel atau sudah tidak aktif dibuang.
2. **Mulai dari Europe PMC.** Ini arsip artikel ilmiah yang bisa diakses gratis. Artikelnya tersedia dalam format XML, jadi teks dan tabelnya sudah rapi dan lebih mudah dicek daripada PDF. Karena itu sumber ini didahulukan sebelum DOAJ.
3. **Ambil PDF dari situs jurnal.** Sebagian besar jurnal Indonesia memakai sistem yang sama (OJS), jadi daftar artikel dan PDF-nya bisa diambil otomatis. File data seperti Excel ikut diambil kalau tersedia.
4. **Siapkan cadangan.** Kalau daftar artikel di situs jurnal tidak bisa dibuka, daftarnya dicari lewat Crossref. Kalau proses terputus, pengambilan dilanjutkan dari posisi terakhir.
5. **Buang duplikat.** Artikel yang sudah pernah diambil tidak diunduh lagi. Setelah diunduh, isi file juga dibandingkan, jadi PDF yang sama hanya disimpan sekali.
6. **Buang file yang salah.** Kadang situs mengirim halaman login atau error, bukan PDF. File seperti itu tidak disimpan. Halaman lepas dari repositori kampus, seperti sampul dan daftar isi, juga dilewati.
7. **Jaga beban server kampus.** Unduhan digilir antar situs, diberi jeda, dan dihentikan sementara kalau situsnya mulai error. Proxy hanya dipakai untuk mengambil daftar SINTA di awal dan untuk sebagian kecil situs yang memblokir akses.

## Arti kolom di daftar jurnal

| Kolom | Isinya |
|---|---|
| `section` | `SINTA` untuk jurnal SINTA, `OA_INTL` untuk jurnal open access dan internasional |
| `rank_or_source` | Peringkat SINTA (`S1` sampai `S6`), atau `EPMC_DOAJ` untuk jurnal open access dan internasional |
| `journal_name` | Nama jurnal |
| `issn` | Nomor ISSN |
| `host` | Alamat situs jurnal |
| `ojs_base_url` | Link halaman utama jurnal |
| `affiliation` | Kampus atau penerbit yang mengelola jurnal |
| `pdf_count` | Jumlah PDF yang sudah terkumpul dari jurnal itu (hitungan minimal, per 28 Desember 2026). Kosong berarti belum ada PDF, PDF-nya belum bisa dicocokkan ke jurnalnya, atau belum dihitung (jurnal open access dan internasional) |

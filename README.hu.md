# pdfparse3.py – működési dokumentáció

*[English version: README.md](README.md)*

A repóban a PDF parser **két változata** van, a teszteszközeikkel:

- **`pdfparse3.py`** (Python 3.8+ / pypy3): a teljes elemző, vagyis tartalomkinyerés, validálás és (a `pdf2str.py`-vel) szövegkinyerés. Erről szól az 1–12. fejezet. A kód a korábbi `pdfparse2.py` és `testpdf.py` összevonása, továbbfejlesztése.
- **`pdfcrypt.py`**: a `pdfparse3.py` opcionális titkosítás-modulja (kulcsszámítás, RC4, AES; 6.1). Csak titkosított PDF-nél töltődik be; nélküle a parser működik, de a titkosított PDF-eket nem fejti vissza.
- **`pdfparse3.cpp`** (C++17): a pdfparse3.py objektum-réteg parser C++ átirata, ugyanazzal a hibatűréssel, de hiba-pontozás és tartalomszűrés nélkül. Lásd a [13. fejezetet](#13-c-átirat-pdfparse3cpp).
- **Teszteszközök:** a `samples_new/run_tests.py` mindkét változatot ellenőrzi a mintákon (11. fejezet); a `pdfdump` (C++) és a `pdfdump.py` (Python) ugyanabban a formátumban írja ki, mit olvasott egy PDF-ből, a `pdfcompare.py` pedig összeveti a kettőt (13. fejezet, `Makefile`).

## 1. Cél és áttekintés

A `pdfparse3.py` egy **megengedő PDF-elemző**, amelyre három feladat épül:

1. **Tartalom kinyerése** a PDF-ből (vírus- és tartalomszűréshez): beágyazott JavaScript, csatolmányok (`/EmbeddedFile`), Launch action célok, URL-ek és `javascript:` URI-k, valamint a PDF elé/után fűzött HTML. A titkosított (üres felhasználói jelszavas) fájlokat visszafejti (a `pdfcrypt.py`-vel).
2. **Konzisztencia-ellenőrzés** (validálás): a szintaktikai, tömörítési és kereszthivatkozási (xref) hibák felderítése, és a **sérülés** (csonka fájl, adatvesztés, sorvége-konverzió, sérült tömörített adat) megkülönböztetése az író programok ártalmatlan szabálytalanságaitól, egy kalibrált pontszámmal (2.4–2.5).
3. **Szövegkinyerés** (`pdf2str.py`, 4.5): az első oldal(ak) szövege, pl. szöveg alapú spamszűréshez, a parser objektum-elérésére (4.4) építve.

Ez a parser nem PDF-megjelenítő: fontokat, képeket nem rajzol, az oldalak tartalmát csak a szövegkinyerés olvassa. A megjelenítés azonban megoldható vele: a parser C++ változatára (13. fejezet) épül a nitroview PDF-megjelenítője (`nitropdf.cpp`), amely egy másik repóban található: [jpeg-nitro](https://github.com/gereoffy/jpeg-nitro). Ami érdekli, az a fájl szerkezete és a benne rejtett aktív tartalom. Az alapelv: *amit csak tud, feldolgoz; a hibákat nem kivételként dobja, hanem megszámolja*. Ezért a hibás, csonka, sérült fájlokon is végigfut, és lehetőleg egyetlen, jól megnevezett hibát ad egy jelenségre (nem százat egy rossz xref-tábla minden sorára).

## 2. Használat

### 2.1 Könyvtárként

```python
from pdfparse3 import parse_pdf
content, errcnt, errors = parse_pdf(data, debug=False, validate=False)
```

| Név | Típus | Jelentés |
|---|---|---|
| `data` | `bytes` | a teljes fájl tartalma |
| `debug` | `bool` | részletes kiírás (tokenek, xref-tábla, DOM) |
| `validate` | `bool` | csak ellenőrzés: a kinyert adat helyett `None` kerül a `content`-be, és lehetőség szerint csak az xref által mutatott objektumokat járja be |
| `content` | `[(data, filename), ...]` | a kinyert tartalmak; `filename` a 2.3 szerinti név |
| `errcnt` | `int` | a hibalista **pontszáma** (`score()`): a sérülést jelző, 10-es súlyú hibák összege, plusz a figyelmeztetések összege legfeljebb 9-ig. Jelentése: 0 = hibátlan, 1–9 = nem szabványos, de használható, ≥10 = sérült (2.4) |
| `errors` | `[(súly, üzenet), ...]` | az egyes hibák |

Ha a fájl nem PDF (nincs benne `%PDF-` fejléc, és az első 1024 byte-ban `%FDF-` sem): `(None, 99, [(99, "not pdf")])`.

A sorvége-sérülés visszaalakítása (8. fejezet, `eol_repair`) a `parse()` elején, a fejléc megtalálása után történik: ha javítani kellett, az elemző a javított adattal dolgozik tovább (`self.d`), és a hibalista elejére egy 5-ös súlyú `TRANSFER` üzenet kerül; az `eol_fixed` attribútum `(irány, darab)` párként őrzi a tényt. Az eredeti byte-sort az elemző nem őrzi meg.

A szöveggel együtt: `pdf2str.parse_pdf_text(data)` → `(content, errcnt, errors, text)` (4.5). A feldolgozás után a `PDFParser` példányon az objektumok szerkezetként is elérhetők (`get_obj`, `deref`, 4.4).

### 2.2 Parancssorból

```
pdfparse3.py [-d] [-v] fájl|könyvtár ...
```

Könyvtár megadásakor annak minden bejegyzését feldolgozza (nem rekurzív). Kimenete fájlonként:

```
=================== <fájl> =====================
... diagnosztikai sorok (JSCR:, FILESTREAM., XREF:, STREAM:, ...) ...
PDF: <talált /Page objektumok>/<gyökér /Pages /Count> pages, <obj-ek>+<objstm-beli obj-ek> objs
CONTENT: <név> <méret> bytes
ERRORS=<errcnt>
```

A program a futása közben **sok mindent kiír a stdout-ra** (a `print` hívások), függetlenül a `debug` kapcsolótól. A hibának számító üzenetek ezen felül az `errors` listába is bekerülnek (`PDFParser.err`). Ami csak `print`, az megjegyzés/megfigyelés, nem hiba.

Szövegkinyerés parancssorból: `pdf2str.py fájl.pdf ...` (4.5); sok fájl párhuzamos vizsgálata naplóval: `pdfscan.py` (12. fejezet).

### 2.3 A kinyert tartalmak nevei

| Név | Tartalom |
|---|---|
| `pdfstream.js` | JavaScript: `/JS` string vagy stream, illetve HTML `<script>` blokk |
| `pdfstream.dat` vagy a csatolmány fájlneve | csatolmány kibontott adata: `/EmbeddedFile` stream, vagy egy Filespec `/EF`-je által hivatkozott stream (titkosított PDF-nél visszafejtve, ha üres felhasználói jelszóval lehet; különben nyersen) |
| `pdfstream.html` | a `%PDF` fejléc előtti vagy a `%%EOF` utáni HTML |
| `pdfstream.launch` | Launch action célja: a `/F`, `/Win`, `/Unix`, `/Mac`, `/P`, `/D`, `/O` értékek szóközzel összefűzve (beágyazott Filespec-nél az ismétlődő kulcs csak egyszer: `/F javascript:void(0)`) |
| `pdfstream.urls` | az URI action-ök céljai (közvetlen string vagy hivatkozott string obj, objstm-ben is), soronként egy, ismétlés nélkül, egy tételben; a `javascript:` URI-k nélkül (azok a `pdfstream.uri.js`-ben) |
| `pdfstream.uri.js` | a `javascript:` URI-k kódja (a séma utáni rész, a `%XX` kódolás visszafejtve). Nem PDF JavaScript (a megjelenítő az URI-t a böngészőnek adja át), de weboldalból nyomtatott PDF-ekben gyakori, és a JS-t kereső szűrőnek hasznos |

### 2.4 Hibasúlyok és pontozás

Két osztály van. A **sérülés** (`DAMAGE` = 10 súly) azt jelenti, hogy a fájl tartalma vagy szerkezete ténylegesen sérült, és a népszerű megjelenítők (Chrome/PDFium, Acrobat, Preview) jellemzően nem nyitják meg. A **figyelmeztetés** (1–5 súly) nem szabványos, de használható fájlt jelez (hibás író program, szemét a `%%EOF` után stb.). A pontszám (`score()`): a sérülések összege + a figyelmeztetések összege, ez utóbbi legfeljebb `WARN_MAX` = 9. Így 0 = hibátlan, 1–9 = nem szabványos, ≥10 = sérült; a küszöb a megjelenítőkkel való ellenőrzés alapján lett kalibrálva (2026-09-25).

| Súly | Mikor |
|---|---|
| 1 | alapértelmezett figyelmeztetés: szintaktikai hiba, rossz stream-hossz, dekódolási hiba (ideértve az író program adler32-hibáját, l. 5.1), egyedi xref-hiba, `%%EOF` utáni régi PDF-maradék stb. |
| 2 | tömegesen rossz xref-tábla (minden bejegyzés egy offsetre mutat, elszámozott tábla, rossz pozíciók); nincs `startxref`; érvénytelen vagy dekódolhatatlan bináris xref (a csonkolást a `TRUNCATED` jelzi külön) |
| 5 | hiányzó `%%EOF`; `TRANSFER`, ha a tartalom nem sérült (visszaalakított sorvégek, csak szöveges fájl, vagy a streameket a konverzió nem érte el); `JUNK` a fejléc előtt, ha az offsetek a fejléchez relatívak, de a fejléc az első 1024 byte-on belül van (bármi áll előtte: HTML, BOM, szöveg, MIME, MacBinary, bináris; a megjelenítők megnyitják) |
| 10 (`DAMAGE`) | `TRUNCATED`, `GAP`, `CORRUPT` (sérült tömörített adat), `ENCODED` (dekódolatlan quoted-printable), `TRANSFER` sérült stream-adattal, `JUNK` a fejléc előtt, ha az offsetek a fejléchez relatívak és a fejléc 1024 byte-on túl van (le nem bontott csomagolás: TNEF, RTFD, mbox; az Acrobat és a Chrome meg sem nyitja), felülírt fájl régi xref-fel a végén, kivétel az xref feldolgozásában, belső kivétel (`PDFparse-Exception`) |
| 99 | nem PDF |

A `TRANSFER`, `GAP`, `TRUNCATED`, `CORRUPT`, `ENCODED` üzenetek és a `%%EOF` utáni régi / más fájlból maradt adatot jelző `JUNK` üzenetek a lista **elejére** kerülnek (`errors.insert(0, ...)`), mert ezek magyarázzák a többi hibát. A fejléc előtti szemét és a `%%EOF` utáni HTML `JUNK` üzenete közönséges bejegyzés, a feldolgozás sorrendjében.

### 2.5 A pontozás kalibrálása (tanulságok)

A súlyok és a sérülés / figyelmeztetés határ nem elméleti: valós PDF-eken, megjelenítőkkel ellenőrizve alakultak ki. Az alapkérdés a validálásnál az, hogy **a fájl megsérült-e** (tárolás, másolás, átvitel közben), nem az, hogy az előállító program mennyire tartotta be a szabványt.

Az ellenőrzés módja: egy kb. 5900 egyedi PDF-es helyi korpusz minden hibásnak jelzett fájlja (és kontrollként 300 hibátlan) hat motorral: **PDFKit** (macOS Preview), **PDFium** (a Chrome beépített nézője), **MuPDF**, **qpdf**, **pypdf**, **pdfminer**; a kétes eseteket (36 fájl és néhány kézzel módosított változat) **Acrobat Reader**-ben (macOS) kézzel. Mellette két szerver kb. 240 ezer, ill. 80 ezer egyedi PDF-jének naplója (`pdfscan.py`).

| Eset | Mit mutattak a megjelenítők | Besorolás |
|---|---|---|
| Az író program hibái (rossz `/Length`, hibás xref-bejegyzések, hiányzó `%%EOF`, rossz szintaxis) | mind megnyitja; pl. egy szkenner minden képstreamjébe +215 byte-os `/Length`-et ír, több száz fájlban | figyelmeztetés, összesen legfeljebb 9 pont (a sok egyforma hiba se emelje sérüléssé) |
| Csonka fájl (`TRUNCATED`) | nem nyílik meg, vagy hiányoznak oldalak; ha csak a záró xref / trailer hiányzik, minden oldal megjelenik | sérülés (a másolat akkor is csonka; az üzenet jelzi, ha a tartalom helyreállítható) |
| Sérült tömörített adat a stream közepén (zlib `Error -3`, `CORRUPT`) | az Acrobat hibaüzenet nélkül üres oldalt mutat, vagy betűkészlet- / képhibát jelez | sérülés |
| adler32-eltérés teljes deflate-adattal | ha csak a checksum alsó 16 bitje rossz (a felső, futó összeg stimmel), minden oldal jó: az író program hibája (egy program minden streamje ilyen); ha az egész checksum más, az Acrobat kép- vagy oldalhibát ad | alsó 16 bit: figyelmeztetés; különben `CORRUPT` |
| Sorvége-sérülés (`TRANSFER`, l. 8.1) bináris fájlban, a stream-adat is megváltozott | képhiba („Insufficient data for an image”), üres kép | sérülés |
| Ugyanez, de minden stream hossza stimmel és mind kibontható | hibátlan (a konverzió csak a szöveges szerkezetet érte); tisztán szöveges fájl visszaalakítva bájtra pontos | figyelmeztetés (5) |
| Szemét a `%PDF` előtt, a fejléc az első 1024 byte-on belül (BOM, HTML, MIME-fejléc, szöveg, MacBinary) | mind megnyitja | figyelmeztetés (5) |
| Ugyanez, a fejléc 1024 byte-on túl (le nem bontott TNEF, RTFD, mbox) | az Acrobat és a Chrome nem nyitja meg | sérülés |
| Csonkolás nélkül felülírt fájl (egy teljes PDF után egy régebbi változat vége a saját xref-jével) | az Acrobat és a PDFKit nem nyitja meg (a végéről olvasva a rossz xref-et találják), a PDFium / MuPDF helyreállítja | sérülés |
| HTML vagy régi adat maradéka a `%%EOF` után, saját xref nélkül | mind megnyitja | figyelmeztetés |
| Dekódolatlan quoted-printable csatolmány (`ENCODED`) | egyik sem nyitja meg | sérülés |

Érdekesség: a macOS-es Acrobat Reader a fejléc előtti HTML-ben bárhol álló `<!`-re (`<!--`, `<!DOCTYPE`) elutasította a fájlt (a `<!` nélkül megnyitotta, a `%%EOF` után vagy a PDF belsejében nem zavarta); minden más megjelenítő kezeli, ezért nem sérülés.

A titkosított fájlok: a helyi korpusz 160 titkosított PDF-jéből 135 csak tulajdonosi jelszóval védett, ezeket az üres felhasználói jelszóval visszafejtjük; a visszafejtés a qpdf-fel mind a 135 fájlon egyezik (807 stream bájtra azonos).

A hatás: az egyik szerveren a régi összegző pontozással 1046 fájl számított sérültnek, a kalibrált pontozással kb. 380 (a naplóból becsülve); a különbség zöme az író programok hibája volt (minden megjelenítő megnyitotta).

### 2.6 Sebesség

A `PDFParser.parse()` CPython 3.14.11-gyel, egy szálon (i9-13900K, 2026-12-24), a helyi korpusz 632 véletlenszerűen választott, különböző tartalmú valós PDF-jén; a fájl beolvasása nélkül, két futásból a jobbik. Content mód, ms fájlonként:

| Méret | Fájl | Medián | Átlag | p95 | Max | MB/s |
|---|---|---|---|---|---|---|
| 80–125 KB | 422 | 4,2 | 5,8 | 13 | 65 | 17 |
| 1–3 MB | 120 | 38 | 98 | 464 | 1622 | 17 |
| 3–10 MB | 57 | 137 | 208 | 764 | 979 | 25 |
| 10 MB fölött | 33 | 302 | 601 | 2747 | 6877 | 38 |
| **1 MB fölött összesen** | **210** | **70** | **207** | **698** | **6877** | **29** |

Az 1 MB fölötti fájlok 98%-a 1 s-on belül kész; a leglassabb egy 76 MB-os. A validate mód csak 4–6%-kal gyorsabb. Az idő inkább a fájl szerkezetétől függ, mint a méretétől: kb. 60%-a a tokenek és az objektumok olvasása, és csak 7–11%-a a zlib-kibontás, ezért a sok apró objektum lassít, a nagy képek alig. A `cryptography` csomag nem volt telepítve, és a rendszer kriptóját a kód akkor még nem használta, így a titkosított fájlokat a beépített kód fejtette vissza (6.1): a 9 titkosított fájl kb. 5 MB/s-mal futott.

A szövegkinyerés (`pdf2str.first_page_text`, 4.5) ezen felül jön: a 80–125 KB-os fájloknál medián 10 ms, legfeljebb 355 ms, 1 MB fölött medián 19 ms, legfeljebb 1,7 s. Összevetés más programokkal: 4.5.

**pypy3** (PyPy 8.0.0, Python 3.12.14), ugyanazon a 210 darab 1 MB fölötti fájlon, ugyanúgy mérve, bemelegedve; content mód, ms fájlonként (zárójelben a CPython 3.14):

| Méret | Fájl | Medián (3.14) | Átlag (3.14) | Max (3.14) | MB/s (3.14) |
|---|---|---|---|---|---|
| 1–3 MB | 120 | 13 (38) | 21 (98) | 119 (1622) | 82 (17) |
| 3–10 MB | 57 | 48 (137) | 57 (208) | 228 (979) | 90 (25) |
| 10 MB fölött | 33 | 108 (302) | 216 (601) | 3269 (6877) | 105 (38) |
| **összesen** | **210** | **22 (70)** | **61 (207)** | **3269 (6877)** | **97 (29)** |

Ez összidőben 3,4-szer gyorsabb a CPython 3.14-nél, egy jellemző fájlon 2,4-szer; a lassú fájlokon nagyobb a különbség (egy 14 MB-os fájl: 2,75 s helyett 0,37 s). A szövegkinyerés összidőben 5,4-szer gyorsabb.

**Hidegen indítva ennek az előnynek a nagy része eltűnik**, mert a pypy JIT-fordítójának nincs ideje bemelegedni. Fájlonként új processzel (40 véletlen, 1 MB fölötti fájl):

| | pypy3 | CPython 3.14 |
|---|---|---|
| `parse()`, medián / átlag | 92 / 119 ms | 86 / 179 ms |
| a teljes futás az értelmező indításával, medián / átlag | 198 / 225 ms | 162 / 257 ms |

Egy jellemző fájlon tehát így a pypy még lassabb is, csak a lassú fájlok nyernek vele. Ha egy processz több fájlt dolgoz fel, a pypy a hátrányát (az indítással együtt) 1 MB fölötti fájloknál az első 6 fájlon belül behozza, a kb. 100 KB-osoknál viszont csak kb. 60 fájl után éri utol a CPythont (10–10 véletlen minta). A gyakorlatban: tömeges vizsgálathoz (`pdfscan.py`) és folyamatosan futó szűrőhöz pypy, ha minden PDF-hez új processz indul, CPython.

## 3. A feldolgozás menete (`PDFParser.parse`)

```
fejléc keresése (%PDF- / %FDF- az első 1024 byte-ban, majd már csak %PDF-, bárhol)
eol_repair – rögtön a fejléc után: ha a startxref nem xref-szekcióra mutat, és a fejléctől a %%EOF-ig tartó
  rész szöveges, egynemű sorvégekkel, a sorvégek visszaalakítása; ha így már jó helyre mutat, innentől a
  javított adat a self.d (a fejléc előtti szemét és a %%EOF utáni farok változatlan marad)
a fejléc-sor és a bináris komment átugrása, binheader megjegyzése
startxref megkeresése a fájl végéről (rfind)
  ├─ offset beolvasása, %%EOF ellenőrzése
  ├─ a %%EOF utáni rész osztályozása: obj-ek (csonka), HTML, nulla-padding, szemét → pend levágása
  ├─ a fejléc előtti szemét: ha az offsetek a fejléchez relatívak, base=hdr
  └─ parse_xref: xref-szekciók (ASCII tábla / xref stream) a /Prev és /XRefStm láncon
verify_xref       – minden xref-bejegyzés tényleg a "N G obj"-ra mutat-e (badxref)
check_xref_zero   – "0 offsetű n" bejegyzések: létező objektumok-e
check_truncated   – csonka fájl, ill. régi PDF-maradék a %%EOF után
setup_crypt       – titkosított fájlnál a kulcs üres felhasználói jelszóval (6.1, pdfcrypt.py); ha megvan, a
                    bejárás minden obj stringjét és streamjét visszafejti (decrypt_obj), különben (vagy
                    pdfcrypt.py nélkül) a fájl "opaque"
objektumok bejárása
  ├─ validate módban, jó xref-fel: walk_xref (csak az xref által mutatott obj-ek, fájlbeli sorrendben)
  └─ egyébként: scan_objs (lineáris végigolvasás, a rejtett obj-eket is megtalálja)
       └─ process_obj → decrypt_obj → parse_stream (dekódolás, objstm bontás) +
                        analyze_obj (JS, URI, Launch, Filespec, oldalak, katalógus)
verify_xref_stm   – a bináris xref szerinti objstm-tagság ellenőrzése
resolve_js        – "/JS 12 0 R" hivatkozások feloldása
resolve_launch    – Launch /F hivatkozások feloldása
resolve_urls      – URI action-ök: pdfstream.urls, a javascript: URI-k pdfstream.uri.js
name_files        – csatolmányok a Filespec /EF hivatkozásai szerint: a nevük, és a /Type /EmbeddedFile nélküli streamek
TRANSFER (eol)    – ha az eol_repair javított, az üzenet a hibalista elejére (5)
check_transfer    – sorvége-konverzió (LF↔CRLF) felismerése
check_gap         – hiányzó/beszúrt byte-ok egy stream belsejében (ha nincs TRANSFER)
CORRUPT           – sérült tömörített adatú streamek, ha más sérülés-diagnózis nem magyarázza
check_encoded     – dekódolatlan quoted-printable (ENCODED)
check_overwritten – csonkolás nélkül felülírt fájl (régi xref a végén)
```

A `parse()` két nagy `try` blokkban fut: bármilyen váratlan kivétel `PDFparse-Exception` hibaként (súly 10, teljes traceback az üzenetben) jelenik meg, a program nem áll le. A visszatérés után a példány a `get_obj` / `deref` felülettel az objektumok szerkezetét is adja (4.4); erre épül a `pdf2str` (4.5).

## 4. Az alsó réteg: lexer és objektum-elemző

### 4.1 Token-olvasó: `parse_pdf_param(d, p, pend, err)`

Egy tokent olvas a `p` pozíciótól; visszaadja az új pozíciót és a tokent. A token típusa a Python-típusából derül ki:

| Visszaadott érték | PDF-elem |
|---|---|
| `int` | szám (max. 20 jegy; a hosszabb "számokat" nem alakítja át, `bytes` marad) |
| `bytes` `/`-jellel kezdve | név (`/Type`); a `#xx` hex-escape feloldva (`/J#53` → `/JS`) |
| `bytes` egyébként | kulcsszó: `obj`, `endobj`, `stream`, `endstream`, `R`, `null`, `true`, `false`, `xref`, `trailer`, `startxref`, `n`, `f`, illetve `%%EOF` |
| `PDFString` | literál `(...)` vagy hex `<...>` string, feloldott escape-ekkel |
| `'<'` / `'>'` (str) | `<<` és `>>` (a `>` egyedül is `'>'`) |
| `'['` `']'` `'{'` `'}'` `')'` (str) | határolók |
| `None` | vége az adatnak |

Jellemző engedékenységek: `endobj` után nem kell whitespace; a lezáratlan `(` string a sor végén záródik (Oracle PDF driver hibája; a string végét a `_string_end` regex-szel, csak a `(` `)` `\` byte-okon lépve keresi, és a lezáratlan string zárójel-mélységeit megjegyzi, így a sok `(`-t tartalmazó bináris szemét sem négyzetes idejű); a `\ddd` oktális escape 1–3 jegyű; a `\r` és `\r\n` a stringen belül `\n`-re alakul; a hex-stringben a whitespace a két nibble között is megengedett, a páratlan utolsó nibble 0-val egészül ki; a kommentek eldobódnak, kivéve a `%%EOF`-ot, ami tokenként visszajön.

### 4.2 Objektum-olvasó: `parse_pdf_obj(d, p, pend, stop, err, lenref)`

Tokeneket gyűjt egy listába (`objs`), amíg a `stop` (tipikusan `endobj`), `%%EOF` vagy a `startxref <szám>` páros el nem jön. Visszatérés: `(pozíció, objs, stream)`.

Fontos részletek:

- **Újraszinkronizálás**: ha a token-listán belül újabb `N G obj` fejléc jön (az előző obj-ból hiányzik az `endobj`), az `N` előtt megáll, és onnan folytatható a következő olvasás.
- **Hosszú `null`/`true`/`false` sorozatok** (pl. tagged PDF `/ParentTree`, százmillió byte is lehet) átugrása byte-összehasonlítással (`NULLCHUNKS`) és regex-szel, mert ezekben szintaktikai hiba nem lehet és elemzéshez nem kellenek.
- **Stream-adat kijelölése** a `stream` kulcsszó után:
  1. a `/Length` közvetlen értéke; ha `L` byte után (legfeljebb 8 whitespace-t átugorva) ott az `endstream`, a hossz jó, és a stream adataiban előforduló `endstream` szöveg sem zavar;
  2. különben az első `endstream` szövegig tart a stream (`d.find`), és a `/Length` eltérését hibaként jelzi (`STREAM: invalid length ...`); 1–3 byte rövidebb `/Length` (a záró sorvége) nem hiba. Kivétel: ha a `/Length` után már objektumok jönnek (`endobj`, majd egy `N G obj` fejléc a megtalált `endstream` előtt), akkor a stream saját `endstream`-je hiányzik, és a stream a `/Length`-nél ér véget (hiba: `STREAM: missing endstream, objects after /Length=...`), különben a köztes objektumokat is lenyelné;
  3. hivatkozott `/Length` (`12 0 R`) esetén a `lenref` visszahívás (`PDFParser.resolve_length`) először az xref szerinti helyen keresi a `N G obj <szám> endobj` objektumot (gyors, az obj-számot ellenőrzi), és csak ha ott nincs meg, az `obj_starts()` teljes-fájl térképéből (az utolsó előfordulást); a kapott hosszat az 1. pont szerint, csak `endstream`-mel megerősítve használja; ha nincs ilyen obj vagy a hossz nem stimmel, az `endstream` keresése dönt (kivétel az 1–2 byte-os streameknél: 9. fejezet);
  4. ha nincs `endstream`, de a `/Length` a fájlba fér, azt használja (hiba); egyébként hiba, és a stream-adatot tokenként olvassa tovább.
  
  A `PDFStream` objektumba a nyers adat, a `/Filter` lista, a `/DecodeParms` és a pozíciók (`pos`, `endpos`, `declared`) kerülnek; ez utóbbiak a sorvége-sérülés felismeréséhez kellenek.

### 4.3 Segédfüggvények a token-listán

- `objs_value(objs, name)`: az első `name` kulcs utáni érték listaként (tömb esetén annak elemei). Nem ismeri a beágyazás mélységét: az első előfordulást veszi.
- `objs_dict(objs, i)`: az `objs[i]`-nél kezdődő `<< >>` **legfelső szintjének** kulcs–érték párjai. Beágyazott dict/tömb értéke `None`, a hivatkozás `('R', oid)`.
- `top_dict(objs)`: az obj törzsének dict-je, ha az `N G obj <<` alakú.
- `dicts_with(objs, key)`: a tokenlista összes olyan dict-je, bármilyen mélyen beágyazva, amelyben szerepel a `key` kulcs (pl. `/EF`). Mint az `objs_dict`, de a beágyazott dict értéke is dict (a tömbé `None`); egy menetben, rekurzió és mélységkorlát nélkül.
- `objs_decodeparms(objs)`: a `/DecodeParms` (vagy `/DP`) dict; tömb esetén a predictort tartalmazót, különben az elsőt.

### 4.4 Objektum-elérés a feldolgozás után és a content stream (a szövegkinyerő modulhoz)

A `parse()` lefutása után a `PDFParser` példányon keresztül az objektumok szerkezetként is elérhetők; ezt a ráépülő szövegbányászó modul használja, a meglévő elemzést nem érinti.

- `objs_tree(objs, i)`: a tokenlista `i`. elemétől kezdődő érték **teljes** szerkezete, az `objs_dict`-tel ellentétben a beágyazott dict-ekkel és tömbökkel együtt: `dict` / `list` / `int` / valós szám `bytes`-ként (`b'14.4'`) / név (`b'/Name'`) / `PDFString` / hivatkozás `('R', oid)` / kulcsszó. Visszaadja a következő indexet is. A mélység 64-re korlátozott (rosszindulatú, nagyon mélyen beágyazott adat ellen). `num(v, default)`: int vagy a lexer által bytes-ként adott valós szám értéke.
- `content_ops(data)`: egy content stream operátorai generátorként, `(operátor, [operandusok])` párokban, az operandusok `objs_tree` értékek (a `TJ` tömbje lista, a `BDC` dict-je dict, a stringek `PDFString`). Az inline képet (`BI ... ID <adat> EI`) egyben adja: `(b'BI', [kép dict, nyers adat])`; az adat hossza a `/L` (`/Length`) kulcs, szűretlen képnél ennek híján a kép méreteiből számolt érték (sor = szélesség × komponens × bit, byte-ra kerekítve), és ha utána `EI` áll, ott a kép vége (10.14); különben az első whitespace-ek közti `EI` jelöli. Az `ID` utáni CR LF egy sorvég, az adat utána kezdődik (10.19). A bináris adatot nem tokenizálja (egy benne levő `(` miatt a lexer a stream hátralevő részét stringnek venné). A lezáratlan `(` stringet a lexer a sor végén zárja. Legfeljebb egymillió operátor.
- `get_obj(oid)`: egy objektum `(érték, PDFStream)` párja az objektumszám alapján: a fájlban levő (a `dom` szerinti utolsó) változat, vagy egy object stream tagja (`xref_stm`, illetve az `objstm` térkép alapján; `objstm_members` bontja ki és gyorsítótárazza). Titkosított fájlnál a stringek és a stream már visszafejtve. Nem létező obj: `(None, None)`; a körkörös hivatkozás ellen a gyorsítótár előbb `(None, None)`-t jegyez, és legfeljebb 64 olvasás ágyazódhat egymásba (10.18).
- `deref(v)`: `('R', oid)` hivatkozás (lánc) feloldása, legfeljebb 32 lépésben; más érték változatlan.
- `root`: a legfrissebb trailer `/Root` obj-száma; `catalog`: az utoljára látott `/Type /Catalog` obj (ha a trailer nem használható).

Tipikus használat: `cat = pdf.deref(('R', pdf.root))`, `pages = pdf.deref(cat[b'/Pages'])`, `page = pdf.deref(pages[b'/Kids'][0])`, `top, st = pdf.get_obj(page[b'/Contents'][1])`, `ops = list(content_ops(st.decode()))`. Teszt: `samples_new/13a–13c`.

### 4.5 Szövegkinyerés: `pdf2str.py`

Külön modul (a két alapfelhasználáshoz – validálás, vírusszűrés – nem kell), az első oldal szövegét adja, rövid első oldalnál a következő oldalakéval kiegészítve (pl. szöveg alapú spamszűrőhöz), a 4.4-es objektum-eléréssel, külső függőség nélkül:

- `first_page_text(pdf, maxops=MAXOPS, errors=None, minwords=100, maxpages=4)`: egy már lefuttatott (`parse()`) `PDFParser`-ből; `str`, vagy `None`, ha nincs kinyerhető szöveg. Ha az első oldalon `minwords`-nél kevesebb a szó (fedőlap: cím, logó, néhány szó), a következő oldalak szövege is hozzáfűződik (sortöréssel), amíg a `minwords` meg nincs, legfeljebb `maxpages` oldalig; `minwords=0`: csak az első oldal. A `maxops` közös keret az összes feldolgozott oldalra, de az első utáni oldalak legalább `MINOPSPAGE` (20 000) operátort kapnak akkor is, ha a keret elfogyott: egy vektorgrafikus fedőlap (a helyi korpuszon pl. egy 100 ezer operátoros Illustrator-borító, amelynek a szövege már az első 312 operátorban megvan) így nem viszi el a keretet a következő, szöveges oldal elől. A legrosszabb eset `maxops + (maxpages-1) * MINOPSPAGE` (100 000 + 3 · 20 000) operátor; azt az oldalt viszont, amelynek `/ToUnicode` nélküli Identity-H fontjáról kiderül, hogy Unicode kódokat használ (l. lent, Fontok), másodszor is feldolgozza, az első menettel azonos korláttal és a keret terhelése nélkül, így az ilyen oldalaknál ez legfeljebb a duplája. A helyi korpuszon a sima közös kerethez képest ez sehol sem rosszabb, 7 fájlban több szöveget ad (egy termékadatlapon 1800 szóval); az oldalankénti 50 ezres korlát viszont összességében rosszabb volt (a rajzokon és a szöveget a grafika után hozó oldalakon többet veszít). A helyi korpuszon a fájlok kb. 11%-ánál rövid (30 szó alatti) az első oldal, de a 2–4. oldalon van érdemi szöveg; a csak képből álló (szkennelt) PDF-eken ez nem segít. Kivételt nem dob (szándékosan rontott PDF se állítsa le a hívót; a hibás oldal szövege kimarad, a többié megmarad); ha az `errors` lista, a kivétel tracebackje ebbe kerül (tömeges teszteléshez, l. `pdfscan.py`). `parse_pdf_text(d)`: `parse_pdf()` és a szöveg egy menetben: `(content, errcnt, errors, text)`. Parancssorból: `pdf2str.py fájl.pdf ...` kiírja az első oldal(ak) szövegét. Nem dob kivételt: hibás operandus (`[1 2] 12 Tf`, `<<...>> Do`) vagy hibás CMap-blokk esetén a szöveg hiányos vagy `None`, a hívó nem áll le (minták: `samples_new/14a–14c`).
- Oldalak: Root → Pages → Kids bejárás sorrendben (`pages(pdf, maxn)`), az öröklött `/Resources`-szel, hurok- és mélységkorláttal. A `/Contents` stream(ek) a `content_ops`-szal; szövegoperátorok (`Tf`, `Tj`, `TJ`, `'`, `"`), a szöveg- és sormátrix (`Td`, `TD`, `T*`, `Tm`, `TL`, `Tc`, `Tw`, `Tz`) és a `cm`/`q`/`Q`: a sortörés a függőleges, a szóköz a vízszintes elmozdulásból (a karakterszélesség a font `/Widths`-éből, ill. a CID font `/W` / `/DW` értékéből), és a `TJ` nagy (−180 alatti) kerningjéből. Form XObject (`Do`) rekurzívan, mélység- és körkorláttal.
- Csak a látható szöveg: az oldal `/CropBox`-án (a `/MediaBox`-szal metszve; ha nincs, a `/MediaBox`-on, az örökölt értékekkel együtt) kívül kezdődő szöveg kimarad, 2% tűréssel (`page_box()`). Példa: egy nagy, többnyelvű nyomdai ívből (használati útmutató) csak a `/MediaBox` átállításával „kivágott” egyoldalas PDF, amelynek a content streamjében a többi kb. 9 nyelv szövege is benne maradt (az oldalon 5,6 ezer, kívüle 49 ezer karakter); az oldalon kívülre rejtett szöveg spamtrükk is lehet. A helyi korpuszon (az első 3 oldal, 9809 szöveges oldal) a karakterek 1,3%-a esett kívül: ilyen kivágások, nyomdai PDF-ek vágójelei és CAD rajzok, látható szöveg nem. A láthatatlan (`3 Tr`) szöveg viszont marad: a korpuszon ez mindig a látható tartalom kereshető másolata volt (szkennelt kép OCR-rétege: 245 oldal; vektorgörbékké alakított betűk fölött: Lucidchart diagram, AutoCAD SHX felirat).
- Fontok: `/ToUnicode` CMap (`bfchar`, `bfrange`, a codespace szerinti kódhossz); egybájtos fontnál WinAnsi / MacRoman / Standard kódolás `/Differences`-szel (a glifnevek → Unicode a Unicode-névből generálva, a magyar `ohungarumlaut` / `odblacute` alakokkal, `uniXXXX` / `uXXXX`); Unicode alapú előre definiált CMap (`/Uni…-UCS2-H`, `UTF16`). Beágyazott Type1 fontnál (`/FontFile`), ha nincs (érvényes) kódolásnév, ill. szimbolikus fontnál `/BaseEncoding` nélküli `/Differences` esetén az alap a font beépített kódolása (ISO 32000 9.6.6), a fontprogram tiszta szöveges részéből (`dup 252 /udieresis put`): pl. egy levélgenerátor `/Encoding /NULL`-lal (Standard szerint olvasva „?gyfØlszolgÆlat” lenne, a pdfminer is így adja), ill. a TeX-fontok saját ékezet- és ligatúra-pozíciói (`Sz?amla` → `Számla`); a helyi korpuszon 118 fájl változott, a pypdf-hez mérve 53 javult, 1 romlott (egy szimbolikus font jelölőnégyzet-glifjei kimaradnak). A nem szabványos `/UNICxxxx` glifnevek is (Unicode kód). A `/ToUnicode` nélküli Identity-H fontnál, ha a kódok Unicode-nak látszanak (van köztük szóköz, szinte mind nyomtatható), a kód maga a karakter; különben az ismeretlen kódú karakterek kimaradnak.
- Minőségkapu nincs: az ismeretlen karakterek kimaradnak, de ha a szövegben több a betű, mint az ismeretlen karakter (szórványos hiányzó glif, többnyire ékezetes betű), a betű mellettiek helyére `?` kerül (`h?llo`), hogy a tokenizáló bármilyen ékezetes betűvel illeszthesse; a külön glifként rajzolt ékezetek a betűjükhöz vonva; a kitöltő sorok (`.......`) és a whitespace összevonva; hogy értelmes szöveg-e, azt a felhasználó (a tartalomszűrő tokenizálása) dönti el. A szöveg a content stream sorrendjében jön (többhasábos oldalt nem rendez át).
- Korlátok: `MAXOPS` (100 000 operátor a hívásra, az oldalak közös kerete, `MINOPSPAGE` l. fent; pypy-vel kb. 1,5 M, CPythonnal kb. 0,2 M operátor/s, így 100 000 operátor CPythonnal is kb. 0,5 s). A helyi korpuszon egy teleírt szöveges oldal többnyire 1–20 ezer operátor (a 3000 karakternél hosszabb oldalak mediánja 1,3 ezer, p90-e 10 ezer), a cellánként vagy szövegdarabonként külön blokkba tett szöveg (Word-táblázatos adatlap) 50 ezerig; a 100 ezer fölötti oldalak (1,5%) szinte mind műszaki rajzok (AutoCAD, ArchiCAD, Visio), amelyek feliratai a szövegszűréshez nem kellenek, `MAXTEXT` (100 000 karakter), `MAXDEPTH` (8 egymásba ágyazott form). Képként beszkennelt oldal (OCR kellene) és saját kódolású beágyazott font nélkülözhetetlen leképezés nélkül: nincs szöveg.
- Ellenőrzés (helyi korpusz, 5804 PDF, első oldal): a pdfminer-rel (`extract_text(maxpages=1)`) összevetve a fájlok 73,7%-ánál a pdfminer szavainak legalább 90%-a megvan, 4,4%-ánál csak a szóhatárok térnek el, az átlagos szóegyezés mindkét irányban 0,96. Sebesség (egy szálon, egyszerre egy mérés, fájlonként egy menet; 1000 véletlen, 1–3 oldalas, 10 MB alatti fájl, összesen 338 MB, medián 120 KB; mindhárom az összes, legfeljebb 3 oldalt dolgozza fel: pdf2str `first_page_text(minwords=10**9, maxpages=3)` a teljes `parse()`-szal és az alapértelmezett 100 000-es `MAXOPS`-szal, pdfminer.six 20251107 `extract_text(maxpages=3)`, pypdf 6.20.1 az első 3 oldal `extract_text()`-je). Méretsávonként átlag / max, ms-ban (zárójelben a fájlok száma):

  | futás | < 100 KB (459) | 100–300 KB (255) | 300 KB–1 MB (213) | 1–3 MB (60) | 3–10 MB (13) | összesen | hiba |
  |---|---|---|---|---|---|---|---|
  | pdf2str, pypy | 5,9 / 78 | 10,0 / 81 | 18,9 / 151 | 26,7 / 130 | 74 / 184 | 11,9 s | 0 |
  | pdfminer, pypy | 16,1 / 544 | 75,9 / 11 712 | 134 / 7 998 | 476 / 15 539 | 884 / 9 770 | 95,3 s | 0 |
  | pypdf, pypy | 7,4 / 222 | 11,0 / 108 | 24,2 / 656 | 55,4 / 573 | 220 / 1 469 | 17,6 s | 5 |
  | pdf2str, CPython 3.9 | 26,8 / 574 | 53,9 / 552 | 121 / 1 199 | 159 / 882 | 427 / 1 995 | 67,0 s | 0 |
  | pdfminer, CPython 3.9 | 58,9 / 1 169 | 157 / 12 252 | 432 / 13 851 | 1 523 / 32 909 | 4 823 / 39 959 | 313,1 s | 0 |
  | pypdf, CPython 3.9 | 23,8 / 576 | 41,6 / 414 | 119 / 2 138 | 381 / 4 445 | 1 540 / 11 204 | 89,8 s | 2 |
  | pdf2str, CPython 3.14 | 19,6 / 421 | 40,5 / 382 | 89,0 / 835 | 119 / 637 | 300 / 972 | 49,3 s | 0 |
  | pdfminer, CPython 3.14 | 33,8 / 714 | 98,4 / 8 846 | 255 / 9 301 | 924 / 21 961 | 2 733 / 23 496 | 186,0 s | 0 |
  | pypdf, CPython 3.14 | 17,4 / 466 | 29,9 / 292 | 87,4 / 1 543 | 284 / 3 277 | 1 189 / 8 320 | 66,7 s | 5 |

  A pdf2str minden értelmezővel és méretsávban a leggyorsabb, és a legrosszabb esete is a legkisebb: a `MAXOPS` keret miatt a szövegkinyerés nem futhat el, a CPythonos 1–2 s-os maximumok nagy része a nagy fájlok teljes `parse()`-a (zlib, titkosítás). Az idő a fájlmérettel arányosan nő, egy méretsávon belül kis szórással: a méretkorlát egyben megbízható időkorlát. A pdfminer ideje inkább a tartalomtól (az oldalak szövegelemeinek számától, az elrendezés-elemzéstől) függ, mint a mérettől: már 100–300 KB-os fájlon is 9–12 s; összidőben pypy alatt kb. 8-szor, CPython alatt kb. 3,8–4,7-szer lassabb. A pypdf kis fájlokon közel van a pdf2str-hez (az is csak a szükséges oldalakat olvassa be), a nagyobbakon 3–4-szer lassabb, és a maximumai is magasabbak. A pypdf hibái: 2 fájl `PdfReadError`, és pypy / CPython 3.14 alatt 3 AES-titkosított fájl `DependencyError` (a `cryptography` csomag hiányzott; a CPython 3.9 alatt volt). A pypy a pdf2str-t 4–5-szörösen gyorsítja, a pdfminert és a pypdf-et kevésbé; a CPython 3.14 kb. 25–40%-kal gyorsabb a 3.9-nél.
- Szintetikus minták: `samples/text_*.pdf` (a várt szöveg a `samples/test_samples.py` `TEXT` táblájában); a `samples_new/run_tests.py` a `13a–13c` és `14a–14c` mintákon ellenőrzi a `pdf2str`-t, ha a modul importálható.

## 5. Stream-dekóderek

A `PDFStream.decode(predictor=False)` a `/Filter` lista sorrendjében alkalmazza a szűrőket. Nem dob kivételt: az **első** hiba a `stream.error`-ba, a megjegyzések a `stream.note`-ba kerülnek, és a részlegesen dekódolt adatot adja vissza. A képformátumoknál (`/DCTDecode`, `/JPXDecode`, `/JBIG2Decode`, `/CCITTFaxDecode`) megáll, a `/Crypt`-et átugorja (a visszafejtést a `decrypt_obj` már elvégezte, 6. fejezet), ismeretlen szűrőt kiír. Az inline-image rövidítéseket (`/Fl`, `/AHx`, `/A85`, `/LZW`, `/RL`) is elfogadja.

| Szűrő | Függvény | Viselkedés |
|---|---|---|
| `/FlateDecode` | `inflate` | Lásd alább. |
| `/LZWDecode` | `LZWDecode` | pypdf-ből átvett; a `/DecodeParms /EarlyChange` (0/1) paramétert kezeli. Érvénytelen kód hiba (a részeredményt adja vissza). A hiányzó EOD (záró) kód **megjegyzés**, ha a stream vége a `/Length` alapján biztos (`PDFStream.exact`: a `/Length` után ott az `endstream`), mert akkor az író pont ennyit írt ki (mint a Flate-nél a hiányzó adler32); ha az `endstream` keresése döntött, **hiba**, mert csonkolásra is utalhat. Az EOD utáni maradékot is megjegyzi. |
| `/ASCII85Decode` | `ASCII85Decode` | Megengedő: 32 bites túlcsordulás levágva, `y` (btoa) elfogadva, érvénytelen karakterek átugorva; mindez megjegyzés, nem hiba. |
| `/ASCIIHexDecode` | `ASCIIHexDecode` | Érvénytelen karakter és hiányzó `>` hiba, de dekódol tovább. |
| `/RunLengthDecode` | `RunLengthDecode` | Egyszerű, hibát nem jelez. |
| predictor | `unpredict` | PNG (10–15) és TIFF (2, csak 8 bit) predictor visszaalakítása. Csak `predictor=True` esetén fut: xref stream, objstm, csatolmány és a `/JS` által hivatkozott JavaScript stream. |

### 5.1 A Flate-kibontás logikája (`inflate`)

A cél: úgy viselkedni, mint a PDF-olvasók, de a **valódi adatsérülést** hibának jelezni.

1. Üres (csak whitespace) stream → üres adat, nem hiba.
2. Normál zlib-kibontás 4 KB-os darabokban (hiba esetén a hibáig kibontott rész megmarad). Ha végigért, kész.
3. Ha nem: nyers deflate (32 K ablak) a zlib-fejléc nélkül, és az Adler-32 ellenőrzőösszeg **kézi** ellenőrzése:
   - hiányzó/csonka checksum → megjegyzés (valid fájlokban is előfordul, az olvasók nem ellenőrzik);
   - checksum-eltérés → **hiba** (adatsérülés gyanúja, a deflate-nek nincs más ellenőrzése); a `CORRUPT` diagnózis ebből számol. Kivétel: ha az adler32 felső 16 bitje (a futó összeg) stimmel, és csak az alsó fele rossz, az az író program checksum-hibája, az adat jó (Acrobat-tal ellenőrizve, pl. BCL easyPDF): 1-es súlyú figyelmeztetés, nem sérülés;
   - túl kicsi ablakméret a fejlécben (`invalid distance too far back`), de 32 K-val jó → megjegyzés;
   - zlib-fejléc nélküli nyers deflate → megjegyzés;
   - `00 00 FF FF` a végén (sync flush, nem lezárt folyam) → megjegyzés.
4. Ha semmi nem jön össze: menti, ami menthető (256 byte-os darabolással), és hibát ad (`ZLIB: <zlib hiba> (decoded N bytes)` vagy `ZLIB: truncated stream?`).

## 6. Az xref kezelése

### 6.1 Szekciók (`parse_xref`)

A `startxref` offsetjétől indulva egy `todo` listán követi a `/Prev` és `/XRefStm` láncot (a már látott offseteket kihagyja, így a hurkok nem végtelenek). Két formátum:

- **ASCII tábla** (`parse_xref_table`): `xref` + alszekció-fejlécek + `offset gen n|f` sorok + `trailer <<...>>`. Az `n` bejegyzések `xref[oid] = (offset+base, gen)`; a `setdefault` miatt a legfrissebb szekció győz. A `0 offsetű n` bejegyzések külön halmazba (`xref_zero`) kerülnek. Javítja azt a gyakori hibát, amikor az első szabad bejegyzés 1-es sorszámmal indul 0 helyett.
- **Xref stream** (`parse_xref_stream`): `/W [a b c]`, `/Index`, `/Size` alapján olvassa a bináris sorokat. 1-es típus → `xref`, 2-es típus → `xref_stm[oid] = (objstm oid, index)`, 1-es típus 0 offsettel → `xref_zero`. A dekódolási hiba itt 2-es súlyú figyelmeztetés, és ha zlib-adathiba, a `CORRUPT` számlálójába is beszámít.

A trailerből a `/Encrypt` objektum számát és az `/ID` első elemét is kiolvassa (`self.encrypt`, `self.fileid`). A bejárás előtt a `setup_crypt` kiszámolja a Standard security handler kulcsát **üres felhasználói jelszóval**, és ellenőrzi (ISO 32000-2 7.6.4.3): RC4 40–128 bit (R2–R4), AES-128 (V4, AESV2), AES-256 (V5, R5/R6 AESV3, a 2.B hash-sel). A titkosított PDF-ek többsége csak tulajdonosi jelszóval (jogosultság-korlátozással) titkosított, ezeket bármelyik néző jelszó nélkül megnyitja. Ha a kulcs jó (`self.crypt`), a `decrypt_obj` minden (nem objstm-beli) obj stringjeit és streamjét a feldolgozás előtt visszafejti (objektumonkénti kulccsal), és a fájl ugyanúgy elemződik, mint egy titkosítatlan (JS, URI, csatolmány a nevével, objstm, sérülés-ellenőrzés). Nem fejti vissza a szabvány szerint titkosítatlan részeket: az xref streamet, a titkosítási szótárt, az aláírás `/Contents`-ét, és `/EncryptMetadata false` mellett a metaadat streamet. Kiírás: `CRYPT: V4 R4 AES 128 bit, empty user password: decrypting`. V4-nél a kulcshossz a crypt filter `/Length`-e (byte-ban, egyes íróknál bitben), AESV2-nél mindig 16 byte, mert a felső szintű `/Length` elmaradhat, és annak 40 bites alapértelmezése hamis „jelszó kell” eredményt adna; a hiányzó `/StmF` `/StrF` a szabvány szerint `/Identity`, azaz nincs titkosítva. Minden crypt filter (`/CF`) a saját `/CFM`-je szerint működik: `/V2` RC4, `/AESV2` és `/AESV3` AES, `/None` (vagy hiányzó `/CFM`) nincs titkosítva (10.15). Ha egy streamnek saját `/Crypt` filtere van, a `/DecodeParms` `/Name`-jében megnevezett crypt filterrel fejtjük vissza (`crypt_filter`; `/Identity`, név nélkül vagy ismeretlen névvel változatlan marad), a `/StmF`-től függetlenül (10.16). Ha felhasználói jelszó kell (vagy közvetlen `/Encrypt` szótár, hiányzó `/ID`, ismeretlen handler, vagy a `pdfcrypt.py` nem tölthető be), a fájl titkosított marad (`opaque()`): a streamek dekódolását és az objstm-ek bontását kihagyja, a csatolmányt nyersen adja ki. A kulcsszámítás (`std_key`), a visszafejtés (`decrypt`) és a rejtjelek a `pdfcrypt.py`-ban vannak, a `pdfparse3.py` csak az `/Encrypt` szótárt és a crypt filtereket értelmezi. A modul opcionális: a `setup_crypt` csak titkosított fájlnál tölti be, és ha hiányzik vagy hibás, a kiírás `CRYPT: V4 R4 AES 128 bit, pdfcrypt not available (...): strings and streams are not decrypted`. Az RC4 és az AES (táblázatos, FIPS-197) külső függőség nélkül itt van; az AES pypy-vel kb. 50–100 MB/s, CPythonnal kb. 1 MB/s, az RC4 CPythonnal kb. 5 MB/s. Ha van elérhető gyors motor, az AES-CBC-t (visszafejtés, és az R6 hash-hez a titkosítás is) és az RC4-et az végzi. A sorrend (`_FAST_CRYPTO`): a `cryptography` csomag; macOS-en a rendszer CommonCryptója (`CCCrypt`); a libcrypto (OpenSSL / LibreSSL), `ctypes`-szal. A `_fast_load` az első használatkor, az AES-hez és az RC4-hez külön, az első olyat választja, amelyik betölthető és a tesztvektorokat is jól számolja. A libcrypto az, amelyet a Python a `hashlib`-hez már betöltött (a `_hashlib` modulon át érhető el), különben a `libcrypto.so.3` / `.1.1`; a `ctypes.util.find_library` nem használható, mert macOS-en a verzió nélküli `/usr/lib/libcrypto.dylib`-et adja, aminek a betöltése `abort()`-tal leállítja a processzt. A sebesség macOS-en, CPythonnal mindhárom motorral több GB/s (AES, hardveres) és 600–800 MB/s (RC4), pypy-vel az AES 1–2 GB/s. Pypy alatt az RC4 mindig a saját: a JIT jól fordítja (400–500 MB/s), és a hívások többsége 64 byte alatti, ahol a `ctypes`-hívás a lassabb; valós titkosított PDF-eken a `parse()` így összidőben hidegen 23%-kal (42 fájl), bemelegedve 4–6%-kal (21 fájl) gyorsabb, mint a CommonCryptóval. Az AES-nél a motor a gyorsabb (hidegen összidőben 7%, 56 fájl), és a kis adatokra sem éri meg a saját kód. A `python3 pdfcrypt.py` kiírja, melyik motort használja az adott gépen, és a motorok és a saját kód sebességét. CPythonnal egy 8 MB-os RC4 / AES-128 / AES-256 csatolmányos PDF teljes `parse_pdf`-je 1,5 / 5,8 / 8,2 s helyett 0,03 / 0,02 / 0,02 s. Az eredmény bájtra azonos (az AES csonka utolsó blokkja itt is elmarad), és bármilyen hibánál (pl. szokatlan kulcshossz) a saját implementáció fut, így a hibák is ugyanazok. A `pdfcrypt._fast_aes=False` és a `pdfcrypt._fast_rc4=False` kikapcsolja (a `test_unit.py` a saját implementációt és minden elérhető motort tesztel, és véletlen vektorokon összeveti őket). Egyik eset sem hiba.

Ha a `startxref` rossz helyre mutat, visszafelé keresi az utolsó `xref` kulcsszót (`rfind_xref`; a `startxref` belsejében levő találat nem számít), két helyen: a `parse()`-ban az érvénytelen offsetnél, és a `parse_xref`-ben, ha az első szekció nem xref.

### 6.2 Ellenőrzés (`verify_xref` és `report_badxref`)

Minden bejegyzésre megnézi, hogy az offseten (max. 4 whitespace-t megengedve) tényleg `N G obj` áll-e a **megegyező** obj-számmal és generációval. A rossz bejegyzések a `badxref` halmazba kerülnek, és **összesítve** kapnak hibát, jelleg szerint: minden bejegyzés egy offsetre mutat (hamis tábla), más objektumokra mutat (elszámozott tábla), az objektum elé mutat (max. K byte-tal), egyéb.

`check_xref_zero`: a 0 offsetű `n` bejegyzés nem hiba, ha az obj nem is létezik (macOS Quartz így jelöli a használaton kívüli számokat), de hiba, ha az obj létezik a fájlban.

`verify_xref_stm`: a 2-es típusú bejegyzések objstm-jei léteznek-e, és tényleg benne van-e az obj.

### 6.3 Bejárás: `walk_xref` vs. `scan_objs`

- `walk_xref`: csak validate módban, ha az xref legfeljebb felerészben rossz és a fájl nem csonka. A rossz offsetű obj-eket az `obj_starts()` gyorsítótárból keresi meg (az utolsó előfordulást); a térképet csak akkor építi fel, ha van rossz bejegyzés. Az `endobj` nélküli obj-eket egy összesített hibával jelzi.
- `scan_objs`: lineáris végigolvasás a fejléctől. Az első obj előtti szemetet átugorja (első 1 KB-on belül), az obj-ok közti szemétnél az `N G obj`-ra szinkronizál (hiba). A `%%EOF` utáni régi PDF-maradékban (`leftover`) a hibákat nem számolja (`quiet`), de a tartalmat kinyeri.

`process_obj` tölti a `dom[oid] = (kezdet, vég)` térképet (a későbbi előfordulás felülírja, mint az incremental update-nél), titkosított fájlnál visszafejti az obj-t (`decrypt_obj`), majd `parse_stream` és `analyze_obj`.

## 7. Tartalom-elemzés

### 7.1 `parse_stream`

Minden streamet kibont (a tömörítési hibák miatt), kivéve a vissza nem fejthető titkosított fájlokat és az xref streameket (azokat a `parse_xref` már ellenőrizte). A dekódolási hiba `STREAM: decoding error in obj #N` hiba, a megjegyzés csak kiírás. `/EmbeddedFile` → `content` (először `pdfstream.dat` néven; a stream obj-száma a `filestreams` térképbe kerül, a végleges nevet a `name_files` adja a feldolgozás végén, és az e `/Type` nélküli csatolmányokat is az veszi ki: 7.3); `/ObjStm` → `parse_objstm`. Előtte `check_stream_length` a sorvége-statisztikához.

### 7.2 Objektum-streamek (`parse_objstm`)

A `/First` byte-os fejlécből (`oid offset` párok) kiolvassa a belső obj-eket, és mindegyiket `analyze_obj`-nak adja (egy obj vége a rákövetkező, offset szerint nagyobb obj kezdete, nem a fejléc sorrendje: 10.10). Ha a fejlécből egyetlen használható pár sem jön ki (hibás `/First` vagy `/N`, vagy nem szám van benne), az egészet egyben elemzi; ha csak a párok száma rossz (eltér az `/N`-től, vagy az utolsó pár csonka), az hiba, de a beolvasott párok objektumait egyenként feldolgozza. A belső obj-ek a `strobjs` és `fsobjs` térképekbe kerülhetnek, a `dom`-ba nem.

### 7.3 `analyze_obj`

Egy obj token-listáján:

- **string-obj**: ha az obj törzse egy string, `strobjs[oid]` (a `/JS 12 0 R` és Launch feloldáshoz); `http`/`script` tartalmút kiír;
- **`/URI`**: a célt (string) gyűjti (`urls`), a hivatkozott string obj-t (`/URI 30 0 R`) a végén oldja fel (`resolve_urls`); ebből lesz a `pdfstream.urls` és a `javascript:` URI-kból a `pdfstream.uri.js`;
- **Filespec**: a `/Type /Filespec`-es vagy `/UF`-es objektum nevei a `fsobjs`-be kerülnek (a Launch actionökhöz). A csatolmányt az `/EF` kulcs jelzi, nem a `/Type`: minden `/EF`-es dict, a más objektumba beágyazott is (annotáció `/FS`-e, `/EmbeddedFiles` névfa), a `filespecs` listába kerül (`dicts_with`). A feldolgozás végén a `name_files` feloldja az `/EF << /F 3 0 R /UF 3 0 R >>` (vagy az `/EF 39 0 R` külön dict-jének) `/F` `/UF` `/DOS` `/Mac` `/Unix` hivatkozásait, és ezek a streamek megkapják a fájlnevet (a `/UF`, `/F`, `/Unix`, `/Mac`, `/DOS` közül az első használhatót, ami hivatkozás is lehet); a későbbi Filespec győz. Ha egy ilyen streamen nincs `/Type /EmbeddedFile`, a `parse_stream` nem ismerte fel: a tartalmát itt veszi ki (10.20). A Filespec vagy név nélküli csatolmány `pdfstream.dat` marad;
- **`/JS`**: minden előfordulás; string → azonnal `pdfstream.js`, hivatkozás → `jsrefs`, a végén `resolve_js` oldja fel (string-obj vagy stream);
- **`/S /Launch`**: az egész action dict-et bejárja, a `/F`, `/Win`, `/Unix`, `/Mac`, `/P`, `/D`, `/O` értékeket összefűzi; a hivatkozott `/F`-et a végén `resolve_launch` oldja fel (Filespec nevei, string-obj, vagy az obj összes stringje);
- **oldalak**: `/Type /Page` számlálás, `/Type /Pages /Count` maximuma; `/Type /Catalog` → `catalog` (a 4.4 szerinti eléréshez, ha a trailer `/Root`-ja nem használható).

A HTML-t (`add_html`) egészében és a `<script>` blokkjait külön JS-ként is kiadja.

## 8. Sérülés-felismerő heurisztikák

Ezek egy-egy jól ismert, egyetlen okra visszavezethető mintát ismernek fel, és a sok kis hiba helyett **egy** magyarázó üzenetet adnak. A súlya 10 (sérülés), ha a táblázat mást nem mond, és a lista elejére kerül; kivétel az utolsó két sor (a fejléc előtti szemét és a `%%EOF` utáni HTML), ezek a lista közönséges bejegyzései.

| Üzenet | Függvény | Mit ismer fel |
|---|---|---|
| `TRUNCATED: ...` | `check_truncated` | Félbeszakadt letöltés/másolás: nullákkal kitöltött vége, vagy PDF-szerkezet az utolsó `%%EOF` után (pl. linearizált fájlból csak az első oldal szekciója teljes). Ha viszont az EOF előtti dokumentum teljes (jó xref) és az EOF utáni maradék nem obj-határon kezdődik, az régi/másik fájl maradéka: `JUNK ... leftover` (súly 1). A `startxref N`-nel végződő, csak `%%EOF`-hiányos fájl nem csonka. Ha az utolsó `endobj` után már csak a csonka xref-tábla áll, az üzenet jelzi, hogy minden obj megvan, a tartalom helyreállítható. |
| `CORRUPT: N streams with corrupt compressed data` | `parse_stream`, `parse()` | Sérült tömörített adat: zlib-hiba a stream közepén vagy adler32-eltérés (nem az író checksum-hibája). Csak akkor, ha más sérülés-diagnózis nem magyarázza. |
| `ENCODED: quoted-printable encoded file` | `check_encoded` | Dekódolatlan e-mail csatolmány: a sorok legalább negyede (és legalább 20 sor) `=` soft line breakkel végződik, és legalább 20 `=XX` escape van. |
| `JUNK: ... older / other version's data after the %%EOF ... (overwritten without truncation)` | `check_overwritten` | Egy teljes PDF után egy régebbi/hosszabb változat vége áll a saját xref-jével és `%%EOF`-jával: a fájlt csonkolás nélkül írták felül. A fájl végéről olvasó megjelenítők a rossz xref-et találják. Sérülés (10). |
| `TRANSFER: LF -> CRLF / CRLF -> LF ...` | `check_transfer`, `check_xref_shift` (a sorvégeket a `counts_upto` egy menetben számolja), `check_stream_length`, `find_last_xref` | Szöveges módú átvitel (base64 nélküli e-mail, ASCII FTP): a streamek hossza pont a bennük levő sorvégek számával tér el a `/Length`-től, a `startxref` és az xref-bejegyzések monoton növekvő mértékben csúsznak. Több egybehangzó jel kell, az ellentmondó jelek elnyomják. Súlya 10, kivéve ha a tartalom nem sérült: csak szöveges fájl (a sorvégek csak whitespace-t érintenek), vagy minden stream hossza stimmel és mind hibátlanul kibontható → 5. |
| `TRANSFER: ... text only file, N line endings reverted (parsed the repaired data)` | `eol_repair` (a `parse()` elején, a fejléc után) | **Visszaalakítás**, ha egyértelmű: a `startxref` nem xref-szekcióra mutat (sem a fejléchez relatívan, sem abszolút), a `%PDF` fejléctől az utolsó `startxref` soráig (és a közvetlenül utána álló `%%EOF`-ig, ha van) tartó részben nincs bináris byte (32 alatt csak TAB, LF, CR), és a sorvégek egyneműek (csak LF → LF→CRLF-fel próbál, azaz CRLF→LF sérülés; mind CRLF → CRLF→LF-fel, azaz LF→CRLF sérülés). A fejléc előtti szemetet és a `%%EOF` utáni farkat (nulla-padding, HTML, más fájl maradéka) nem vizsgálja és nem is bántja, így egy CRLF-es levelezőfejléc vagy egy bináris farok nem zavar. Csak akkor fogadja el, ha a visszaalakított adatban a `startxref` xref-szekcióra mutat; ilyenkor az elemzés a javított adattal folytatódik, a hamis xref- és stream-hibák nem is keletkeznek, csak ez az (5-ös súlyú) üzenet marad. Kevert sorvégeknél vagy bináris adatnál nem kísérletezik, mert a 0D 0A eredetileg is lehetett az adatban; ott a `check_transfer` jelez. |
| `GAP: N bytes missing/inserted inside the stream at offset ...` | `check_gap` | Minden rossz xref-bejegyzés (legalább 3) **ugyanannyival** csúszik, és egy korábbi stream hossza ennyivel tér el (2 byte tűréssel): sérült másolás egy stream belsejében. |
| `JUNK: N bytes before the %PDF header (...)` | `junk_kind` | UTF-8 BOM, TNEF (Outlook `winmail.dat`; a PDF hosszát az attribútum-fejlécből veszi, a konténer többi része nem számít szemétnek), RTFD, ZIP, OLE2, RTF, MacBinary, HTML, MIME-fejlécek, szöveg vagy bináris a fejléc előtt. Ha az offsetek a fejléchez relatívak, `base` beállítása; súlya 5, ha a fejléc az első 1024 byte-on belül van, különben 10. *Érdekesség:* egy macOS-es Acrobat Reader a fejléc előtti HTML-ben bárhol álló `<!`-re (`<!--`, `<!DOCTYPE`) 1024 byte-on belül is elutasította a fájlt (a `<!` nélkül megnyitotta; a `%%EOF` után vagy a PDF belsejében nem zavarta). Minden más megjelenítő és parser kezeli, ezért nem sérülés; más Acrobat-verziókkal és operációs rendszereken még ellenőrizni kell. |
| `JUNK: N bytes after %%EOF (HTML)` | `parse` | HTML a PDF után (poliglott fájl); tartalomként is kiadja. Súlya 1. |

### 8.1 A sorvége-sérülés (`TRANSFER`) eredete

A `CRLF -> LF` sérülés tipikus forrása **nem a tárolás, hanem egy e-mail csatolmány hibás dekódolása**. Egyes programok (pl. számlázó rendszerek) a PDF-et quoted-printable kódolással küldik base64 helyett. A QP-ben a „kemény” sortörés a kanonikus CRLF-et jelenti, a bináris adat magányos CR / LF byte-jai pedig `=0D` / `=0A` alakban szerepelnek, így a PDF bájtra pontosan visszaállítható. Az a dekóder viszont, amely a kemény sortörést a helyi sorvégre (LF) alakítja, a PDF-ből kiveszi azokat a CR-eket, amelyek CRLF-ként a sorok végén álltak. Ilyen:

- a **Thunderbird** a csatolmány mentésekor (macOS-en és Linuxon; a fejlesztők álláspontja szerint ez RFC-szerű viselkedés, a Mozilla 630571-es hibajegye „WORKSFORME” lezárással),
- a Python **`email`** csomagja (`get_payload(decode=True)`), ha a levél LF-re normalizált mbox-ból jön.

A javítás a dekódoló oldalon van: QP-kódolt bináris (pl. `application/pdf`) csatolmánynál a kemény sortörés CRLF, azaz CR nélküli levélnél a dekódolás előtt a magányos LF-ekből CRLF lesz:

```python
if b'\r' not in body: body=body.replace(b'\n',b'\r\n')
data=binascii.a2b_qp(body)
```

A már sérült PDF-ből a visszaalakítás csak akkor biztos, ha a fájl tisztán szöveges (az `eol_repair` ezt teszi); bináris fájlnál, ill. vegyes eredeti sorvégeknél nem, ott az eredeti levélből kell újra kibontani. Az egyik e-mailes szerveren a mellékletek között 217 ilyen `CRLF -> LF` sérült PDF volt; a `TRANSFER`-esek kb. felénél a konverzió a stream-adatot nem érte el (figyelmeztetés), a többinél a képek / tömörített adat is sérült.

A fordított irány (`LF -> CRLF`) szöveges módú átvitel nyoma (ASCII módú FTP, egyes levelezőátjárók); tisztán szöveges fájlnál (pl. ASCII85-kódolt streamekkel) az `eol_repair` bájtra pontosan visszaalakítja.

## 9. Ismert tervezési korlátok

- A hivatkozott `/Length` feloldása a fájlban levő `N G obj <szám> endobj` alakú objektumra épül; ha a hossz-objektum egy object streamben van, nem találja meg, és az `endstream` keresése dönt (mint régen). Kivétel az a stream, amelyben az `endstream`-ig (a sorvéggel együtt) csak 1–2 byte van, és a feloldhatatlan `/Length` az 1-es objektumra hivatkozik (1 byte-nál a 2-esre is): ennek az adata hibaüzenet nélkül elvész.
- Titkosított PDF-et csak üres felhasználói jelszóval fejt vissza (a felhasználói jelszavast nem); a `/Encrypt` csak a trailerből derül ki, a `scan_objs` közben talált `trailer`-ből nem; közvetlen (nem hivatkozott) `/Encrypt` szótár esetén a fájlt nem fejti vissza.
- A csonkolt LZW stream csak a hosszából ismerhető fel: az LZW-ben nincs záró blokk vagy ellenőrzőösszeg, ezért a hiányzó EOD kód megjegyzés, ha a `/Length` biztosan megadja a stream végét, és hiba, ha nem (10.9). Egy `/Length`-hez igazított, de csonka LZW adat (pl. `samples/lzw_trunc.pdf`) így nem hiba. A Flate-nél a hiányzó záró blokk hiba, kivéve, ha az adat sync flush-sel (`00 00 FF FF`) végződik: az csak megjegyzés (5.1).
- A TIFF-predictor csak 8 bit/komponensre működik.
- A hivatkozott `/DecodeParms`-t (`6 0 R`) és a benne levő hivatkozott értékeket (`<< /Columns 5 0 R >>`) feloldja (`resolve_filter`), de tömbben (`[6 0 R]`, `[<< /Columns 5 0 R >>]`) és xref streamnél nem. Ott a hivatkozott érték `TypeError`-t, azaz hamis `Predictor:` hibát ad, a hivatkozott dict esetén pedig a predictor visszaalakítása hibaüzenet nélkül elmarad.
- Inline image (`BI ... ID ... EI`) csak tartalom-streamen belül létezik, amit a parser objektumszinten nem elemez; a `parse_pdf_obj` `BI`/`ID`/`EI` ága gyakorlatilag csak szemétnél fut (a kiírás 256 byte-ra vágva). A content streamet a `content_ops` dolgozza fel (4.4), az inline képet egyben.
- Validate módban (`walk_xref`) a rejtett, xref-ben nem szereplő obj-ok nem kerülnek elő (szándékos: a szerkesztett PDF-ben ugyanaz az obj többször is szerepel, csak az utolsó érvényes).
- Minden streamet kibont (képeket is), ami nagy fájloknál lassú, de ez a tömörítési hibák felderítéséhez kell.
- A `pdf2str` korlátai a 4.5 pontban: nincs OCR, a saját kódolású beágyazott font és a `/ToUnicode` nélküli (nem Unicode-kódú) CID font karakterei kimaradnak, a többhasábos oldalt nem rendezi át.

## 10. Javítási napló: az eredeti változat hibái (mind javítva)

**Ebben a fejezetben nincs nyitott hiba.** Az itt leírt hibák az eredeti (`d993039`) változat átnézésekor és a későbbi ellenőrzésekkor kerültek elő, mindegyik az adott bemenettel **reprodukálva** lett, és mindegyik **javítva van a repóban** (egy-egy külön commit, az alpontok elején megnevezve). A fejezet azért marad meg, mert dokumentálja, miért úgy működik a kód, ahogy, és mert a `samples_new/` regressziós mintái (11. fejezet) ezekre a pontokra hivatkoznak. Az alpontok a hiba eredeti leírását, a reprodukciót és a megvalósított javítást tartalmazzák; a 10.1–10.7 pontokban a sorszámok az **eredeti** változatra vonatkoznak, a többi pont függvénynévvel hivatkozik.

### 10.1 A buffer legvégén álló szám/kulcsszó utolsó karaktere elveszik – `parse_pdf_param`, 501–510. sor (javítva)

> **Javítva**: commit `22a058a`. Teszt: `samples_new/01_objstm_last_token.pdf`.

A "read BODY" ciklus a következő karaktert **előreolvassa**, mielőtt az aktuálist hozzáfűzné; ha a token pontosan a `pend`-nél ér véget, a ciklus a hozzáfűzés előtt kilép. Egykarakteres token esetén üres `b''` jön vissza.

Reprodukció:

```
parse_pdf_obj(b'123',0,3)     -> [12]
parse_pdf_obj(b'true',0,4)    -> [b'tru']
parse_pdf_obj(b'12 0 R',0,6)  -> [12, 0, b'']
objstm: '1 0 2 8 <</A 1>>612'  -> #2 = 61   (612 helyett)
```

Hatás: az objektum-streamek **utolsó** obj-ának utolsó tokenje (ha a stream nem whitespace-szel végződik), valamint az `objstm` régió-határon záródó tokenek. A fő fájlnál ritkán érint (a `%%EOF` és az `endobj` külön kezelt), de pl. egy `/Count 5`-tel záródó objstm-obj oldalszáma elveszik. A megvalósított javítás: a ciklus szerkezetének megfordítása (először hozzáfűzés, majd a következő karakter vizsgálata `p<pend` feltétellel).

### 10.2 Nem numerikus `startxref` érték → 10-es súlyú "exception" hiba tracebackkel – `parse`, 851. sor (javítva)

> **Javítva**: commit `3250f1b`. Teszt: `samples_new/02_startxref_no_value.pdf`.

Az `int(d[o:q])` a külső `try`-ba esik, így pl. egy `startxref\n%%EOF` (hiányzó offset) fájl `XREF: exception!!! Traceback ...` hibát kap (súly 10), és az xref-keresési tartalék (`rfind(b'xref')`) sem fut le. Ezen felül a `parse_pdf_obj` is ad egy `Xref: INVALID offset format` hibát ugyanerre.

Reprodukció: minimális fájl `startxref\n%%EOF` végződéssel → `errcnt=11`, az első hiba egy traceback.

A megvalósított javítás: az `int()` külön `try`-ba, célzott üzenettel (`XREF: invalid startxref value`), és utána a meglévő `rfind`-es tartalék futtatása.

### 10.3 Hivatkozott `/Length` + tömörítetlen csatolmány, amelyben `endstream` szerepel → a csatolmány csonkul – `parse_pdf_obj`, 642. és 667. sor (javítva)

> **Javítva**: commit `06c024d` (`resolve_length`, `lenref`). Teszt: `samples_new/03_indirect_length_embedded_pdf.pdf`.

Indirekt `/Length` esetén mindig az első `endstream` szövegig tart a stream. Egy tömörítetlen `/EmbeddedFile`, amely maga is PDF (vagy bármi, amiben `endstream` van), az első belső `endstream`-nél elvágódik; a maradékot a lexer tokenként olvassa, és hamis `INVALID object type: b'endstream'` hibák keletkeznek.

Reprodukció: beágyazott 60 byte-os mini-PDF, `/Length 5 0 R` → 38 byte tartalom, plusz a hamis hiba.

A megvalósított javítás: a `PDFParser.resolve_length` az `obj_starts()` gyorsítótárból megkeresi a `N G obj <szám> endobj` objektumot (az utolsó előfordulást), a `parse_pdf_obj` ezt a `lenref` visszahíváson kapja, és a hosszat csak akkor használja, ha utána tényleg `endstream` áll, ahogy a közvetlen `/Length`-nél. A rossz feloldás így nem árt: marad az `endstream` keresése.

### 10.4 Csatolmány-nevek sorrend alapján párosulnak – `analyze_obj`, 1470–1477. sor és `parse_stream`, 1216–1218. sor (javítva)

> **Javítva**: commit `51c9808` (`efnames`, `filestreams`, `name_files`; a `streamname` megszűnt), kiegészítve a hivatkozott `/EF 39 0 R` alakkal (`efrefs`, `efdicts`), amelyet a privát minták összehasonlító futása hozott elő. Teszt: `samples_new/04a_...`, `04b_...`, `04c_...`. Az `efnames`, `efrefs`, `efdicts` térképek helyett azóta a `filespecs` lista van (10.20).

A Filespec neve a `streamname` változóba kerül, és a **következő** `/EmbeddedFile` kapja meg; utólag csak az utolsó `pdfstream.dat` nevezhető át. Két Filespec, majd két stream sorrendnél az első stream a második nevét kapja, a második névtelen marad. A kód a `/EF << /F 3 0 R >>` hivatkozást (amely egyértelműen összeköti a kettőt) nem használja. A szerző maga is jelzi ("hu de gany").

Reprodukció: Filespec(alpha, EF→3), Filespec(beta, EF→4), stream 3 (`AAAAA`), stream 4 (`BBBBB`) → `[(AAAAA, 'beta.txt'), (BBBBB, 'pdfstream.dat')]`.

A megvalósított javítás: az `analyze_obj` az `/EF` dict `/F`/`/UF` hivatkozásait `efnames[stream oid] = név` térképbe teszi, a `parse_stream` a csatolmány `content`-indexét obj-szám szerint jegyzi (`filestreams`), és a feldolgozás végén a `name_files` párosítja őket. A `streamname` mechanizmus megszűnt. Ez a többszörös csatolmányú (pl. PDF/A-3, ZUGFeRD) fájloknál számít.

### 10.5 `rfind(b'xref')` a korábbi `startxref` kulcsszóban is talál – 893., 1050. és 1270. sor (javítva)

> **Javítva**: commit `837eeba` (`rfind_xref`, `re_xrefkw`). Teszt: `samples_new/05_bad_startxref_xrefstream_prev_section.pdf`.

A `xref` részstringje a `startxref`-nek. Ha a fájl csak xref streameket használ (nincs ASCII `xref`), de van benne korábbi incremental-update `startxref`, a három tartalék-keresés annak belsejébe mutat: a `parse_xref` ezt `xref` táblaként próbálja olvasni (`invalid subsection header` hiba), a `find_last_xref` pedig hamis `startxref`-eltolást számol a `TRANSFER` heurisztikának.

Reprodukció: két szekciós fájl, a második xref stream → `rfind` = a korábbi `startxref`+5.

A megvalósított javítás: közös `rfind_xref(start, end)` segédfüggvény a `re_xrefkw` mintával (`(?<![a-zA-Z])xref(?![a-zA-Z])`), amely az utolsó találatot adja; a három hely ezt hívja.

### 10.6 `self.startxref` a `base` korrekció előtti értéket tárolja – 852. sor (javítva)

> **Javítva**: commit `fbf138b`. Teszt: `samples_new/06_junk_before_header.pdf`.

Ha a fejléc előtt szemét van és az offsetek a fejléchez relatívak (`base=hdr`), a `self.startxref[0]` a korrigálatlan `o`. A `check_transfer` ezt hasonlítja a `find_last_xref` abszolút pozíciójához, így `xdelta = hdr` hamis eltolás jön ki, ami befolyásolhatja a `TRANSFER` döntést (`xok`, `xsign`) és az üzenet `startxref off by N` részét.

Reprodukció: 8 byte szemét + helyes fájl → `base=8`, `startxref=(40, ...)`, `find_last_xref=48`.

A megvalósított javítás: a `self.startxref` a `base` korrekció után, közvetlenül az xref feldolgozása előtt kap értéket.

### 10.7 Négyzetes idejű részek nagy, sérült fájlokon (javítva)

> **Javítva**: commit `6c32c09` (`walk_xref` az `obj_starts()`-ból, `counts_upto`). Teszt: `samples_new/07_validate_bad_xref_offsets.pdf` és a `counts_upto` egységteszt.

- `walk_xref`, 941. sor: minden rossz xref-bejegyzésre külön teljes-fájl regex keresés (`badxref × fájlméret`). A már meglévő, gyorsítótárazott `obj_starts()` térkép ugyanezt adja egy menetben.
- `check_xref_shift`, 1325–1326. sor: minden sorra `d.count(b'\r\n', 0, P)` a fájl elejétől (`badxref × fájlméret`). A sorok pozíció szerint rendezettek, így a számlálás inkrementálisan, egy menetben elvégezhető.

Egy 50 MB-os, több ezer rossz bejegyzésű fájlnál ez percekig tarthatott. Nem helyességi hiba volt, de a "megengedő, mindent feldolgoz" célnak ellentmondott.

### 10.8 Kisebb észrevételek (lezárva)

- A nem használt `deflate_complete` és `import base64` törölve (commit `900aeb0`).
- Az objstm-fejléc sorrendje és a mély fejléc a 10.10–10.11-be került (javítva).
- **`analyze_obj` /Launch**: az `objs[i-2]` őrfeltételt kapott (commit `276030f`). Működési hibát nem okozott: az `analyze_obj` tokenlistája mindig `oid gen obj`-jal kezdődik, így az index legalább 2.
- **Kiírások mérete**: a közvetlen `/JS` string és az `embedded image` kiírása is 256 byte-ra vágva (commit `1f3c4fa`); a `content` teljes marad.
- **`os.listdir`** a parancssori indításban: nem létező útvonalnál kivétellel leáll. Nem javítjuk, csak tesztelésnél fut, jó paraméterrel.

### 10.9 LZW: `/EarlyChange 0` hamis „invalid code” hibák, hiányzó EOD kód hibaként – `LZWDecode` (javítva)

> **Javítva**: commitok `a729b3d` (EarlyChange), `eaf0415` (EOD megjegyzés) és `2e3b28d` (csak biztos hossznál). Teszt: `samples_new/08_lzw_earlychange0_no_eod.pdf`.

A privát minták összehasonlító futásán derült ki (`err_lzw` könyvtár): egy fájl 5 LZW streamje mind `/EarlyChange 0`-val készült, és az író egyiknél sem írta ki a záró (EOD) kódot. A dekóder csak az EarlyChange=1 szélességváltást ismerte, ezért a 511./512. kód után két streamnél hamis „invalid code 1023 (dict size 511)” / „invalid code 936” hibát adott, és a kibontás a kép töredékénél megállt (10937 byte a 244280 helyett). A másik három streamnél a hiányzó EOD kód volt hiba, holott mind az 5 stream pontosan a kép méretére bomlik ki. A régi kód egyiküknél (obj 97) azért nem szólt, mert a hivatkozott `/Length` feloldása előtt a sorvége byte-ot is az adathoz vette, és annak első 5 bitje véletlenül kiegészítette a félbemaradt STOP kódot.

A megvalósított javítás: a `LZWDecode` `early` paramétert kap a stream `/DecodeParms`-ából (a szélességváltás feltétele `dictlen + early >= 2^bits`). A buffer vége EOD nélkül `note` lesz a dekódolt mérettel, ha a stream vége biztos (`PDFStream.exact`: a `parse_pdf_obj` a `/Length` után megtalálta az `endstream`-et, tehát az író pont ennyit írt ki, csak az EOD-t hagyta el), és `error` marad, ha az `endstream` keresése döntött (rossz vagy feloldhatatlan `/Length`, hiányzó `endstream`), mert az csonkolásra is utalhat. A deflate hiányzó adler32-jével analóg döntés, a hossz-bizonyosság feltételével.

### 10.10 Objstm: az obj-határok a fejléc sorrendjéből – `parse_objstm` (javítva)

> **Javítva**: commit `3d8fde8`. Teszt: `samples_new/09_objstm_unsorted_header.pdf`.

Az object stream fejlécének `oid offset` párjait a kód offset szerint növekvőnek feltételezte: a k-adik obj vége a k+1-edik pár offsetje volt. A specifikáció (ISO 32000-1, 7.5.7) valóban növekvő sorrendet ír elő, tehát a rendezetlen fejléc szabálysértő, de a tűrő feldolgozás a „megengedő” célnak és a biztonsági vizsgálatnak is megfelel (egy szándékosan rendezetlen fejléccel nem lehet objektumot elrejteni). Fordított sorrendnél a következő pár offsetje kisebb, ezért hamis „invalid offset” hiba lett és az obj kimaradt; nagyobb ugrásnál több obj olvadt egy tokenlistába, és az `analyze_obj` az egyik obj `/JS`-ét vagy `/Type /Page`-ét a másik számához kötötte. Kísérlet: ugyanaz a két oldal-obj a fejléc két sorrendjével 2, ill. 1 oldalt és egy hamis hibát adott.

A megvalósított javítás: a határ a rákövetkező, offset szerint nagyobb obj kezdete (rendezett offsethalmaz), az utolsóé az adat vége.

### 10.11 A `%PDF` fejléc az első 1024 byte-on túl – `parse`, `scan_objs` (javítva)

> **Javítva**: commit `1a47bea`. Teszt: `samples_new/10_deep_header_text_after_version.pdf`.

A fejlécet a kód az első 1024 byte után is megtalálja (`deep_header`, pl. RTFD csomagba ágyazott PDF), de a fejléc-sor további feldolgozásában három ciklus abszolút `p<1024` korláttal futott: a verzió utáni rész átugrása a sor végéig, a bináris komment átugrása, és a `scan_objs` elején az első `N G obj` keresése. 1024 utáni fejlécnél ezek eleve nem futottak le. Következmény: a `binheader` hamis lett (a TRANSFER-üzenet „binary header comment: NO” részét rontotta), `bad pdf header!` íródott ki, és ha a verzió után szöveg állt a sorban (`%PDF-1.5 www.opoosoft.com`), az objektumként értelmeződött: hamis „INVALID object type” hiba, amit ugyanez a fájl kevesebb szeméttel hiba nélkül átvészelt.

A megvalósított javítás: a korlátok a fejléchez relatívak (`hdr+1024`, ill. a fejléc végétől 1024), 0 offsetű fejlécnél változatlan érték.

### 10.12 Titkosítás: V4 kulcshossz és a `/StmF` `/StrF` alapértelmezése – `setup_crypt` (javítva)

> **Javítva** az `1af305d`-ben bevezetett titkosítás ellenőrzésekor: commit `fe93fc4`. Teszt: `samples_new/12g_enc_aes128_no_length.pdf` (és a 12a–12f a visszafejtés egészére).

Az ellenőrzés: a beépített RC4 és AES (CBC, 128/192/256 bit, titkosítás és visszafejtés) 900 véletlen vektoron és a FIPS-197 C.1 vektoron egyezik a pycryptodome-mal; a pypdf-fel generált fájlok mind az öt módban (RC4-40, RC4-128, AES-128, AES-256 R5, AES-256 R6) helyesen fejtődnek vissza, a csatolmány byte-ra egyezik a pypdf saját visszafejtésével, a felhasználói jelszavas fájl zárt marad; a sebesség CPythonnal AES-128-nál 1,3 MB/s, RC4-nél 5,2 MB/s. Két hiba került elő: V4 AESV2-nél a felső szintű `/Length` elmaradhat (a crypt filter `/Length 16`-ja adja a hosszt), és a 40 bites alapértelmezéssel a kulcs rossz, a fájl hamisan „jelszó kell” lett; a hiányzó `/StmF` `/StrF` a szabvány szerint `/Identity` (nincs titkosítva), a kód titkosítottnak vette. A megvalósított javítás: a crypt filter `/Length`-e (byte vagy bit) felülírja a felső szintűt, AESV2-nél mindig 16 byte; `None` → `/Identity`.

### 10.13 `/Length` nélküli rövid stream adata elveszik – `parse_pdf_obj` (javítva)

> **Javítva**: commit `3f96ae2`. Teszt: `samples_new/16a_stream_no_length_short.pdf`.

A C++ átirat (akkor még `nitropdf` néven a jpeg-nitro repóban, 13. fejezet) átnézésekor került elő, a hiba az eredetiben is megvolt. Ha a `/Length` rossz, a stream az `endstream`-ig tart, de 3 byte eltérésig a `/Length` marad érvényben (az `endstream` előtti sorvége miatt). Ezt a tűrést a `/Length` **nélküli** stream is megkapta (ott a hossz 0-nak számított): a legfeljebb 3 byte-os adata elveszett, üres stream lett. A megvalósított javítás: `/Length` nélkül minden az `endstream`-ig a stream (a sorvégével együtt, ahogy a hosszabb, `/Length` nélküli streameknél eddig is).

### 10.14 Szűretlen inline kép: a pixelek közti ` EI ` lezárja a képet – `content_ops` (javítva)

> **Javítva**: commit `f2c4d62`. Teszt: a `content_ops inline image` egységtesztek a `run_tests.py`-ban.

Az inline kép végét az első whitespace-ek közti `EI` jelölte. Szűretlen képnél az adat nyers pixel, amelyben ez a három byte előfordulhat: a kép ott véget ért, a maradék pixeleket a lexer operátorokként olvasta (`BI /W 7 /H 1 /BPC 8 /CS /G ID x EI y! EI` → egy 1 byte-os kép, majd `y!` és `EI` „operátorok”). A megvalósított javítás: szűretlen képnél (nincs `/F`) az adat hossza a méreteiből adódik (sor = `/W` × komponens × `/BPC`, byte-ra kerekítve, × `/H`; `/IM true`: 1 bit; a `/CS` `/G`, `/RGB`, `/CMYK`, `/I` és a hosszú nevek); ha ennyi byte (vagy a `/L`) után whitespace, majd `EI` áll, ott a kép vége, és ez az `EI` után határoló jel is jöhet. Ha a méret nem számolható, nem fér el, vagy utána nincs `EI`, marad az `EI` keresése (szűrt képnél az `EI%` adat is lehet, ott nem zár).

### 10.15 `/CFM /None` crypt filter: a titkosítatlan adat „visszafejtése” – `setup_crypt` (javítva)

> **Javítva**: commit `ba7e67c`. Teszt: `samples_new/17a_crypt_cfm_none.pdf`.

A `setup_crypt` az `/Encrypt` szótár első `/CFM`-jét vette minden filterre, és ami nem AES volt, az RC4 lett. A `/CFM /None` (és a hiányzó `/CFM`, aminek ez az alapértelmezése) azt jelenti, hogy a filter nem titkosít: egy ilyen `/StmF` melletti, nyílt szövegű streamet RC4-gyel „visszafejtettünk”, szemét lett belőle, a benne levő JS, URL vagy csatolmány elveszett, miközben a nézők látják. A megvalósított javítás: a `/CF` minden filterét külön olvassuk be (mód a `/CFM`-ből, kulcshossz a `/Length`-ből), a `/StmF` és a `/StrF` a megnevezett filtere szerint működik; a `/CF`-ben nem szereplő név `/Identity`-nek számít.

### 10.16 A stream saját `/Crypt` filtere: titkosítva maradt – `decrypt_obj`, `crypt_filter` (javítva)

> **Javítva**: commit `cef043f`. Teszt: `samples_new/18a`–`18h_crypt_filter_*.pdf` és a `/Crypt` egységtesztek.

Egy stream a `/Filter /Crypt` szűrővel és a `/DecodeParms` `/Name`-jével a `/StmF`-től eltérő crypt filtert kérhet (ISO 32000, 7.6.5); `/StmF /Identity` mellett így csak a megnevezett streamek titkosítottak. A `decrypt_obj` az ilyen streamet kihagyta, sőt minden obj-et, amelynek tokenjei között **bárhol** `/Crypt` név állt (akár egy `/X /Crypt` bejegyzésben): a tartalma rejtve maradt a vizsgálat elől, miközben a nézők visszafejtik. A megvalósított javítás: a `crypt_filter` megkeresi a stream `/Crypt` szűrőjét és a hozzá tartozó `/Name`-et (tömbös `/Filter` és `/DecodeParms`, hivatkozott értékek is), és a megnevezett filter módjával fejt vissza; `/Identity`, hiányzó vagy ismeretlen név: változatlan; ha a streamnek nincs `/Crypt` szűrője, a `/StmF` szerint. Ha a `/StmF` és a `/StrF` is `/Identity`, a kulcshossz a többi crypt filter `/Length`-éből jön.

### 10.17 `refval`: négyzetes idő sok hivatkozott `/Filter`-nél (javítva)

> **Javítva**: commit `f3ff8b6`. Teszt: a `15g` ellenőrzés a `run_tests.py`-ban (20 000 stream, memóriában összeállítva).

A hivatkozott `/Filter` és `/DecodeParms` feloldása (`refval`), ha az obj nem volt az xref szerinti helyén (object streamben van, vagy nem létezik), az `obj_starts()` teljes térképén ment végig, hivatkozásonként. 30 000 ilyen stream (3,7 MB-os fájl) 25 másodperc volt, és innen négyzetesen nő. A megvalósított javítás: a `last_start` egyszer felépített indexe adja egy obj szám utolsó fejlécének pozícióját.

### 10.18 `get_obj`: korlát nélküli egymásba ágyazódás object streamek láncán (javítva)

> **Javítva**: commit `fcdd6b5`. Teszt: `samples_new/15f_objstm_filter_chain_3000.pdf`.

Ha egy object stream `/Filter`-e egy másik object streamben levő obj-ra hivatkozik, az megint egy harmadikban levőre, és így tovább, a `get_obj` → `objstm_members` → `get_obj` → `resolve_filter` → `deref` lánc minden tagnál mélyebbre megy: néhány száz tag után `RecursionError` a `get_obj` / `deref` hívójánál (a `parse()` nem érintett, az a fájl sorrendjében halad). A megvalósított javítás: legfeljebb 64 olvasás ágyazódhat egymásba, azon túl az obj `(None, None)`, de ez nem kerül a gyorsítótárba (felülről kérve megvan). A C++ átiratban ugyanez veremtúlcsordulás volt.

### 10.19 Inline kép: az `ID` utáni CR LF-ből az LF az adat elején maradt – `content_ops` (javítva)

> **Javítva**: commit `c6d6ffb`. Teszt: `samples_new/21a_inline_jpeg_id_crlf.pdf` és a `content_ops inline image` egységtesztek a `run_tests.py`-ban.

Az `ID` után egy whitespace byte-ot léptünk át. A FastReport (számlázóprogramok: Seller, HQCash, QualitySoft) a content stream sorait CR-rel zárja, az `ID` után viszont CR LF-et ír, és utána jön a JPEG (`/F [/DCT]`): az LF az adat első byte-ja lett, az `FF D8` elé került, és a képet egy dekóder sem olvasta (a nitropdf szürke téglalapot rajzolt a számlák logója helyére; a helyi korpusz 6369 PDF-jéből 112-ben van ilyen kép). A megvalósított javítás: az `ID` utáni CR LF együtt egy sorvég (a MuPDF is így olvassa). Kivétel a szűretlen kép, amelynek a méretéből (10.14) kiderül, hogy az LF az első pixele: ha az adat a CR utántól számolva ér pontosan az `EI`-ig, az LF adat; ha az LF utántól számolva, akkor sorvég. Szűrt képnél (ahol a méret nem ismert) az LF mindig sorvég.

A C++ átiratban ugyanez a hiba megvolt, ott is javítva.

### 10.20 Csatolmányok: `/Type` nélküli vagy beágyazott Filespecnél a név, `/Type /EmbeddedFile` nélkül a tartalom is elveszett – `analyze_obj`, `parse_stream`, `name_files` (javítva)

> **Javítva**: commit `e7be773` (`dicts_with`, `filespecs`, `name_files`). Teszt: `samples_new/22a_...`, `22b_...`, `22c_...` és a `run_tests.py` `22` és `dicts_with` ellenőrzései.

A dokumentáció és a kód összevetésekor derült ki; az eredeti változatban is megvolt. A csatolmányokat csak a `/Type` kulcsok alapján ismertük fel. A Filespecnek önálló, `/Type /Filespec`-es objektumnak kellett lennie: `/Type` nélkül, `/Type /F`-fel, vagy egy annotáció `/FS`-ébe, ill. az `/EmbeddedFiles` névfába ágyazva a csatolmány `pdfstream.dat` maradt, így a kiterjesztést néző szűrő nem látta, hogy az pl. egy `.exe`. A streamen `/Type /EmbeddedFile`-nak kellett lennie, pedig ez a kulcs ott elhagyható: nélküle a csatolmány tartalma egyáltalán nem került ki, és hibaüzenet sem volt.

A megvalósított javítás: az `/EF` kulcs dönt. Minden dict, amelyben van ilyen, Filespec, bármilyen mélyen beágyazva, és amelyik streamre az `/EF`-je hivatkozik, az csatolmány. Mindkettőt a feldolgozás végén oldjuk fel (`name_files`), mert a stream megelőzheti a Filespecet. Felhasználói jelszót kérő fájlnál az ilyen stream is nyersen kerül ki, mint a többi csatolmány. Ha egy objektum utolsó változata már nem `/EmbeddedFile`, a nevet az utolsó változat kapja, nem a korábbi. A C++ átiratot nem érinti: az nem nyer ki csatolmányt.

## 11. Tesztek (`samples_new/`, `samples/`)

A `samples/` könyvtárban a szintetikus minták (`samples/*.pdf`), a generátoruk (`gen_samples.py`) és a tesztjeik: `test_samples.py` (a minták elvárt eredményei, a `pdf2str` szövege is, és a működés `pdfcrypt.py` nélkül) és `test_unit.py` (lexer, dekóderek, AES / RC4 tesztvektorok, objektum-elérés, `pdf2str` robusztusság). Leírás és futtatás: `samples/README.md`. A minták bájtra reprodukálhatók (`python3 samples/gen_samples.py` után a `git status` nem mutat változást).

A `samples_new/` könyvtár a 10. fejezet javításainak, a titkosításnak, az objektum-elérésnek és a `pdf2str` robusztusságának regressziós tesztjeit tartalmazza: kis, kézzel összeállított PDF-eket, mindegyik egy-egy hibát vagy esetet céloz.

| Fájl | Mit tesztel |
|---|---|
| `00_clean_minimal.pdf` | hibátlan minimális PDF: 0 hiba, 1/1 oldal, 3 jó xref-bejegyzés |
| `01_objstm_last_token.pdf` | object stream, amelynek utolsó obj-a egy szám, és az adat pont ott végződik (10.1) |
| `02_startxref_no_value.pdf` | `startxref` után rögtön `%%EOF` (10.2): célzott hiba, az xref-et a tartalék megtalálja |
| `03_indirect_length_embedded_pdf.pdf` | tömörítetlen beágyazott PDF (benne `endstream`), hivatkozott `/Length` (10.3): teljes csatolmány, `inner.pdf` néven |
| `04a_attachments_filespec_first.pdf`, `04b_attachments_stream_first.pdf`, `04c_attachments_indirect_ef.pdf` | két csatolmány, a Filespec-ek a streamek előtt / után, ill. hivatkozott `/EF 8 0 R` dict-tel (10.4): `alpha.txt`/`beta.txt` helyes párosítás |
| `05_bad_startxref_xrefstream_prev_section.pdf` | ASCII xref-es első szekció + xref stream-es incremental update rossz `startxref`-fel (10.5): nincs hamis `invalid subsection header` |
| `06_junk_before_header.pdf` | 8 byte szemét a `%PDF` előtt (10.6): `base=8`, a `startxref` a korrigált érték |
| `07_validate_bad_xref_offsets.pdf` | validate mód, 2/4 xref-bejegyzés eltolva, a JS az egyik rossz offsetű obj-ban (10.7): a `walk_xref` mindet megtalálja |
| `08_lzw_earlychange0_no_eod.pdf` (+ `08_payload.bin`) | három LZW csatolmány (10.9): `/EarlyChange 0` záró kód nélkül és alap EarlyChange záró kóddal (byte-ra egyeznek a payloaddal, a hiányzó EOD megjegyzés), valamint záró kód nélkül feloldhatatlan `/Length 99 0 R`-rel: ez az egyetlen hiba |
| `09_objstm_unsorted_header.pdf` | object stream fordított sorrendű fejléccel (10.10): mindkét belső obj megvan, 3 oldal, 0 hiba |
| `10_deep_header_text_after_version.pdf` | 2000 byte szemét a `%PDF` előtt és szöveg a verzió után a fejléc-sorban (10.11): `base=2000`, `binheader` igaz, csak a JUNK hiba |
| `../samples/lf_text_ok.pdf`, `../samples/lf_text_crlf.pdf` | (a `samples/`-ben, a másik repóval szinkronban) csak-LF szöveges PDF és LF→CRLF-sérült változata: az `eol_repair` visszaalakítja, csak a TRANSFER marad (8. fejezet) |
| `11c_lf_text_bad_startxref.pdf` | negatív teszt: csak-LF szöveges PDF más okból rossz `startxref`-fel: nem alakítja vissza, a szokásos `invalid startxref offset` hiba marad |
| `11d_crlf_junk_lf_damaged_body.pdf` | CRLF-es levelezőfejléc a `%PDF` előtt + CRLF→LF-sérült törzs: a fejléctől vizsgálva visszaalakítja, TRANSFER + JUNK marad (az egész fájlt nézve kevert sorvégek lennének) |
| `11e_lf_damaged_body_binary_tail.pdf` | CRLF→LF-sérült törzs + bináris farok a `%%EOF` után (nulla-padding, szemét): a farkat nem vizsgálja, visszaalakítja, csak a TRANSFER marad |
| `11f_lf_damaged_body_no_eof_zero_tail.pdf` | mint a 11e, de nincs `%%EOF`, a `startxref` értéke után rögtön nulla-padding: a vizsgált rész a `startxref` soráig tart, visszaalakítja, a `missing EOF` hiba marad |
| `12a`–`12e_enc_*.pdf` | pypdf-fel generált titkosított PDF-ek (üres felhasználói jelszó, `owner` tulajdonosi jelszó): RC4-40 (V1 R2), RC4-128 (V2 R3), AES-128 (V4 R4), AES-256 R5, AES-256 R6; JS OpenAction, URI link és `payload.bin` csatolmány, mind visszafejtve, 0 hiba, a `CRYPT:` kiírás ellenőrizve |
| `12f_enc_userpw.pdf` | felhasználói jelszavas (`secret`) AES-128: nem fejthető vissza, a kinyert tartalomban nincs nyílt szöveg |
| `12g_enc_aes128_no_length.pdf` | a 12c a felső szintű `/Length` nélkül: V4 AESV2-nél a kulcs akkor is 16 byte |
| `13a_text_content_raw.pdf`, `13b_text_content_flate.pdf`, `13c_text_content_aes128.pdf` | szöveges oldaltartalom (`Tj`, `TJ`, inline kép `(`-lel az adatban), nyersen, Flate-tel, ill. pypdf-fel AES-128-cal titkosítva (4.4): a `get_obj`/`deref`/`content_ops` lánc `Hello`, `World`-öt ad, az inline kép adata ép, a font feloldva |
| `14a_pdf2str_tf_array_operand.pdf`, `14b_pdf2str_do_dict_operand.pdf`, `14c_pdf2str_bfrange_overflow.pdf` | a `pdf2str` robusztussága (4.5): tömb a `Tf`, dict a `Do` operandusában (nincs kivétel, az `ok` szöveg megvan), túlcsorduló `bfrange` a `/ToUnicode`-ban (a `bfchar` leképezés megmarad: `H`) |
| `15a_filter_ref_to_stream.pdf`, `15b_nested_arrays_100000.pdf`, `15c_nested_arrays_content.pdf`, `15d`/`15e_repair_length_ref_objstm_*.pdf`, `15f_objstm_filter_chain_3000.pdf` | a C++ átirat (akkor még `nitropdf`, 13. fejezet) átnézésének memóriahiba-mintái: stream obj-ra hivatkozó `/Filter`, 100 000 egymásba ágyazott tömb obj-ban és 300 000 content streamben (a 64-es mélység alatt null), javító mód + object streambe mutató `/Length`, 3000 object stream lánca. A pdfparse3 kivétel nélkül, a várt eredménnyel olvassa őket (a C++ változat javítás előtt mindegyiken elszállt); a `15f` a `get_obj` láncát is ellenőrzi (10.18) |
| `16a_stream_no_length_short.pdf` | `/Length` nélküli, 1 byte-os stream (10.13): az adata megvan |
| `17a_crypt_cfm_none.pdf` | `/StmF /StdCF`, a filter `/CFM`-je `/None` (10.15): a stream változatlan (`q Q`) |
| `18a`–`18h_crypt_filter_*.pdf` | `/StmF`, `/StrF` `/Identity`, a stream saját `/Crypt` filtere névvel kér crypt filtert (10.16): AESV2, a kulcshossz csak a filterben, nem `/StdCF` nevű filter, bitben adott `/Length`, `/Length` nélküli stream, RC4 128 és 40 bit, RC4 `/Length` nélkül; mind visszafejtve (`q Q`) |
| `19a_hybrid_xrefstm_hidden_object.pdf`, `19b_hybrid_xrefstm_newer_revision.pdf` | hibrid xref: a 3-as obj egy object streamben van, az xref táblában szabad (`f`), a tábla `/XRefStm`-je adja meg. 19a: a rejtett obj megvan; 19b: egy újabb szekció (incremental update) felülírja. (A C++ átirat hibája volt, 13. fejezet; a Python mindig jól olvasta) |
| `20a_rotate_beyond_int.pdf`, `20b_xrefstm_index_beyond_int.pdf`, `20c_encrypt_v_beyond_int.pdf` | egésznél nagyobb szám (41 jegy) ott, ahol egész kell: a lap `/Rotate`-je, az xref stream `/Index`-e, az `/Encrypt` `/V`, `/R`, `/P` értéke. A Python gond nélkül olvassa; a C++ átiratban az átalakítás definiálatlan volt (13. fejezet) |
| `21a_inline_jpeg_id_crlf.pdf` | inline JPEG (`/F [/DCT]`), az `ID` után CR LF (a FastReport számláinak logója, 10.19): az adat a JPEG elejével (`FF D8`) kezdődik, mindkét változatban |
| `22a_filespec_no_type.pdf`, `22b_filespec_inline.pdf`, `22c_embedded_stream_no_type.pdf` | csatolmányok, amelyeket csak a Filespec `/EF`-je jelez (10.20): Filespec `/Type` nélkül, `/Type /F`-fel, hivatkozott névvel; annotációba és névfába ágyazott Filespec; `/Type /EmbeddedFile` nélküli streamek (a Filespec előtt és után, Flate, hivatkozott `/EF`, név nélkül). Content módban az adat a helyes névvel, validate módban ugyanazok a nevek |

- `make_samples.py` – a fájlok determinisztikus (újra)generálása, helyes xref-táblával (van benne egy kis LZW-kódoló is); új minta ide kerül. A titkosított minták (12a–12g) pypdf-fel készülnek, és csak akkor, ha hiányoznak (véletlen IV és só miatt nem determinisztikusak); pypdf nélkül a meglévő fájlok maradnak. A 17a és a 18a–18h kész fájlok (a C++ átirat átnézéséből, a `samples/encrypted_aes.pdf` `/Encrypt` szótárából készültek), ezeket (és a 19a, 19b fájlokat) nem generálja újra.
- `run_tests.py` – lefuttatja a mintákat (a fenti két `samples/`-beli fájlt, az `uri_js.pdf`-et és a `tnef_container.pdf`-et is) és a hozzájuk tartozó elvárásokat, valamint egységteszteket (lexer token a buffer végén, `counts_upto`, `rfind_xref`, `objs_tree`, `num`, `dicts_with`, `content_ops` az inline képekkel, a `/Crypt` szűrő kezelése, a `refval` ideje), és ha a `pdf2str` importálható, annak szövegét a 13-as és 14-es mintákon. Ha a `pdfdump` le van fordítva (`make`), a 15–21-es mintákat a C++ átiraton is ellenőrzi (13. fejezet). Jelenleg 126 ellenőrzés, a C++-éival 151 (ha a `pdfdump-asan` is le van fordítva, `make asan`, a 20-as mintákat a sanitizerek alatt is futtatja: 154). Kilépési kód 0, ha minden rendben; `-v` kapcsolóval a sikeres ellenőrzéseket is kiírja.

```bash
python3 samples_new/run_tests.py -v
```

Az eredeti (`d993039`) változaton a 10.1–10.7 javítások ellenőrzései közül 12 bukik, a jelenlegi változaton mind átmegy. A `samples/` tesztjei (`test_unit.py`, `test_samples.py`) a `samples/README.md` szerint futtathatók; a `pdfparse3.py` minden módosítása után mindhárom csomagot érdemes futtatni.

## 12. Tömeges vizsgálat: `pdfscan.py`

Sok (akár több százezer) PDF vizsgálata párhuzamosan, JSONL naplóval a későbbi elemzéshez (Python 3.8+, pypy3-mal kb. 5-ször gyorsabb):

```
pdfscan.py scan [-j N] [-o scan.jsonl.gz] [--files files.txt] [--resume] [--timeout 120] [--max-size 500] [--mode both|validate|content|features] [--all] [--follow-dirs] [--no-dedup] [--no-text] DIR|FILE ...
pdfscan.py report scan.jsonl.gz ... [-n 5] [--list KATEGORIA] [--dedup]
pdfscan.py pack files.txt ids.txt out.tgz
pdfscan.py paths [-0] files.txt ids.txt
pdfscan.py select [-n 400] [--per 3] [--drawings 150] [--max-mb 30] [--seed 1] [--why] [--stats] scan.jsonl.gz ...
```

- `scan`: fájlonként validate és content módban is (`--mode`), időkorláttal és méretkorláttal; a státusz `ok` / `notpdf` / `timeout` / `crash` / `toobig` / `readerror` / `duplicate`. Az azonos tartalmú (sha256) fájlokat alapból csak egyszer vizsgálja (megosztott `multiprocessing` Manager; ha az nem indul el, figyelmeztet, és deduplikáció nélkül folytatja). `--resume`: megszakadt futás folytatása; enélkül meglévő naplóba nem ír.
- **Adatvédelem:** a napló **nem tartalmaz könyvtárútvonalat** (az ügyfél / projekt nem látszik), csak az útvonal sha256-jának elejét (`id`) és a fájlnevet. A teljes útvonal a `files.txt`-be kerül (`id <TAB> sha256 <TAB> útvonal`), ami a vizsgált gépen marad; a `.gitignore` kizárja a `files.txt`-t és a naplókat.
- `report`: összesítés: státuszok, osztályok módonként (0 = hibátlan, 1–9 = figyelmeztetés, ≥10 = sérült, a `score()` szerint), a sérült fájlok a fő diagnózis szerint, a diagnózisok súly szerint, hibatípusok, leglassabb fájlok és kategóriánként példa-azonosítók. `--list KATEGORIA` (vagy `DAMAGED` / `WARNING`): az azonosítók soronként, a `pack`-nek átadható listaként; hibatípusnál és diagnózisnál típusonként és módonként legfeljebb 50 azonosító.
- **Szöveg (`pdf2str`):** content módban az első oldal szövegét is kinyeri (`--no-text`: kikapcsolva; ha a `pdf2str.py` nincs meg, magától kimarad), de a naplóba **csak a mérőszámai kerülnek** (`text: {chars, words, lines, time[, error]}`), maga a szöveg nem (személyes adat lehet). A `report` kiírja, hány fájlban van szöveg, a karakterszámok mediánját, a kinyerés kivételeit típus szerint és a leglassabb kinyeréseket; `--list NOTEXT` / `--list TEXTERROR`: a szöveg nélküli, ill. kivételt adó fájlok azonosítói.
- `pack`: mintakéréshez a megadott azonosítójú fájlok becsomagolása **könyvtár nélkül**, `<id>_<név>` néven (a `tar -T` az útvonalakat is eltárolná). `paths`: az azonosítók → teljes útvonalak (csak a vizsgált gépen használandó).
- **Jellemzők (`--mode features`, `pdffeat.py`):** a szöveg helyett azt naplózza, mit használ egy PDF a megjelenítéshez (fontok, képszűrők, színterek, árnyalatok, átlátszóság, rétegek, annotációk, az első oldalak operátorszáma, a Producer / Creator), a content mód hibalistája mellett. Az `/Info`-ból csak a Producer és a Creator kerül a naplóba, a cím és a szerző nem. A `pdffeat.py fájl.pdf ...` ugyanezt írja ki egyes fájlokra, JSON-ként.
- `select`: mintakészletet válogat a `--mode features` naplójából (a `nitropdf` fejlesztéséhez készült): minden jellemzőt legalább `--per` fájllal lefed, ha van annyi, majd rajzokkal (`--drawings`) és véletlen fájlokkal egészíti ki `-n`-ig. A kimenete az azonosítók soronként (a `pack` `ids.txt`-je); `--why`: a név, a méret, a kiválasztás oka és a jellemzők is, `--stats`: a jellemzők gyakorisága (stderr-re).

## 13. C++ átirat: `pdfparse3.cpp`

A `pdfparse3.cpp` / `pdfparse3.h` a `pdfparse3.py` **objektum-rétegének** átirata C++17-re, megjelenítőhöz: a [jpeg-nitro](https://github.com/gereoffy/jpeg-nitro) repóban levő nitroview PDF-nézője épül rá. Eredetileg ott készült, `src/nitropdf.cpp` néven a parser és a megjelenítés egy fájlban volt; 2026-11-ben a parser átkerült ide, az eredeti Python változat mellé (a commitjai az üzeneteikkel együtt), a `nitropdf.cpp`-ben pedig már csak a megjelenítés (render) maradt, amely a parsert innen használja. Ugyanazt a hibatűrést hordozza, mint a Python változat (4–6. fejezet), de nem pontoz és nem diagnosztizál: csak megtalálja és kiadja az objektumokat.

- **Amit tud:** a lexer (lezáratlan string, `#xx` névescape, páratlan hex nibble), az indirekt objektumok az xref szekciókból (tábla és stream, a `/Prev` / `/XRefStm` lánc, hibrid fájl) vagy, ha az xref hiányzik vagy rossz, a fájl végigolvasásával (javító mód), az object streamek, a stream-szűrők (Flate, LZW, ASCII85, ASCIIHex, RunLength, a PNG és TIFF predictorokkal; a képszűrőket a hívóra hagyja), a Standard security handler üres felhasználói jelszóval (RC4, AES-128, AES-256, a crypt filterek és a stream saját `/Crypt` szűrője), az oldalfa az öröklött attribútumokkal, és a content stream lexere (az inline képpel).
- **Amit nem:** pontozás, sérülés-diagnózisok, JS / URI / csatolmány kinyerése, szövegkinyerés. Ezek a Python változat dolgai.
- **Eltérés a működésben:** az objektumokat csak akkor olvassa be, amikor először kérik (`Doc::object`, `Doc::resolve`), és megtartja őket; a Python a `parse()` során az egész fájlt bejárja. Az értékek (`Val`) a dokumentum memóriájába mutatnak, másolás nélkül.
- **Függőségek:** a C++17 standard könyvtár és a zlib. A hash-ek és a rejtjelek (MD5, SHA-256/384/512, RC4, AES-CBC) a `pdfcrypt.c` / `pdfcrypt.h` fájlban vannak (C99, `pc_` előtagú függvények), külső könyvtár nélkül.

A `pdfcrypt.c` Clanggal x86-64-en futásidőben választja az AES-NI-t, szoftveres fallbackkel; ehhez nem kell `-maes` vagy AVX2. ARM64-en a célprocesszor AES-támogatásával használja az ARM Crypto intrinsics függvényeit (pl. `-mcpu=apple-m1`, Linux/Windows alatt `-march=armv8-a+crypto`); alap `armv8-a` célra a szoftveres változat fordul. A `-DPC_AES_HARDWARE=0` mindkét platformon kizárja a hardveres backendet. A CBC egyblokkos ciklust használ, az API és a kulcskontextus változatlan. A hash-ek szoftveresek maradtak.

Az RC4 skaláris: 32 bites állapottáblát és osztás nélküli kulcsindexelést használ, a bájtonkénti ciklus pedig a cserélt értékeket regiszterben tartja az állapottábla újraolvasása helyett. Az MD5 64 lépését Clang teljesen kibontja, így a körfüggvények, indexek és forgatások fordításkor konstansok lesznek. Mindkét gyorsítás külön CPU-kiterjesztés nélkül működik x86-64-en és ARM64-en.

Az interfész a `pdfparse3.h`-ban (`namespace pdfparse3`): `Doc::open` (az adatot nem másolja), `object`, `resolve`, `get`, `stream`, `decode`, `root`, `pageCount`, `page`, `contents`, a `ContentLexer`, és a tesztekhez az `objectIds`, `repaired`, `crypt`, `notes`.

**Fordítás és tesztek** (`Makefile`):

```bash
make            # pdfdump: a pdfparse3.cpp képe egy PDF-ről (minden obj kanonikusan kiírva, a streamek kibontott mérete és MD5-je, az oldalak)
make asan       # pdfdump-asan: ugyanez AddressSanitizer / UBSan alatt
make compare    # pdfdump a pdfdump.py (pdfparse3.py) ellen a samples/ és samples_new/ fájljain, a különbségek az OUT könyvtárba
make test       # make test-crypt, majd samples_new/run_tests.py, a C++ ellenőrzésekkel együtt
make test-crypt # AES-CBC, RC4 és MD5 tesztvektorok, natív és szoftveres AES-backend
```

A `pdfdump.py` a Python változat képét írja ki ugyanabban a formátumban, a `pdfcompare.py` fájlonként összeveti a kettőt (hiányzó obj-ek, eltérő értékek és streamek, az oldalak operátorszáma és inline képeik adata: `inline=darab:byte:MD5`). A két változat a repó 127 mintájából 125-ön azonos eredményt ad; a két ismert eltérés szándékos: a `nullrun_values.pdf`-ben a Python a hosszú `null` sorozatot átugorja (4. fejezet), a C++ megtartja, a `xrefstm_corrupt.pdf`-ben pedig a C++ javító módja megtalálja azt az oldal-objektumot, amit a Python nullnak ad.

**A C++ átirat saját hibái** (mind javítva; a commitjaik `nitropdf:` kezdetűek, a `20a`–`20c` javításáé, `8b28667`, `pdfparse3.cpp:`; a minták a `samples_new/` 15–20-as fájljai, a `run_tests.py` `cpp` ellenőrzései):

| Hiba | Minta |
|---|---|
| a streamek vektora a `decode()` közben nőtt, a hivatkozás felszabadított memóriába mutatott (use after free) | `15a` |
| a mélységkorlát csak visszafelé számított: 100 000 egymásba ágyazott tömb veremtúlcsordulás | `15b`, `15c` |
| a javító mód visszatekerte az arénát, amibe közben egy objektum gyorsítótárazva lett | `15d`, `15e` |
| object streamek láncán a betöltés korlát nélkül rekurzált | `15f` |
| hibrid xref: a tábla szabad bejegyzése elrejtette az `/XRefStm` szerinti objektumot | `19a`, `19b` |
| a fájl számai sima casttal lettek egészek: az egésznél nagyobb értéknél ez definiálatlan, és x86-on mást ad, mint ARM-on (egy 41 jegyű `/Rotate` 270, illetve 90 fok). Most `toInt`: a típus határán megáll, mindenhol 90 | `20a`–`20c` |

A többi javítása (`/Length` nélküli rövid stream, inline kép, crypt filterek) a Python változatban is megvolt hibaként, azok a 10.13–10.16 és a 10.19 pontban szerepelnek. Új hibánál mindkét változatot érdemes megnézni, és a mintát a `samples_new/`-ba tenni: a `run_tests.py` mindkettőn lefuttatja.


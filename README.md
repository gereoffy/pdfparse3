# pdfparse3.py – technical documentation

*[Magyar változat: README.hu.md](README.hu.md)*

The repository contains **two variants** of the PDF parser, together with their test tools:

- **`pdfparse3.py`** (Python 3.8+ / pypy3): the full parser, i.e. content extraction, validation and (with `pdf2str.py`) text extraction. Chapters 1–12 describe this one. The code is the merged and further developed successor of the earlier `pdfparse2.py` and `testpdf.py`.
- **`pdfcrypt.py`**: the optional encryption module of `pdfparse3.py` (key computation, RC4, AES; 6.1). It is loaded only for an encrypted PDF; without it the parser works, but does not decrypt encrypted PDFs.
- **`pdfparse3.cpp`** (C++17): a C++ port of the object-layer parser of pdfparse3.py, with the same fault tolerance, but without error scoring and content filtering. See [chapter 13](#13-c-port-pdfparse3cpp).
- **Test tools:** `samples_new/run_tests.py` checks both variants on the samples (chapter 11); `pdfdump` (C++) and `pdfdump.py` (Python) print what they have read from a PDF in the same format, and `pdfcompare.py` compares the two (chapter 13, `Makefile`).

## 1. Purpose and overview

`pdfparse3.py` is a **lenient PDF parser** that serves three tasks:

1. **Content extraction** from the PDF (for virus and content filtering): embedded JavaScript, attachments (`/EmbeddedFile`), Launch action targets, URLs and `javascript:` URIs, and HTML prepended or appended to the PDF. Encrypted files (with an empty user password) are decrypted (by `pdfcrypt.py`).
2. **Consistency checking** (validation): detecting syntax, compression and cross-reference (xref) errors, and telling **damage** (truncated file, data loss, line-ending conversion, corrupt compressed data) apart from the harmless irregularities of writer programs, with a calibrated score (2.4–2.5).
3. **Text extraction** (`pdf2str.py`, 4.5): the text of the first page(s), e.g. for text-based spam filtering, built on the object access of the parser (4.4).

This parser is not a PDF viewer: it draws no fonts or images, and only the text extraction reads the page contents. Rendering is possible on top of it, though: the PDF viewer of nitroview (`nitropdf.cpp`) is built on the C++ variant of the parser (chapter 13); it lives in a separate repository, [jpeg-nitro](https://github.com/gereoffy/jpeg-nitro). What it cares about is the structure of the file and the active content hidden in it. The basic principle: *process whatever can be processed; errors are not raised as exceptions but counted*. So it runs to the end on faulty, truncated and damaged files as well, and tries to report a single, well-named error for one phenomenon (not a hundred for every row of a bad xref table).

## 2. Usage

### 2.1 As a library

```python
from pdfparse3 import parse_pdf
content, errcnt, errors = parse_pdf(data, debug=False, validate=False)
```

| Name | Type | Meaning |
|---|---|---|
| `data` | `bytes` | the full content of the file |
| `debug` | `bool` | verbose output (tokens, xref table, DOM) |
| `validate` | `bool` | check only: `None` is stored in `content` instead of the extracted data, and where possible only the objects referenced by the xref are visited |
| `content` | `[(data, filename), ...]` | the extracted content; `filename` is a name from 2.3 |
| `errcnt` | `int` | the **score** of the error list (`score()`): the sum of the weight-10 errors that indicate damage, plus the sum of the warnings capped at 9. Meaning: 0 = clean, 1–9 = non-standard but usable, ≥10 = damaged (2.4) |
| `errors` | `[(weight, message), ...]` | the individual errors |

If the file is not a PDF (it has no `%PDF-` header, nor an `%FDF-` one within the first 1024 bytes): `(None, 99, [(99, "not pdf")])`.

Line-ending damage is reverted (chapter 8, `eol_repair`) at the beginning of `parse()`, after the header has been found: if a repair was needed, the parser continues with the repaired data (`self.d`), and a weight-5 `TRANSFER` message is put at the front of the error list; the `eol_fixed` attribute records the fact as a `(direction, count)` pair. The parser does not keep the original bytes.

Together with the text: `pdf2str.parse_pdf_text(data)` → `(content, errcnt, errors, text)` (4.5). After parsing, the objects are also available as structures on the `PDFParser` instance (`get_obj`, `deref`, 4.4).

### 2.2 From the command line

```
pdfparse3.py [-d] [-v] file|directory ...
```

Given a directory, it processes every entry in it (not recursively). Output per file:

```
=================== <file> =====================
... diagnostic lines (JSCR:, FILESTREAM., XREF:, STREAM:, ...) ...
PDF: </Page objects found>/<root /Pages /Count> pages, <objects>+<objects in objstms> objs
CONTENT: <name> <size> bytes
ERRORS=<errcnt>
```

While running, the program **prints a lot to stdout** (the `print` calls), regardless of the `debug` switch. Messages that count as errors are additionally added to the `errors` list (`PDFParser.err`). Whatever is only printed is a note or an observation, not an error.

Text extraction from the command line: `pdf2str.py file.pdf ...` (4.5); scanning many files in parallel with a log: `pdfscan.py` (chapter 12).

### 2.3 Names of the extracted content

| Name | Content |
|---|---|
| `pdfstream.js` | JavaScript: a `/JS` string or stream, or an HTML `<script>` block |
| `pdfstream.dat` or the file name of the attachment | the decoded data of an attachment: an `/EmbeddedFile` stream, or a stream referenced by the `/EF` of a Filespec (decrypted for an encrypted PDF if that is possible with an empty user password; raw otherwise) |
| `pdfstream.html` | HTML before the `%PDF` header or after `%%EOF` |
| `pdfstream.launch` | the target of a Launch action: the `/F`, `/Win`, `/Unix`, `/Mac`, `/P`, `/D`, `/O` values joined with spaces (for a nested Filespec the repeated key appears only once: `/F javascript:void(0)`) |
| `pdfstream.urls` | the targets of URI actions (a direct string or a referenced string object, also inside an objstm), one per line, without repetition, in a single item; without the `javascript:` URIs (those go to `pdfstream.uri.js`) |
| `pdfstream.uri.js` | the code of `javascript:` URIs (the part after the scheme, with the `%XX` encoding decoded). Not PDF JavaScript (the viewer hands the URI to the browser), but common in PDFs printed from web pages, and useful for a filter looking for JS |

### 2.4 Error weights and scoring

There are two classes. **Damage** (`DAMAGE` = weight 10) means that the content or the structure of the file is really damaged, and the popular viewers (Chrome/PDFium, Acrobat, Preview) typically do not open it. A **warning** (weight 1–5) indicates a non-standard but usable file (buggy writer program, junk after `%%EOF`, etc.). The score (`score()`) is the sum of the damages plus the sum of the warnings, the latter capped at `WARN_MAX` = 9. So 0 = clean, 1–9 = non-standard, ≥10 = damaged; the threshold was calibrated by checking with viewers (2026-09-25).

| Weight | When |
|---|---|
| 1 | default warning: syntax error, wrong stream length, decoding error (including the adler32 bug of a writer program, see 5.1), a single xref error, leftover of an old PDF after `%%EOF`, etc. |
| 2 | xref table wrong in bulk (every entry points to one offset, misnumbered table, wrong positions); no `startxref`; invalid or undecodable binary xref (truncation is reported separately by `TRUNCATED`) |
| 5 | missing `%%EOF`; `TRANSFER` if the content is not damaged (line endings reverted, text-only file, or the conversion did not reach the streams); `JUNK` before the header if the offsets are relative to the header but the header is within the first 1024 bytes (whatever precedes it: HTML, BOM, text, MIME, MacBinary, binary; the viewers open it) |
| 10 (`DAMAGE`) | `TRUNCATED`, `GAP`, `CORRUPT` (corrupt compressed data), `ENCODED` (undecoded quoted-printable), `TRANSFER` with damaged stream data, `JUNK` before the header if the offsets are relative to the header and the header is beyond 1024 bytes (an unpacked container: TNEF, RTFD, mbox; Acrobat and Chrome do not open it at all), overwritten file with an old xref at the end, exception in xref processing, internal exception (`PDFparse-Exception`) |
| 99 | not a PDF |

The `TRANSFER`, `GAP`, `TRUNCATED`, `CORRUPT`, `ENCODED` messages and the `JUNK` ones about an older / other file's data after `%%EOF` are put at the **front** of the list (`errors.insert(0, ...)`), because they explain the other errors. The `JUNK` messages about junk before the header and about HTML after `%%EOF` are ordinary entries, in the order of processing.

### 2.5 Calibrating the score (lessons learned)

The weights and the damage / warning boundary are not theoretical: they evolved on real PDFs, checked with viewers. The basic question of validation is whether **the file got damaged** (in storage, copying or transfer), not how closely the producing program followed the standard.

How it was checked: every file flagged as faulty in a local corpus of about 5,900 unique PDFs (and 300 clean ones as a control) with six engines: **PDFKit** (macOS Preview), **PDFium** (the built-in viewer of Chrome), **MuPDF**, **qpdf**, **pypdf**, **pdfminer**; the doubtful cases (36 files and a few hand-modified variants) manually in **Acrobat Reader** (macOS). In addition, the logs of about 240,000 and 80,000 unique PDFs from two servers (`pdfscan.py`).

| Case | What the viewers showed | Classification |
|---|---|---|
| Bugs of the writer program (wrong `/Length`, faulty xref entries, missing `%%EOF`, bad syntax) | all of them open it; e.g. a scanner writes a `/Length` that is 215 bytes too large into every image stream, in several hundred files | warning, at most 9 points in total (many identical errors should not add up to damage either) |
| Truncated file (`TRUNCATED`) | does not open, or pages are missing; if only the final xref / trailer is missing, every page is shown | damage (the copy is truncated all the same; the message says if the content is recoverable) |
| Corrupt compressed data in the middle of a stream (zlib `Error -3`, `CORRUPT`) | Acrobat shows an empty page without an error message, or reports a font / image error | damage |
| adler32 mismatch with complete deflate data | if only the lower 16 bits of the checksum are wrong (the upper, running sum matches), every page is fine: a bug of the writer program (every stream of one program is like this); if the whole checksum differs, Acrobat gives an image or page error | lower 16 bits: warning; otherwise `CORRUPT` |
| Line-ending damage (`TRANSFER`, see 8.1) in a binary file, the stream data changed as well | image error ("Insufficient data for an image"), empty image | damage |
| The same, but every stream length matches and all of them decode | flawless (the conversion only touched the textual structure); a pure text file is byte-exact after reverting | warning (5) |
| Junk before `%PDF`, the header within the first 1024 bytes (BOM, HTML, MIME header, text, MacBinary) | all of them open it | warning (5) |
| The same, the header beyond 1024 bytes (unpacked TNEF, RTFD, mbox) | Acrobat and Chrome do not open it | damage |
| File overwritten without truncation (after a complete PDF, the end of an older version with its own xref) | Acrobat and PDFKit do not open it (reading from the end they find the wrong xref), PDFium / MuPDF recover it | damage |
| HTML or leftover old data after `%%EOF`, without its own xref | all of them open it | warning |
| Undecoded quoted-printable attachment (`ENCODED`) | none of them opens it | damage |

A curiosity: Acrobat Reader on macOS rejected the file on a `<!` anywhere in the HTML before the header (`<!--`, `<!DOCTYPE`); without the `<!` it opened it, and after `%%EOF` or inside the PDF it did not mind. Every other viewer handles it, so this is not damage.

Encrypted files: of the 160 encrypted PDFs of the local corpus, 135 are protected by an owner password only; these are decrypted with the empty user password, and the decryption agrees with qpdf on all 135 files (807 streams byte-identical).

The effect: on one of the servers 1,046 files counted as damaged with the old additive scoring, and about 380 with the calibrated scoring (estimated from the log); most of the difference was writer program bugs (every viewer opened them).

### 2.6 Speed

`PDFParser.parse()` with CPython 3.14.11, on one thread (i9-13900K, 2026-12-24), on 632 randomly chosen real PDFs of the local corpus with distinct content; without reading the file, the better of two runs. Content mode, in ms per file:

| Size | Files | Median | Mean | p95 | Max | MB/s |
|---|---|---|---|---|---|---|
| 80–125 KB | 422 | 4.2 | 5.8 | 13 | 65 | 17 |
| 1–3 MB | 120 | 38 | 98 | 464 | 1,622 | 17 |
| 3–10 MB | 57 | 137 | 208 | 764 | 979 | 25 |
| over 10 MB | 33 | 302 | 601 | 2,747 | 6,877 | 38 |
| **over 1 MB, total** | **210** | **70** | **207** | **698** | **6,877** | **29** |

98% of the files over 1 MB are done within 1 s; the slowest one is 76 MB. Validate mode is only 4–6% faster. The time depends on the structure of the file rather than on its size: about 60% of it is reading the tokens and the objects, and only 7–11% is the zlib decompression, so many small objects slow it down, while large images hardly do. The `cryptography` package was not installed, and the code did not use the crypto library of the system yet, so the encrypted files were decrypted by the built-in code (6.1): the 9 encrypted files ran at about 5 MB/s.

The text extraction (`pdf2str.first_page_text`, 4.5) comes on top of this: median 10 ms, at most 355 ms for the files of 80–125 KB, and median 19 ms, at most 1.7 s over 1 MB. A comparison with other programs is in 4.5.

**pypy3** (PyPy 8.0.0, Python 3.12.14), on the same 210 files over 1 MB, in the same way, after warming up; content mode, in ms per file (CPython 3.14 in parentheses):

| Size | Files | Median (3.14) | Mean (3.14) | Max (3.14) | MB/s (3.14) |
|---|---|---|---|---|---|
| 1–3 MB | 120 | 13 (38) | 21 (98) | 119 (1,622) | 82 (17) |
| 3–10 MB | 57 | 48 (137) | 57 (208) | 228 (979) | 90 (25) |
| over 10 MB | 33 | 108 (302) | 216 (601) | 3,269 (6,877) | 105 (38) |
| **total** | **210** | **22 (70)** | **61 (207)** | **3,269 (6,877)** | **97 (29)** |

In total time this is 3.4 times faster than CPython 3.14, on a typical file 2.4 times; the difference is larger on the slow files (a 14 MB file: 0.37 s instead of 2.75 s). The text extraction is 5.4 times faster in total time.

**In a cold start most of this advantage is gone**, because the JIT compiler of pypy has no time to warm up. With a new process for every file (40 random files over 1 MB):

| | pypy3 | CPython 3.14 |
|---|---|---|
| `parse()`, median / mean | 92 / 119 ms | 86 / 179 ms |
| the whole run with starting the interpreter, median / mean | 198 / 225 ms | 162 / 257 ms |

So on a typical file pypy is even slower this way, and only the slow files gain from it. If one process handles several files, pypy makes up for its disadvantage (starting included) within the first 6 files over 1 MB, but on files of about 100 KB it only draws level after about 60 (10 random samples each). In practice: pypy for bulk scanning (`pdfscan.py`) and for a filter that keeps running, CPython if a new process starts for every PDF.

## 3. Processing flow (`PDFParser.parse`)

```
find the header (%PDF- / %FDF- in the first 1024 bytes, then only %PDF-, anywhere)
eol_repair – right after the header: if startxref does not point to an xref section, and the part from the
  header to %%EOF is text with uniform line endings, revert the line endings; if it then points to the right
  place, the repaired data becomes self.d from here on (junk before the header and the tail after %%EOF are
  left untouched)
skip the header line and the binary comment, remember binheader
find startxref from the end of the file (rfind)
  ├─ read the offset, check %%EOF
  ├─ classify the part after %%EOF: objects (truncated), HTML, zero padding, junk → cut pend
  ├─ junk before the header: if the offsets are relative to the header, base=hdr
  └─ parse_xref: xref sections (ASCII table / xref stream) along the /Prev and /XRefStm chain
verify_xref       – does every xref entry really point to its "N G obj" (badxref)
check_xref_zero   – "n" entries with offset 0: do the objects exist
check_truncated   – truncated file, or leftover of an old PDF after %%EOF
setup_crypt       – for an encrypted file, the key with an empty user password (6.1, pdfcrypt.py); if found,
                    the traversal decrypts the strings and the stream of every object (decrypt_obj),
                    otherwise (or without pdfcrypt.py) the file is "opaque"
object traversal
  ├─ in validate mode with a good xref: walk_xref (only the objects the xref points to, in file order)
  └─ otherwise: scan_objs (linear read, finds hidden objects as well)
       └─ process_obj → decrypt_obj → parse_stream (decoding, objstm unpacking) +
                        analyze_obj (JS, URI, Launch, Filespec, pages, catalog)
verify_xref_stm   – check objstm membership as stated by the binary xref
resolve_js        – resolve "/JS 12 0 R" references
resolve_launch    – resolve Launch /F references
resolve_urls      – URI actions: pdfstream.urls, the javascript: URIs to pdfstream.uri.js
name_files        – attachments from the /EF references of the Filespecs: names, and streams without /Type /EmbeddedFile
TRANSFER (eol)    – if eol_repair repaired the file, the message goes to the front of the error list (5)
check_transfer    – detect line-ending conversion (LF↔CRLF)
check_gap         – bytes missing / inserted inside a stream (if there is no TRANSFER)
CORRUPT           – streams with corrupt compressed data, if no other damage diagnosis explains them
check_encoded     – undecoded quoted-printable (ENCODED)
check_overwritten – file overwritten without truncation (old xref at the end)
```

`parse()` runs in two large `try` blocks: any unexpected exception shows up as a `PDFparse-Exception` error (weight 10, the full traceback in the message), and the program does not stop. After it returns, the instance also provides the structure of the objects through the `get_obj` / `deref` interface (4.4); `pdf2str` (4.5) is built on this.

## 4. The lower layer: lexer and object parser

### 4.1 Token reader: `parse_pdf_param(d, p, pend, err)`

Reads one token from position `p`; returns the new position and the token. The kind of the token is told by its Python type:

| Returned value | PDF element |
|---|---|
| `int` | number (at most 20 digits; longer "numbers" are not converted and stay `bytes`) |
| `bytes` starting with `/` | name (`/Type`); `#xx` hex escapes resolved (`/J#53` → `/JS`) |
| other `bytes` | keyword: `obj`, `endobj`, `stream`, `endstream`, `R`, `null`, `true`, `false`, `xref`, `trailer`, `startxref`, `n`, `f`, and `%%EOF` |
| `PDFString` | literal `(...)` or hex `<...>` string, with escapes resolved |
| `'<'` / `'>'` (str) | `<<` and `>>` (a lone `>` is `'>'` too) |
| `'['` `']'` `'{'` `'}'` `')'` (str) | delimiters |
| `None` | end of data |

Typical leniencies: no whitespace is needed after `endobj`; an unterminated `(` string is closed at the end of the line (a bug of the Oracle PDF driver; `_string_end` looks for the end of the string with a regex, stepping only on the `(` `)` `\` bytes, and remembers the parenthesis depths of an unterminated string, so even binary junk full of `(` is not quadratic in time); the `\ddd` octal escape has 1–3 digits; `\r` and `\r\n` inside a string become `\n`; in a hex string whitespace is allowed between the two nibbles as well, and an odd last nibble is padded with 0; comments are dropped, except `%%EOF`, which is returned as a token.

### 4.2 Object reader: `parse_pdf_obj(d, p, pend, stop, err, lenref)`

Collects tokens into a list (`objs`) until `stop` (typically `endobj`), `%%EOF` or the `startxref <number>` pair arrives. Returns `(position, objs, stream)`.

Important details:

- **Resynchronisation**: if another `N G obj` header appears inside the token list (the `endobj` of the previous object is missing), it stops before the `N`, and the next read can continue from there.
- **Long `null`/`true`/`false` runs** (e.g. the `/ParentTree` of a tagged PDF, which may be a hundred million bytes) are skipped with byte comparison (`NULLCHUNKS`) and a regex, because they cannot contain a syntax error and are not needed for the analysis.
- **Delimiting the stream data** after the `stream` keyword:
  1. the direct value of `/Length`; if `endstream` follows after `L` bytes (skipping at most 8 whitespace bytes), the length is right, and an `endstream` text inside the stream data does no harm either;
  2. otherwise the stream lasts until the first `endstream` text (`d.find`), and the `/Length` mismatch is reported as an error (`STREAM: invalid length ...`); a `/Length` that is 1–3 bytes short (the closing line ending) is not an error. Exception: if objects already follow after `/Length` (`endobj`, then an `N G obj` header, before the `endstream` found), the stream's own `endstream` is missing, and the stream ends at `/Length` (error: `STREAM: missing endstream, objects after /Length=...`), otherwise it would swallow the objects in between;
  3. for a referenced `/Length` (`12 0 R`) the `lenref` callback (`PDFParser.resolve_length`) first looks for the `N G obj <number> endobj` object at the position given by the xref (fast, the object number is checked), and only if it is not there, in the whole-file map of `obj_starts()` (the last occurrence); the length obtained is used as in point 1, only when confirmed by `endstream`; if there is no such object or the length does not fit, the search for `endstream` decides (for an exception with streams of 1–2 bytes see chapter 9);
  4. if there is no `endstream` but `/Length` fits in the file, that is used (error); otherwise it is an error and the stream data is read on as tokens.
  
  The `PDFStream` object gets the raw data, the `/Filter` list, the `/DecodeParms` and the positions (`pos`, `endpos`, `declared`); the latter are needed for detecting line-ending damage.

### 4.3 Helper functions on the token list

- `objs_value(objs, name)`: the value after the first `name` key, as a list (for an array, its elements). It does not know the nesting depth: it takes the first occurrence.
- `objs_dict(objs, i)`: the key–value pairs of the **top level** of the `<< >>` starting at `objs[i]`. The value of a nested dict/array is `None`, a reference is `('R', oid)`.
- `top_dict(objs)`: the dict of the object body, if it has the form `N G obj <<`.
- `dicts_with(objs, key)`: every dict of the token list, at any nesting depth, that contains the `key` key (e.g. `/EF`). Like `objs_dict`, but the value of a nested dict is a dict too (that of an array is `None`); one pass, without recursion or a depth limit.
- `objs_decodeparms(objs)`: the `/DecodeParms` (or `/DP`) dict; for an array, the one containing the predictor, otherwise the first.

### 4.4 Object access after parsing, and content streams (for the text extraction module)

After `parse()` has run, the objects are also available as structures through the `PDFParser` instance; the text mining module built on top uses this, and the existing analysis is not affected.

- `objs_tree(objs, i)`: the **full** structure of the value starting at element `i` of the token list, unlike `objs_dict` including nested dicts and arrays: `dict` / `list` / `int` / real number as `bytes` (`b'14.4'`) / name (`b'/Name'`) / `PDFString` / reference `('R', oid)` / keyword. It also returns the next index. The depth is limited to 64 (against malicious, very deeply nested data). `num(v, default)`: the value of an int or of a real number given by the lexer as bytes.
- `content_ops(data)`: the operators of a content stream as a generator, in `(operator, [operands])` pairs; the operands are `objs_tree` values (the array of `TJ` is a list, the dict of `BDC` is a dict, strings are `PDFString`). An inline image (`BI ... ID <data> EI`) is returned as one item: `(b'BI', [image dict, raw data])`; the length of the data is the `/L` (`/Length`) key, or for an unfiltered image without it the value computed from the image dimensions (row = width × components × bits, rounded up to bytes), and if `EI` follows, that is the end of the image (10.14); otherwise the first `EI` between whitespace marks it. The CR LF after `ID` is one line ending, the data starts after it (10.19). The binary data is not tokenised (a `(` in it would make the lexer take the rest of the stream as a string). An unterminated `(` string is closed by the lexer at the end of the line. At most one million operators.
- `get_obj(oid)`: the `(value, PDFStream)` pair of an object by its object number: the version in the file (the last one according to `dom`), or a member of an object stream (by `xref_stm` or the `objstm` map; `objstm_members` unpacks and caches it). For an encrypted file the strings and the stream are already decrypted. Non-existent object: `(None, None)`; against circular references the cache first records `(None, None)`, and at most 64 reads may be nested (10.18).
- `deref(v)`: resolves a `('R', oid)` reference (chain), in at most 32 steps; any other value is returned unchanged.
- `root`: the object number of the `/Root` of the most recent trailer; `catalog`: the last `/Type /Catalog` object seen (if the trailer is not usable).

Typical use: `cat = pdf.deref(('R', pdf.root))`, `pages = pdf.deref(cat[b'/Pages'])`, `page = pdf.deref(pages[b'/Kids'][0])`, `top, st = pdf.get_obj(page[b'/Contents'][1])`, `ops = list(content_ops(st.decode()))`. Test: `samples_new/13a–13c`.

### 4.5 Text extraction: `pdf2str.py`

A separate module (not needed for the two basic uses, validation and virus filtering) that returns the text of the first page, completed with that of the following pages if the first page is short (e.g. for a text-based spam filter), using the object access of 4.4, without external dependencies:

- `first_page_text(pdf, maxops=MAXOPS, errors=None, minwords=100, maxpages=4)`: from a `PDFParser` that has already been run (`parse()`); `str`, or `None` if there is no extractable text. If the first page has fewer than `minwords` words (cover page: title, logo, a few words), the text of the following pages is appended too (with a line break) until `minwords` is reached, up to `maxpages` pages; `minwords=0`: the first page only. `maxops` is a shared budget for all processed pages, but the pages after the first get at least `MINOPSPAGE` (20,000) operators even if the budget has run out: a vector-graphics cover page (in the local corpus e.g. an Illustrator cover of 100,000 operators whose text is already there in the first 312 operators) thus does not take the budget away from the next, textual page. The worst case is `maxops + (maxpages-1) * MINOPSPAGE` (100,000 + 3 · 20,000) operators; a page whose Identity-H font without `/ToUnicode` turns out to use Unicode codes (see Fonts below) is processed a second time, with the same limit as the first time and without charging the budget, so for such pages it is at most twice as much. On the local corpus this is nowhere worse than a plain shared budget and gives more text in 7 files (1,800 more words on a product data sheet); a per-page limit of 50,000, on the other hand, was worse overall (it loses more on drawings and on pages that bring the text after the graphics). In the local corpus the first page is short (under 30 words) for about 11% of the files, while pages 2–4 have real text; this does not help on PDFs consisting of images only (scans). It raises no exception (a deliberately broken PDF must not stop the caller either; the text of the faulty page is left out, that of the others is kept); if `errors` is a list, the traceback of the exception is appended to it (for bulk testing, see `pdfscan.py`). `parse_pdf_text(d)`: `parse_pdf()` and the text in one pass: `(content, errcnt, errors, text)`. From the command line: `pdf2str.py file.pdf ...` prints the text of the first page(s). It raises no exception: for a bad operand (`[1 2] 12 Tf`, `<<...>> Do`) or a bad CMap block the text is incomplete or `None`, and the caller does not stop (samples: `samples_new/14a–14c`).
- Pages: Root → Pages → Kids traversal in order (`pages(pdf, maxn)`), with inherited `/Resources`, with loop and depth limits. The `/Contents` stream(s) with `content_ops`; text operators (`Tf`, `Tj`, `TJ`, `'`, `"`), the text and line matrices (`Td`, `TD`, `T*`, `Tm`, `TL`, `Tc`, `Tw`, `Tz`) and `cm`/`q`/`Q`: a line break comes from vertical movement, a space from horizontal movement (the character width from the `/Widths` of the font, or the `/W` / `/DW` of a CID font), and from the large (below −180) kerning of `TJ`. Form XObjects (`Do`) recursively, with depth and cycle limits.
- Visible text only: text starting outside the `/CropBox` of the page (intersected with the `/MediaBox`; if absent, the `/MediaBox`, including inherited values) is left out, with a 2% tolerance (`page_box()`). Example: a one-page PDF "cut out" of a large multilingual printing sheet (user manual) merely by changing the `/MediaBox`, whose content stream still holds the text of the other 9 or so languages (5,600 characters on the page, 49,000 outside it); text hidden outside the page can also be a spam trick. In the local corpus (the first 3 pages, 9,809 pages with text) 1.3% of the characters fell outside: such cut-outs, the crop marks of print PDFs and CAD drawings, but no visible text. Invisible (`3 Tr`) text, however, is kept: in the corpus it was always a searchable copy of the visible content (OCR layer of a scanned image: 245 pages; above letters converted to vector curves: Lucidchart diagram, AutoCAD SHX lettering).
- Fonts: `/ToUnicode` CMap (`bfchar`, `bfrange`, code length from the codespace); for single-byte fonts the WinAnsi / MacRoman / Standard encodings with `/Differences` (glyph names → Unicode generated from the Unicode names, with the Hungarian `ohungarumlaut` / `odblacute` forms, `uniXXXX` / `uXXXX`); Unicode-based predefined CMaps (`/Uni…-UCS2-H`, `UTF16`). For an embedded Type1 font (`/FontFile`), if there is no (valid) encoding name, or for a symbolic font with `/Differences` without `/BaseEncoding`, the base is the built-in encoding of the font (ISO 32000 9.6.6), read from the cleartext part of the font program (`dup 252 /udieresis put`): e.g. a letter generator with `/Encoding /NULL` (read as Standard it would be "?gyfØlszolgÆlat" for the Hungarian "ügyfélszolgálat", and pdfminer returns it like that too), or the own accent and ligature positions of TeX fonts (`Sz?amla` → `Számla`); in the local corpus 118 files changed, compared to pypdf 53 improved and 1 got worse (the checkbox glyphs of a symbolic font are left out). The non-standard `/UNICxxxx` glyph names as well (Unicode code). For an Identity-H font without `/ToUnicode`, if the codes look like Unicode (there is a space among them, almost all are printable), the code itself is the character; otherwise characters with unknown codes are left out.
- No quality gate: unknown characters are left out, but if the text has more letters than unknown characters (a stray missing glyph, mostly an accented letter), those next to a letter become `?` (`h?llo`), so that the tokeniser can match them with any accented letter; accents drawn as separate glyphs are merged with their letter; filler lines (`.......`) and whitespace are collapsed; whether the text is meaningful is decided by the user (the tokenisation of the content filter). The text comes in content stream order (a multi-column page is not rearranged).
- Limits: `MAXOPS` (100,000 operators per call, the shared budget of the pages, `MINOPSPAGE` see above; about 1.5 M operators/s with pypy and about 0.2 M with CPython, so 100,000 operators take about 0.5 s even with CPython). In the local corpus a fully written text page is mostly 1–20 thousand operators (for pages longer than 3,000 characters the median is 1.3 thousand and the p90 is 10 thousand), text put into a separate block per cell or per fragment (a Word-table data sheet) up to 50 thousand; pages above 100 thousand (1.5%) are almost all technical drawings (AutoCAD, ArchiCAD, Visio), whose labels are not needed for text filtering, `MAXTEXT` (100,000 characters), `MAXDEPTH` (8 nested forms). A page scanned as an image (it would need OCR) and an embedded font with its own encoding and no usable mapping: no text.
- Verification (local corpus, 5,804 PDFs, first page): compared with pdfminer (`extract_text(maxpages=1)`), for 73.7% of the files at least 90% of the pdfminer words are present, for 4.4% only the word boundaries differ, and the average word agreement is 0.96 in both directions. Speed (single thread, one measurement at a time, one pass per file; 1,000 random files of 1–3 pages and under 10 MB, 338 MB in total, median 120 KB; all three process all pages, at most 3: pdf2str `first_page_text(minwords=10**9, maxpages=3)` including the full `parse()` and with the default `MAXOPS` of 100,000, pdfminer.six 20251107 `extract_text(maxpages=3)`, pypdf 6.20.1 `extract_text()` of the first 3 pages). Average / max per size band, in ms (the number of files in parentheses):

  | run | < 100 KB (459) | 100–300 KB (255) | 300 KB–1 MB (213) | 1–3 MB (60) | 3–10 MB (13) | total | errors |
  |---|---|---|---|---|---|---|---|
  | pdf2str, pypy | 5.9 / 78 | 10.0 / 81 | 18.9 / 151 | 26.7 / 130 | 74 / 184 | 11.9 s | 0 |
  | pdfminer, pypy | 16.1 / 544 | 75.9 / 11,712 | 134 / 7,998 | 476 / 15,539 | 884 / 9,770 | 95.3 s | 0 |
  | pypdf, pypy | 7.4 / 222 | 11.0 / 108 | 24.2 / 656 | 55.4 / 573 | 220 / 1,469 | 17.6 s | 5 |
  | pdf2str, CPython 3.9 | 26.8 / 574 | 53.9 / 552 | 121 / 1,199 | 159 / 882 | 427 / 1,995 | 67.0 s | 0 |
  | pdfminer, CPython 3.9 | 58.9 / 1,169 | 157 / 12,252 | 432 / 13,851 | 1,523 / 32,909 | 4,823 / 39,959 | 313.1 s | 0 |
  | pypdf, CPython 3.9 | 23.8 / 576 | 41.6 / 414 | 119 / 2,138 | 381 / 4,445 | 1,540 / 11,204 | 89.8 s | 2 |
  | pdf2str, CPython 3.14 | 19.6 / 421 | 40.5 / 382 | 89.0 / 835 | 119 / 637 | 300 / 972 | 49.3 s | 0 |
  | pdfminer, CPython 3.14 | 33.8 / 714 | 98.4 / 8,846 | 255 / 9,301 | 924 / 21,961 | 2,733 / 23,496 | 186.0 s | 0 |
  | pypdf, CPython 3.14 | 17.4 / 466 | 29.9 / 292 | 87.4 / 1,543 | 284 / 3,277 | 1,189 / 8,320 | 66.7 s | 5 |

  pdf2str is the fastest with every interpreter and in every size band, and its worst case is the smallest as well: because of the `MAXOPS` budget the text extraction cannot run away, and most of the 1–2 s maxima under CPython are the full `parse()` of large files (zlib, encryption). The time grows in proportion to the file size, with little spread within a size band: a size limit is a reliable time limit at the same time. The time of pdfminer depends on the content (the number of text elements on the pages, the layout analysis) rather than on the size: already 9–12 s on a 100–300 KB file; in total time it is about 8 times slower under pypy and about 3.8–4.7 times slower under CPython. pypdf is close to pdf2str on small files (it too reads only the pages it needs), 3–4 times slower on the larger ones, and its maxima are higher as well. The errors of pypdf: `PdfReadError` on 2 files, and under pypy / CPython 3.14 `DependencyError` on 3 AES-encrypted files (the `cryptography` package was missing; it was present under CPython 3.9). pypy speeds pdf2str up 4–5 times, pdfminer and pypdf less; CPython 3.14 is about 25–40% faster than 3.9.
- Synthetic samples: `samples/text_*.pdf` (the expected text is in the `TEXT` table of `samples/test_samples.py`); `samples_new/run_tests.py` checks `pdf2str` on the `13a–13c` and `14a–14c` samples if the module can be imported.

## 5. Stream decoders

`PDFStream.decode(predictor=False)` applies the filters in the order of the `/Filter` list. It raises no exception: the **first** error goes to `stream.error`, the notes to `stream.note`, and it returns the partially decoded data. It stops at image formats (`/DCTDecode`, `/JPXDecode`, `/JBIG2Decode`, `/CCITTFaxDecode`), skips `/Crypt` (the decryption has already been done by `decrypt_obj`, chapter 6), and prints unknown filters. The inline-image abbreviations (`/Fl`, `/AHx`, `/A85`, `/LZW`, `/RL`) are accepted as well.

| Filter | Function | Behaviour |
|---|---|---|
| `/FlateDecode` | `inflate` | See below. |
| `/LZWDecode` | `LZWDecode` | Taken from pypdf; handles the `/DecodeParms /EarlyChange` (0/1) parameter. An invalid code is an error (the partial result is returned). A missing EOD (end) code is a **note** if the end of the stream is certain from `/Length` (`PDFStream.exact`: `endstream` follows after `/Length`), because then the writer wrote out exactly this much (like the missing adler32 of Flate); if the search for `endstream` decided, it is an **error**, because it may also indicate truncation. Leftover data after the EOD is noted too. |
| `/ASCII85Decode` | `ASCII85Decode` | Lenient: 32-bit overflow truncated, `y` (btoa) accepted, invalid characters skipped; all of this is a note, not an error. |
| `/ASCIIHexDecode` | `ASCIIHexDecode` | An invalid character and a missing `>` are errors, but decoding continues. |
| `/RunLengthDecode` | `RunLengthDecode` | Simple, reports no errors. |
| predictor | `unpredict` | Reverses the PNG (10–15) and TIFF (2, 8 bit only) predictors. Runs only with `predictor=True`: xref stream, objstm, attachment, and the JavaScript stream referenced by `/JS`. |

### 5.1 The Flate decompression logic (`inflate`)

The goal: to behave like the PDF readers do, but to report **real data corruption** as an error.

1. Empty (whitespace only) stream → empty data, not an error.
2. Normal zlib decompression in 4 KB chunks (on an error the part decompressed up to the error is kept). If it reaches the end, done.
3. If not: raw deflate (32 K window) without the zlib header, and a **manual** check of the Adler-32 checksum:
   - missing / truncated checksum → note (it occurs in valid files too, the readers do not check it);
   - checksum mismatch → **error** (suspected data corruption, deflate has no other check); the `CORRUPT` diagnosis counts these. Exception: if the upper 16 bits of the adler32 (the running sum) match and only the lower half is wrong, that is a checksum bug of the writer program and the data is fine (checked with Acrobat, e.g. BCL easyPDF): a weight-1 warning, not damage;
   - window size too small in the header (`invalid distance too far back`), but fine with 32 K → note;
   - raw deflate without a zlib header → note;
   - `00 00 FF FF` at the end (sync flush, the stream was not closed) → note.
4. If nothing works: it salvages what it can (in 256-byte chunks) and reports an error (`ZLIB: <zlib error> (decoded N bytes)` or `ZLIB: truncated stream?`).

## 6. Handling the xref

### 6.1 Sections (`parse_xref`)

Starting from the `startxref` offset, it follows the `/Prev` and `/XRefStm` chain on a `todo` list (offsets already seen are skipped, so loops are not infinite). Two formats:

- **ASCII table** (`parse_xref_table`): `xref` + subsection headers + `offset gen n|f` lines + `trailer <<...>>`. The `n` entries give `xref[oid] = (offset+base, gen)`; because of `setdefault` the most recent section wins. `n` entries with offset 0 go to a separate set (`xref_zero`). It fixes the common bug where the first free entry starts with number 1 instead of 0.
- **Xref stream** (`parse_xref_stream`): reads the binary rows according to `/W [a b c]`, `/Index`, `/Size`. Type 1 → `xref`, type 2 → `xref_stm[oid] = (objstm oid, index)`, type 1 with offset 0 → `xref_zero`. A decoding error here is a weight-2 warning, and if it is a zlib data error, it also counts towards `CORRUPT`.

From the trailer it also reads the number of the `/Encrypt` object and the first element of `/ID` (`self.encrypt`, `self.fileid`). Before the traversal, `setup_crypt` computes the key of the Standard security handler with an **empty user password** and verifies it (ISO 32000-2 7.6.4.3): RC4 40–128 bit (R2–R4), AES-128 (V4, AESV2), AES-256 (V5, R5/R6 AESV3, with the 2.B hash). Most encrypted PDFs are encrypted with an owner password only (permission restrictions), and any viewer opens these without a password. If the key is right (`self.crypt`), `decrypt_obj` decrypts the strings and the stream of every object (not those inside an objstm) before processing (with a per-object key), and the file is analysed exactly like an unencrypted one (JS, URI, attachment with its name, objstm, damage checks). The parts that are unencrypted by the standard are not decrypted: the xref stream, the encryption dictionary, the `/Contents` of a signature, and with `/EncryptMetadata false` the metadata stream. Output: `CRYPT: V4 R4 AES 128 bit, empty user password: decrypting`. For V4 the key length is the `/Length` of the crypt filter (in bytes, in bits with some writers), and always 16 bytes for AESV2, because the top-level `/Length` may be missing and its 40-bit default would give a false "password needed" result; a missing `/StmF` `/StrF` is `/Identity` by the standard, i.e. not encrypted. Every crypt filter (`/CF`) works according to its own `/CFM`: `/V2` is RC4, `/AESV2` and `/AESV3` are AES, `/None` (or a missing `/CFM`) is not encrypted (10.15). If a stream has its own `/Crypt` filter, it is decrypted with the crypt filter named in the `/Name` of `/DecodeParms` (`crypt_filter`; with `/Identity`, no name or an unknown name it is left unchanged), independently of `/StmF` (10.16). If a user password is needed (or with a direct `/Encrypt` dictionary, a missing `/ID`, an unknown handler, or if `pdfcrypt.py` cannot be loaded), the file stays encrypted (`opaque()`): stream decoding and objstm unpacking are skipped, and the attachment is returned raw. The key computation (`std_key`), the decryption (`decrypt`) and the ciphers are in `pdfcrypt.py`; `pdfparse3.py` only interprets the `/Encrypt` dictionary and the crypt filters. The module is optional: `setup_crypt` loads it only for an encrypted file, and if it is missing or broken, the output is `CRYPT: V4 R4 AES 128 bit, pdfcrypt not available (...): strings and streams are not decrypted`. RC4 and AES (table based, FIPS-197) are here, without external dependencies; AES runs at about 50–100 MB/s with pypy and about 1 MB/s with CPython. RC4 runs at about 5 MB/s with CPython. If a fast backend is available, it does AES-CBC (decryption, and encryption too for the R6 hash) and RC4. The order (`_FAST_CRYPTO`): the `cryptography` package; on macOS the CommonCrypto of the system (`CCCrypt`); libcrypto (OpenSSL / LibreSSL) through `ctypes`. At first use `_fast_load` picks, separately for AES and for RC4, the first one that can be loaded and also computes the test vectors correctly. The libcrypto is the one Python has already loaded for `hashlib` (reached through the `_hashlib` module), otherwise `libcrypto.so.3` / `.1.1`; `ctypes.util.find_library` cannot be used, because on macOS it returns the unversioned `/usr/lib/libcrypto.dylib`, and loading that stops the process with `abort()`. The speed on macOS with CPython is several GB/s (AES, in hardware) and 600–800 MB/s (RC4) with all three backends, and 1–2 GB/s for AES with pypy. Under pypy RC4 is always the built-in one: the JIT compiles it well (400–500 MB/s), and most of the calls are below 64 bytes, where the `ctypes` call is the slower one; on real encrypted PDFs the total time of `parse()` is 23% less this way when started cold (42 files) and 4–6% less once warmed up (21 files) than with CommonCrypto. For AES the backend is faster (7% of the total time when cold, 56 files), and the built-in code is not worth it for small data either. `python3 pdfcrypt.py` prints which backend it uses on the given machine, and the speed of the backends and of the built-in code. With CPython the full `parse_pdf` of a PDF with an 8 MB RC4 / AES-128 / AES-256 attachment takes 0.03 / 0.02 / 0.02 s instead of 1.5 / 5.8 / 8.2 s. The result is byte-identical (the truncated last block of AES is dropped here too), and on any error (e.g. an unusual key length) the built-in implementation runs, so the errors are the same as well. `pdfcrypt._fast_aes=False` and `pdfcrypt._fast_rc4=False` turn it off (`test_unit.py` tests the built-in implementation and every available backend, and compares them on random vectors). None of these cases is an error.

If `startxref` points to the wrong place, it searches backwards for the last `xref` keyword (`rfind_xref`; a match inside `startxref` does not count), in two places: in `parse()` at an invalid offset, and in `parse_xref` if the first section is not an xref.

### 6.2 Verification (`verify_xref` and `report_badxref`)

For every entry it checks whether there really is an `N G obj` at the offset (allowing at most 4 whitespace bytes) with the **matching** object number and generation. The bad entries go to the `badxref` set and get an error **in summary**, by their nature: every entry points to one offset (bogus table), they point to other objects (misnumbered table), they point before the object (by at most K bytes), other.

`check_xref_zero`: an `n` entry with offset 0 is not an error if the object does not exist at all (macOS Quartz marks unused numbers this way), but it is an error if the object exists in the file.

`verify_xref_stm`: whether the objstms of the type-2 entries exist, and whether the object is really in them.

### 6.3 Traversal: `walk_xref` vs. `scan_objs`

- `walk_xref`: only in validate mode, if at most half of the xref is bad and the file is not truncated. Objects with a bad offset are looked up in the `obj_starts()` cache (the last occurrence); the map is built only if there is a bad entry. Objects without `endobj` are reported with one summary error.
- `scan_objs`: a linear read from the header. It skips junk before the first object (within the first 1 KB), and at junk between objects it resynchronises to `N G obj` (error). In the leftover of an old PDF after `%%EOF` (`leftover`) the errors are not counted (`quiet`), but the content is extracted.

`process_obj` fills the `dom[oid] = (start, end)` map (a later occurrence overwrites, as with an incremental update), decrypts the object in an encrypted file (`decrypt_obj`), then calls `parse_stream` and `analyze_obj`.

## 7. Content analysis

### 7.1 `parse_stream`

It decodes every stream (for the sake of compression errors), except in encrypted files that cannot be decrypted and except xref streams (those have already been checked by `parse_xref`). A decoding error is a `STREAM: decoding error in obj #N` error, a note is only printed. `/EmbeddedFile` → `content` (first under the name `pdfstream.dat`; the object number of the stream goes to the `filestreams` map, and the final name is given by `name_files` at the end of processing, which also extracts the attachments without this `/Type`: 7.3); `/ObjStm` → `parse_objstm`. Before that, `check_stream_length` for the line-ending statistics.

### 7.2 Object streams (`parse_objstm`)

It reads the inner objects from the header of `/First` bytes (`oid offset` pairs) and passes each one to `analyze_obj` (the end of an object is the start of the next object by offset, not by header order: 10.10). If the header gives no usable pair (invalid `/First` or `/N`, or something that is not a number in it), the whole stream is analysed as one; if only the number of the pairs is wrong (it differs from `/N`, or the last pair is incomplete), that is an error, but the objects of the pairs read are processed one by one. The inner objects may get into the `strobjs` and `fsobjs` maps, but not into `dom`.

### 7.3 `analyze_obj`

On the token list of one object:

- **string object**: if the body of the object is a string, `strobjs[oid]` (for resolving `/JS 12 0 R` and Launch); those containing `http`/`script` are printed;
- **`/URI`**: collects the target (string) (`urls`), and resolves a referenced string object (`/URI 30 0 R`) at the end (`resolve_urls`); this produces `pdfstream.urls`, and `pdfstream.uri.js` from the `javascript:` URIs;
- **Filespec**: the names of an object with `/Type /Filespec` or `/UF` go into `fsobjs` (for the Launch actions). An attachment is marked by the `/EF` key, not by the `/Type`: every dict with an `/EF`, also one nested in another object (the `/FS` of an annotation, the `/EmbeddedFiles` name tree), goes to the `filespecs` list (`dicts_with`). At the end of processing `name_files` resolves the `/F` `/UF` `/DOS` `/Mac` `/Unix` references in `/EF << /F 3 0 R /UF 3 0 R >>` (or in the separate dict of `/EF 39 0 R`), and gives the file name (the first usable one of `/UF`, `/F`, `/Unix`, `/Mac`, `/DOS`, which may be a reference too) to these streams; a later Filespec wins. If such a stream has no `/Type /EmbeddedFile`, `parse_stream` did not recognise it: its content is extracted here (10.20). An attachment without a Filespec or without a name stays `pdfstream.dat`;
- **`/JS`**: every occurrence; a string → `pdfstream.js` immediately, a reference → `jsrefs`, resolved at the end by `resolve_js` (string object or stream);
- **`/S /Launch`**: walks the whole action dict and joins the `/F`, `/Win`, `/Unix`, `/Mac`, `/P`, `/D`, `/O` values; a referenced `/F` is resolved at the end by `resolve_launch` (the names of the Filespec, a string object, or all strings of the object);
- **pages**: counts `/Type /Page`, takes the maximum of `/Type /Pages /Count`; `/Type /Catalog` → `catalog` (for the access described in 4.4, if the `/Root` of the trailer is not usable).

HTML (`add_html`) is returned as a whole, and its `<script>` blocks separately as JS as well.

## 8. Damage detection heuristics

Each of these recognises a well-known pattern that can be traced back to a single cause, and gives **one** explanatory message for it instead of many small errors. Its weight is 10 (damage) unless the table says otherwise, and it is put at the front of the list, except for the last two rows (junk before the header, HTML after `%%EOF`), which are ordinary entries of the list.

| Message | Function | What it recognises |
|---|---|---|
| `TRUNCATED: ...` | `check_truncated` | Interrupted download / copy: the end is filled with zeros, or there is PDF structure after the last `%%EOF` (e.g. only the first-page section of a linearised file is complete). If, however, the document before the EOF is complete (good xref) and the leftover after the EOF does not start on an object boundary, it is the leftover of an old / other file: `JUNK ... leftover` (weight 1). A file ending in `startxref N` that only lacks `%%EOF` is not truncated. If only the truncated xref table follows the last `endobj`, the message says that every object is there and the content is recoverable. |
| `CORRUPT: N streams with corrupt compressed data` | `parse_stream`, `parse()` | Corrupt compressed data: a zlib error in the middle of a stream or an adler32 mismatch (not the checksum bug of the writer). Only if no other damage diagnosis explains it. |
| `ENCODED: quoted-printable encoded file` | `check_encoded` | Undecoded e-mail attachment: at least a quarter of the lines (and at least 20) end in an `=` soft line break, and there are at least 20 `=XX` escapes. |
| `JUNK: ... older / other version's data after the %%EOF ... (overwritten without truncation)` | `check_overwritten` | After a complete PDF, the end of an older / longer version follows with its own xref and `%%EOF`: the file was overwritten without truncation. Viewers reading from the end of the file find the wrong xref. Damage (10). |
| `TRANSFER: LF -> CRLF / CRLF -> LF ...` | `check_transfer`, `check_xref_shift` (the line endings are counted in one pass by `counts_upto`), `check_stream_length`, `find_last_xref` | Text-mode transfer (e-mail without base64, ASCII FTP): the stream lengths differ from `/Length` by exactly the number of line endings in them, and `startxref` and the xref entries drift by a monotonically growing amount. Several concordant signals are needed, and contradicting signals suppress it. Its weight is 10, unless the content is not damaged: a text-only file (line endings only affect whitespace), or every stream length matches and all of them decode without error → 5. |
| `TRANSFER: ... text only file, N line endings reverted (parsed the repaired data)` | `eol_repair` (at the beginning of `parse()`, after the header) | **Reverting**, if it is unambiguous: `startxref` does not point to an xref section (neither relative to the header nor absolutely), there is no binary byte (below 32 only TAB, LF, CR) in the part from the `%PDF` header to the line of the last `startxref` (and to the `%%EOF` right after it, if there is one), and the line endings are uniform (LF only → it tries LF→CRLF, i.e. CRLF→LF damage; all CRLF → it tries CRLF→LF, i.e. LF→CRLF damage). Junk before the header and the tail after `%%EOF` (zero padding, HTML, leftover of another file) are neither examined nor touched, so a mail header with CRLF or a binary tail does not interfere. It is accepted only if `startxref` points to an xref section in the reverted data; in that case the analysis continues with the repaired data, the false xref and stream errors do not even arise, and only this (weight-5) message remains. With mixed line endings or binary data it does not experiment, because the 0D 0A may have been in the data originally; there `check_transfer` reports. |
| `GAP: N bytes missing/inserted inside the stream at offset ...` | `check_gap` | Every bad xref entry (at least 3) is off by the **same amount**, and the length of an earlier stream differs by that much (within 2 bytes): a damaged copy inside a stream. |
| `JUNK: N bytes before the %PDF header (...)` | `junk_kind` | UTF-8 BOM, TNEF (Outlook `winmail.dat`; the length of the PDF is taken from the attribute header, the rest of the container does not count as junk), RTFD, ZIP, OLE2, RTF, MacBinary, HTML, MIME headers, text or binary before the header. If the offsets are relative to the header, `base` is set; the weight is 5 if the header is within the first 1024 bytes, otherwise 10. *A curiosity:* an Acrobat Reader on macOS rejected the file on a `<!` anywhere in the HTML before the header (`<!--`, `<!DOCTYPE`), even within 1024 bytes (without the `<!` it opened it; after `%%EOF` or inside the PDF it did not mind). Every other viewer and parser handles it, so it is not damage; it still needs checking with other Acrobat versions and operating systems. |
| `JUNK: N bytes after %%EOF (HTML)` | `parse` | HTML after the PDF (polyglot file); it is returned as content as well. Weight 1. |

### 8.1 Where line-ending damage (`TRANSFER`) comes from

The typical source of `CRLF -> LF` damage is **not storage but the faulty decoding of an e-mail attachment**. Some programs (e.g. invoicing systems) send the PDF with quoted-printable encoding instead of base64. In QP a "hard" line break means the canonical CRLF, and the lone CR / LF bytes of the binary data appear as `=0D` / `=0A`, so the PDF can be restored byte for byte. A decoder that converts the hard line break to the local line ending (LF), however, removes from the PDF the CRs that stood at the ends of lines as CRLF. Such decoders:

- **Thunderbird** when saving the attachment (on macOS and Linux; according to the developers this is RFC-conformant behaviour, Mozilla bug 630571 was closed as "WORKSFORME"),
- the Python **`email`** package (`get_payload(decode=True)`), if the message comes from an mbox normalised to LF.

The fix is on the decoding side: for a QP-encoded binary attachment (e.g. `application/pdf`) the hard line break is CRLF, i.e. for a message without CRs the lone LFs become CRLF before decoding:

```python
if b'\r' not in body: body=body.replace(b'\n',b'\r\n')
data=binascii.a2b_qp(body)
```

From an already damaged PDF the revert is certain only if the file is pure text (this is what `eol_repair` does); for a binary file, or with mixed original line endings, it is not, and the PDF has to be extracted again from the original message. On one of the e-mail servers there were 217 PDFs with such `CRLF -> LF` damage among the attachments; for about half of the `TRANSFER` cases the conversion did not reach the stream data (warning), for the rest the images / compressed data were damaged as well.

The opposite direction (`LF -> CRLF`) is the trace of a text-mode transfer (ASCII-mode FTP, some mail gateways); for a pure text file (e.g. with ASCII85-encoded streams) `eol_repair` reverts it byte for byte.

## 9. Known design limitations

- Resolving a referenced `/Length` relies on an object of the form `N G obj <number> endobj` in the file; if the length object is in an object stream, it is not found, and the search for `endstream` decides (as before). An exception is a stream with only 1–2 bytes before `endstream` (the line ending included) whose unresolvable `/Length` refers to object 1 (for 1 byte, also object 2): its data is lost, without an error.
- An encrypted PDF is decrypted only with an empty user password (one with a user password is not); `/Encrypt` is only learnt from the trailer, not from a `trailer` found during `scan_objs`; a file with a direct (not referenced) `/Encrypt` dictionary is not decrypted.
- A truncated LZW stream can only be recognised from its length: LZW has no closing block or checksum, so a missing EOD code is a note if `/Length` reliably gives the end of the stream, and an error if it does not (10.9). LZW data that is truncated but matches `/Length` (e.g. `samples/lzw_trunc.pdf`) is therefore not an error. For Flate a missing final block is an error, except when the data ends with a sync flush (`00 00 FF FF`): that is only a note (5.1).
- The TIFF predictor only works for 8 bits per component.
- A referenced `/DecodeParms` (`6 0 R`) and the referenced values in it (`<< /Columns 5 0 R >>`) are resolved (`resolve_filter`), but not inside an array (`[6 0 R]`, `[<< /Columns 5 0 R >>]`) and not for an xref stream. There a referenced value gives a `TypeError`, i.e. a false `Predictor:` error, and with a referenced dict the predictor is not reversed, without an error.
- An inline image (`BI ... ID ... EI`) exists only inside a content stream, which the parser does not analyse at object level; the `BI`/`ID`/`EI` branch of `parse_pdf_obj` practically runs only on junk (the output is cut to 256 bytes). Content streams are processed by `content_ops` (4.4), with the inline image as one item.
- In validate mode (`walk_xref`) hidden objects that are not in the xref do not turn up (intentional: in an edited PDF the same object occurs several times, and only the last one is valid).
- It decodes every stream (images too), which is slow on large files, but this is needed to detect compression errors.
- The limitations of `pdf2str` are in 4.5: no OCR, the characters of an embedded font with its own encoding and of a CID font without `/ToUnicode` (with non-Unicode codes) are left out, a multi-column page is not rearranged.

## 10. Fix log: bugs of the original version (all fixed)

**There is no open bug in this chapter.** The bugs described here turned up during the review of the original (`d993039`) version and during later checks; each of them was **reproduced** with the given input, and each of them **is fixed in the repository** (one separate commit each, named at the beginning of the subsections). The chapter is kept because it documents why the code works the way it does, and because the regression samples in `samples_new/` (chapter 11) refer to these points. The subsections contain the original description of the bug, the reproduction and the fix that was implemented; in 10.1–10.7 the line numbers refer to the **original** version, the other points refer to function names.

### 10.1 The last character of a number/keyword at the very end of the buffer is lost – `parse_pdf_param`, lines 501–510 (fixed)

> **Fixed**: commit `22a058a`. Test: `samples_new/01_objstm_last_token.pdf`.

The "read BODY" loop **reads ahead** the next character before appending the current one; if the token ends exactly at `pend`, the loop exits before the append. For a one-character token an empty `b''` is returned.

Reproduction:

```
parse_pdf_obj(b'123',0,3)     -> [12]
parse_pdf_obj(b'true',0,4)    -> [b'tru']
parse_pdf_obj(b'12 0 R',0,6)  -> [12, 0, b'']
objstm: '1 0 2 8 <</A 1>>612'  -> #2 = 61   (instead of 612)
```

Effect: the last token of the **last** object of object streams (if the stream does not end in whitespace), and tokens ending on an `objstm` region boundary. It rarely affects the main file (`%%EOF` and `endobj` are handled separately), but e.g. the page count of an objstm object ending in `/Count 5` is lost. The fix implemented: reversing the structure of the loop (append first, then examine the next character under the `p<pend` condition).

### 10.2 Non-numeric `startxref` value → weight-10 "exception" error with a traceback – `parse`, line 851 (fixed)

> **Fixed**: commit `3250f1b`. Test: `samples_new/02_startxref_no_value.pdf`.

`int(d[o:q])` falls into the outer `try`, so e.g. a file with `startxref\n%%EOF` (missing offset) gets an `XREF: exception!!! Traceback ...` error (weight 10), and the xref search fallback (`rfind(b'xref')`) does not run either. On top of that, `parse_pdf_obj` also gives an `Xref: INVALID offset format` error for the same thing.

Reproduction: a minimal file ending in `startxref\n%%EOF` → `errcnt=11`, the first error is a traceback.

The fix implemented: `int()` in its own `try`, with a targeted message (`XREF: invalid startxref value`), followed by running the existing `rfind` fallback.

### 10.3 Referenced `/Length` + uncompressed attachment containing `endstream` → the attachment is truncated – `parse_pdf_obj`, lines 642 and 667 (fixed)

> **Fixed**: commit `06c024d` (`resolve_length`, `lenref`). Test: `samples_new/03_indirect_length_embedded_pdf.pdf`.

With an indirect `/Length` the stream always lasts until the first `endstream` text. An uncompressed `/EmbeddedFile` that is itself a PDF (or anything that contains `endstream`) is cut at the first inner `endstream`; the lexer reads the rest as tokens, and false `INVALID object type: b'endstream'` errors arise.

Reproduction: an embedded 60-byte mini PDF, `/Length 5 0 R` → 38 bytes of content, plus the false error.

The fix implemented: `PDFParser.resolve_length` finds the `N G obj <number> endobj` object in the `obj_starts()` cache (the last occurrence), `parse_pdf_obj` gets it through the `lenref` callback, and the length is used only if `endstream` really follows, as with a direct `/Length`. A wrong resolution therefore does no harm: the search for `endstream` remains.

### 10.4 Attachment names are paired by order – `analyze_obj`, lines 1470–1477 and `parse_stream`, lines 1216–1218 (fixed)

> **Fixed**: commit `51c9808` (`efnames`, `filestreams`, `name_files`; `streamname` is gone), extended with the referenced `/EF 39 0 R` form (`efrefs`, `efdicts`), which the comparison run on the private samples brought up. Test: `samples_new/04a_...`, `04b_...`, `04c_...`. The `efnames`, `efrefs`, `efdicts` maps have since been replaced by the `filespecs` list (10.20).

The name of the Filespec goes into the `streamname` variable, and the **next** `/EmbeddedFile` gets it; afterwards only the last `pdfstream.dat` can be renamed. With two Filespecs followed by two streams, the first stream gets the name of the second and the second stays unnamed. The code does not use the `/EF << /F 3 0 R >>` reference (which unambiguously links the two). The author notes it too ("hu de gany", roughly "ugly hack").

Reproduction: Filespec(alpha, EF→3), Filespec(beta, EF→4), stream 3 (`AAAAA`), stream 4 (`BBBBB`) → `[(AAAAA, 'beta.txt'), (BBBBB, 'pdfstream.dat')]`.

The fix implemented: `analyze_obj` puts the `/F`/`/UF` references of the `/EF` dict into the `efnames[stream oid] = name` map, `parse_stream` records the `content` index of the attachment by object number (`filestreams`), and `name_files` pairs them at the end of processing. The `streamname` mechanism is gone. This matters for files with several attachments (e.g. PDF/A-3, ZUGFeRD).

### 10.5 `rfind(b'xref')` also matches inside an earlier `startxref` keyword – lines 893, 1050 and 1270 (fixed)

> **Fixed**: commit `837eeba` (`rfind_xref`, `re_xrefkw`). Test: `samples_new/05_bad_startxref_xrefstream_prev_section.pdf`.

`xref` is a substring of `startxref`. If the file uses only xref streams (no ASCII `xref`) but contains an earlier incremental-update `startxref`, the three fallback searches point inside it: `parse_xref` tries to read it as an `xref` table (`invalid subsection header` error), and `find_last_xref` computes a false `startxref` shift for the `TRANSFER` heuristic.

Reproduction: a two-section file, the second one an xref stream → `rfind` = the earlier `startxref`+5.

The fix implemented: a common `rfind_xref(start, end)` helper with the `re_xrefkw` pattern (`(?<![a-zA-Z])xref(?![a-zA-Z])`), which returns the last match; the three places call it.

### 10.6 `self.startxref` stores the value from before the `base` correction – line 852 (fixed)

> **Fixed**: commit `fbf138b`. Test: `samples_new/06_junk_before_header.pdf`.

If there is junk before the header and the offsets are relative to the header (`base=hdr`), `self.startxref[0]` is the uncorrected `o`. `check_transfer` compares it with the absolute position from `find_last_xref`, so a false shift of `xdelta = hdr` comes out, which may influence the `TRANSFER` decision (`xok`, `xsign`) and the `startxref off by N` part of the message.

Reproduction: 8 bytes of junk + a correct file → `base=8`, `startxref=(40, ...)`, `find_last_xref=48`.

The fix implemented: `self.startxref` gets its value after the `base` correction, right before the xref is processed.

### 10.7 Quadratic-time parts on large, damaged files (fixed)

> **Fixed**: commit `6c32c09` (`walk_xref` from `obj_starts()`, `counts_upto`). Test: `samples_new/07_validate_bad_xref_offsets.pdf` and the `counts_upto` unit test.

- `walk_xref`, line 941: a separate whole-file regex search for every bad xref entry (`badxref × file size`). The already existing, cached `obj_starts()` map gives the same in one pass.
- `check_xref_shift`, lines 1325–1326: `d.count(b'\r\n', 0, P)` from the start of the file for every row (`badxref × file size`). The rows are sorted by position, so the counting can be done incrementally, in one pass.

On a 50 MB file with several thousand bad entries this could take minutes. It was not a correctness bug, but it contradicted the "lenient, processes everything" goal.

### 10.8 Minor remarks (closed)

- The unused `deflate_complete` and `import base64` were removed (commit `900aeb0`).
- The order of the objstm header and the deep header moved to 10.10–10.11 (fixed).
- **`analyze_obj` /Launch**: `objs[i-2]` got a guard condition (commit `276030f`). It caused no malfunction: the token list of `analyze_obj` always starts with `oid gen obj`, so the index is at least 2.
- **Size of the output**: the printing of a direct `/JS` string and of the `embedded image` is cut to 256 bytes as well (commit `1f3c4fa`); `content` stays complete.
- **`os.listdir`** in the command-line entry point: it stops with an exception on a non-existent path. Not fixed; it only runs in testing, with a good argument.

### 10.9 LZW: false "invalid code" errors with `/EarlyChange 0`, missing EOD code reported as an error – `LZWDecode` (fixed)

> **Fixed**: commits `a729b3d` (EarlyChange), `eaf0415` (EOD as a note) and `2e3b28d` (only with a certain length). Test: `samples_new/08_lzw_earlychange0_no_eod.pdf`.

It came up in the comparison run on the private samples (`err_lzw` directory): all 5 LZW streams of one file were made with `/EarlyChange 0`, and the writer did not write the end (EOD) code for any of them. The decoder only knew the EarlyChange=1 width change, so after the 511th/512th code it gave a false "invalid code 1023 (dict size 511)" / "invalid code 936" error on two streams, and decoding stopped at a fraction of the image (10,937 bytes instead of 244,280). For the other three streams the missing EOD code was the error, although all 5 streams decode to exactly the size of the image. The old code did not complain about one of them (obj 97) because, before the referenced `/Length` was resolved, it took the line-ending byte as data too, and its first 5 bits happened to complete the unfinished STOP code.

The fix implemented: `LZWDecode` gets an `early` parameter from the `/DecodeParms` of the stream (the condition of the width change is `dictlen + early >= 2^bits`). The end of the buffer without an EOD becomes a `note` with the decoded size if the end of the stream is certain (`PDFStream.exact`: `parse_pdf_obj` found `endstream` after `/Length`, so the writer wrote out exactly this much and only left the EOD out), and stays an `error` if the search for `endstream` decided (wrong or unresolvable `/Length`, missing `endstream`), because that may also indicate truncation. A decision analogous to the missing adler32 of deflate, with the condition that the length is certain.

### 10.10 Objstm: object boundaries taken from the header order – `parse_objstm` (fixed)

> **Fixed**: commit `3d8fde8`. Test: `samples_new/09_objstm_unsorted_header.pdf`.

The code assumed the `oid offset` pairs of the object stream header to be in increasing offset order: the end of the k-th object was the offset of the (k+1)-th pair. The specification (ISO 32000-1, 7.5.7) does prescribe increasing order, so an unsorted header violates it, but tolerant processing serves both the "lenient" goal and the security check (a deliberately unsorted header cannot be used to hide an object). With reversed order the offset of the next pair is smaller, so a false "invalid offset" error arose and the object was skipped; with a larger jump several objects merged into one token list, and `analyze_obj` attached the `/JS` or the `/Type /Page` of one object to the number of the other. Experiment: the same two page objects gave 2 pages with one header order, and 1 page plus a false error with the other.

The fix implemented: the boundary is the start of the next object by offset (sorted offset set), and for the last one the end of the data.

### 10.11 The `%PDF` header beyond the first 1024 bytes – `parse`, `scan_objs` (fixed)

> **Fixed**: commit `1a47bea`. Test: `samples_new/10_deep_header_text_after_version.pdf`.

The code finds the header after the first 1024 bytes as well (`deep_header`, e.g. a PDF embedded in an RTFD package), but in the further processing of the header line three loops ran with an absolute `p<1024` limit: skipping the part after the version to the end of the line, skipping the binary comment, and searching for the first `N G obj` at the start of `scan_objs`. With a header beyond 1024 these did not run at all. Consequence: `binheader` became false (it spoiled the "binary header comment: NO" part of the TRANSFER message), `bad pdf header!` was printed, and if text followed the version in the line (`%PDF-1.5 www.opoosoft.com`), it was interpreted as an object: a false "INVALID object type" error, which the same file survived without an error when it had less junk.

The fix implemented: the limits are relative to the header (`hdr+1024`, and 1024 from the end of the header); for a header at offset 0 the value is unchanged.

### 10.12 Encryption: V4 key length and the default of `/StmF` `/StrF` – `setup_crypt` (fixed)

> **Fixed** while verifying the encryption (added in `1af305d`): commit `fe93fc4`. Test: `samples_new/12g_enc_aes128_no_length.pdf` (and 12a–12f for decryption as a whole).

The verification: the built-in RC4 and AES (CBC, 128/192/256 bit, encryption and decryption) agree with pycryptodome on 900 random vectors and on the FIPS-197 C.1 vector; files generated with pypdf decrypt correctly in all five modes (RC4-40, RC4-128, AES-128, AES-256 R5, AES-256 R6), the attachment is byte-identical to the result of pypdf's own decryption, and the file with a user password stays closed; the speed with CPython is 1.3 MB/s for AES-128 and 5.2 MB/s for RC4. Two bugs turned up: for V4 AESV2 the top-level `/Length` may be missing (the `/Length 16` of the crypt filter gives the length), and with the 40-bit default the key was wrong, so the file falsely became "password needed"; a missing `/StmF` `/StrF` is `/Identity` (not encrypted) by the standard, but the code took it as encrypted. The fix implemented: the `/Length` of the crypt filter (bytes or bits) overrides the top-level one, and it is always 16 bytes for AESV2; `None` → `/Identity`.

### 10.13 The data of a short stream without `/Length` is lost – `parse_pdf_obj` (fixed)

> **Fixed**: commit `3f96ae2`. Test: `samples_new/16a_stream_no_length_short.pdf`.

It turned up during the review of the C++ port (then still named `nitropdf`, in the jpeg-nitro repository, chapter 13); the bug was in the original as well. If `/Length` is wrong, the stream lasts until `endstream`, but up to a difference of 3 bytes `/Length` stays in effect (because of the line ending before `endstream`). A stream **without** `/Length` got this tolerance too (its length counted as 0 there): its data of at most 3 bytes was lost and it became an empty stream. The fix implemented: without `/Length` everything up to `endstream` is the stream (including the line ending, as it has always been for longer streams without `/Length`).

### 10.14 Unfiltered inline image: an ` EI ` among the pixels closes the image – `content_ops` (fixed)

> **Fixed**: commit `f2c4d62`. Test: the `content_ops inline image` unit tests in `run_tests.py`.

The end of an inline image was marked by the first `EI` between whitespace. For an unfiltered image the data is raw pixels, in which these three bytes can occur: the image ended there, and the lexer read the remaining pixels as operators (`BI /W 7 /H 1 /BPC 8 /CS /G ID x EI y! EI` → a 1-byte image, then the "operators" `y!` and `EI`). The fix implemented: for an unfiltered image (no `/F`) the length of the data follows from its dimensions (row = `/W` × components × `/BPC`, rounded up to bytes, × `/H`; `/IM true`: 1 bit; the `/CS` values `/G`, `/RGB`, `/CMYK`, `/I` and the long names); if whitespace and then `EI` follow after that many bytes (or after `/L`), that is the end of the image, and this `EI` may be followed by a delimiter as well. If the size cannot be computed, does not fit, or no `EI` follows it, the search for `EI` remains (for a filtered image `EI%` can be data too, so it does not close there).

### 10.15 `/CFM /None` crypt filter: "decrypting" unencrypted data – `setup_crypt` (fixed)

> **Fixed**: commit `ba7e67c`. Test: `samples_new/17a_crypt_cfm_none.pdf`.

`setup_crypt` took the first `/CFM` of the `/Encrypt` dictionary for every filter, and whatever was not AES became RC4. `/CFM /None` (and a missing `/CFM`, of which this is the default) means that the filter does not encrypt: a cleartext stream under such a `/StmF` was "decrypted" with RC4 and turned into garbage, and the JS, URL or attachment in it was lost, while the viewers do see it. The fix implemented: every filter of `/CF` is read separately (mode from `/CFM`, key length from `/Length`), and `/StmF` and `/StrF` work according to the filter they name; a name that is not in `/CF` counts as `/Identity`.

### 10.16 The own `/Crypt` filter of a stream: it stayed encrypted – `decrypt_obj`, `crypt_filter` (fixed)

> **Fixed**: commit `cef043f`. Test: `samples_new/18a`–`18h_crypt_filter_*.pdf` and the `/Crypt` unit tests.

With the `/Filter /Crypt` filter and the `/Name` of `/DecodeParms`, a stream can ask for a crypt filter different from `/StmF` (ISO 32000, 7.6.5); with `/StmF /Identity` only the named streams are encrypted this way. `decrypt_obj` skipped such a stream, and in fact every object that had a `/Crypt` name **anywhere** among its tokens (even in an `/X /Crypt` entry): its content stayed hidden from the analysis, while the viewers decrypt it. The fix implemented: `crypt_filter` finds the `/Crypt` filter of the stream and the `/Name` belonging to it (array `/Filter` and `/DecodeParms`, referenced values too), and decrypts with the mode of the named filter; `/Identity`, a missing or an unknown name: unchanged; if the stream has no `/Crypt` filter, according to `/StmF`. If both `/StmF` and `/StrF` are `/Identity`, the key length comes from the `/Length` of the other crypt filters.

### 10.17 `refval`: quadratic time with many referenced `/Filter`s (fixed)

> **Fixed**: commit `f3ff8b6`. Test: the `15g` check in `run_tests.py` (20,000 streams, assembled in memory).

Resolving a referenced `/Filter` and `/DecodeParms` (`refval`), when the object was not at its xref position (it is in an object stream, or does not exist), went through the whole `obj_starts()` map, per reference. 30,000 such streams (a 3.7 MB file) took 25 seconds, growing quadratically from there. The fix implemented: an index built once by `last_start` gives the position of the last header of an object number.

### 10.18 `get_obj`: unbounded nesting along a chain of object streams (fixed)

> **Fixed**: commit `fcdd6b5`. Test: `samples_new/15f_objstm_filter_chain_3000.pdf`.

If the `/Filter` of an object stream refers to an object in another object stream, that one again to an object in a third, and so on, the `get_obj` → `objstm_members` → `get_obj` → `resolve_filter` → `deref` chain goes deeper with every member: after a few hundred members a `RecursionError` at the caller of `get_obj` / `deref` (`parse()` is not affected, it proceeds in file order). The fix implemented: at most 64 reads may be nested; beyond that the object is `(None, None)`, but this is not cached (it is there when requested from the top). In the C++ port the same thing was a stack overflow.

### 10.19 Inline image: of the CR LF after `ID`, the LF stayed at the start of the data – `content_ops` (fixed)

> **Fixed**: commit `c6d6ffb`. Test: `samples_new/21a_inline_jpeg_id_crlf.pdf` and the `content_ops inline image` unit tests in `run_tests.py`.

One whitespace byte was skipped after `ID`. FastReport (invoicing programs: Seller, HQCash, QualitySoft) ends the lines of the content stream with CR, but writes CR LF after `ID`, followed by the JPEG (`/F [/DCT]`): the LF became the first byte of the data, got in front of the `FF D8`, and no decoder could read the image (nitropdf drew a grey rectangle in place of the logo of the invoices; 112 of the 6,369 PDFs of the local corpus have such an image). The fix implemented: the CR LF after `ID` is one line ending together (MuPDF reads it this way too). The exception is an unfiltered image whose size (10.14) shows that the LF is its first pixel: if the data reaches exactly to the `EI` when counted from after the CR, the LF is data; if when counted from after the LF, it is a line ending. For a filtered image (where the size is not known) the LF is always a line ending.

The C++ port had the same bug, and it is fixed there as well.

### 10.20 Attachments: without `/Type` or in a nested Filespec the name, and without `/Type /EmbeddedFile` the content as well, was lost – `analyze_obj`, `parse_stream`, `name_files` (fixed)

> **Fixed**: commit `e7be773` (`dicts_with`, `filespecs`, `name_files`). Test: `samples_new/22a_...`, `22b_...`, `22c_...` and the `22` and `dicts_with` checks in `run_tests.py`.

It turned up while checking this documentation against the code; the original version had it too. Attachments were recognised by the `/Type` keys only. The Filespec had to be an object of its own with `/Type /Filespec`: without `/Type`, with `/Type /F`, or nested in the `/FS` of an annotation or in the `/EmbeddedFiles` name tree, the attachment stayed `pdfstream.dat`, so a filter looking at the extension did not see that it is e.g. an `.exe`. The stream had to have `/Type /EmbeddedFile`, although this key is optional there: without it the content of the attachment was not extracted at all, and there was no error message either.

The fix implemented: what counts is the `/EF` key. Every dict that has one is a Filespec, at any nesting depth, and whatever stream its `/EF` refers to is an attachment. Both are resolved at the end of processing (`name_files`), because the stream may come before the Filespec. In a file that needs a user password such a stream is returned raw, like the other attachments. If the last revision of an object is no longer an `/EmbeddedFile`, the name goes to the last revision, not to the earlier one. The C++ port is not affected: it does not extract attachments.

## 11. Tests (`samples_new/`, `samples/`)

The `samples/` directory holds the synthetic samples (`samples/*.pdf`), their generator (`gen_samples.py`) and their tests: `test_samples.py` (the expected results of the samples, including the text from `pdf2str`, and the operation without `pdfcrypt.py`) and `test_unit.py` (lexer, decoders, AES / RC4 test vectors, object access, `pdf2str` robustness). Description and how to run them: `samples/README.md`. The samples are byte-reproducible (after `python3 samples/gen_samples.py`, `git status` shows no change).

The `samples_new/` directory contains the regression tests of the fixes of chapter 10, of the encryption, of the object access and of the robustness of `pdf2str`: small, hand-assembled PDFs, each targeting one bug or case.

| File | What it tests |
|---|---|
| `00_clean_minimal.pdf` | clean minimal PDF: 0 errors, 1/1 pages, 3 good xref entries |
| `01_objstm_last_token.pdf` | object stream whose last object is a number, with the data ending exactly there (10.1) |
| `02_startxref_no_value.pdf` | `%%EOF` right after `startxref` (10.2): targeted error, the fallback finds the xref |
| `03_indirect_length_embedded_pdf.pdf` | uncompressed embedded PDF (containing `endstream`), referenced `/Length` (10.3): complete attachment, named `inner.pdf` |
| `04a_attachments_filespec_first.pdf`, `04b_attachments_stream_first.pdf`, `04c_attachments_indirect_ef.pdf` | two attachments, the Filespecs before / after the streams, or with a referenced `/EF 8 0 R` dict (10.4): correct `alpha.txt`/`beta.txt` pairing |
| `05_bad_startxref_xrefstream_prev_section.pdf` | first section with an ASCII xref + incremental update with an xref stream and a bad `startxref` (10.5): no false `invalid subsection header` |
| `06_junk_before_header.pdf` | 8 bytes of junk before `%PDF` (10.6): `base=8`, `startxref` is the corrected value |
| `07_validate_bad_xref_offsets.pdf` | validate mode, 2/4 xref entries shifted, the JS is in one of the objects with a bad offset (10.7): `walk_xref` finds them all |
| `08_lzw_earlychange0_no_eod.pdf` (+ `08_payload.bin`) | three LZW attachments (10.9): `/EarlyChange 0` without an end code and default EarlyChange with an end code (byte-identical to the payload, the missing EOD is a note), and one without an end code with an unresolvable `/Length 99 0 R`: this is the only error |
| `09_objstm_unsorted_header.pdf` | object stream with a header in reversed order (10.10): both inner objects are found, 3 pages, 0 errors |
| `10_deep_header_text_after_version.pdf` | 2000 bytes of junk before `%PDF` and text after the version in the header line (10.11): `base=2000`, `binheader` true, only the JUNK error |
| `../samples/lf_text_ok.pdf`, `../samples/lf_text_crlf.pdf` | (in `samples/`, in sync with the other repository) an LF-only text PDF and its LF→CRLF damaged variant: `eol_repair` reverts it, only TRANSFER remains (chapter 8) |
| `11c_lf_text_bad_startxref.pdf` | negative test: an LF-only text PDF whose `startxref` is wrong for another reason: it is not reverted, the usual `invalid startxref offset` error remains |
| `11d_crlf_junk_lf_damaged_body.pdf` | mail header with CRLF before `%PDF` + CRLF→LF damaged body: examined from the header it is reverted, TRANSFER + JUNK remain (looking at the whole file the line endings would be mixed) |
| `11e_lf_damaged_body_binary_tail.pdf` | CRLF→LF damaged body + binary tail after `%%EOF` (zero padding, junk): the tail is not examined, it is reverted, only TRANSFER remains |
| `11f_lf_damaged_body_no_eof_zero_tail.pdf` | like 11e, but there is no `%%EOF`, zero padding follows right after the `startxref` value: the examined part lasts to the `startxref` line, it is reverted, the `missing EOF` error remains |
| `12a`–`12e_enc_*.pdf` | encrypted PDFs generated with pypdf (empty user password, owner password `owner`): RC4-40 (V1 R2), RC4-128 (V2 R3), AES-128 (V4 R4), AES-256 R5, AES-256 R6; JS OpenAction, URI link and a `payload.bin` attachment, all decrypted, 0 errors, the `CRYPT:` output checked |
| `12f_enc_userpw.pdf` | AES-128 with a user password (`secret`): cannot be decrypted, there is no cleartext in the extracted content |
| `12g_enc_aes128_no_length.pdf` | 12c without the top-level `/Length`: for V4 AESV2 the key is still 16 bytes |
| `13a_text_content_raw.pdf`, `13b_text_content_flate.pdf`, `13c_text_content_aes128.pdf` | textual page content (`Tj`, `TJ`, an inline image with a `(` in its data), raw, with Flate, and encrypted with AES-128 by pypdf (4.4): the `get_obj`/`deref`/`content_ops` chain gives `Hello`, `World`, the data of the inline image is intact, the font is resolved |
| `14a_pdf2str_tf_array_operand.pdf`, `14b_pdf2str_do_dict_operand.pdf`, `14c_pdf2str_bfrange_overflow.pdf` | robustness of `pdf2str` (4.5): an array as the operand of `Tf`, a dict as the operand of `Do` (no exception, the `ok` text is there), an overflowing `bfrange` in `/ToUnicode` (the `bfchar` mapping survives: `H`) |
| `15a_filter_ref_to_stream.pdf`, `15b_nested_arrays_100000.pdf`, `15c_nested_arrays_content.pdf`, `15d`/`15e_repair_length_ref_objstm_*.pdf`, `15f_objstm_filter_chain_3000.pdf` | memory-error samples from the review of the C++ port (then still `nitropdf`, chapter 13): a `/Filter` referring to a stream object, 100,000 nested arrays in an object and 300,000 in a content stream (null below depth 64), repair mode + a `/Length` pointing into an object stream, a chain of 3000 object streams. pdfparse3 reads them without an exception, with the expected result (the C++ variant crashed on each of them before its fix); `15f` also checks the `get_obj` chain (10.18) |
| `16a_stream_no_length_short.pdf` | 1-byte stream without `/Length` (10.13): its data is there |
| `17a_crypt_cfm_none.pdf` | `/StmF /StdCF`, the `/CFM` of the filter is `/None` (10.15): the stream is unchanged (`q Q`) |
| `18a`–`18h_crypt_filter_*.pdf` | `/StmF`, `/StrF` are `/Identity`, the own `/Crypt` filter of the stream asks for a crypt filter by name (10.16): AESV2, key length only in the filter, a filter not named `/StdCF`, `/Length` given in bits, stream without `/Length`, RC4 128 and 40 bit, RC4 without `/Length`; all decrypted (`q Q`) |
| `19a_hybrid_xrefstm_hidden_object.pdf`, `19b_hybrid_xrefstm_newer_revision.pdf` | hybrid xref: object 3 is in an object stream, free (`f`) in the xref table, and given by the `/XRefStm` of the table. 19a: the hidden object is found; 19b: a newer section (incremental update) overrides it. (This was a bug of the C++ port, chapter 13; the Python has always read it correctly) |
| `20a_rotate_beyond_int.pdf`, `20b_xrefstm_index_beyond_int.pdf`, `20c_encrypt_v_beyond_int.pdf` | a number larger than an integer (41 digits) where an integer is required: the `/Rotate` of the page, the `/Index` of the xref stream, the `/V`, `/R`, `/P` values of `/Encrypt`. The Python reads it without trouble; in the C++ port the conversion was undefined (chapter 13) |
| `21a_inline_jpeg_id_crlf.pdf` | inline JPEG (`/F [/DCT]`), CR LF after `ID` (the logo of FastReport invoices, 10.19): the data starts with the beginning of the JPEG (`FF D8`), in both variants |
| `22a_filespec_no_type.pdf`, `22b_filespec_inline.pdf`, `22c_embedded_stream_no_type.pdf` | attachments marked only by the `/EF` of the Filespec (10.20): Filespec without `/Type`, with `/Type /F`, with a referenced name; Filespec nested in an annotation and in the name tree; streams without `/Type /EmbeddedFile` (before and after the Filespec, Flate, referenced `/EF`, no name). In content mode the data with the right names, in validate mode the same names |

- `make_samples.py` – deterministic (re)generation of the files, with a correct xref table (it includes a small LZW encoder too); new samples go here. The encrypted samples (12a–12g) are made with pypdf, and only if they are missing (they are not deterministic because of the random IV and salt); without pypdf the existing files stay. 17a and 18a–18h are ready-made files (from the review of the C++ port, built from the `/Encrypt` dictionary of `samples/encrypted_aes.pdf`); these (and the 19a, 19b files) are not regenerated.
- `run_tests.py` – runs the samples (also the two `samples/` files above, `uri_js.pdf` and `tnef_container.pdf`) with their expectations, plus unit tests (lexer token at the end of the buffer, `counts_upto`, `rfind_xref`, `objs_tree`, `num`, `dicts_with`, `content_ops` with the inline images, the handling of the `/Crypt` filter, the timing of `refval`), and, if `pdf2str` can be imported, its text on the 13 and 14 samples. If `pdfdump` is built (`make`), it also checks the 15–21 samples on the C++ port (chapter 13). Currently 126 checks, 151 with those of the C++ (if `pdfdump-asan` is built as well, `make asan`, it also runs the 20 samples under the sanitizers: 154). Exit code 0 if everything is fine; with the `-v` switch it prints the passing checks too.

```bash
python3 samples_new/run_tests.py -v
```

On the original (`d993039`) version 12 of the checks of the 10.1–10.7 fixes fail; on the current version all of them pass. The tests of `samples/` (`test_unit.py`, `test_samples.py`) are run as described in `samples/README.md`; after any change to `pdfparse3.py` it is worth running all three suites.

## 12. Bulk scanning: `pdfscan.py`

Scanning many (up to several hundred thousand) PDFs in parallel, with a JSONL log for later analysis (Python 3.8+, about 5 times faster with pypy3):

```
pdfscan.py scan [-j N] [-o scan.jsonl.gz] [--files files.txt] [--resume] [--timeout 120] [--max-size 500] [--mode both|validate|content|features] [--all] [--follow-dirs] [--no-dedup] [--no-text] DIR|FILE ...
pdfscan.py report scan.jsonl.gz ... [-n 5] [--list CATEGORY] [--dedup]
pdfscan.py pack files.txt ids.txt out.tgz
pdfscan.py paths [-0] files.txt ids.txt
pdfscan.py select [-n 400] [--per 3] [--drawings 150] [--max-mb 30] [--seed 1] [--why] [--stats] scan.jsonl.gz ...
```

- `scan`: per file, in both validate and content mode (`--mode`), with a time limit and a size limit; the status is `ok` / `notpdf` / `timeout` / `crash` / `toobig` / `readerror` / `duplicate`. Files with identical content (sha256) are scanned only once by default (a shared `multiprocessing` Manager; if it cannot start, it warns and continues without deduplication). `--resume`: continue an interrupted run; without it, it does not write into an existing log.
- **Privacy:** the log **contains no directory path** (the customer / project is not visible), only the beginning of the sha256 of the path (`id`) and the file name. The full path goes to `files.txt` (`id <TAB> sha256 <TAB> path`), which stays on the scanned machine; `.gitignore` excludes `files.txt` and the logs.
- `report`: a summary: statuses, classes per mode (0 = clean, 1–9 = warning, ≥10 = damaged, according to `score()`), the damaged files by main diagnosis, the diagnoses by weight, error types, the slowest files and example ids per category. `--list CATEGORY` (or `DAMAGED` / `WARNING`): the ids one per line, as a list that can be passed to `pack`; for an error type or a diagnosis at most 50 ids per type and mode.
- **Text (`pdf2str`):** in content mode it also extracts the text of the first page (`--no-text`: turned off; if `pdf2str.py` is not there, it is skipped automatically), but **only its metrics** go into the log (`text: {chars, words, lines, time[, error]}`), not the text itself (it may be personal data). `report` prints how many files have text, the median of the character counts, the exceptions of the extraction by type and the slowest extractions; `--list NOTEXT` / `--list TEXTERROR`: the ids of the files without text, and of those raising an exception.
- `pack`: for requesting samples, packs the files with the given ids **without directories**, under the name `<id>_<name>` (`tar -T` would store the paths too). `paths`: ids → full paths (to be used only on the scanned machine).
- **Features (`--mode features`, `pdffeat.py`):** instead of the text, it logs what each PDF uses for rendering (fonts, image filters, colour spaces, shadings, transparency, layers, annotations, the operator counts of the first pages, the Producer / Creator), next to the error list of the content mode. From `/Info` only the Producer and the Creator are logged, not the title or the author. `pdffeat.py file.pdf ...` prints the same for single files as JSON.
- `select`: picks a sample set from the log of `--mode features` (it was made for the development of `nitropdf`): it covers every feature with at least `--per` files where there are that many, then adds drawings (`--drawings`) and random files up to `-n`. Its output is the ids one per line (the `ids.txt` of `pack`); `--why` also prints the name, the size, the reason and the features, `--stats` the frequency of the features (to stderr).

## 13. C++ port: `pdfparse3.cpp`

`pdfparse3.cpp` / `pdfparse3.h` is a port of the **object layer** of `pdfparse3.py` to C++17, for a viewer: the PDF viewer of nitroview, in the [jpeg-nitro](https://github.com/gereoffy/jpeg-nitro) repository, is built on it. It was originally written there, with the parser and the rendering in one file under the name `src/nitropdf.cpp`; in 2026-11 the parser was moved here, next to the original Python variant (its commits together with their messages), and `nitropdf.cpp` now contains only the rendering, which uses the parser from this repository. It carries the same fault tolerance as the Python variant (chapters 4–6), but it does not score or diagnose: it only finds and returns the objects.

- **What it does:** the lexer (unterminated string, `#xx` name escape, odd hex nibble), the indirect objects from the xref sections (table and stream, the `/Prev` / `/XRefStm` chain, hybrid files) or, if the xref is missing or bad, by reading through the file (repair mode), the object streams, the stream filters (Flate, LZW, ASCII85, ASCIIHex, RunLength, with the PNG and TIFF predictors; the image filters are left to the caller), the Standard security handler with an empty user password (RC4, AES-128, AES-256, the crypt filters and the own `/Crypt` filter of a stream), the page tree with inherited attributes, and the lexer of the content stream (with the inline image).
- **What it does not:** scoring, damage diagnoses, extraction of JS / URIs / attachments, text extraction. These belong to the Python variant.
- **Difference in operation:** objects are read only when they are first requested (`Doc::object`, `Doc::resolve`), and are kept; the Python walks the whole file during `parse()`. The values (`Val`) point into the memory of the document, without copying.
- **Dependencies:** the C++17 standard library and zlib. The hashes and the ciphers (MD5, SHA-256/384/512, RC4, AES-CBC) are in `pdfcrypt.c` / `pdfcrypt.h` (C99, functions with the `pc_` prefix), without an external library.

With Clang on x86-64, `pdfcrypt.c` selects AES-NI at run time, with a software fallback; this needs neither `-maes` nor AVX2. On ARM64 it uses the ARM Crypto intrinsics when the target processor has AES support (e.g. `-mcpu=apple-m1`, or `-march=armv8-a+crypto` on Linux/Windows); for a plain `armv8-a` target the software variant is compiled. `-DPC_AES_HARDWARE=0` excludes the hardware backend on both platforms. CBC uses a one-block loop, and the API and the key context are unchanged. The hashes remained software.

RC4 is scalar: it uses a 32-bit state table and division-free key indexing, and the per-byte loop keeps the swapped values in registers instead of re-reading the state table. Clang fully unrolls the 64 steps of MD5, so the round functions, indices and rotations become compile-time constants. Both speed-ups work without any special CPU extension on x86-64 and ARM64.

The interface is in `pdfparse3.h` (`namespace pdfparse3`): `Doc::open` (it does not copy the data), `object`, `resolve`, `get`, `stream`, `decode`, `root`, `pageCount`, `page`, `contents`, the `ContentLexer`, and for the tests `objectIds`, `repaired`, `crypt`, `notes`.

**Building and tests** (`Makefile`):

```bash
make            # pdfdump: the view pdfparse3.cpp has of a PDF (every object printed canonically, the decoded size and MD5 of the streams, the pages)
make asan       # pdfdump-asan: the same under AddressSanitizer / UBSan
make compare    # pdfdump against pdfdump.py (pdfparse3.py) on the files of samples/ and samples_new/, the differences go to the OUT directory
make test       # make test-crypt, then samples_new/run_tests.py, including the C++ checks
make test-crypt # AES-CBC, RC4 and MD5 test vectors, native and software AES backend
```

`pdfdump.py` prints the view of the Python variant in the same format, and `pdfcompare.py` compares the two file by file (missing objects, differing values and streams, the operator count of the pages and the data of their inline images: `inline=count:bytes:MD5`). The two variants give identical results on 125 of the 127 samples of the repository; the two known differences are intentional: in `nullrun_values.pdf` the Python skips the long `null` run (chapter 4) while the C++ keeps it, and in `xrefstm_corrupt.pdf` the repair mode of the C++ finds the page object that the Python returns as null.

**The own bugs of the C++ port** (all fixed; their commits start with `nitropdf:`, that of `20a`–`20c`, `8b28667`, with `pdfparse3.cpp:`; the samples are the 15–20 files of `samples_new/`, the `cpp` checks of `run_tests.py`):

| Bug | Sample |
|---|---|
| the vector of streams grew during `decode()`, and the reference pointed into freed memory (use after free) | `15a` |
| the depth limit only counted on the way back: 100,000 nested arrays caused a stack overflow | `15b`, `15c` |
| repair mode rewound the arena into which an object had been cached in the meantime | `15d`, `15e` |
| loading recursed without a limit along a chain of object streams | `15f` |
| hybrid xref: a free entry of the table hid the object given by `/XRefStm` | `19a`, `19b` |
| the numbers of the file became integers with a plain cast: for a value larger than an integer this is undefined, and gives a different result on x86 than on ARM (a 41-digit `/Rotate` is 270 or 90 degrees). Now `toInt`: it stops at the limit of the type, 90 everywhere | `20a`–`20c` |

Its other fixes (short stream without `/Length`, inline image, crypt filters) were bugs in the Python variant as well; those are listed in 10.13–10.16 and 10.19. For a new bug it is worth looking at both variants and putting the sample into `samples_new/`: `run_tests.py` runs it on both.

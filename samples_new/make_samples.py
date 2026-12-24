#! /usr/bin/python3
# A samples_new/ konyvtar teszt-pdf-jeinek (ujra)generalasa. Minden file egy-egy javitott hibat (README 10.x)
# vagy egy alap esetet fed le; az elvart eredmenyeket a run_tests.py ellenorzi.
# Hasznalat: python3 make_samples.py   (a sajat konyvtaraba ir)

import os

HERE=os.path.dirname(os.path.abspath(__file__))

# egy pdf osszeallitasa helyes xref tablaval. objs: [(oid, torzs), ...]  (a torzs az "N 0 obj" es "endobj" kozti resz)
def build(objs,root=1,version=b'1.4',startxref_value=None,eof=True,header_tail=b'',comment=b'%\xe2\xe3\xcf\xd3',eol=b'\n'):
    d=b'%PDF-'+version+header_tail+eol+comment+eol
    offs={}
    for oid,body in objs:
        offs[oid]=len(d)
        d+=b'%d 0 obj'%oid+eol+body+eol+b'endobj'+eol
    xo=len(d)
    size=max(offs)+1
    xeol=b' '+eol if eol==b'\n' else eol     # az xref bejegyzes 20 byte: "n \n" ill. "n\r\n"
    d+=b'xref'+eol+b'0 %d'%size+eol+b'0000000000 65535 f'+xeol
    for oid in range(1,size):
        d+=(b'%010d 00000 n'%offs[oid] if oid in offs else b'0000000000 65535 f')+xeol
    d+=b'trailer'+eol+b'<</Size %d/Root %d 0 R>>'%(size,root)+eol+b'startxref'+eol
    d+=(b'%d'%xo if startxref_value is None else startxref_value)+eol
    if eof: d+=b'%%EOF'+eol
    return d,offs,xo

def stream(dct,data):
    return dct[:-2]+b'/Length %d>>stream\n'%len(data)+data+b'\nendstream'

BASE=[(1,b'<</Type/Catalog/Pages 2 0 R>>'),(2,b'<</Type/Pages/Kids[3 0 R]/Count 1>>'),(3,b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>')]

def write(name,d):
    with open(os.path.join(HERE,name),'wb') as f: f.write(d)
    print("%-45s %6d bytes"%(name,len(d)))

# 00: hibatlan minimalis pdf (alap eset: 0 hiba)
clean,_,_=build(BASE)
write('00_clean_minimal.pdf',clean)

# 01: object stream, amelynek utolso obj-a egy szam, es az adat pont ott vegzodik (nincs zaro whitespace).
#     A lexer hibaja miatt 612 helyett 61 lett. (README 10.1)
hdr=b'5 0 6 8 '   # 8 byte: oid/offset parok
data=hdr+b'<</A 1>>612'
d,_,_=build(BASE+[(4,stream(b'<</Type/ObjStm/N 2/First %d>>'%len(hdr),data))])
write('01_objstm_last_token.pdf',d)

# 02: a startxref utan nincs ertek, rogton %%EOF (README 10.2)
d,_,_=build(BASE,startxref_value=b'')
write('02_startxref_no_value.pdf',d)

# 03: tomoritetlen csatolmany (egy teljes pdf, benne 'endstream'), hivatkozott /Length-el (README 10.3)
inner,_,_=build(BASE+[(4,stream(b'<</Foo/Bar>>',b'BT /F1 12 Tf (endstream inside) Tj ET'))])
d,_,_=build(BASE+[
    (4,stream(b'<</Type/EmbeddedFile/Subtype/application#2Fpdf>>',inner).replace(b'/Length %d>>'%len(inner),b'/Length 6 0 R>>')),
    (5,b'<</Type/Filespec/F(inner.pdf)/UF(inner.pdf)/EF<</F 4 0 R/UF 4 0 R>>>>'),
    (6,b'%d'%len(inner))])
write('03_indirect_length_embedded_pdf.pdf',d)

# 04a/04b: ket csatolmany; a Filespec-ek a streamek elott, ill. utan (README 10.4)
fs=[(6,b'<</Type/Filespec/F(alpha.txt)/EF<</F 4 0 R>>>>'),(7,b'<</Type/Filespec/UF(beta.txt)/EF<</UF 5 0 R>>>>')]
st=[(4,stream(b'<</Type/EmbeddedFile>>',b'AAAAA')),(5,stream(b'<</Type/EmbeddedFile>>',b'BBBBB'))]
d,_,_=build(BASE+fs+st); write('04a_attachments_filespec_first.pdf',d)
d,_,_=build(BASE+st+fs); write('04b_attachments_stream_first.pdf',d)
# 04c: az /EF hivatkozas (kulon obj-ban a << /F 4 0 R >> dict), a Filespec-ek a streamek utan, az EF dict-ek legvegen
fsr=[(6,b'<</Type/Filespec/F(alpha.txt)/EF 8 0 R>>'),(7,b'<</Type/Filespec/UF(beta.txt)/EF 9 0 R>>'),(8,b'<</F 4 0 R>>'),(9,b'<</UF 5 0 R/F 5 0 R>>')]
d,_,_=build(BASE+st+fsr); write('04c_attachments_indirect_ef.pdf',d)

# 05: elso szekcio ASCII xref-fel, majd incremental update xref stream-mel es rossz startxref-fel:
#     az egyetlen ASCII "xref" szo a korabbi "startxref"-ben van (README 10.5)
first,offs,xo1=build(BASE)
d=first
o4=len(d)
d+=b'4 0 obj\n<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Rotate 90>>\nendobj\n'
o5=len(d)
rows=b''.join(bytes([1])+off.to_bytes(2,'big')+b'\0' for off in (0,offs[1],offs[2],offs[3],o4,o5))
d+=b'5 0 obj\n'+stream(b'<</Type/XRef/W[1 2 1]/Size 6/Root 1 0 R/Prev %d>>'%xo1,rows)+b'\nendobj\n'
d+=b'startxref\n99999\n%%EOF\n'
write('05_bad_startxref_xrefstream_prev_section.pdf',d)

# 06: szemet a %PDF header elott, az offsetek a headerhez relativak (README 10.6)
write('06_junk_before_header.pdf',b'JUNKJUNK'+clean)

# 07: validate mod, rossz xref offsetek (2/4 bejegyzes 3 byte-tal eltolva), a JS az egyik rossz offsetu obj-ban:
#     a walk_xref-nek az obj_starts-bol kell megtalalnia (README 10.7)
objs=[(1,b'<</Type/Catalog/Pages 2 0 R/OpenAction 4 0 R>>'),(2,b'<</Type/Pages/Kids[3 0 R]/Count 1>>'),
      (3,b'<</Type/Page/Parent 2 0 R>>'),(4,b'<</S/JavaScript/JS(app.alert\\(1\\))>>')]
d,offs,xo=build(objs)
for oid in (3,4):
    d=d.replace(b'%010d 00000 n \n'%offs[oid],b'%010d 00000 n \n'%(offs[oid]+3))
write('07_validate_bad_xref_offsets.pdf',d)

# egyszeru LZW kodolo (a dekoder tesztjehez). early: /EarlyChange; eod=False: a zaro kod kihagyasa (egyes irok igy tesznek)
def lzw_encode(data,early=1,eod=True):
    table={bytes([i]):i for i in range(256)}
    nxt=258; bits=9
    codes=[(256,9)]
    w=b''
    for c in data:
        wc=w+bytes([c])
        if wc in table: w=wc; continue
        codes.append((table[w],bits))
        table[wc]=nxt; nxt+=1
        if nxt+early>(1<<bits) and bits<12: bits+=1
        w=bytes([c])
    if w: codes.append((table[w],bits))
    if eod: codes.append((257,bits))
    acc=n=0; out=bytearray()
    for code,b in codes:
        acc=(acc<<b)|code; n+=b
        while n>=8: out.append((acc>>(n-8))&0xFF); n-=8
    if n: out.append((acc<<(8-n))&0xFF)
    return bytes(out)

# 08: LZW /EarlyChange 0 zaro kod nelkul (obj 4), es alap EarlyChange 1 zaro koddal (obj 5): mindketto teljes,
#     obj 8: zaro kod nelkul, bizonytalan hosszal -> hiba (README 10.9). Az adat eleg hosszu, hogy a 9->10->11 bites szelessegvaltas is megtortenjen.
import random
random.seed(8)
payload=bytes(random.randrange(256) for _ in range(3000))
assert lzw_encode(payload,0,False)!=lzw_encode(payload,1,True)
d,_,_=build(BASE+[
    (4,stream(b'<</Type/EmbeddedFile/Filter/LZWDecode/DecodeParms<</EarlyChange 0>>>>',lzw_encode(payload,0,False))),
    (5,stream(b'<</Type/EmbeddedFile/Filter/LZWDecode>>',lzw_encode(payload,1,True))),
    (6,b'<</Type/Filespec/F(early0_noeod.bin)/EF<</F 4 0 R>>>>'),
    (7,b'<</Type/Filespec/F(early1_eod.bin)/EF<</F 5 0 R>>>>'),
    # zaro kod nelkul ES feloldhatatlan /Length (99 0 R): a stream vege bizonytalan -> a hianyzo EOD itt hiba
    (8,stream(b'<</Type/EmbeddedFile/Filter/LZWDecode>>',lzw_encode(payload,1,False)).replace(b'/Length %d>>'%len(lzw_encode(payload,1,False)),b'/Length 99 0 R>>')),
    (9,b'<</Type/Filespec/F(noeod_uncertain.bin)/EF<</F 8 0 R>>>>')])
write('08_lzw_earlychange0_no_eod.pdf',d)
with open(os.path.join(HERE,'08_payload.bin'),'wb') as f: f.write(payload)

# 09: object stream, amelynek fejlece nem offset szerinti sorrendben sorolja a parokat (6-os obj elobb, pedig az adatban
#     a 5-os az elso). Az obj hatarait a rendezett offsetekbol kell szamolni (README 10.10). Mindket obj /Type/Page.
o5=b'<</Type/Page/Parent 2 0 R/A 1>>  '; o6=b'<</Type/Page/Parent 2 0 R/B 2>>'
hdr=b'6 %d 5 0 '%len(o5)
d,_,_=build(BASE+[(4,stream(b'<</Type/ObjStm/N 2/First %d>>'%len(hdr),hdr+o5+o6))])
write('09_objstm_unsorted_header.pdf',d)

# 10: a %PDF header az elso 1024 byte-on tul (2000 byte szemet elotte), es a header sorban a verzio utan szoveg
#     ("%PDF-1.4 www.example.com", van ilyen iro). A header-sor feldolgozasanak korlatja a headerhez relativ kell
#     legyen, kulonben binheader=False es hamis "INVALID object type" hiba (README 10.11).
d,_,_=build(BASE,header_tail=b' www.example.com')
write('10_deep_header_text_after_version.pdf',b'J'*2000+d)

# 11c: negativ teszt az eol_repair-hez (a pozitiv tesztek a review-bol a samples/lf_text_ok.pdf es lf_text_crlf.pdf):
#     csak-LF, szoveges (binaris komment nelkuli) pdf, a startxref mas okbol rossz (+3 byte). Nem szabad
#     "visszaalakitani" (a visszaalakitott adatban a startxref nem mutatna xref-re), a szokasos
#     "invalid startxref offset" hiba marad, az xref-et a tartalek megtalalja.
d,offs,xo=build(BASE,comment=b'%comment')
d=d.replace(b'startxref\n%d\n'%xo,b'startxref\n%d\n'%(xo+3))
write('11c_lf_text_bad_startxref.pdf',d)

# 11d: CRLF sorvegu szoveges pdf, CRLF -> LF serulessel, es elotte CRLF-es levelezo fejlec (szemet). Az eol_repair csak a
#     %PDF headertol nezi a sorvegeket, igy a szemet eltero sorvegei nem zavarjak: visszaalakitja, TRANSFER + JUNK marad.
#     (Az egesz file-t nezve kevert sorvegek lennenek, es nem javitana.)
d,_,_=build(BASE,comment=b'%comment',eol=b'\r\n')
junk=b'Content-Type: application/pdf\r\nContent-Transfer-Encoding: 8bit\r\n\r\n'
write('11d_crlf_junk_lf_damaged_body.pdf',junk+d.replace(b'\r\n',b'\n'))

# 11e: CRLF sorvegu szoveges pdf CRLF -> LF serulessel, es a %%EOF utan binaris farok (nulla padding + szemet). Az
#     eol_repair csak a headertol az utolso startxref %%EOF-jaig vizsgal es javit, a farok nem szamit binarisnak es
#     valtozatlan marad: visszaalakitja, TRANSFER + a padding/szemet kiirasa marad.
d,_,_=build(BASE,comment=b'%comment',eol=b'\r\n')
write('11e_lf_damaged_body_binary_tail.pdf',d.replace(b'\r\n',b'\n')+b'\x00'*100+bytes(range(1,32))+b'\x00'*100)

# 11f: mint a 11e, de a %%EOF hianyzik, es rogton a startxref erteke utan jon a nulla padding: a vizsgalt resz a
#     startxref soraig tart, a javitas megtortenik, a "missing EOF" hiba (5) jogosan marad.
d,_,_=build(BASE,comment=b'%comment',eol=b'\r\n',eof=False)
write('11f_lf_damaged_body_no_eof_zero_tail.pdf',d.replace(b'\r\n',b'\n')+b'\x00'*200)

# 12a-12g: titkositott pdf-ek (README 6.1, 10.12). NEM a build()-del, hanem pypdf-fel generalva (ha van): ures felhasznaloi
#     jelszo + "owner" tulajdonosi jelszo, RC4-40 / RC4-128 / AES-128 / AES-256 R5 / AES-256 R6, es egy felhasznaloi
#     jelszavas (12f, "secret": nem fejtheto vissza). Veletlen IV/so miatt csak akkor generalodnak, ha hianyoznak. 12g: a 12c, a felso szintu /Length nelkul (V4 AESV2: a kulcs akkor
#     is 16 byte). Tartalom: JS OpenAction, URI link, payload.bin csatolmany.
try:
    import warnings; warnings.simplefilter('ignore')
    from pypdf import PdfWriter
    from pypdf.annotations import Link
    JS='app.alert("pypdf js");'; ATT=b'ATTACHMENT-DATA-'*4; URL='http://pypdf.example/u'
    def make_enc(name,alg,user=''):
        if os.path.exists(os.path.join(HERE,name)): return   # (veletlen IV / so: a meglevo file-t nem irjuk felul)
        w=PdfWriter(); w.add_blank_page(width=200,height=200)
        w.add_js(JS); w.add_attachment('payload.bin',ATT)
        w.add_annotation(page_number=0,annotation=Link(rect=(10,10,100,100),url=URL))
        w.encrypt(user_password=user,owner_password='owner',algorithm=alg)
        with open(os.path.join(HERE,name),'wb') as f: w.write(f)
        print("%-45s %6d bytes (pypdf)"%(name,os.path.getsize(os.path.join(HERE,name))))
    for alg,name in (('RC4-40','12a_enc_rc4_40.pdf'),('RC4-128','12b_enc_rc4_128.pdf'),('AES-128','12c_enc_aes128.pdf'),('AES-256-R5','12d_enc_aes256_r5.pdf'),('AES-256','12e_enc_aes256_r6.pdf')):
        make_enc(name,alg)
    make_enc('12f_enc_userpw.pdf','AES-128',user='secret')
    if not os.path.exists(os.path.join(HERE,'12g_enc_aes128_no_length.pdf')):
        d=open(os.path.join(HERE,'12c_enc_aes128.pdf'),'rb').read()
        i=d.index(b'/Length 128')
        write('12g_enc_aes128_no_length.pdf',d[:i]+b' '*11+d[i+11:])   # (ugyanannyi szokoz: az offsetek nem valtoznak)
except ImportError:
    print("(pypdf nincs: a 12a-12g titkositott mintak nem generalodnak ujra, a meglevok maradnak)")

# 13: szoveges oldaltartalom az objektum-eleres / content_ops tesztjehez (README 4.4): Tj, TJ tomb, inline kep, amelynek
#     adataban '(' van. 13a nyers, 13b Flate; 13c a 13b pypdf-fel AES-128-cal titkositva (csak ha hianyzik).
import zlib
TEXTCS=b'BT /F1 12 Tf 20 100 Td (Hello) Tj [(Wor) -30 (ld)] TJ ET\nq BI /W 1 /H 1 /CS /G /BPC 8 ID \x28 EI Q\n'
TEXTBASE=[(1,b'<</Type/Catalog/Pages 2 0 R>>'),(2,b'<</Type/Pages/Kids[3 0 R]/Count 1>>'),
    (3,b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Resources<</Font<</F1 5 0 R>>>>/Contents 4 0 R>>'),
    (5,b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>')]
d,_,_=build(TEXTBASE+[(4,stream(b'<<>>',TEXTCS))]); write('13a_text_content_raw.pdf',d)
d,_,_=build(TEXTBASE+[(4,stream(b'<</Filter/FlateDecode>>',zlib.compress(TEXTCS)))]); write('13b_text_content_flate.pdf',d)
try:
    from pypdf import PdfReader, PdfWriter
    if not os.path.exists(os.path.join(HERE,'13c_text_content_aes128.pdf')):
        w=PdfWriter(clone_from=PdfReader(os.path.join(HERE,'13b_text_content_flate.pdf')))
        w.encrypt(user_password='',owner_password='owner',algorithm='AES-128')
        with open(os.path.join(HERE,'13c_text_content_aes128.pdf'),'wb') as f: w.write(f)
        print("13c_text_content_aes128.pdf (pypdf)")
except ImportError:
    pass

# 14: a pdf2str (szovegkinyeres) robusztussagi mintai (README 4.5):
#  14a: a Tf operandusa nem nev, hanem tomb ("[1 2] 12 Tf"): a fonts.get(lista) TypeError-t dobott, a parse_pdf_text elszallt
#  14b: a Do operandusa dict ("<</a 1>> Do"), es van /XObject eroforras: ugyanaz az xo.get-nel
#  14c: /ToUnicode CMap, amelyben egy bfchar (<41> -> 'H') utan egy tulcsordulo bfrange all (<f0> <ff> <fa>: egybyte-os
#       cel, a 0xfa+15 nem fer el): az OverflowError miatt az egesz CMap elveszett, az 'A' nem lett 'H'
#  Elvart: 14a/14b: nincs kivetel, a szoveg tartalmazza az "ok"-t; 14c: a szoveg "H".
TEXTPAGE=lambda extra: [(1,b'<</Type/Catalog/Pages 2 0 R>>'),(2,b'<</Type/Pages/Kids[3 0 R]/Count 1>>'),
    (3,b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Resources<</Font<</F1 5 0 R>>'+extra+b'>>/Contents 4 0 R>>')]
d,_,_=build(TEXTPAGE(b'')+[(4,stream(b'<<>>',b'BT [1 2] 12 Tf (bad) Tj ET BT /F1 12 Tf (ok) Tj ET')),
    (5,b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>')])
write('14a_pdf2str_tf_array_operand.pdf',d)
d,_,_=build(TEXTPAGE(b'/XObject<</X1 6 0 R>>')+[(4,stream(b'<<>>',b'q <</a 1>> Do Q BT /F1 12 Tf (ok) Tj ET')),
    (5,b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>'),
    (6,stream(b'<</Type/XObject/Subtype/Form/BBox[0 0 10 10]>>',b'0 0 1 1 re f'))])
write('14b_pdf2str_do_dict_operand.pdf',d)
cmap=(b'/CIDInit /ProcSet findresource begin begincmap /CMapName /T def\n'
      b'1 begincodespacerange <00> <ff> endcodespacerange\n'
      b'1 beginbfchar <41> <0048> endbfchar\n'
      b'1 beginbfrange <f0> <ff> <fa> endbfrange\n'
      b'endcmap CMapName currentdict /CMap defineresource pop end end\n')
d,_,_=build(TEXTPAGE(b'')+[(4,stream(b'<<>>',b'BT /F1 12 Tf (A) Tj ET')),
    (5,b'<</Type/Font/Subtype/Type1/BaseFont/Helvetica/ToUnicode 6 0 R>>'),(6,stream(b'<<>>',cmap))])
write('14c_pdf2str_bfrange_overflow.pdf',d)

# 15: a nitropdf (a pdfparse3 C++ atirata, jpeg-nitro) 2026-11-09-i review-janak memoriahiba-mintai. A pdfparse3-ban ezek
#     nem hibak (nincs mely rekurzio, nincs kezi memoriakezeles): itt azt rogzitjuk, hogy kivetel es elakadas nelkul,
#     a vart eredmennyel olvassa oket. A C++ valtozat javitas elott mindegyiken elszallt (ASan-nal latszik mind).
#  15a: egy stream /Filter-e egy masik STREAM obj-ra hivatkozik (es az megint egy masikra...): a C++-ban a streamek
#       vektora a decode() kozben nott, a hivatkozas felszabaditott memoriaba mutatott (use after free)
#  15b: 100 000 egymasba agyazott tomb egy obj-ban; 15c: ugyanez egy content streamben (300 000 '['): a C++ ertek-
#       olvasoja korlat nelkul rekurzalt (verem-tulcsordulas); a melysegkorlat (64) alatti resz null
#  15d/15e: javito mod (az xref stream /Prev-je sehova sem mutat), egy stream /Length-e olyan obj-ra hivatkozik, amit az
#       xref object stream tagjakent ad meg, a file-ban viszont kozvetlen obj (a katalogus): a C++-ban a scan kozben
#       betoltott es cache-elt obj memoriajat a scan visszatekerte (15d: 70 KB-os string, a blokk felszabadult;
#       15e: kicsi, a kovetkezo obj-ek felulirtak: a katalogus helyen szemet)
#  15f: 3000 object stream, mindegyik /Filter-e a kovetkezoben levo obj-ra hivatkozik: a C++ betoltoje lancban
#       rekurzalt (verem-tulcsordulas 512 KB-os szalvermen). A pdfparse3-ban a refval() itt negyzetes ideju volt
#       (minden hivatkozasnal vegigment az obj_starts-on), l. run_tests 15f.
import struct
PAGEC=[(1,b'<</Type/Catalog/Pages 2 0 R>>'),(2,b'<</Type/Pages/Kids[3 0 R]/Count 1>>'),
       (3,b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 50 50]/Contents 4 0 R>>')]
d,_,_=build(PAGEC+[(4,stream(b'<</Filter 5 0 R>>',b'q Q\n'))]+
            [(k,stream(b'<</Filter %d 0 R>>'%(k+1) if k<12 else b'<<>>',b'x')) for k in range(5,13)])
write('15a_filter_ref_to_stream.pdf',d)
d,_,_=build(PAGEC+[(4,stream(b'<<>>',b'q Q\n')),(5,b'['*100000+b']'*100000)])
write('15b_nested_arrays_100000.pdf',d)
d,_,_=build(PAGEC+[(4,stream(b'<<>>',b'['*300000+b' TJ\n'))])
write('15c_nested_arrays_content.pdf',d)

# xref stream-es file kezzel: objs [(oid, torzs)], az xref stream sajat oid-ja xo; rows(offs, x) adja a sorokat (W [1 4 2])
def build_xs(objs,xo,size,rows,extra=b''):
    d=b'%PDF-1.7\n%\xe2\xe3\xcf\xd3\n'
    offs={}
    for oid,body in objs:
        offs[oid]=len(d)
        d+=b'%d 0 obj\n'%oid+body+b'\nendobj\n'
    x=len(d)
    r=rows(offs,x)
    d+=b'%d 0 obj\n'%xo+b'<</Type/XRef/Size %d/W[1 4 2]%s/Length %d>>\nstream\n'%(size,extra,len(r))+r+b'\nendstream\nendobj\n'
    return d+b'startxref\n%d\n%%%%EOF\n'%x

def scan_arena(big):
    objs=[(5,b'<</Type/Catalog/Pages 2 0 R/Big('+b'A'*big+b')>>'),   # a file-ban kozvetlen obj; az xref szerint a #6 objstm tagja
          (4,b'<</Length 5 0 R>>\nstream\nq Q\n\nendstream'),(2,PAGEC[1][1]),(3,PAGEC[2][1])]
    objs+=[(k,b'<</Filler('+b'%04d'%k*40+b')/K[1 2 3 4 5 6 7 8]>>') for k in range(8,40)]
    def rows(offs,x):
        return b''.join(struct.pack('>BIH',2,6,0) if k==5 else struct.pack('>BIH',1,x,0) if k==7 else
                        struct.pack('>BIH',1,offs[k],0) if k in offs else struct.pack('>BIH',0,0,65535 if k==0 else 0) for k in range(8))
    return build_xs(objs,7,8,rows,b'/Root 5 0 R/Prev 99999999')
write('15d_repair_length_ref_objstm_big.pdf',scan_arena(70000))
write('15e_repair_length_ref_objstm_small.pdf',scan_arena(8))

def objstm_chain(n):
    objs=[(1,PAGEC[0][1]),(2,PAGEC[1][1]),(3,b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 50 50]>>')]
    for k in range(n):   # a 10+k objstm tagja a 10+n+k obj ("null"); a /Filter-e a 10+n+k+1-re hivatkozik (a kovetkezoben)
        head=b'%d 0 '%(10+n+k)
        data=head+b'null'
        filt=b'/Filter %d 0 R'%(10+n+k+1) if k+1<n else b''
        objs.append((10+k,b'<</Type/ObjStm/N 1/First %d%s/Length %d>>\nstream\n'%(len(head),filt,len(data))+data+b'\nendstream'))
    size=10+2*n+1
    def rows(offs,x):
        return b''.join(struct.pack('>BIH',1,offs[k],0) if k in offs else struct.pack('>BIH',2,k-n,0) if 10+n<=k<10+2*n else
                        struct.pack('>BIH',1,x,0) if k==size-1 else struct.pack('>BIH',0,0,0) for k in range(size))
    return build_xs(objs,size-1,size,rows,b'/Root 1 0 R')
write('15f_objstm_filter_chain_3000.pdf',objstm_chain(3000))

# 16: /Length nelkuli, legfeljebb 3 byte-os stream (a nitropdf review-bol): az adat az endstream-ig tart. A 3 byte-os
#     turest (kicsit rovid /Length) a /Length nelkuli stream is megkapta, igy az adata elveszett (ures stream lett).
d,_,_=build(PAGEC+[(4,b'<<>>stream\nx\nendstream')])
write('16a_stream_no_length_short.pdf',d)

# 17, 18: crypt filter mintak a nitropdf review-bol (kesz file-ok, nem generaljuk ujra: a samples/encrypted_aes.pdf
#     /Encrypt dict-jebol keszultek, az 1-es obj egy "q Q\n" tartalmu stream):
#  17a: /StmF /StdCF, de a filter /CFM-je /None: a stream nincs titkositva (RC4-gyel "visszafejtve" szemet lett)
#  18a-18h: /StmF es /StrF /Identity, a stream sajat /Crypt filtere kert nevvel egy crypt filtert (/DecodeParms /Name):
#       a: AESV2; b: a kulcshossz csak a filter /Length-eben (a felso szintu hianyzik); c: nem /StdCF nevu filter;
#       d: a filter /Length-e bitben; e: a streamnek nincs /Length-e; f, g, h: RC4 (V2) 128 es 40 bites kulccsal, ill.
#       /Length nelkul (40 bit). Eddig ezeket visszafejtes nelkul hagytuk.
#  19a, 19b: hibrid xref (kesz file-ok, szinten a review-bol): a 3-as obj egy object streamben van, az xref tablaban
#       szabad ("f"), a tabla /XRefStm-je adja meg. 19a: a rejtett obj megvan (a C++ atiratban null lett: a tabla szabad
#       bejegyzese nyert); 19b: egy ujabb szekcio (incremental update) felulirja, az az ervenyes.

# 20: egesznel nagyobb szamok ott, ahol a C++ atirat egessze alakit (a nitropdf fuzz-probajabol): a sima cast ott
#     definialatlan, es x86-on mast ad, mint ARM-on. a: /Rotate 41 jeggyel (most mindenhol 90: a legnagyobb int / 90 % 4);
#     b: xref stream /Index-eben; c: az /Encrypt /V, /R, /P erteke.
BIG=b'1'+b'0'*40
d,_,_=build(BASE[:2]+[(3,b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Rotate '+BIG+b'>>')])
write('20a_rotate_beyond_int.pdf',d)
def rows20(offs,x):
    return b''.join(struct.pack('>BIH',1,offs[k],0) if k in offs else struct.pack('>BIH',1,x,0) if k==4 else struct.pack('>BIH',0,0,0) for k in range(5))+struct.pack('>BIH',1,0,0)
write('20b_xrefstm_index_beyond_int.pdf',build_xs(BASE,4,5,rows20,b'/Root 1 0 R/Index[0 5 '+BIG+b' 1]'))
d,_,_=build(BASE+[(4,b'<</Filter/Standard/V '+BIG+b'/R '+BIG+b'/P -'+BIG+b'/O('+b'o'*32+b')/U('+b'u'*32+b')>>')])
write('20c_encrypt_v_beyond_int.pdf',d.replace(b'/Root 1 0 R>>',b'/Root 1 0 R/Encrypt 4 0 R>>'))


# 21: inline kep, amelynek az ID-je utan CR LF all (a FastReport igy irja a szamlak logoit: /F [/DCT], az adat egy JPEG).
#     A ket byte egyutt egy sorveg: az adat az FF D8-cal kezdodik (eddig az LF az elejen maradt, es egy dekoder sem
#     olvasta a kepet).
CRLFCS=b'q 100 0 0 50 20 100 cm\rBI\r/W 4\r/H 2\r/CS /RGB\r/BPC 8\r/F [/DCT]\rID\r\n\xff\xd8\xff\xd9\rEI\rQ\n'
d,_,_=build(TEXTBASE+[(4,stream(b'<<>>',CRLFCS))]); write('21a_inline_jpeg_id_crlf.pdf',d)

# 22: csatolmanyok, amelyeket csak a Filespec /EF-je jelez (README 10.20). 22a: a kulon obj-ban levo Filespec-en nincs /Type,
#     vagy /Type /F, vagy a neve hivatkozas (/UF 10 0 R); 22b: a Filespec beagyazva all (FileAttachment annotacio /FS-e, ill.
#     az /EmbeddedFiles nevfa); 22c: a stream-eken nincs /Type /EmbeddedFile (a stream a Filespec elott es utan, Flate-tel,
#     kozvetlen es hivatkozott /EF, nev nelkuli Filespec): a tartalmuk is kimaradt.
import zlib
EF_=lambda n: b'/EF<</F %d 0 R>>'%n
emb=lambda n,data: (n,stream(b'<</Type/EmbeddedFile>>',data))
d,_,_=build(BASE+[emb(4,b'AAAAA'),emb(5,b'BBBBB'),emb(6,b'CCCCC'),(7,b'<</F(alpha.txt)/UF(alpha.txt)'+EF_(4)+b'>>'),
                  (8,b'<</Type/F/F(beta.txt)'+EF_(5)+b'>>'),(9,b'<</Type/Filespec/UF 10 0 R'+EF_(6)+b'>>'),(10,b'(gamma.txt)')])
write('22a_filespec_no_type.pdf',d)
d,_,_=build([(1,b'<</Type/Catalog/Pages 2 0 R/Names<</EmbeddedFiles<</Names[(b)<</Type/Filespec/F(beta.txt)'+EF_(5)+b'>>]>>>>>>'),BASE[1],
             (3,b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Annots[<</Type/Annot/Subtype/FileAttachment/Rect[10 10 30 30]/FS<</Type/Filespec/F(alpha.txt)'+EF_(4)+b'>>>>]>>'),
             emb(4,b'AAAAA'),emb(5,b'BBBBB')])
write('22b_filespec_inline.pdf',d)
z=zlib.compress(b'BBBBB')
d,_,_=build([BASE[0],BASE[1],(3,b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 10 0 R>>'),(4,stream(b'<<>>',b'AAAAA')),
             (5,b'<</Type/Filespec/F(alpha.txt)'+EF_(4)+b'>>'),(6,b'<</Type/Filespec/F(beta.txt)/EF 7 0 R>>'),(7,b'<</F 8 0 R>>'),
             (8,stream(b'<</Filter/FlateDecode>>',z)),(9,b'<</Type/Filespec'+EF_(11)+b'>>'),(10,stream(b'<<>>',b'q Q')),(11,stream(b'<<>>',b'CCCCC'))])
write('22c_embedded_stream_no_type.pdf',d)

#! /usr/bin/python3
# A samples_new/ teszt-pdf-jeinek ellenorzese az elvart eredmenyekkel (README 10.x javitasok regresszios tesztje),
# plusz nehany kozvetlen egysegteszt a lexerre es a segedfuggvenyekre.
# Hasznalat: python3 samples_new/run_tests.py [-v]      (kilepesi kod: 0 = minden OK)

import sys,os,io,contextlib,random
HERE=os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0,os.path.dirname(HERE))
import pdfparse3 as P

verbose='-v' in sys.argv
fails=0

def check(name,cond,info=""):
    global fails
    if not cond: fails+=1
    if not cond or verbose: print("%s  %s  %s"%("OK  " if cond else "FAIL",name,info))

def load(name): return open(os.path.join(HERE,name),'rb').read()

def run(name,validate=False,debug=False):
    buf=io.StringIO()
    pdf=P.PDFParser(load(name),debug=debug,validate=validate)
    with contextlib.redirect_stdout(buf): pdf.parse()
    return pdf,buf.getvalue()

def msgs(pdf): return [m for w,m in pdf.errors]

# 00: hibatlan pdf
pdf,out=run('00_clean_minimal.pdf')
check('00 no errors',pdf.errors==[],str(pdf.errors))
check('00 pages',pdf.pagecnt==1 and pdf.pagenum==1,"%d/%s"%(pdf.pagecnt,pdf.pagenum))
check('00 xref ok',len(pdf.xref)==3 and not pdf.badxref,str(pdf.xref))

# 01: objstm utolso tokenje (10.1)
pdf,out=run('01_objstm_last_token.pdf',debug=True)
check('01 last token intact',"-> #6: [612]" in out,[l for l in out.splitlines() if 'OBJSTREAM' in l][-1:])
check('01 no errors',pdf.errors==[],str(pdf.errors))

# 02: startxref ertek nelkul (10.2)
pdf,out=run('02_startxref_no_value.pdf')
check('02 targeted error',any(m.startswith('XREF: invalid startxref value') for m in msgs(pdf)),str(msgs(pdf)))
check('02 no exception',not any('exception' in m for m in msgs(pdf)),str(msgs(pdf)))
check('02 xref found by fallback',len(pdf.xref)==3 and not pdf.badxref,str(pdf.xref))
check('02 weight',sum(w for w,m in pdf.errors)<=2,str(pdf.errors))

# 03: hivatkozott /Length, tomoritetlen beagyazott pdf (10.3)
pdf,out=run('03_indirect_length_embedded_pdf.pdf')
inner=[c for c in pdf.content if c[1]=='inner.pdf']
check('03 attachment name',len(inner)==1,str([n for d,n in pdf.content]))
import re
declared=int(re.search(rb'6 0 obj\s*(\d+)\s*endobj',load('03_indirect_length_embedded_pdf.pdf')).group(1))
check('03 attachment complete',inner and len(inner[0][0])==declared and bytes(inner[0][0]).rstrip().endswith(b'%%EOF') and inner[0][0].count(b'endstream')==2,"%d/%d bytes"%(len(inner[0][0]) if inner else 0,declared))
check('03 no errors',pdf.errors==[],str(pdf.errors))

# 04: ket csatolmany, Filespec elobb / utobb (10.4)
for name in ('04a_attachments_filespec_first.pdf','04b_attachments_stream_first.pdf','04c_attachments_indirect_ef.pdf'):
    pdf,out=run(name)
    got=sorted((bytes(d),n) for d,n in pdf.content)
    check(name[:3]+' names',got==[(b'AAAAA','alpha.txt'),(b'BBBBB','beta.txt')],str(got))
    check(name[:3]+' no errors',pdf.errors==[],str(pdf.errors))

# 05: rossz startxref, az egyetlen ASCII "xref" a korabbi "startxref"-ben (10.5)
pdf,out=run('05_bad_startxref_xrefstream_prev_section.pdf')
check('05 no false table error',not any('subsection' in m for m in msgs(pdf)),str(msgs(pdf)))
check('05 invalid offset reported',any(m.startswith('XREF: invalid startxref offset') for m in msgs(pdf)),str(msgs(pdf)))
check('05 objects scanned',sorted(pdf.dom)==[1,2,3,4,5],str(sorted(pdf.dom)))

# 06: szemet a header elott (10.6)
pdf,out=run('06_junk_before_header.pdf')
check('06 base',pdf.base==8,str(pdf.base))
check('06 startxref adjusted',pdf.startxref and pdf.startxref[0]==pdf.find_last_xref(pdf.startxref[1]),str(pdf.startxref))
check('06 only JUNK error',[m[:4] for m in msgs(pdf)]==['JUNK'] and not pdf.badxref,str(msgs(pdf)))

# 07: validate mod, rossz offsetek -> walk_xref az obj_starts-bol (10.7)
pdf,out=run('07_validate_bad_xref_offsets.pdf',validate=True)
check('07 bad entries detected',sorted(pdf.badxref)==[3,4],str(pdf.badxref))
check('07 all objects walked',sorted(pdf.dom)==[1,2,3,4],str(sorted(pdf.dom)))
check('07 js found',[n for d,n in pdf.content]==['pdfstream.js'],str(pdf.content))
check('07 single summary error',msgs(pdf)==['XREF: 2/4 entries point to wrong positions'],str(msgs(pdf)))

# 08: LZW /EarlyChange 0 zaro kod nelkul + alap LZW zaro koddal (10.9)
pdf,out=run('08_lzw_earlychange0_no_eod.pdf')
payload=load('08_payload.bin')
got={n:bytes(d) for d,n in pdf.content}
check('08 early0/no-eod complete',got.get('early0_noeod.bin')==payload,"%s bytes"%len(got.get('early0_noeod.bin',b'')))
check('08 early1/eod complete',got.get('early1_eod.bin')==payload,"%s bytes"%len(got.get('early1_eod.bin',b'')))
check('08 uncertain-length/no-eod content',got.get('noeod_uncertain.bin',b'').startswith(payload),"%s bytes"%len(got.get('noeod_uncertain.bin',b'')))
check('08 only the uncertain one is an error',len(pdf.errors)==1 and pdf.errors[0][1].startswith('STREAM: decoding error in obj #8: LZW: no EOD code and the stream length is uncertain'),str(pdf.errors))
check('08 missing EOD is a note',any('obj #4: LZW: no EOD code' in l for l in out.splitlines()),str([l for l in out.splitlines() if 'LZW' in l]))

# 09: objstm fejlec nem offset-sorrendben (10.10): mindket belso obj megvan, nincs hamis hiba
pdf,out=run('09_objstm_unsorted_header.pdf',debug=True)
check('09 both objects parsed',all(("-> #%d: ['<', b'/Type', b'/Page'"%o) in out for o in (5,6)),str([l[:80] for l in out.splitlines() if 'OBJSTREAM #4' in l]))
check('09 pages counted',pdf.pagecnt==3,str(pdf.pagecnt))
check('09 no errors',pdf.errors==[],str(pdf.errors))

# 10: header 1024 byte-on tul + szoveg a verzio utan (10.11)
pdf,out=run('10_deep_header_text_after_version.pdf')
check('10 deep header detected',pdf.deep_header and pdf.base==2000,"deep=%s base=%s"%(pdf.deep_header,pdf.base))
check('10 binary header comment seen',pdf.binheader==True,str(pdf.binheader))
check('10 only JUNK error',[m[:4] for m in msgs(pdf)]==['JUNK'] and 'bad pdf header' not in out,str(msgs(pdf)))
check('10 pages',pdf.pagecnt==1 and not pdf.badxref,"%d %s"%(pdf.pagecnt,pdf.badxref))

# 11: sorvege-serules visszaalakitasa (eol_repair, a parse_pdf-en keresztul). A pozitiv tesztek a review-bol
#     a samples/ konyvtarban vannak (a masik repoval szinkronban), a negativ a samples_new-ban.
def load_s(name): return open(os.path.join(os.path.dirname(HERE),'samples',name),'rb').read()
def parse_quiet(data):
    with contextlib.redirect_stdout(io.StringIO()): return P.parse_pdf(data)
c,n,e=parse_quiet(load_s('lf_text_ok.pdf'))
check('11a samples/lf_text_ok',n==0 and e==[],str(e))
c,n,e=parse_quiet(load_s('lf_text_crlf.pdf'))
check('11b samples/lf_text_crlf repaired: only TRANSFER',n==5 and len(e)==1 and 'text only file, 37 line endings reverted' in e[0][1] and e[0][1].startswith('TRANSFER: LF -> CRLF'),str(e))
c,n,e=parse_quiet(load('11c_lf_text_bad_startxref.pdf'))
check('11c not repaired',not any(m.startswith('TRANSFER') for w,m in e) and len(e)==1 and e[0][1].startswith('XREF: invalid'),str(e))   # a rossz startxref hibaja marad, az xref-et a tartalek megtalalja
c,n,e=parse_quiet(load('11d_crlf_junk_lf_damaged_body.pdf'))
check('11d CRLF junk + LF-damaged body repaired',[m[:8] for w,m in e]==['TRANSFER','JUNK: 66'] and 'CRLF -> LF' in e[0][1] and 'reverted' in e[0][1],str(e))
c,n,e=parse_quiet(load('11e_lf_damaged_body_binary_tail.pdf'))
check('11e binary tail after EOF ignored, body repaired',len(e)==1 and e[0][1].startswith('TRANSFER: CRLF -> LF') and 'reverted' in e[0][1],str(e))
c,n,e=parse_quiet(load('11f_lf_damaged_body_no_eof_zero_tail.pdf'))
check('11f no EOF + zero tail: repaired, missing EOF stays',[m[:8] for w,m in e]==['TRANSFER','XREF: mi'] and e[0][1].startswith('TRANSFER: CRLF -> LF') and n==9,str(e))   # (a figyelmeztetesek osszege legfeljebb WARN_MAX)
# 12: URI action-ok (samples/uri_js.pdf: javascript: URI-k kulon, a tobbi URL egy listaban; Launch beagyazott Filespec-kel)
c,n,e=parse_quiet(load_s('uri_js.pdf'))
got=sorted((nm,bytes(dd)) for dd,nm in c)
check('12 uri_js content',n==0 and got==[('pdfstream.launch',b'/F javascript:void(0)'),('pdfstream.uri.js',b'app.alert(1)'),('pdfstream.uri.js',b"var x=window.open('/a')"),('pdfstream.urls',b'http://example.org/a\n')],str(got))
# 13: TNEF (winmail.dat) kontener: a pdf a csatolmany-attributumban, a kontener tobbi resze nem szemet a %%EOF utan
c,n,e=parse_quiet(load_s('tnef_container.pdf'))
check('13 tnef container',n==10 and len(e)==1 and 'TNEF container' in e[0][1] and 'header beyond' in e[0][1] and sorted(nm for dd,nm in c)==['evil.exe','pdfstream.js','pdfstream.urls'],"%s %s"%(str(e),[nm for dd,nm in c]))
# 12: titkositott pdf-ek ures felhasznaloi jelszoval (pypdf): a JS, az URL es a csatolmany visszafejtve, 0 hiba
JS=b'app.alert("pypdf js");'; ATT=b'ATTACHMENT-DATA-'*4; URL=b'http://pypdf.example/u\n'
for name,desc in (('12a_enc_rc4_40.pdf','V1 R2 RC4 40 bit'),('12b_enc_rc4_128.pdf','V2 R3 RC4 128 bit'),('12c_enc_aes128.pdf','V4 R4 AES 128 bit'),
                  ('12d_enc_aes256_r5.pdf','V5 R5 AES 256 bit'),('12e_enc_aes256_r6.pdf','V5 R6 AES 256 bit'),('12g_enc_aes128_no_length.pdf','V4 R4 AES 128 bit')):
    buf=io.StringIO()
    with contextlib.redirect_stdout(buf): c,n,e=P.parse_pdf(load(name))
    got={nm:bytes(d) for d,nm in c}
    check(name[:3]+' decrypted content',n==0 and got.get('pdfstream.js')==JS and got.get('payload.bin')==ATT and got.get('pdfstream.urls')==URL,str([(nm,len(d)) for d,nm in c])+str(e))
    check(name[:3]+' crypt message',('CRYPT: %s, empty user password: decrypting'%desc) in buf.getvalue(),str([l for l in buf.getvalue().splitlines() if l.startswith('CRYPT')]))
buf=io.StringIO()
with contextlib.redirect_stdout(buf): c,n,e=P.parse_pdf(load('12f_enc_userpw.pdf'))
check('12f user password: not decrypted, no plaintext',n==0 and 'user password needed' in buf.getvalue() and not any(JS in bytes(d) or ATT in bytes(d) for d,nm in c),str([(nm,len(d)) for d,nm in c]))
# 13: objektum-eleres a feldolgozas utan (get_obj, deref, objs_tree) es content_ops: katalogus -> oldal -> content stream
#     (nyers / Flate / AES-128 titkositott) -> Tj/TJ szoveg, inline kep '(' adattal, font hivatkozas
def pstr(x): return x.get() if isinstance(x,P.PDFString) else b''
for name in ('13a_text_content_raw.pdf','13b_text_content_flate.pdf','13c_text_content_aes128.pdf'):
    pdf,out=run(name)
    try:
        cat=pdf.deref(('R',pdf.root)); page=pdf.deref(pdf.deref(cat[b'/Pages'])[b'/Kids'][0])
        top,st=pdf.get_obj(page[b'/Contents'][1])
        with contextlib.redirect_stdout(io.StringIO()): ops=list(P.content_ops(bytes(st.decode())))
        text=[pstr(a[0]) if op==b'Tj' else b''.join(pstr(x) for x in a[0]) for op,a in ops if op in (b'Tj',b'TJ')]
        img=[a[1] for op,a in ops if op==b'BI']
        font=pdf.deref(pdf.deref(page[b'/Resources'])[b'/Font'][b'/F1']).get(b'/BaseFont')
        res=(text,img,font,len(ops),pdf.errors)
    except Exception as ex:
        res=repr(ex)
    check(name[:3]+' text via get_obj/content_ops',res==([b'Hello',b'World'],[b'('],b'/Helvetica',9,[]),str(res))
# objs_tree / num / content_ops egysegtesztek
s=b'<</A 1/B [1 2 0 R (x)]/C <</D /N>>/F>>'
objs=P.parse_pdf_obj(s,0,len(s),err=lambda m,n=1:None)[1]
v,i=P.objs_tree(objs,0)
check('objs_tree nested',i==len(objs) and v[b'/A']==1 and v[b'/B'][1]==('R',2) and pstr(v[b'/B'][2])==b'x' and v[b'/C']=={b'/D':b'/N'} and v[b'/F'] is None,str(v))
check('num',(P.num(b'14.4'),P.num(b'-.5'),P.num(7),P.num(b'x',-1))==(14.4,-0.5,7,-1))
ops=list(P.content_ops(b'/Span <</MCID 3>> BDC (a(b)c) Tj BI /W 3 /L 3 ID EI  EI (unterminated\n1 0 0 RG\n'))
check('content_ops BDC/nested string/inline image with /L/unterminated string',[op for op,a in ops]==[b'BDC',b'Tj',b'BI',b'RG'] and ops[0][1][1]=={b'/MCID':3} and pstr(ops[1][1][0])==b'a(b)c' and ops[2][1][1]==b'EI ' and pstr(ops[3][1][0])==b'unterminated' and ops[3][1][1:]==[1,0,0],str(ops))   # (a lezaratlan string a sor vegen zarul, es operandus lesz)
# inline kep: a szuretlen kep vege a mereteibol (a pixelek kozti " EI " nem zarja le), szurt kepnel az EI keresese marad
def bi(s):
    with contextlib.redirect_stdout(io.StringIO()): return [(op,bytes(a[1]) if op==b'BI' else len(a)) for op,a in P.content_ops(s)]
check('content_ops inline image: " EI " among the pixels of an unfiltered image',bi(b'BI /W 7 /H 1 /BPC 8 /CS /G ID x EI y! EI Q')==[(b'BI',b'x EI y!'),(b'Q',0)],str(bi(b'BI /W 7 /H 1 /BPC 8 /CS /G ID x EI y! EI Q')))
check('content_ops inline image: one pixel after ID CR LF',bi(b'BI /W 1 /H 1 /BPC 8 /CS /G ID\r\n EI Q')==[(b'BI',b'\n'),(b'Q',0)],str(bi(b'BI /W 1 /H 1 /BPC 8 /CS /G ID\r\n EI Q')))
# az ID utani CR LF egy sorveg (10.19), kiveve ha a szuretlen kep merete szerint az LF az elso pixel (a fenti teszt)
check('content_ops inline image: filtered data after ID CR LF',bi(b'BI /W 1 /H 1 /BPC 8 /CS /G /F /AHx ID\r\n41> EI Q')==[(b'BI',b'41>'),(b'Q',0)],str(bi(b'BI /W 1 /H 1 /BPC 8 /CS /G /F /AHx ID\r\n41> EI Q')))
check('content_ops inline image: unfiltered, its size fits after ID CR LF',bi(b'BI /W 1 /H 1 /BPC 8 /CS /G ID\r\nx EI Q')==[(b'BI',b'x'),(b'Q',0)],str(bi(b'BI /W 1 /H 1 /BPC 8 /CS /G ID\r\nx EI Q')))
check('content_ops inline image: unfiltered, the LF after ID CR is its first pixel',bi(b'BI /W 2 /H 1 /BPC 8 /CS /G ID\r\nx EI Q')==[(b'BI',b'\nx'),(b'Q',0)],str(bi(b'BI /W 2 /H 1 /BPC 8 /CS /G ID\r\nx EI Q')))
check('content_ops inline image: filtered, "EI" followed by a delimiter is data',bi(b'BI /W 4 /H 1 /BPC 8 /CS /G /F /A85 ID A EI%A~> EI Q')==[(b'BI',b'A EI%A~>'),(b'Q',0)],str(bi(b'BI /W 4 /H 1 /BPC 8 /CS /G /F /A85 ID A EI%A~> EI Q')))
check('content_ops inline image: RGB rows, image mask, a size that does not fit',
      (bi(b'BI /W 2 /H 2 /BPC 8 /CS /RGB ID 0123 EI 6789 EI Q'),bi(b'BI /W 9 /H 2 /IM true ID a EI\nEI Q'),bi(b'BI /W 100 /H 100 /BPC 8 /CS /G ID ab EI Q'))==
      ([(b'BI',b'0123 EI 6789'),(b'Q',0)],[(b'BI',b'a EI'),(b'Q',0)],[(b'BI',b'ab'),(b'Q',0)]),
      str((bi(b'BI /W 2 /H 2 /BPC 8 /CS /RGB ID 0123 EI 6789 EI Q'),bi(b'BI /W 9 /H 2 /IM true ID a EI\nEI Q'),bi(b'BI /W 100 /H 100 /BPC 8 /CS /G ID ab EI Q'))))
# 14: pdf2str robusztussag (ha a modul elerheto): rossz operandusok nem okozhatnak kivetelt, a tulcsordulo bfrange
#     nem veszitheti el a CMap tobbi bejegyzeset
try:
    import pdf2str
except ImportError:
    pdf2str=None
if pdf2str:
    def text_of(name):
        with contextlib.redirect_stdout(io.StringIO()):
            try: return pdf2str.parse_pdf_text(load(name))[3]
            except Exception as ex: return 'EXCEPTION: '+repr(ex)
    t=text_of('14a_pdf2str_tf_array_operand.pdf'); check('14a Tf with array operand: no exception, text found',type(t)==str and 'ok' in t and not t.startswith('EXCEPTION'),repr(t))
    t=text_of('14b_pdf2str_do_dict_operand.pdf'); check('14b Do with dict operand: no exception, text found',type(t)==str and 'ok' in t and not t.startswith('EXCEPTION'),repr(t))
    t=text_of('14c_pdf2str_bfrange_overflow.pdf'); check('14c bfrange overflow keeps the bfchar mapping',t=='H',repr(t))
    for name,exp in (('13a_text_content_raw.pdf','HelloWorld'),('13b_text_content_flate.pdf','HelloWorld'),('13c_text_content_aes128.pdf','HelloWorld')):
        t=text_of(name); check(name[:3]+' pdf2str text',t==exp,repr(t))

# 15: a nitropdf (C++ atirat) review-janak memoriahiba-mintai (l. make_samples.py): a pdfparse3 kivetel nelkul, a vart
#     eredmennyel olvassa oket (a C++ valtozat javitas elott mindegyiken elszallt)
pdf,out=run('15a_filter_ref_to_stream.pdf')
with contextlib.redirect_stdout(io.StringIO()): top,st=pdf.get_obj(4)
check('15a filter is a reference to a stream obj: read, no errors',pdf.errors==[] and pdf.pagecnt==1 and top.get(b'/Filter')==('R',5) and bytes(st.decode())==b'q Q\n',str((pdf.errors,top)))
pdf,out=run('15b_nested_arrays_100000.pdf')
with contextlib.redirect_stdout(io.StringIO()): v=pdf.get_obj(5)[0]
depth=0
while type(v)==list and v: v=v[0]; depth+=1
check('15b 100000 nested arrays: no errors, null below depth 64',pdf.errors==[] and pdf.pagecnt==1 and depth==64 and v is None,"depth=%d %s"%(depth,str(pdf.errors)))
pdf,out=run('15c_nested_arrays_content.pdf')
with contextlib.redirect_stdout(io.StringIO()): ops=list(P.content_ops(bytes(pdf.get_obj(4)[1].decode())))
check('15c 300000 nested arrays in a content stream: one operator',pdf.errors==[] and [(op,len(a)) for op,a in ops]==[(b'TJ',1)],str([(op,len(a)) for op,a in ops][:4]))
for name,big in (('15d_repair_length_ref_objstm_big.pdf',70000),('15e_repair_length_ref_objstm_small.pdf',8)):
    pdf,out=run(name)
    with contextlib.redirect_stdout(io.StringIO()): cat=pdf.deref(('R',pdf.root)); st=pdf.get_obj(4)[1]
    check(name[:3]+' /Length refers to an obj the xref puts into a missing object stream: the catalog intact',
          type(cat)==dict and cat.get(b'/Type')==b'/Catalog' and cat.get(b'/Pages')==('R',2) and len(cat[b'/Big'].get())==big and pdf.pagecnt==1 and
          st is not None and bytes(st.decode())==b'q Q\n\n',str(cat)[:80])
    check(name[:3]+' errors: the bad /Prev and the missing object stream only',[m[:28] for m in msgs(pdf)]==['XREF: invalid /Prev offset: ','XREF: object stream #6 not f'],str(msgs(pdf)))
pdf,out=run('15f_objstm_filter_chain_3000.pdf')
check('15f chain of 3000 object streams: no errors, all objects',pdf.errors==[] and pdf.pagecnt==1 and len(pdf.dom)==3004 and len(pdf.xref_stm)==3000,"%s dom=%d stm=%d"%(str(pdf.errors),len(pdf.dom),len(pdf.xref_stm)))
# (a lanc elso tagjat kerve a get_obj lancban olvasta az object streameket: RecursionError; most 64 szint utan nincs obj,
#  a tagok megvannak)
try:
    with contextlib.redirect_stdout(io.StringIO()): res=(pdf.get_obj(3010),pdf.get_obj(6009))
except RecursionError as ex: res=repr(ex)
check('15f get_obj through the chain: no RecursionError, the members read',res==((b'null',None),(b'null',None)),str(res)[:80])

# 15g: sok stream, mindegyik /Filter-e egy nem letezo obj-ra hivatkozik: a refval minden hivatkozasnal vegigment az
#     obj_starts-on (negyzetes ido: 20 000 streamnel 10+ s), most egy index adja az obj utolso fejlecet
import time
N=20000
dd=b'%PDF-1.4\n'+b''.join(b'%d 0 obj\n<</Filter 99999 0 R/Length 1>>stream\nx\nendstream\nendobj\n'%k for k in range(1,N+1))+b'trailer\n<</Size %d>>\n'%(N+1)
t0=time.time()
with contextlib.redirect_stdout(io.StringIO()): pdf=P.PDFParser(dd); pdf.parse()
check('15g 20000 streams with a referenced /Filter: linear time',len(pdf.dom)==N and time.time()-t0<8,"%.1fs dom=%d"%(time.time()-t0,len(pdf.dom)))

# 16: /Length nelkuli rovid stream: az adata megvan (a sorvegevel egyutt, mint a hosszabb, /Length nelkuli streameknel)
pdf,out=run('16a_stream_no_length_short.pdf')
with contextlib.redirect_stdout(io.StringIO()): st=pdf.get_obj(4)[1]
check('16a short stream without /Length: its data kept',st is not None and bytes(st.data)==b'x\n' and pdf.pagecnt==1,repr(bytes(st.data)) if st is not None else 'no stream')

# 17: /CFM /None crypt filter: a stream nincs titkositva, valtozatlanul adjuk (az 1-es obj tartalma "q Q\n")
def stream1(name):
    pdf,out=run(name)
    with contextlib.redirect_stdout(io.StringIO()): top,st=pdf.get_obj(1)
    return (bytes(st.decode()) if st is not None else None),pdf.errors,[l for l in out.splitlines() if l.startswith('CRYPT')]
r=stream1('17a_crypt_cfm_none.pdf')
check('17a /CFM /None: the stream as it is',r[0]==b'q Q\n' and r[1]==[],str(r))

# 18: a stream sajat /Crypt filtere nevvel ker egy crypt filtert (/StmF, /StrF: /Identity): azzal fejtjuk vissza
for name in ('18a_crypt_filter_aes.pdf','18b_crypt_filter_aes_cf_length_only.pdf','18c_crypt_filter_aes_custom_name.pdf','18d_crypt_filter_aes_length_bits.pdf',
             '18e_crypt_filter_aes_no_stream_length.pdf','18f_crypt_filter_rc4_128.pdf','18g_crypt_filter_rc4_40.pdf','18h_crypt_filter_rc4_default40.pdf'):
    r=stream1(name)
    check(name[:3]+' explicit /Crypt filter: decrypted',r[0]==b'q Q\n' and any('empty user password: decrypting' in l for l in r[2]),str(r))
# a /Crypt nev mashol all a stream dict-jeben (nem filter): a stream a /StmF szerint titkositott, vissza kell fejteni
# (eddig az obj-ben barhol allo /Crypt nev miatt kimaradt); /Crypt filter /Identity nevvel vagy nev nelkul: valtozatlan
pdf=P.PDFParser(b'')
pdf.crypt={'key':b'k'*16,'n':16,'R':4,'stm':'rc4','str':'rc4','metadata':True,'filters':{b'/StdCF':'rc4'}}
def dec(dct):
    src=b'1 0 obj '+dct+b' stream\nABCD\nendstream endobj'
    q,objs,st=P.parse_pdf_obj(src,0,len(src),stop=b'endobj',err=lambda m,n=1:None)
    pdf.decrypt_obj(1,objs,st)
    return bytes(st.data)
enc=dec(b'<</Length 4>>')
check('/Crypt as a value elsewhere in the dict: decrypted as /StmF says',enc!=b'ABCD' and dec(b'<</X /Crypt /Length 4>>')==enc,str(dec(b'<</X /Crypt /Length 4>>')))
check('/Crypt filter: /Identity, no name, an unknown name: as it is; a named one: with that filter',
      (dec(b'<</Filter /Crypt /DecodeParms <</Name /Identity>> /Length 4>>'),dec(b'<</Filter /Crypt /Length 4>>'),dec(b'<</Filter [/Crypt] /DecodeParms [<</Name /Nope>>] /Length 4>>'),
       dec(b'<</Filter [/Crypt /FlateDecode] /DecodeParms [<</Name /StdCF>> null] /Length 4>>'))==(b'ABCD',b'ABCD',b'ABCD',enc),
      str(dec(b'<</Filter [/Crypt /FlateDecode] /DecodeParms [<</Name /StdCF>> null] /Length 4>>')))

# 19: hibrid xref: az xref tabla szerint szabad, az /XRefStm szerinti object streamben levo obj megvan; egy ujabb szekcio
#     (incremental update) felulirja
for name,marker in (('19a_hybrid_xrefstm_hidden_object.pdf',b'hybrid'),('19b_hybrid_xrefstm_newer_revision.pdf',b'new')):
    pdf,out=run(name)
    with contextlib.redirect_stdout(io.StringIO()): v=pdf.get_obj(3)[0]
    check(name[:3]+' hybrid xref: object 3',type(v)==dict and v.get(b'/Type')==b'/StructTreeRoot' and pstr(v.get(b'/Marker'))==marker and pdf.errors==[],str(v)+str(pdf.errors))

# 20: egesznel nagyobb szam ott, ahol egesz kell (/Rotate, az xref stream /Index-e, az /Encrypt /V /R /P erteke): az oldal megvan
for name in ('20a_rotate_beyond_int.pdf','20b_xrefstm_index_beyond_int.pdf','20c_encrypt_v_beyond_int.pdf'):
    pdf,out=run(name)
    with contextlib.redirect_stdout(io.StringIO()): v=pdf.get_obj(3)[0]
    check(name[:3]+' number beyond an integer: the page is read',type(v)==dict and v.get(b'/Type')==b'/Page',str(v))

# 21: inline JPEG, az ID utan CR LF: az adat a JPEG elejevel kezdodik
pdf,out=run('21a_inline_jpeg_id_crlf.pdf')
with contextlib.redirect_stdout(io.StringIO()): ops=list(P.content_ops(bytes(pdf.get_obj(4)[1].decode())))
check('21a inline JPEG after ID CR LF: the data begins with the JPEG',[bytes(a[1]) for op,a in ops if op==b'BI']==[b'\xff\xd8\xff\xd9'] and [op for op,a in ops]==[b'q',b'cm',b'BI',b'Q'],str(ops)[:200])

# 22: csatolmanyok, amelyeket csak a Filespec /EF-je jelez (10.20): a Filespec /Type nelkul vagy beagyazva, a stream /Type nelkul
A5,B5,C5=(b'AAAAA','alpha.txt'),(b'BBBBB','beta.txt'),(b'CCCCC','gamma.txt')
def items(c): return sorted((bytes(d) if d is not None else None,n) for d,n in c)
for name,exp in (('22a_filespec_no_type.pdf',[A5,B5,C5]),('22b_filespec_inline.pdf',[A5,B5]),('22c_embedded_stream_no_type.pdf',[A5,B5,(b'CCCCC','pdfstream.dat')])):
    pdf,out=run(name)
    check(name[:3]+' attachments with their names',items(pdf.content)==exp and pdf.errors==[],str(items(pdf.content))+str(pdf.errors))
    pdf,out=run(name,validate=True)
    check(name[:3]+' validate mode: the same names, no data',sorted(n for d,n in pdf.content)==sorted(n for d,n in exp) and all(d is None for d,n in pdf.content) and pdf.errors==[],str(pdf.content)+str(pdf.errors))
# ugyanez titkositott file-ban: visszafejtve, ill. felhasznaloi jelszoval nyersen (a nev is titkositott, ott pdfstream.dat)
def untyped(name):
    src=load(name)
    assert src.count(b'/Type /EmbeddedFile')==1
    buf=io.StringIO()
    with contextlib.redirect_stdout(buf): return P.parse_pdf(src.replace(b'/Type /EmbeddedFile',b'/Typ_ /EmbeddedFile'))
c,n,e=untyped('12c_enc_aes128.pdf')
check('22 encrypted, stream without /Type: decrypted, named',n==0 and {nm:bytes(d) for d,nm in c}.get('payload.bin')==ATT,str([(nm,len(d)) for d,nm in c])+str(e))
c,n,e=untyped('12f_enc_userpw.pdf')
check('22 user password, stream without /Type: returned raw',n==0 and [len(d) for d,nm in c if nm=='pdfstream.dat']==[96] and not any(ATT in bytes(d) for d,nm in c),str([(nm,len(d)) for d,nm in c])+str(e))
# incremental update: az utolso valtozat kapja a nevet akkor is, ha arrol hianyzik a /Type; a predictor visszaalakitva
def objs_pdf(*objs): return b'%PDF-1.4\n'+b''.join(b'%d 0 obj\n'%k+b+b'\nendobj\n' for k,b in objs)+b'trailer\n<</Root 1 0 R>>\n'
def strm(dct,data): return b'<<'+dct+b'/Length %d>>stream\n'%len(data)+data+b'\nendstream'
fs9=(9,b'<</Type/Filespec/F(alpha.txt)/EF<</F 4 0 R>>>>')
c,n,e=parse_quiet(objs_pdf(fs9,(4,strm(b'/Type/EmbeddedFile',b'old')),(4,strm(b'',b'new'))))
check('22 a later revision without /Type gets the name',[(bytes(d),nm) for d,nm in c]==[(b'old','pdfstream.dat'),(b'new','alpha.txt')],str(c))
import zlib
c,n,e=parse_quiet(objs_pdf((4,strm(b'/Filter/FlateDecode/DecodeParms<</Predictor 12/Columns 3>>',zlib.compress(b'\2abc\2\0\0\1'))),fs9))
check('22 stream without /Type: its predictor reversed',[(bytes(d),nm) for d,nm in c]==[(b'abcabd','alpha.txt')],str(c))
# egy /EF nevu font / hianyzo cel nem csatolmany
c,n,e=parse_quiet(objs_pdf((3,b'<</Type/Page/Resources<</Font<</EF 5 0 R>>>>>>'),(5,b'<</Type/Font/ToUnicode 4 0 R>>'),(4,strm(b'',b'x')),(9,b'<</Type/Filespec/F(a)/EF<</F 77 0 R>>>>')))
check('22 a font named /EF, a missing stream: no attachment',c==[] and not any('77' in m for w,m in e),str(c)+str(e))
# dicts_with: minden dict a kulccsal, barmilyen melyen (a melyseg nem rejti el), lezaratlanul is; linearis ido
def dw(s): return P.dicts_with(P.parse_pdf_obj(s,0,len(s),err=lambda m,n=1:None)[1],b'/EF')
v=dw(b'<</X'+b'['*100+b']'*100+b'/A[<</EF<</F 4 0 R>>/F(x)>>]/EF 5 0 R/N 7>>')
check('dicts_with nested',len(v)==2 and v[0][b'/EF']=={b'/F':('R',4)} and pstr(v[0][b'/F'])==b'x' and v[1]=={b'/X':None,b'/A':None,b'/EF':('R',5),b'/N':7},str(v))
check('dicts_with unterminated, no value',dw(b'<</A<</EF 4 0 R')==[{b'/EF':('R',4)}] and dw(b'[/EF 1]')==[] and dw(b'<</A/EF>>')==[] and dw(b'>>]<</EF>>')==[],str((dw(b'<</A<</EF 4 0 R'),dw(b'[/EF 1]'),dw(b'<</A/EF>>'))))
t0=time.time(); objs=[1,0,b'obj','<']+[b'/EF']*600001+['<']*300000; v=P.dicts_with(objs,b'/EF')
check('dicts_with linear time',len(v)==1 and time.time()-t0<8,"%.1fs %d"%(time.time()-t0,len(v)))

# pdfparse3.cpp (a C++ atirat): ha a pdfdump le van forditva (make), a 15-20-as mintak rajta is: nincs elszallas, es
# ugyanaz az eredmeny, mint a pythonnal
DUMP=os.path.join(os.path.dirname(HERE),'pdfdump')
if os.path.exists(DUMP):
    import subprocess,hashlib
    def cdump(name):
        r=subprocess.run([DUMP,os.path.join(HERE,name)],capture_output=True,timeout=120)
        return r.returncode,r.stdout.decode('latin-1').splitlines()
    def cobj(lines,oid): return next((l for l in lines if l.startswith('obj %d '%oid)),'')
    for name,mode in (('15a_filter_ref_to_stream.pdf','xref'),('15b_nested_arrays_100000.pdf','xref'),('15c_nested_arrays_content.pdf','xref'),
                      ('15d_repair_length_ref_objstm_big.pdf','repair'),('15e_repair_length_ref_objstm_small.pdf','repair'),('15f_objstm_filter_chain_3000.pdf','xref')):
        rc,l=cdump(name)
        check('cpp '+name[:3]+' read, one page',rc==0 and len(l)>0 and all(x in l[0] for x in ('pages=1','decerr=0','mode='+mode)),"rc=%d %s"%(rc,l[:1]))
        if name[:3]=='15b': check('cpp 15b null below depth 64',cobj(l,5)=='obj 5 '+'['*64+'null'+']'*64,cobj(l,5)[:80])
        if name[:3]=='15e': check('cpp 15e the catalog intact',cobj(l,5)=='obj 5 <</Big <4141414141414141> /Pages R2 /Type /Catalog>>',cobj(l,5)[:80])
        if name[:3]=='15f': check('cpp 15f all objects',' objs=6004 ' in l[0],l[0])
    rc,l=cdump('16a_stream_no_length_short.pdf')
    check('cpp 16a short stream without /Length',rc==0 and ' stream dec=2 ' in cobj(l,4),cobj(l,4))
    for name in sorted(n for n in os.listdir(HERE) if n[:2] in ('17','18') and n.endswith('.pdf')):
        rc,l=cdump(name)
        check('cpp '+name[:3]+' crypt filter: "q Q"',rc==0 and cobj(l,1).endswith(' stream dec=4 md5=52b7036b err=0'),cobj(l,1))
    for name,marker in (('19a_hybrid_xrefstm_hidden_object.pdf','687962726964'),('19b_hybrid_xrefstm_newer_revision.pdf','6e6577')):
        rc,l=cdump(name)
        check('cpp '+name[:3]+' hybrid xref: object 3',rc==0 and cobj(l,3)=='obj 3 <</Marker <%s> /Type /StructTreeRoot>>'%marker,cobj(l,3))
    # 20: a szam egessze alakitasa (toInt) a tipus hataran megall: a /Rotate 41 jeggyel mindenhol 90 (a sima cast x86-on 270-et adott)
    rc,l=cdump('20a_rotate_beyond_int.pdf')
    check('cpp 20a /Rotate of 41 digits: 90',rc==0 and any(x.startswith('page 1 ') and ' rotate=90 ' in x for x in l),str([x for x in l if x.startswith('page')]))
    for name in ('20b_xrefstm_index_beyond_int.pdf','20c_encrypt_v_beyond_int.pdf'):
        rc,l=cdump(name)
        check('cpp '+name[:3]+' read, one page',rc==0 and len(l)>0 and 'pages=1' in l[0],"rc=%d %s"%(rc,l[:1]))
    rc,l=cdump('21a_inline_jpeg_id_crlf.pdf')
    check('cpp 21a inline JPEG after ID CR LF: its 4 bytes',rc==0 and any(x.startswith('page 1 ') and x.endswith(' ops=4 inline=1:4:'+hashlib.md5(b'\xff\xd8\xff\xd9').hexdigest()[:8]) for x in l),str([x for x in l if x.startswith('page')]))
    ASAN=os.path.join(os.path.dirname(HERE),'pdfdump-asan')
    if os.path.exists(ASAN):     # (make asan: a definialatlan atalakitast csak a sanitizer latja)
        for name in ('20a_rotate_beyond_int.pdf','20b_xrefstm_index_beyond_int.pdf','20c_encrypt_v_beyond_int.pdf'):
            r=subprocess.run([ASAN,os.path.join(HERE,name)],capture_output=True,timeout=120)
            check('cpp asan '+name[:3]+' no sanitizer report',r.returncode==0 and b'runtime error' not in r.stderr and b'AddressSanitizer' not in r.stderr,r.stderr.decode('latin-1')[:200])
else:
    print("(a pdfdump nincs leforditva: a pdfparse3.cpp ellenorzesei kimaradnak; make pdfdump)")

# egysegtesztek
def tok(s): return P.parse_pdf_obj(s,0,len(s),err=lambda m,n=1:None)[1]
check('lexer token at end of buffer',(tok(b'123'),tok(b'true'),tok(b'R'),tok(b'12 0 R'))==([123],[b'true'],[b'R'],[12,0,b'R']),str((tok(b'123'),tok(b'true'),tok(b'R'))))
if hasattr(P.PDFParser,'counts_upto'):
    random.seed(1)
    dd=bytes(random.choice(b'\r\n\r\nab') for _ in range(5000))
    pdf=P.PDFParser(dd)
    ps=sorted(random.sample(range(0,5000),200))
    for needle in (b'\r\n',b'\n'):
        c=pdf.counts_upto(needle,ps)
        check('counts_upto %r'%needle,all(c[p]==dd.count(needle,0,p) for p in ps))
if hasattr(P.PDFParser,'rfind_xref'):
    d=b'xref 0 1\nstartxref\n5\nstartxref\n9'
    check('rfind_xref skips startxref',P.PDFParser(d).rfind_xref(0,len(d))==0)

print("%s: %d failed"%("ALL OK" if not fails else "FAILED",fails))
sys.exit(1 if fails else 0)

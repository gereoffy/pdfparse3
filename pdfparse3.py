#! /usr/bin/python3

# PDF parser: beagyazott JavaScript es csatolmany (EmbeddedFile) kinyerese, es kozben
# konzisztencia ellenorzes (szintaktikai / tomoritesi / xref hibak szamlalasa).
# A korabbi pdfparse2.py es testpdf.py osszevonasa. Megengedo: amit csak tud, feldolgoz,
# a talalt hibakat pedig megszamolja.
#
#   content,errcnt,errors = parse_pdf(data, validate=False)
#       content = [(data,filename),...]    JS eseten filename="pdfstream.js"
#                 validate=True eseten data=None (nem taroljuk a kibontott adatot, csak ellenorzunk)
#       errcnt  = a hibak sulyozott osszege
#       errors  = [(suly,uzenet),...]
#   nem pdf eseten: (None,99,[(99,"not pdf")])

# https://resources.infosecinstitute.com/topic/pdf-file-format-basic-structure/#gref

import os
import sys
import traceback
import zlib
import re
import struct
import bisect
import hashlib

WHITESPACE=b'\x00\t\n\x0c\r '
# pontozas: a DAMAGE (10) sulyu hibak a serulest jelzik (csonka file, adatvesztes, a stream adatot is megvaltoztato
# atvitel, szemet a pdf elott, ha a header 1024 byte-on tul van / felulirt file, dekodolatlan kodolas), a
# tobbi csak figyelmeztetes (nem szabvanyos, de hasznalhato file: hibas iro program, html / regi adat maradeka a %%EOF
# utan...). A
# figyelmeztetesek osszege legfeljebb WARN_MAX, igy a pontszam: 0 = hibatlan, 1..9 = nem szabvanyos, >=10 = serult.
DAMAGE=10
WARN_MAX=9
NOT_CTRL=bytes(range(32,256))+b'\t\n\r'   # a 32 alatti byte-ok kozul ezek lehetnek szoveges file-ban (l. eol_repair)

def hexdigit(a):
    if a>=0x30 and a<=0x39: return a-0x30
    if a>=0x41 and a<=0x46: return a+10-0x41
    if a>=0x61 and a<=0x66: return a+10-0x61
    return None

# alapertelmezett hibakezelo a lexerhez: csak kiirja
def print_err(msg,n=1):
    print(msg)

# based on https://github.com/py-pdf/pypdf/blob/main/pypdf/filters.py
# early: a /DecodeParms /EarlyChange erteke (alap 1): a kodszelesseg egy koddal korabban (1) vagy pontosan a
# szotar megtelesekor (0) no. Rossz ertekkel a 511./512. kod utan "invalid code" hiba jon.
class LZWDecode:
        def __init__(self, data: bytes, early: int = 1) -> None:
            self.STOP = 257
            self.CLEARDICT = 256
            self.data = data
            self.early = 1 if early not in (0,1) else early
            self.noeod = False   # az adat EOD (stop) kod nelkul ert veget
            self.error = None
            self.note = None
            self.bytepos = 0
            self.bitpos = 0
            self.dict = [b''] * 4096
            for i in range(256):
                self.dict[i] = bytes([i])
            self.reset_dict()

        def reset_dict(self) -> None:
            self.dictlen = 258
            self.bitspercode = 9

        def next_code(self) -> int:
            fillbits = self.bitspercode
            value = 0
            while fillbits > 0:
                if self.bytepos >= len(self.data):
                    return -1
                nextbits = self.data[self.bytepos]
                bitsfromhere = 8 - self.bitpos
                bitsfromhere = min(bitsfromhere, fillbits)
                value |= (
                    (nextbits >> (8 - self.bitpos - bitsfromhere))
                    & (0xFF >> (8 - bitsfromhere))
                ) << (fillbits - bitsfromhere)
                fillbits -= bitsfromhere
                self.bitpos += bitsfromhere
                if self.bitpos >= 8:
                    self.bitpos = 0
                    self.bytepos = self.bytepos + 1
            return value

        # hiba eseten a reszben dekodolt adatot adja vissza, a hiba a self.error-ba kerul.
        # A hianyzo EOD (stop) kod nem hiba, csak megjegyzes: egyes irok nem irjak ki (a kep adata ettol teljes), es az
        # olvasok nem is ellenorzik -- mint a deflate-nel a hianyzo adler32. (A csonkolt LZW stream igy nem ismerheto
        # fel, az LZW-ben nincs zaro blokk vagy checksum.)
        def decode(self) -> bytes:
            cW = self.CLEARDICT
            baos = []
            while True:
                pW = cW
                cW = self.next_code()
                if cW == -1:
                    self.noeod = True
                    self.note = "no EOD code at the end of the data (%d bytes decoded)"%(sum(len(x) for x in baos))
                    break
                if cW == self.STOP:
                    break
                elif cW == self.CLEARDICT:
                    self.reset_dict()
                elif pW == self.CLEARDICT:
                    if cW >= self.dictlen:
                        self.error = "invalid code %d after clear"%(cW)
                        break
                    baos.append(self.dict[cW])
                else:
                    if self.dictlen >= 4096:
                        self.error = "dictionary overflow (missing clear code)"
                        break
                    if cW < self.dictlen:
                        baos.append(self.dict[cW])
                        p = self.dict[pW] + self.dict[cW][:1]
                        self.dict[self.dictlen] = p
                        self.dictlen += 1
                    elif cW == self.dictlen:
                        p = self.dict[pW] + self.dict[pW][:1]
                        baos.append(p)
                        self.dict[self.dictlen] = p
                        self.dictlen += 1
                    else:
                        self.error = "invalid code %d (dict size %d)"%(cW,self.dictlen)
                        break
                    if (
                        self.dictlen + self.early >= (1 << self.bitspercode)
                        and self.bitspercode < 12
                    ):
                        self.bitspercode += 1
            bleft=len(self.data)-self.bytepos
#            print("LZW bytesleft=%d  decoded %d -> %d bytes, %d runs"%(bleft, len(self.data),len(b''.join(baos)),len(baos)))
            # az EOD kod utani adatot a spec szerint figyelmen kivul kell hagyni: csak megjegyzes
            if not self.error and bleft>3: self.note = "%d bytes left in LZW buffer after the EOD code"%(bleft)
            return b''.join(baos)


# return: data,hibauzenet (az ervenytelen karaktereket atugorja)
def ASCIIHexDecode(d):
    p=0
    pend=len(d)
    data=bytearray()
    err=None
    while p<pend:
        if d[p]==0x3E: break # EOD '>'
        if d[p]<=32:  # skip whitespace
            p+=1
            continue
        x=hexdigit(d[p])
        p+=1
        if x==None:
            if not err: err="ASCIIHex: invalid char 0x%02X at %d"%(d[p-1],p-1)
            continue
        while p<pend and d[p]<=32: p+=1  # a ket nibble kozott is lehet whitespace
        y=hexdigit(d[p]) if p<pend else None
        if y==None:
            y=0  # az utolso nibble hianyozhat
        else:
            p+=1
        data.append((x<<4)+y)
    if p>=pend: err=err or "ASCIIHex: missing EOD '>'"
    return data,err

# ASCII85 kibontas, megengedo modon (a python base64.a85decode szigorubb a pdf nezoknel):
#  - a 32 biten tulcsordulo csoportot levagjuk ("Ascii85 overflow", egyes irok ilyet irnak, a nezok elfogadjak)
#  - 'y' (btoa kiterjesztes: 4 szokoz) es az ervenytelen karakterek: atugorjuk / elfogadjuk, megjegyzessel
# return: data,megjegyzes
def ASCII85Decode(d):
    if d[:2]==b'<~': d=d[2:]
    e=d.find(b'~>')
    if e>=0: d=d[:e]
    out=bytearray()
    note=[]
    grp=[]
    for c in d:
        if 33<=c<=117:
            grp.append(c-33)
            if len(grp)==5:
                v=(((grp[0]*85+grp[1])*85+grp[2])*85+grp[3])*85+grp[4]
                if v>0xFFFFFFFF:
                    if 'overflow' not in note: note.append('overflow')
                    v&=0xFFFFFFFF
                out+=v.to_bytes(4,'big')
                grp=[]
        elif c==0x7A and not grp: out+=b'\0\0\0\0'          # z
        elif c==0x79 and not grp:                             # y (btoa)
            out+=b'    '
            if 'y' not in note: note.append('y')
        elif c in WHITESPACE: continue
        elif 'invalid char' not in note: note.append('invalid char')
    if grp:
        n=len(grp)
        if n==1: note.append('1 char in the last group')
        else:
            grp+=[84]*(5-n)
            v=((((grp[0]*85+grp[1])*85+grp[2])*85+grp[3])*85+grp[4])&0xFFFFFFFF
            out+=v.to_bytes(4,'big')[:n-1]
    return out,("ASCII85: "+", ".join(note)) if note else None

def RunLengthDecode(d):
    p=0
    pend=len(d)
    data=bytearray()
    while p<pend:
        n=d[p]
        p+=1
        if n==128: break # EOD
        if n<128:
            data+=d[p:p+n+1]
            p+=n+1
        else:
            if p<pend: data+=bytes([d[p]])*(257-n)
            p+=1
    return data

# raw deflate kibontas (zlib header es checksum nelkul, 32K ablakkal), kis darabokban, hogy hiba eseten is
# megmaradjon, ami kijott. return: data, a deflate adat teljes-e, a deflate adat utani byte-ok
def raw_inflate(d,chunk=4096):
    zo=zlib.decompressobj(-15)
    out=[]
    try:
        for i in range(0,len(d),chunk):
            out.append(zo.decompress(d[i:i+chunk]))
            if zo.eof: break
    except zlib.error:
        pass
    return b''.join(out),zo.eof,zo.unused_data

# zlib kibontas. hiba eseten az addig kibontott adatot adja vissza + hibauzenet
# return: data,hiba,megjegyzes
# Ha a sima zlib hibat ad vagy nem er a vegere, raw deflate-tel is megprobaljuk (ahogy az olvasok), es az adler32
# checksumot kezzel ellenorizzuk:
#  - hianyzo (vagy csak reszben meglevo) checksum: megjegyzes. Valid pdf-ekben is elofordul (foleg pici streameknel),
#    az olvasok nem ellenorzik. (2026-09: a tesztkorpusz osszes ilyen streamje ilyen volt, PDFKit-tel megnyiltak.)
#  - tul kicsi ablakmeret a zlib headerben ("invalid distance too far back"), de 32K ablakkal jo, es a checksum is
#    stimmel: megjegyzes (az olvasok 32K ablakkal bontanak)
#  - zlib header nelkuli raw deflate: megjegyzes
#  - "00 00 FF FF" a vegen (sync flush, de a folyamot nem zartak le): az adat teljes, megjegyzes
#  - rossz checksum: hiba, mert az adat serulesere utalhat (a deflate-ben nincs mas ellenorzes)
def inflate(d):
    if d.strip(WHITESPACE)==b'': return b'',None,None   # ures stream (csak a sorvege van meg az endstream elott)
    zo=zlib.decompressobj()
    out=[]
    err=None
    try:
        # darabokban, hogy hiba eseten a hiba elotti resz megmaradjon
        for i in range(0,len(d),4096):
            out.append(zo.decompress(d[i:i+4096]))
            if zo.eof: break
        out.append(zo.flush())
    except zlib.error as e:
        err=str(e)
    dd=b''.join(out)
    if not err and zo.eof: return dd,None,None
    hdr_ok=len(d)>=2 and d[0]&15==8 and (d[0]*256+d[1])%31==0
    for data,skip in ([(d[2:],2)] if hdr_ok else [])+[(d,0)]:
        rd,reof,unused=raw_inflate(data)
        if not reof: continue
        if skip==0 and hdr_ok: continue
        if skip==0: return rd,None,"ZLIB: raw deflate without zlib header (decoded %d bytes)"%(len(rd))
        tail=unused.rstrip(WHITESPACE) if len(unused.rstrip(WHITESPACE))<4 else unused[:4]
        if len(tail)<4: return rd,None,"ZLIB: missing adler32 checksum (decoded %d/%d bytes)"%(len(rd),len(d))
        a=zlib.adler32(rd)
        st=int.from_bytes(tail[:4],'big')
        if a!=st:
            # az adler32 felso 16 bitje (B) az also resz (A) futo osszege az egesz adaton: serult adatnal az is teljesen
            # mas lenne. Ha a felso fele stimmel, csak az also rossz, az az iro program checksum hibaja, az adat jo
            # (Acrobat-tal ellenorizve, pl. BCL easyPDF: minden stream ilyen). Kulonben az adat serult (CORRUPT).
            if a>>16==st>>16:
                return rd,"ZLIB: adler32 checksum bug of the writer (only the low 16 bits differ), data OK (decoded %d bytes)"%(len(rd)),None
            return rd,"ZLIB: adler32 checksum mismatch, deflate data complete (decoded %d bytes)"%(len(rd)),None
        if err and 'too far back' in err: return rd,None,"ZLIB: window size in zlib header too small, OK with 32K window (decoded %d bytes)"%(len(rd))
        return rd,None,"ZLIB: %s, but raw deflate and checksum OK (decoded %d bytes)"%(err or 'not finished',len(rd))
    if not err and d.rstrip(WHITESPACE).endswith(b'\x00\x00\xff\xff'):
        return dd,None,"ZLIB: stream ends with sync flush, no final block (decoded %d/%d bytes)"%(len(dd),len(d))
    # mentsuk ami mentheto
    for data in ([d[2:]] if hdr_ok else [])+[d]:
        rd,reof,unused=raw_inflate(data,256)
        if len(rd)>len(dd): dd=rd
    if err: return dd,"ZLIB: %s (decoded %d bytes)"%(err,len(dd)),None
    return dd,"ZLIB: truncated stream? decoded %d/%d bytes"%(len(dd),len(d)),None

# PNG (10-15) es TIFF (2) predictor visszaalakitasa (/DecodeParms)
def unpredict(d,parms):
    pred=parms.get(b'/Predictor',1)
    if type(pred)!=int or pred<=1: return d
    colors=parms.get(b'/Colors',1)
    bpc=parms.get(b'/BitsPerComponent',8)
    cols=parms.get(b'/Columns',1)
    bpp=max(1,(colors*bpc+7)//8)
    rowlen=(colors*bpc*cols+7)//8
    out=bytearray()
    if pred==2:
        if bpc!=8: raise ValueError("TIFF predictor with BitsPerComponent=%d not supported"%(bpc))
        for r in range(0,len(d),rowlen):
            row=bytearray(d[r:r+rowlen])
            for i in range(bpp,len(row)): row[i]=(row[i]+row[i-bpp])&0xFF
            out+=row
        return out
    if pred<10: raise ValueError("unknown predictor %d"%(pred))
    prev=bytearray(rowlen)
    for r in range(0,len(d),rowlen+1):
        ft=d[r]
        row=bytearray(d[r+1:r+1+rowlen])
        if len(row)<rowlen: raise ValueError("PNG predictor: truncated row (%d/%d bytes)"%(len(row),rowlen))
        if ft==1:
            for i in range(bpp,rowlen): row[i]=(row[i]+row[i-bpp])&0xFF
        elif ft==2:
            for i in range(rowlen): row[i]=(row[i]+prev[i])&0xFF
        elif ft==3:
            for i in range(rowlen): row[i]=(row[i]+(((row[i-bpp] if i>=bpp else 0)+prev[i])>>1))&0xFF
        elif ft==4:
            for i in range(rowlen):
                a=row[i-bpp] if i>=bpp else 0
                b=prev[i]
                c=prev[i-bpp] if i>=bpp else 0
                pa=abs(b-c); pb=abs(a-c); pc=abs(a+b-2*c)
                row[i]=(row[i]+(a if pa<=pb and pa<=pc else (b if pb<=pc else c)))&0xFF
        elif ft!=0:
            raise ValueError("PNG predictor: invalid filter type %d"%(ft))
        out+=row
        prev=row
    return out

# special string object
# --- titkositas (Standard security handler): visszafejtes ures felhasznaloi jelszoval ---
# A titkositott pdf-ek nagy resze csak tulajdonosi jelszoval (jogosultsag korlatozasra) titkositott: az ures felhasznaloi
# jelszoval barmelyik nezo megnyitja. Ilyenkor a stringek es a streamek visszafejthetok, igy a JS / URI / csatolmany
# keresese es a serules-ellenorzes is mukodik. RC4 (40-128 bit, R2-R4), AES-128 (AESV2, R4) es AES-256 (AESV3, R5/R6).
# Kulso fuggoseg nelkul: az RC4 es az AES (tablazatos, FIPS-197) itt van megirva. Ha elerheto a cryptography csomag vagy a
# rendszer kriptoja (macOS: CommonCrypto, mashol: libcrypto), akkor az vegzi (CPythonnal az AES ~1000x, az RC4 ~100x
# gyorsabb), kulonben a sajat implementacio.

PDF_PAD=bytes.fromhex('28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A')

# gyors utak (motorok): mindegyik egy (aes,rc4) part ad, aes(key,iv,data,encrypt) es rc4(key,data), bytes-okkal; barmilyen
# hibanal kivetel. A hosszakat (kulcs, IV, 16-tal oszthato adat) a hivo ellenorzi, a C fuggvenyek nem kaphatnak rosszat.

def _fast_cryptography():
    from cryptography.hazmat.primitives.ciphers import Cipher,algorithms,modes
    try: from cryptography.hazmat.decrepit.ciphers.algorithms import ARC4
    except ImportError: ARC4=getattr(algorithms,'ARC4',None)   # (a 43-as verzio elott itt volt)
    def aes(key,iv,data,encrypt):
        c=Cipher(algorithms.AES(key),modes.CBC(iv))
        c=c.encryptor() if encrypt else c.decryptor()
        return c.update(data)+c.finalize()
    def rc4(key,data):   # (nem minden kulcshosszt fogad el: a tobbinel kivetel, a sajat implementacio fut)
        c=Cipher(ARC4(key),None).encryptor()
        return c.update(data)+c.finalize()
    return aes,rc4

def _fast_commoncrypto():
    # macOS: a rendszer resze, mindig van
    import ctypes as ct
    f=ct.CDLL('/usr/lib/libSystem.B.dylib').CCCrypt
    f.restype=ct.c_int32
    f.argtypes=[ct.c_uint32]*3+[ct.c_char_p,ct.c_size_t,ct.c_char_p,ct.c_char_p,ct.c_size_t,ct.c_void_p,ct.c_size_t,ct.POINTER(ct.c_size_t)]
    def crypt(op,alg,key,iv,data):
        out=ct.create_string_buffer(len(data) or 1)
        n=ct.c_size_t(0)
        r=f(op,alg,0,key,len(key),iv,data,len(data),out,len(data),ct.byref(n))   # options 0: CBC, padding nelkul
        if r!=0 or n.value!=len(data): raise ValueError("CCCrypt: %d"%r)
        return out.raw[:len(data)]
    return (lambda key,iv,data,encrypt: crypt(0 if encrypt else 1,0,key,iv,data)),(lambda key,data: crypt(0,4,key,None,data))

def _fast_libcrypto():
    # Az OpenSSL / LibreSSL libcrypto-ja. Eloszor az, amelyiket a python a hashlib-hez mar betoltotte (a _hashlib modulon at
    # a fuggosegei is latszanak), igy nem kell a nevet kitalalni. ctypes.util.find_library() nem jo: macOS-en a verzio
    # nelkuli /usr/lib/libcrypto.dylib-et adja, aminek a betoltese abort()-tal leallitja a processzt (nem kivetel!)
    import ctypes as ct
    vp,cp,i=ct.c_void_p,ct.c_char_p,ct.c_int
    def load(name):
        C=ct.CDLL(name)
        for fn,res,args in (('EVP_CIPHER_CTX_new',vp,[]),('EVP_CIPHER_CTX_free',None,[vp]),('EVP_CIPHER_CTX_set_padding',i,[vp,i]),
                            ('EVP_aes_128_cbc',vp,[]),('EVP_aes_192_cbc',vp,[]),('EVP_aes_256_cbc',vp,[]),
                            ('EVP_CipherInit_ex',i,[vp,vp,vp,cp,cp,i]),('EVP_CipherUpdate',i,[vp,vp,ct.POINTER(i),cp,i])):
            f=getattr(C,fn)
            f.restype=res
            f.argtypes=args
        return C
    def names():
        try:
            import _hashlib
            yield _hashlib.__file__
        except (ImportError,AttributeError): pass   # (statikusan forditott python)
        yield 'libcrypto.so.3'
        yield 'libcrypto.so.1.1'
    for name in names():
        try: C=load(name)
        except (OSError,AttributeError): continue
        break
    else: raise ImportError("no libcrypto")
    ciphers={16:C.EVP_aes_128_cbc(),24:C.EVP_aes_192_cbc(),32:C.EVP_aes_256_cbc()}
    def aes(key,iv,data,encrypt):
        out=ct.create_string_buffer(len(data) or 1)
        n=i(0)
        c=C.EVP_CIPHER_CTX_new()
        if not c: raise MemoryError
        try:
            if C.EVP_CipherInit_ex(c,ciphers[len(key)],None,key,iv,1 if encrypt else 0)!=1: raise ValueError("EVP_CipherInit_ex")
            C.EVP_CIPHER_CTX_set_padding(c,0)
            for p in range(0,len(data),1<<30):   # (a hossz int: 2 GB alatt)
                part=data[p:p+(1<<30)]
                if C.EVP_CipherUpdate(c,ct.byref(out,p),ct.byref(n),part,len(part))!=1 or n.value!=len(part):
                    raise ValueError("EVP_CipherUpdate")
        finally: C.EVP_CIPHER_CTX_free(c)
        return out.raw[:len(data)]
    # az RC4 az OpenSSL 3-ban az EVP-n at csak a (ritkan betoltott) legacy providerrel megy, a regi RC4() viszont anelkul is
    try:
        C.RC4_set_key.restype=C.RC4.restype=None
        C.RC4_set_key.argtypes=[vp,i,cp]
        C.RC4.argtypes=[vp,ct.c_size_t,cp,vp]
    except AttributeError: return aes,None       # (no-rc4-gyel forditott)
    def rc4(key,data):
        state=ct.create_string_buffer(258*8)     # RC4_KEY: 258 RC4_INT, ami legfeljebb 8 byte-os
        out=ct.create_string_buffer(len(data) or 1)
        C.RC4_set_key(state,len(key),key)
        C.RC4(state,len(data),data,out)
        return out.raw[:len(data)]
    return aes,rc4

_FAST_CRYPTO=(_fast_cryptography,_fast_commoncrypto,_fast_libcrypto)

# None: meg nem probaltuk, False: nincs (vagy kikapcsolva: a tesztek False-ra allitjak), kulonben a motor fuggvenye
_fast_aes=None
_fast_rc4=None

def _fast_load():
    """ az elso hasznalatkor (lusta import): kulon az AES-hez es az RC4-hez az elso motor, ami betoltheto, es a
    tesztvektorokat (FIPS-197 C.1, RFC 6229) is jol szamolja """
    global _fast_aes,_fast_rc4
    pt=bytes.fromhex('00112233445566778899aabbccddeeff')
    ct=bytes.fromhex('69c4e0d86a7b0430d8cdb78070b4c55a')
    key=bytes(range(16))
    iv=bytes(16)
    for motor in _FAST_CRYPTO:
        if _fast_aes is not None and _fast_rc4 is not None: break
        try: aes,rc=motor()
        except Exception: continue
        try:
            if _fast_aes is None and aes(key,iv,pt,True)==ct and aes(key,iv,ct,False)==pt: _fast_aes=aes
        except Exception: pass
        try:
            if _fast_rc4 is None and rc(b'\1\2\3\4\5',iv).hex()=='b2396305f03dc027ccc3524a0a1118a8': _fast_rc4=rc
        except Exception: pass
    if _fast_aes is None: _fast_aes=False
    if _fast_rc4 is None: _fast_rc4=False

def rc4(key,data):
    if _fast_rc4 is None: _fast_load()
    if _fast_rc4 and 0<len(key)<=256:
        try: return _fast_rc4(bytes(key),bytes(data))
        except Exception: pass                   # barmilyen hibanal a sajat implementacio
    S=list(range(256))
    j=0
    kl=len(key)
    for i in range(256):
        j=(j+S[i]+key[i%kl])&255
        S[i],S[j]=S[j],S[i]
    out=bytearray(len(data))
    i=j=0
    for k in range(len(data)):
        i=(i+1)&255
        si=S[i]
        j=(j+si)&255
        sj=S[j]
        S[i]=sj
        S[j]=si
        out[k]=data[k]^S[(si+sj)&255]
    return bytes(out)

def _aes_tables():
    exp=[0]*256
    log=[0]*256
    x=1
    for i in range(255):
        exp[i]=x
        log[x]=i
        x^=(x<<1)^(0x11B if x&0x80 else 0)   # x*3 GF(2^8)-ban
        x&=0xFF
    def mul(a,b): return exp[(log[a]+log[b])%255] if a and b else 0
    sbox=[0]*256
    inv=[0]*256
    for a in range(256):
        b=exp[(255-log[a])%255] if a else 0   # (a multiplikativ inverz; 1-re exp[0])
        s=b
        for k in range(1,5): s^=((b<<k)|(b>>(8-k)))&0xFF
        s^=0x63
        sbox[a]=s
        inv[s]=a
    te=[[0]*256 for i in range(4)]
    td=[[0]*256 for i in range(4)]
    for a in range(256):
        s=sbox[a]
        w=(mul(s,2)<<24)|(s<<16)|(s<<8)|mul(s,3)
        si=inv[a]
        v=(mul(si,14)<<24)|(mul(si,9)<<16)|(mul(si,13)<<8)|mul(si,11)
        for k in range(4):
            te[k][a]=((w>>(8*k))|(w<<(32-8*k)))&0xFFFFFFFF
            td[k][a]=((v>>(8*k))|(v<<(32-8*k)))&0xFFFFFFFF
    return sbox,inv,te,td

AES_SBOX,AES_INV,AES_TE,AES_TD=_aes_tables()

# kulcs-kiterjesztes: (titkosito kulcsok, visszafejto kulcsok (InvMixColumns-szal), korok szama)
def aes_key(key):
    nk=len(key)//4
    nr=nk+6
    w=list(struct.unpack('>%dI'%nk,key))
    rcon=1
    for i in range(nk,4*(nr+1)):
        t=w[i-1]
        if i%nk==0:
            t=((t<<8)|(t>>24))&0xFFFFFFFF
            t=(AES_SBOX[t>>24]<<24)|(AES_SBOX[(t>>16)&255]<<16)|(AES_SBOX[(t>>8)&255]<<8)|AES_SBOX[t&255]
            t^=rcon<<24
            rcon=(rcon<<1)^(0x11B if rcon&0x80 else 0)
        elif nk>6 and i%nk==4:
            t=(AES_SBOX[t>>24]<<24)|(AES_SBOX[(t>>16)&255]<<16)|(AES_SBOX[(t>>8)&255]<<8)|AES_SBOX[t&255]
        w.append(w[i-nk]^t)
    S=AES_SBOX
    T0,T1,T2,T3=AES_TD
    dk=[]
    for r in range(nr,-1,-1):
        for c in range(4):
            x=w[4*r+c]
            if 0<r<nr: x=T0[S[x>>24]]^T1[S[(x>>16)&255]]^T2[S[(x>>8)&255]]^T3[S[x&255]]
            dk.append(x)
    return w,dk,nr

def _fast_aes_cbc(key,iv,data,encrypt):
    """ a gyors motorral (a csonka utolso blokk eldobva, mint a sajat implementacioban), vagy None: ha nincs, vagy
    barmilyen hibanal (pl. rossz kulcs vagy IV hossz) a sajat implementacio fut, igy a hibak es az eredmeny ugyanazok """
    if type(key)==tuple: return None
    if _fast_aes is None: _fast_load()
    if not _fast_aes or len(key) not in (16,24,32) or len(iv)!=16: return None
    try: return _fast_aes(bytes(key),bytes(iv),bytes(data[:len(data)//16*16]),encrypt)
    except Exception: return None

def aes_cbc_decrypt(key,iv,data):
    r=_fast_aes_cbc(key,iv,data,False)
    if r is not None: return r
    w,dk,nr=key if type(key)==tuple else aes_key(key)
    T0,T1,T2,T3=AES_TD
    I=AES_INV
    n=len(data)//16
    blocks=struct.unpack('>%dI'%(4*n),data[:16*n])
    p0,p1,p2,p3=struct.unpack('>4I',iv)
    out=[]
    for b in range(0,4*n,4):
        c0,c1,c2,c3=blocks[b:b+4]
        s0=c0^dk[0]; s1=c1^dk[1]; s2=c2^dk[2]; s3=c3^dk[3]
        k=4
        for r in range(1,nr):
            t0=T0[s0>>24]^T1[(s3>>16)&255]^T2[(s2>>8)&255]^T3[s1&255]^dk[k]
            t1=T0[s1>>24]^T1[(s0>>16)&255]^T2[(s3>>8)&255]^T3[s2&255]^dk[k+1]
            t2=T0[s2>>24]^T1[(s1>>16)&255]^T2[(s0>>8)&255]^T3[s3&255]^dk[k+2]
            t3=T0[s3>>24]^T1[(s2>>16)&255]^T2[(s1>>8)&255]^T3[s0&255]^dk[k+3]
            s0,s1,s2,s3=t0,t1,t2,t3
            k+=4
        out.append(((I[s0>>24]<<24)|(I[(s3>>16)&255]<<16)|(I[(s2>>8)&255]<<8)|I[s1&255])^dk[k]^p0)
        out.append(((I[s1>>24]<<24)|(I[(s0>>16)&255]<<16)|(I[(s3>>8)&255]<<8)|I[s2&255])^dk[k+1]^p1)
        out.append(((I[s2>>24]<<24)|(I[(s1>>16)&255]<<16)|(I[(s0>>8)&255]<<8)|I[s3&255])^dk[k+2]^p2)
        out.append(((I[s3>>24]<<24)|(I[(s2>>16)&255]<<16)|(I[(s1>>8)&255]<<8)|I[s0&255])^dk[k+3]^p3)
        p0,p1,p2,p3=c0,c1,c2,c3
    return struct.pack('>%dI'%len(out),*out)

# (csak az R6 jelszo-hash-hez kell)
def aes_cbc_encrypt(key,iv,data):
    r=_fast_aes_cbc(key,iv,data,True)
    if r is not None: return r
    w,dk,nr=aes_key(key)
    T0,T1,T2,T3=AES_TE
    S=AES_SBOX
    n=len(data)//16
    blocks=struct.unpack('>%dI'%(4*n),data[:16*n])
    c0,c1,c2,c3=struct.unpack('>4I',iv)
    out=[]
    for b in range(0,4*n,4):
        s0=blocks[b]^c0^w[0]; s1=blocks[b+1]^c1^w[1]; s2=blocks[b+2]^c2^w[2]; s3=blocks[b+3]^c3^w[3]
        k=4
        for r in range(1,nr):
            t0=T0[s0>>24]^T1[(s1>>16)&255]^T2[(s2>>8)&255]^T3[s3&255]^w[k]
            t1=T0[s1>>24]^T1[(s2>>16)&255]^T2[(s3>>8)&255]^T3[s0&255]^w[k+1]
            t2=T0[s2>>24]^T1[(s3>>16)&255]^T2[(s0>>8)&255]^T3[s1&255]^w[k+2]
            t3=T0[s3>>24]^T1[(s0>>16)&255]^T2[(s1>>8)&255]^T3[s2&255]^w[k+3]
            s0,s1,s2,s3=t0,t1,t2,t3
            k+=4
        c0=((S[s0>>24]<<24)|(S[(s1>>16)&255]<<16)|(S[(s2>>8)&255]<<8)|S[s3&255])^w[k]
        c1=((S[s1>>24]<<24)|(S[(s2>>16)&255]<<16)|(S[(s3>>8)&255]<<8)|S[s0&255])^w[k+1]
        c2=((S[s2>>24]<<24)|(S[(s3>>16)&255]<<16)|(S[(s0>>8)&255]<<8)|S[s1&255])^w[k+2]
        c3=((S[s3>>24]<<24)|(S[(s0>>16)&255]<<16)|(S[(s1>>8)&255]<<8)|S[s2&255])^w[k+3]
        out+=[c0,c1,c2,c3]
    return struct.pack('>%dI'%len(out),*out)

# ISO 32000-2 7.6.4.3.4 (2.B algoritmus): az R6 jelszo-hash
def pdf_hash_2b(pw,salt,udata):
    K=hashlib.sha256(pw+salt+udata).digest()
    i=0
    while True:
        K1=(pw+K+udata)*64
        E=aes_cbc_encrypt(K[:16],K[16:32],K1)
        h=sum(E[:16])%3
        K=(hashlib.sha256,hashlib.sha384,hashlib.sha512)[h](E).digest()
        i+=1
        if i>=64 and E[-1]<=i-32: break
    return K[:32]

class PDFString():
    def __init__(self,d):
        self.data=d
    def get(self):
        return bytes(self.data)
    # print formatuma:
    def __repr__(self):
        return str(self.data[0:16])

class PDFStream():
    def __init__(self,d,f=None,parms=None):
        self.data=d
        self.fmt=f
        self.parms=parms
        self.error=None
        self.note=None
        self.pos=None       # az adat kezdete, az endstream pozicioja es a /Length (ha kozvetlen ertek)
        self.endpos=None    # a file-ban (a sorvege-serules felismeresehez)
        self.declared=None
        self.exact=False    # a stream vege biztos: a /Length utan (whitespace-ek utan) ott az endstream
    def add_note(self,n):
        if n: self.note=self.note+"; "+n if self.note else n
    # nem dob exceptiont: hiba eseten az addig dekodolt adatot adja vissza, a (legelso) hiba a self.error-ba kerul
    # predictor=True: a /DecodeParms predictort is visszaalakitja (xref, objstm - kepeknel lassu es felesleges)
    def decode(self,predictor=False):
        self.error=None
        self.note=None
        d=self.data
        for f in self.fmt or []:
            e=None
            try:
                if f in [b'/ASCII85Decode',b'/A85']:
                    d,n=ASCII85Decode(d)
                    self.add_note(n)
                elif f in [b'/ASCIIHexDecode',b'/AHx']: d,e=ASCIIHexDecode(d)
                elif f in [b'/FlateDecode',b'/Fl']:
                    d,e,n=inflate(d)
                    self.add_note(n)
                elif f in [b'/LZWDecode',b'/LZW']:
                    lz=LZWDecode(d,(self.parms or {}).get(b'/EarlyChange',1))
                    d=lz.decode()
                    if lz.error: e="LZW: "+lz.error
                    # a hianyzo EOD csak akkor megjegyzes, ha a stream veget a /Length biztosan megadja (az iro pont
                    # ennyit irt ki, csak az EOD-t hagyta el). Ha az endstream keresese dontott (rossz/hianyzo /Length,
                    # hianyzo endstream), a hiany csonkolasra is utalhat: hiba.
                    elif lz.noeod and not self.exact: e="LZW: no EOD code and the stream length is uncertain (%d bytes decoded)"%(len(d))
                    if lz.note and not e: self.add_note("LZW: "+lz.note)
                elif f in [b'/RunLengthDecode',b'/RL']: d=RunLengthDecode(d)
                elif f in [b'/CCITTFaxDecode',b'/CCF',b'/JBIG2Decode',b'/JPXDecode',b'/DCTDecode',b'/DCT']:  # picture formats
                    break
                elif f!=b'/Crypt':
                    print("STREAM: unsupported format "+str(f))
            except Exception as ex:
                e="%s: %s"%(str(f),repr(ex))
            if e and not self.error: self.error=e
        if predictor and self.parms:
            try:
                d=unpredict(d,self.parms)
            except Exception as ex:
                if not self.error: self.error="Predictor: "+repr(ex)
        return d
    # print formatuma:
    def __repr__(self):
#        return str(self.data[0:16])
        unc=0 #len(self.decode())
        try:
            return "Stream(%d/%d):%s"%(len(self.data),unc,str(b''.join(self.fmt)) )
        except Exception:
            return "Stream(%d/%d)"%(len(self.data),unc)

re_strspec=re.compile(rb'[()\\]')
re_eol=re.compile(rb'[\r\n]')
_strcache=[None]   # (d, pend, [a '(' / ')' poziciok], [melyseg utana], [a melyseg minimuma innen a vegeig])

# a (string) vege: a lezaro ')' utani pozicio, vagy None, ha pend elott nincs lezarva. Csak a ( ) \ bajtokon lep (C-ben
# keresve). A le nem zart string vegigolvasasa utan a zarojel-melysegeket megjegyezzuk: ha ugyanebben a tartomanyban
# egy kesobbi '(' is le nem zart stringet kezd (pl. binaris szemet sok '(' bajttal a %%EOF utan), az a melysegekbol
# azonnal latszik, igy a sok le nem zart string sem negyzetes ideju.
def _string_end(d,p,pend):
    c=_strcache[0]
    if c is not None and c[0] is d and c[1]==pend and p-1>=c[2][0]:
        # a '(' a mar bejart tartomanyban van (akar a cache-ben levo, akar a korabbi bejaras altal escape-kent atugrott
        # '(' -- pl. "\(" parok a szemetben -- , a ket bejaras onnantol ugyanazokat a zarojeleket latja): az uj string
        # akkor zarul le, ha a melyseg az elotte allo utolso zarojel utani ertek ala csokken
        pos,dep,smin=c[2],c[3],c[4]
        i=bisect.bisect_right(pos,p-1)
        if i>=len(pos) or smin[i]>=dep[i-1]: return None
    depth=1
    pos=[p-1]
    dep=[1]
    while True:
        m=re_strspec.search(d,p,pend)
        if m is None: break
        q=m.start()
        c=d[q]
        if c==0x5C:
            p=q+2          # backslash: a kovetkezo bajt (pl. \( \) \\) nem szamit
            continue
        p=q+1
        depth+=1 if c==0x28 else -1
        if depth<=0: return p
        pos.append(q)
        dep.append(depth)
    smin=dep[:]
    for k in range(len(smin)-2,-1,-1):
        if smin[k+1]<smin[k]: smin[k]=smin[k+1]
    _strcache[0]=(d,pend,pos,dep,smin)
    return None

def parse_pdf_param(d,p,pend,err=print_err):

    while p<pend:

        # 'endobj' utan nem mindig van whitespace... :(
        if p+6<=pend and d[p:p+6]==b'endobj':
            p+=6
            return p,b'endobj'

        c=d[p]
        p+=1
        if c<=32: continue # ignore whitespace

        t=chr(c)

        if c in [0x3C,0x3E] and p<pend and d[p]==c: # <<DICT>>
            p+=1
            return p,t #objs.append(t)

        if c in [41, 62, 91,93, 123,125]:  #  ) > [] {}
            return p,t

        data=bytearray()

        if c==0x25:  # %COMMENT
            if p+4<=pend and d[p:p+4]==b'%EOF':
                p+=4
#                print("EOF!!")
#                return p,None
                return p,b'%%EOF'
            data.append(c) # % jel az elejere!
            while p<pend:
                c=d[p]
                p+=1
                if c==10 or c==13:
                    break
                data.append(c)
            #print(data)
            continue # ignore comment

        if c==0x3C:          # <HEXSTRING>
            nib=None
            closed=False
            while p<pend:
                c=d[p]
                p+=1
                if c<=0x20: continue # skip ws/newline (a ket nibble kozott is!)
                if c==0x3E: # > = end of string
                    closed=True
                    break
                x=hexdigit(c)
                if x==None:
                    err("Invalid HEX string char 0x%02X at 0x%X"%(c,p-1))
                    p-=1 # fixme?
                    break
                if nib==None:
                    nib=x
                else:
                    data.append((nib<<4)+x)
                    nib=None
            if nib!=None: data.append(nib<<4)  # az utolso nibble hianyozhat is...
            if not closed and p>=pend: err("Unterminated HEX string at end of data")
            return p,PDFString(data)

        if c==0x28:   # (string)
            s0=p
            in_str=1
            e=_string_end(d,p,pend)
            if e is None and re_eol.search(d,s0,pend):
                p=pend   # (le nem zart: lent a sorvegnel zarjuk le, a bajtokat nem kell vegigolvasni)
            send=pend if e is None else e
            while p<send:
                c=d[p]
                p+=1
                if c==0x28:   # (
                    in_str+=1
                elif c==0x29:   # )
                    in_str-=1
                    if in_str<=0: break
                elif c==0x0D: # sorvege (CR, CRLF) -> LF
                    if p<pend and d[p]==0x0A: p+=1
                    c=0x0A
                elif c==0x5C and p<pend: # backshash!
                    x=d[p]
                    p+=1
                    if   x==0x6E: c=10 # n
                    elif x==0x72: c=13 # r
                    elif x==0x74: c=9  # t
                    elif x==0x62: c=8  # b
                    elif x==0x66: c=12 # f
                    elif x==10 or x==13: # multiple lines: a backslash+sorvege nem resze a stringnek
                        if x==13 and p<pend and d[p]==10: p+=1
                        continue
                    elif x>=0x30 and x<=0x37: # \ddd oktalis kod, 1-3 szamjegy (malware-ek szeretik)
                        c=x-0x30
                        n=1
                        while n<3 and p<pend and 0x30<=d[p]<=0x37:
                            c=c*8+d[p]-0x30
                            p+=1
                            n+=1
                        c&=0xFF
                    else:
                        c=x  # \( \) \\  es ismeretlen escape: a backslash-t eldobjuk
                data.append(c)
            if in_str>0:
                # le nem zart string (pl. Oracle PDF driver: "/CreatorDate (" ): a szabaly szerint a vegeig tartana,
                # es a linearis olvasasnal az egesz file-t lenyelne. Az elso sorvegnel zarjuk le.
                err("Unterminated string at end of data (closed at the end of the line)")
                e=[x for x in (d.find(b'\r',s0,pend),d.find(b'\n',s0,pend)) if x>=0]
                if e:
                    p=min(e)
                    data=bytearray(d[s0:p])
            return p,PDFString(data)

        if c==0x2F:  # /name
            data.append(c) # / jel az elejere!
            while p<pend:
                c=d[p]
#                if c<0x21 or c>0x7E: break
                if c<=0x20 or c in [40,41, 60,62, 91,93, 123,125, 47, 37]: break  #  () <> [] {} / %
                if c==0x23 and p+2<pend:          #    #xx (hex)   pl. /J#53 = /JS
                    x=hexdigit(d[p+1])
                    x2=hexdigit(d[p+2])
                    if x!=None and x2!=None:
                        c=(x<<4)|x2
                        p+=2
                p+=1
                data.append(c)
            return p,bytes(data)

        else:
            # read BODY
            # (az aktualis karaktert eloszor hozzafuzzuk, es utana nezzuk a kovetkezot: igy a buffer legvegen
            # allo token utolso karaktere sem veszik el, pl. objstm utolso obj-a, "true" -> "tru" volt)
            data.append(c)
            while p<pend:
                c=d[p] # next char
                if c<=0x20 or c in [40,41, 60,62, 91,93, 123,125, 47, 37]:  #  () <> [] {} / %  = whitespace/separator
                    break
                p+=1
                data.append(c)
            try:
                if len(data)<=20: return p,int(data)   # (tobb millio jegyu "szamot" nem alakitunk at: negyzetes ideju lenne)
            except Exception:
                pass
            return p,bytes(data)

    return p,None # EOF


# b'/Filter', '[', b'/ASCII85Decode', b'/FlateDecode', ']
def objs_value(objs,name):
  try:
    i=objs.index(name)
    i+=1
    d=objs[i]
    if d=='[':
        d=[]
        i+=1
        while objs[i]!=']':
            d.append(objs[i])
            i+=1
        return d
    else:
        return [d]
  except Exception:
    return None

# az objs[i]-nel kezdodo '<' ... '>' dict feldolgozasa (csak a legfelso szint):  {b'/Name': ertek, ...}
# a beagyazott dict/tomb erteke None, a referencia ('R',oid)
def objs_dict(objs,i):
    dct={}
    key=None
    depth=0
    while i<len(objs):
        t=objs[i]
        i+=1
        if t=='<' or t=='[':
            depth+=1
            if depth==2 and key!=None:
                dct[key]=None
                key=None
            continue
        if t=='>' or t==']':
            depth-=1
            if depth<=0: break
            continue
        if depth!=1: continue
        if key==None:
            if type(t)==bytes and t.startswith(b'/'): key=t
        else:
            if type(t)==int and i+1<len(objs) and type(objs[i])==int and objs[i+1]==b'R':
                t=('R',t)
                i+=2
            dct[key]=t
            key=None
    return dct

# a tokenlista osszes olyan dict-je (barmilyen melyen beagyazva), amelyben szerepel a key kulcs: [{b'/Nev': ertek, ...}, ...]
# Mint az objs_dict, de a beagyazott dict erteke is dict (a tombe None). Egy menetben, rekurzio es melysegkorlat nelkul,
# igy sem a sok ilyen dict, sem a szandekosan mely beagyazas nem lassitja vagy rejti el.
def dicts_with(objs,key):
    found=[]
    stack=[]   # a nyitott dict-ek / tombok: [dict vagy None (tomb), az ertekre varo kulcs]
    def close():
        v=stack.pop()[0]
        if v is not None and key in v: found.append(v)
    i=0
    while i<len(objs):
        t=objs[i]
        i+=1
        if t=='>' or t==']':
            if stack: close()
            continue
        top=stack[-1] if stack else None
        isval=top is not None and top[0] is not None and top[1] is not None   # (egy dict kulcsanak az erteke)
        if t=='<' or t=='[':
            v={} if t=='<' else None
            if isval: top[0][top[1]],top[1]=v,None
            stack.append([v,None])
        elif isval:
            if type(t)==int and i+1<len(objs) and type(objs[i])==int and objs[i+1]==b'R':
                t=('R',t)
                i+=2
            top[0][top[1]],top[1]=t,None
        elif top is not None and top[0] is not None and type(t)==bytes and t.startswith(b'/'): top[1]=t
    while stack: close()   # (lezaratlan dict: hianyzo '>>')
    return found

# /DecodeParms << ... >>   vagy   /DecodeParms [ null << ... >> ]  (filterenkent)
# a predictort tartalmazo dict-et adja vissza (ha van), kulonben az elsot
def objs_decodeparms(objs):
    for name in [b'/DecodeParms',b'/DP']:
        try:
            i=objs.index(name)+1
        except ValueError:
            continue
        if i>=len(objs): return None
        if objs[i]=='<': return objs_dict(objs,i)
        if objs[i]!='[': return None
        dicts=[]
        depth=0
        while i<len(objs):
            t=objs[i]
            if t=='[': depth+=1
            elif t==']':
                depth-=1
                if depth<=0: break
            elif t=='<' and depth==1: dicts.append(objs_dict(objs,i))
            i+=1
        for dct in dicts:
            if b'/Predictor' in dct: return dct
        return dicts[0] if dicts else None
    return None


# hivatkozott /Filter es /DecodeParms ("/Filter 13 0 R", "/Filter [13 0 R]"): a lexer szintjen (objs_value,
# objs_decodeparms) nem oldhato fel, kulonben a stream kibontatlan maradna. top: a stream dict-je (objs_tree), deref: a
# hivatkozas feloldasa
def resolve_filter(stream,top,deref):
    if type(top)!=dict: return
    f=top.get(b'/Filter')
    if type(f)==tuple or (type(f)==list and any(type(x)==tuple for x in f)):
        f=deref(f)
        if type(f)==bytes: stream.fmt=[f]
        elif type(f)==list: stream.fmt=[deref(x) for x in f]
    dp=top.get(b'/DecodeParms',top.get(b'/DP'))
    if type(dp)==tuple or (type(dp)==dict and any(type(x)==tuple for x in dp.values())):
        dp=deref(dp)
        if type(dp)==dict: stream.parms={k:deref(x) for k,x in dp.items()}

# van-e a [s,e) tartomanyban egy endobj, utana egy "N G obj" fejlec (a hianyzo endstream jele, l. parse_pdf_obj)
def objs_after(d,s,e):
    k=d.find(b'endobj',s,e)
    return k>=0 and re_objstart.search(d,k+6,e) is not None

NULLCHUNKS=[b' null'*4096,b' null'*64,b' null']
re_nullrun=re.compile(rb'(?:[\x00\t\n\x0c\r ]+(?:null|true|false)(?![^\x00\t\n\x0c\r ()<>\[\]{}/%]))+')

# lenref(oid,gen): a hivatkozott /Length obj erteke (int) vagy None (l. PDFParser.resolve_length)
def parse_pdf_obj(d,p,pend,stop=None,err=print_err,lenref=None):
    pend=min(pend,len(d))
    objs=[]
    starts=[]   # a tokenek kezdete (elotte whitespace lehet)
    stream=None
    while p<pend:
        starts.append(p)
        p,data=parse_pdf_param(d,p,pend,err)
        if data==None: break  # EOF
        objs.append(data)
        # uj "N G obj" fejlec a kozepen: az elozo obj-bol hianyzik az endobj, vagy egy xref szakasz utan nincs
        # startxref. Itt lezarjuk, kulonben az utana kovetkezo obj-eket is lenyelnenk.
        if data==b'obj' and len(objs)>3 and type(objs[-2])==int and type(objs[-3])==int:
            return starts[-3],objs[:-3],stream
        if data in (b'null',b'true',b'false') and d.startswith(NULLCHUNKS[0],p) and p+len(NULLCHUNKS[0])<=pend:
            # hosszu "null null null ..." sorozatok (pl. tagged pdf /ParentTree: szazmillio byte is lehet) atugrasa
            # egyben: az elemzeshez nem kellenek, es szintaktikai hiba sem lehet bennuk. A szabalyos " null" ismetlodest
            # nagy darabokban, byte osszehasonlitassal ugorjuk at (gyors), a maradekot regex-szel. Csak ha legalabb
            # 4096 " null" kovetkezik: a rovid sorozatok ertekek (/Extend [true true], [R /XYZ null null 0]), azokat
            # nem szabad elhagyni (a get_obj ertekeibol kimaradtak).
            for chunk in NULLCHUNKS:
                while d.startswith(chunk,p) and p+len(chunk)<=pend: p+=len(chunk)
            m=re_nullrun.match(d,p,pend)
            if m: p=m.end()
            continue
        if data==b'%%EOF': break  # %%EOF
        if data==stop: break      # endobj

        if data==b'startxref':
#            print("Xref: %d bytes left"%(pend-p))
            q,data=parse_pdf_param(d,p,pend,err)
            try:
                xo=int(data)
#                print("Xref: offset=%d !"%(xo))
                objs.append(data)
                return q,objs,stream
            except Exception:
                err("Xref: INVALID offset format")

        # handle embedded image:
        if data in [b'ID',b'BI',b'EI']: print("STREAM: embedded image !!! %d tokens: %s"%(len(objs),str(objs)[:256]))
#        if data==b'ID' and b'BI' in objs:

        # handle embedded stream:
        if data==b'stream':
            stream_len=0
            haslen=False   # van /Length (szam vagy hivatkozas)
            try:
                fi=objs.index(b'/Length')
                stream_len=int(objs[fi+1])
                haslen=True
                if fi+3<len(objs) and objs[fi+3]==b'R': stream_len=-stream_len # referenced object
            except Exception:
                pass
            if stream_len<0 and lenref:
                # hivatkozott /Length ("12 0 R"): feloldjuk. Csak akkor hasznaljuk (lent), ha a hossz utan tenyleg
                # endstream all, igy a rossz feloldas nem art. Nelkule az elso 'endstream' szoveg dontene, ami a
                # tomoritetlen csatolmanyt (pl. beagyazott pdf) a benne levo 'endstream'-nel elvagna.
                try:
                    L=lenref(-stream_len,int(objs[fi+2]))
                    if type(L)==int and L>0: stream_len=L
                except Exception:
                    pass
            declared=stream_len if stream_len>0 else None
            filt=objs_value(objs,b'/Filter')
            parms=objs_decodeparms(objs)
#            if filt: filt=b''.join(filt)
            # 0D 0A 65 | 6E 64 73 74 | 72 65 61 6D | 0D 0A
            if p<pend and d[p] in [9,32]: p+=1 # skip whitepace after 'stream'
            if p<pend and d[p] in [13,10]: # skip CR/LF
                if d[p]==13 and p+1<pend and d[p+1]==10: p+=1
                p+=1
            # 'p' points to stream data!
            q=-1
            if stream_len>0:
                # ha a /Length utan (esetleg whitespace-ek utan) ott az endstream, akkor a /Length jo,
                # igy a stream adataban elofordulo 'endstream' szoveg sem zavar
                e=p+stream_len
                while e<pend and e<p+stream_len+8 and d[e] in WHITESPACE: e+=1
                if d[e:e+9]==b'endstream':
                    stream=PDFStream(d[p:p+stream_len],filt,parms)
                    stream.pos,stream.endpos,stream.declared=p,e,declared
                    stream.exact=True
                    objs.append(stream)
                    p=e
                    continue
            q=d.find(b'endstream',p,pend)
            if q<0:
                if stream_len>0 and p+stream_len<=pend:
                    err("STREAM: missing endstream! using /Length=%d at 0x%X"%(stream_len,p))
                    stream=PDFStream(d[p:p+stream_len],filt,parms)
                    objs.append(stream)
                    p+=stream_len
                else:
                    err("STREAM: missing endstream! at 0x%X"%(p))
            else:
                # ez nem annyira jo otlet, van olyan file ahol a 0D 0A a vege a streamnek de csak a 0A a newline, a 0D meg adat!
#                if d[q-1] in [13,10]:  # skip CR/LF
#                    q-=1
#                    if d[q]==10 and d[q-1]==13: q-=1
                # 'q' points to end of stream data!
#                print("STREAM DATA  %s  0x%X - 0x%X  %d/%d%s"%(str(b'---' if not filt else b''.join(filt)), p,q,q-p,stream_len,"  !!!" if (q-p)<stream_len else ""))
                if q>p and 0<stream_len<(q-p)-3 and objs_after(d,p+stream_len,q):
                    # hianyzo endstream: a /Length utan mar obj-ek kovetkeznek (endobj, majd "N G obj"), az endstream egy
                    # kesobbi obj-e. A stream a /Length-nel er veget, kulonben az obj-eket is lenyelne (a CoreGraphics is
                    # igy olvassa)
                    err("STREAM: missing endstream, objects after /Length=%d at 0x%X"%(stream_len,p))
                    stream=PDFStream(d[p:p+stream_len],filt,parms)
                    stream.pos,stream.endpos,stream.declared=p,p+stream_len,declared
                    objs.append(stream)
                    p+=stream_len
                    continue
                if q>p:
                    if stream_len>(q-p):
                        # a /Length utan nincs endstream (azt fent mar neztuk), tehat a /Length rossz:
                        # az endstream-ig tarto resz a stream (kulonben a kovetkezo obj-ek is belekerulnenek)
                        err("STREAM: invalid length / /Length points beyond endstream %d/%d 0x%X-0x%X"%(stream_len,q-p,p,q))
                        stream_len=q-p
                    # (/Length nelkul minden az endstream-ig a stream, a legfeljebb 3 byte-os is: a 3 byte turest csak
                    # a kicsit rovid /Length kapja, nelkule a rovid adat elveszett)
                    if stream_len<(q-p)-3 or not haslen:
                        if stream_len>0: err("STREAM: invalid length / too long! %d/%d 0x%X-0x%X"%(stream_len,q-p,p,q))
                        stream_len=q-p  # ha a stream_len nem jo, akkor az endstream poziciojat vesszuk figyelembe!
                    stream=PDFStream(d[p:p+stream_len],filt,parms)
                    stream.pos,stream.endpos,stream.declared=p,q,declared
                    objs.append(stream)
                elif stream_len>0:
                    err("STREAM: missing data (%d) 0x%X"%(stream_len,p))
                p=q

    return p,objs,stream


# az obj eleje:  "12 0 obj"
# (csak szamsor elejen indulhat, es korlatos hosszu: az alairt pdf-ek /Contents <0000...> helyfoglaloja szazezer
# jegyu szamsor, azon a korlatlan \d+ negyzetes ideju lenne)
re_objstart=re.compile(rb'(?<![0-9])(\d{1,10})[\x00\t\n\x0c\r ]{1,32}(\d{1,10})[\x00\t\n\x0c\r ]{1,32}obj')
re_xreftype=re.compile(rb'/Type[\x00\t\n\x0c\r ]*/XRef\b')
re_xrefkw=re.compile(rb'(?<![a-zA-Z])xref(?![a-zA-Z])')   # az 'xref' kulcsszo (a 'startxref' belseje nem!)
# egy csak szamot tartalmazo obj ("12 0 obj 4567 endobj"): a hivatkozott /Length feloldasahoz
re_lenobj=re.compile(rb'\d{1,10}[\x00\t\n\x0c\r ]{1,32}\d{1,10}[\x00\t\n\x0c\r ]{1,32}obj[\x00\t\n\x0c\r ]*(\d{1,10})[\x00\t\n\x0c\r ]*endobj')
# MS Outlook TNEF (winmail.dat) alairasa: a csatolmanyok attributumokban vannak, a pdf elott az attAttachData
# (0x800F, atpByte) fejlec all: szint(1) id(2) tipus(2) hossz(4, little endian), a pdf utan checksum(2) es a tobbi attributum
TNEF_SIG=b'\x78\x9f\x3e\x22'

# a %PDF header elotti szemet tipusa
def junk_kind(j):
    if j[:3]==b'\xef\xbb\xbf': return 'UTF-8 BOM'
    if j[:4]==TNEF_SIG: return 'TNEF container (MS Outlook winmail.dat), the PDF is an attachment in it'
    if j[:4]==b'rtfd': return 'RTFD package (macOS rich text with attachments)'
    if j[:4]==b'PK\x03\x04': return 'ZIP archive'
    if j[:4] in (b'\xd0\xcf\x11\xe0',): return 'OLE2 container (MS Office / msg)'
    if j[:5]==b'{\\rtf': return 'RTF document'
    # regi Mac: 128 byte-os MacBinary fejlec (0, nev hossza, nev, ..., tipus/letrehozo a 65. byte-tol)
    if len(j)==128 and j[0]==0 and 1<=j[1]<=63 and j[74]==0: return 'MacBinary header, type/creator %s'%(j[65:73].decode('latin-1'))
    if j.lstrip()[:1]==b'<': return 'HTML'
    if re.search(rb'(?i)content-type:|content-transfer-encoding:|^--|^------=_',j.lstrip()): return 'MIME headers'
    if all(32<=c<127 or c in (9,10,13) for c in j): return 'text: %s'%(j.strip()[:40].decode('ascii'))
    return 'binary data'

# pdf szerkezet (a %%EOF utani resz csonka pdf-e, vagy csak szemet / html)
re_structure=re.compile(rb'(?<![0-9])\d{1,10}[\x00\t\n\x0c\r ]{1,32}\d{1,10}[\x00\t\n\x0c\r ]{1,32}obj\b|(?<![a-z])xref[\x00\t\n\x0c\r ]+\d{1,10}[\x00\t\n\x0c\r ]+\d{1,10}[\x00\t\n\x0c\r ]|trailer[\x00\t\n\x0c\r ]*<<|endobj|endstream|\d{10} \d{5} [nf]')
re_script=re.compile(rb'(?is)<script\b([^>]*)>(.*?)</script\s*>')
re_html=re.compile(rb'<(!DOCTYPE|html|head|body|script|div|meta|!--)',re.I)
re_complete_tail=re.compile(rb'startxref[\x00\t\n\x0c\r ]+\d+[\x00\t\n\x0c\r ]*(%(%(E(OF?)?)?)?)?[\x00\t\n\x0c\r ]*$')

def top_dict(objs):
    return objs_dict(objs,3) if len(objs)>3 and objs[3]=='<' else {}

# a tokenlista i. elemetol kezdodo ertek teljes szerkezete (a beagyazott dict-ek es tombok is, az objs_dict-tel
# ellentetben): dict / list / int / szam bytes-kent (b'14.4') / nev (b'/Name') / PDFString / ('R',oid) / kulcsszo.
# return: (ertek, a kovetkezo index). A melyseg korlatozott (rosszindulatu, nagyon melyen beagyazott adat ellen).
def objs_tree(objs,i,depth=0):
    if i>=len(objs): return None,i
    t=objs[i]
    if t=='<' or t=='[':
        if depth>=64: return None,len(objs)
        close='>' if t=='<' else ']'
        i+=1
        if t=='<':
            v={}
            while i<len(objs) and objs[i]!=close:
                k=objs[i]
                i+=1
                if not (type(k)==bytes and k.startswith(b'/')): continue   # (hibas kulcs: atugorjuk)
                if i>=len(objs) or objs[i]==close:
                    v[k]=None
                    break
                v[k],i=objs_tree(objs,i,depth+1)
        else:
            v=[]
            while i<len(objs) and objs[i]!=close:
                x,i=objs_tree(objs,i,depth+1)
                v.append(x)
        return v,i+1
    if type(t)==int and i+2<len(objs) and type(objs[i+1])==int and objs[i+2]==b'R': return ('R',t),i+3
    return t,i+1

re_number=re.compile(rb'[+-]?(\d+\.?\d*|\.\d+)$')

# szam ertek (int, vagy a lexer altal bytes-kent adott valos szam), kulonben a default
def num(v,default=0):
    if type(v)==int: return v
    if type(v)==bytes and re_number.match(v):
        try: return float(v)
        except ValueError: pass
    return default

# content stream operatorai: (operator, [operandusok]) parok, az operandusok objs_tree ertekek (a TJ tombje lista, a
# BDC dict-je dict). Az inline kep (BI ... ID <binaris adat> EI) egyben: (b'BI', [kep dict, nyers adat]); a binaris
# adatot nem tokenizaljuk (a lexer egy benne levo '(' miatt a stream hatralevo reszet stringnek vehetne).
def content_ops(d,maxops=1000000):
    p=0
    n=len(d)
    toks=[]
    img=None
    nops=0
    while p<n and nops<maxops:
        p2,t=parse_pdf_param(d,p,n,err=lambda m: None)
        if p2<=p: break
        p=p2
        if t is None: continue
        if type(t)==bytes and not t.startswith(b'/') and t not in (b'true',b'false',b'null') and not re_number.match(t):
            ops=[]
            i=0
            while i<len(toks):
                v,i=objs_tree(toks,i)
                ops.append(v)
            toks=[]
            nops+=1
            if t==b'BI':
                img=ops
                continue
            if t==b'ID':
                # az ID utan egy whitespace, az adat vege az "EI" (elotte es utana whitespace / adat vege). PDF 2.0: /L
                # "ID" CR LF: a ketto egyutt egy sorveg (a FastReport igy irja az inline JPEG-eit; az adat elejen
                # maradt LF-fel egy dekoder sem olvasta), kiveve ha a kep ismert merete szerint az LF az elso byte-ja
                # (szuretlen kep, amely annyi byte utan "EI"-vel zarul: lent dol el)
                dic={}
                for k in range(0,len(ops)-1,2):
                    if type(ops[k])==bytes: dic[ops[k]]=ops[k+1]
                q=p+1 if p<n and d[p] in WHITESPACE else p
                crlf=q>p and d[p:p+1]==b'\r' and d[q:q+1]==b'\n'
                L=dic.get(b'/L',dic.get(b'/Length'))
                size=L if type(L)==int and 0<=L<=n-q else None
                # szuretlen kep: az adat merete a kep mereteibol (sor = szelesseg x komponens x bit, byte-ra kerekitve).
                # A pixelek kozott is lehet " EI ": az elso ilyennel a kep idejekoran veget ert, a maradekbol hamis
                # operatorok lettek.
                par=lambda a,b: dic.get(a,dic.get(b))
                filt=par(b'/F',b'/Filter')
                if size is None and (filt is None or filt==[]):
                    w,h,bpc,cs=par(b'/W',b'/Width'),par(b'/H',b'/Height'),par(b'/BPC',b'/BitsPerComponent'),par(b'/CS',b'/ColorSpace')
                    if type(cs)==list and cs: cs=b'/I' if cs[0] in (b'/I',b'/Indexed') else None
                    colors={b'/G':1,b'/DeviceGray':1,b'/I':1,b'/Indexed':1,b'/RGB':3,b'/DeviceRGB':3,b'/CMYK':4,b'/DeviceCMYK':4}.get(cs if type(cs)==bytes else None,0)
                    bits=bpc if type(bpc)==int and bpc in (1,2,4,8,16) else 0
                    if par(b'/IM',b'/ImageMask')==b'true': colors=bits=1
                    if type(w)==int and type(h)==int and w>0 and h>0 and colors and bits and (w*colors*bits+7)//8*h<=n-q:
                        size=(w*colors*bits+7)//8*h
                m=None
                e=after=n
                def sized(s):
                    # az ismert meret utan (whitespace-ek utan) all az EI: ott a kep vege (utana hatarolo jel is johet)
                    x=s+size
                    if x>n: return None
                    while x<n and d[x] in WHITESPACE: x+=1
                    if x>s+size and d[x:x+2]==b'EI' and (x+2==n or d[x+2] in WHITESPACE or d[x+2] in b'()<>[]{}/%'): return s+size,x+2
                    return None
                if size is not None:
                    r=sized(q)
                    if r is None and crlf:
                        r=sized(q+1)       # (a merete az LF utantol illik)
                        if r: q+=1
                    if r: e,after=r
                if e==n:
                    if crlf and not (filt is None or filt==[]): q+=1   # (szurt adat nem a sorveg maradekaval kezdodik)
                    m=re.compile(rb'[\x00\t\n\x0c\r ]EI(?=[\x00\t\n\x0c\r ]|$)').search(d,min(n,q+(L if type(L)==int and 0<L<=n-q else 0)))
                    if m: e,after=m.start(),m.end()
                yield b'BI',[dic,d[q:e]]
                p=after
                img=None
                continue
            yield t,ops
        else:
            toks.append(t)

# pdf szoveg (PDFDocEncoding / UTF-16 BOM-mal) -> utf-8 byte-ok, olvashato kiirashoz / tartalomhoz
def text_bytes(b):
    if b.startswith(b'\xfe\xff') or b.startswith(b'\xff\xfe'): return b.decode('utf-16','replace').encode('utf-8')
    return b

def decode_filename(s):
    if s.startswith(b'\xfe\xff') or s.startswith(b'\xff\xfe'): return s.decode("utf-16",errors="ignore")
    return s.decode("utf-8",errors="ignore")


class PDFParser():

    def __init__(self,d,debug=False,validate=False):
        self.d=d
        self.debug=debug
        self.validate=validate
        self.errors=[]      # [(suly,uzenet),...]
        self.content=[]     # [(data,filename),...]
        self.encrypt=0
        self.crypt=None     # visszafejtes (ures felhasznaloi jelszoval): {'key','n','stm','str','metadata'}, l. setup_crypt
        self.fileid=None    # a trailer /ID elso eleme (a kulcs szamitasahoz)
        self.objcache={}    # get_obj: oid -> (ertek, stream)
        self._loading=0     # get_obj: az eppen (egymasba agyazva) olvasott obj-ek szama
        self.root=None      # a (legfrissebb) trailer /Root obj-e
        self.catalog=None   # az utolso /Type /Catalog obj (ha nincs hasznalhato trailer)
        self.stmcache={}    # get_obj: objstm oid -> {oid: tokenlista}
        self.xref={}        # oid -> (offset,gen)          ASCII xref tabla, vagy binaris xref type=1
        self.badxref=set()  # az xref-ben rossz pozicioval szereplo oid-k
        self.xref_stream_oids=set() # az xref streamek obj szamai
        self.xref_zero=set() # 0 offsetu "n" bejegyzesek (hasznalaton kivuli obj szamok, pl. macOS Quartz)
        self._starts=None   # a file-ban talalhato "N G obj" poziciok (obj_starts)
        self._last=None     # obj szam -> az utolso fejlecenek pozicioja (last_start)
        self.base=0         # az offsetek ehhez kepest ertendok (szemet a header elott)
        self.truncated=False
        self.deep_header=False  # a %PDF header az elso 1024 byte-on tul van
        self.quiet=False    # a hibakat csak kiirjuk, nem szamoljuk (a %%EOF utani regi adat maradekaban)
        self.leftover=None  # a %%EOF utani regi adat kezdete
        self.oid=0          # az utoljara feldolgozott obj
        self.xref_stm={}    # oid -> (objstm oid,index)    binaris xref type=2 (object streamben levo obj)
        self.objstm={}      # objstm oid -> set(a benne levo oid-k)
        self.dom={}         # oid -> (start,end) pozicio a file-ban
        self.strobjs={}     # oid -> string (a csak egy stringet tartalmazo obj-ek, pl. /JS 12 0 R eseten)
        self.fsobjs={}      # oid -> a filespec nevei
        self.launchrefs=[]  # Launch action-ok, amelyeknek az /F-je hivatkozas: (eddigi cel, [oid,...])
        self.jsrefs={}      # /JS altal hivatkozott obj-ek (dict, hogy a sorrend megmaradjon)
        self.pagecnt=0
        self.pagenum=None
        self.objsnum=0
        self.uriobjid=-1
        self.urls=[]        # az URI action-ok celjai (content modban kiadjuk: pdfstream.urls, a javascript: URI-k pdfstream.uri.js)
        self.urlrefs=[]     # /URI 30 0 R: a hivatkozott string obj-ek, a vegen oldjuk fel (resolve_urls)
        self.filespecs=[]   # a csatolmanyos (/EF kulcsu) Filespec dict-ek, a vegen oldjuk fel (name_files)
        self.filestreams={} # csatolmany stream oid -> index a self.content-ben (a nevet a vegen kapja: name_files)
        # sorvege-serules (szoveges atvitel, pl. base64 nelkul kuldott email) felismeresehez:
        self.len_ok=0       # a /Length stimmel
        self.len_crlf=0     # hosszabb, legfeljebb annyival, ahany CRLF van benne  (LF -> CRLF)
        self.len_lf=0       # rovidebb, legfeljebb annyival, ahany LF van benne    (CRLF -> LF)
        self.len_other=0    # mas elteres
        self.len_mismatch=[] # (a stream adatanak pozicioja, tenyleges - /Length) az eltero hosszu streameknel
        self.startxref=None # (a startxref erteke, a 'startxref' kulcsszo pozicioja)
        self.binheader=False # van-e binaris komment a header utan (a levelezok ettol binarisnak latjak a file-t)
        self.decerr=0        # stream dekodolasi hibak szama (l. check_transfer)
        self.corrupt=0       # hibas tomoritett adatu streamek (zlib adathiba a stream kozepen, nem csak a checksum rossz)
        self.eol_fixed=None  # (kind,db) ha a sorvegeket visszaalakitottuk, es a self.d mar a javitott adat, l. eol_repair

    def err(self,msg,n=1):
        print(msg)
        if not self.quiet: self.errors.append((n,msg))

    # html (a pdf elott / utan): egeszeben, es a benne levo <script> blokkok JS-kent is
    def add_html(self,h):
        self.add_content(h,"pdfstream.html")
        for m in re_script.finditer(h):
            if m.group(2).strip():
                print("JSCR(html): %d bytes: %s"%(len(m.group(2)),str(m.group(2)[:256])))
                self.add_content(m.group(2),"pdfstream.js")

    def add_content(self,data,name):
        self.content.append((None if self.validate else data,name))

    def parse(self):
      d=self.d
      try:
        pend=len(d)

        p=d.find(b'%PDF-',0,1024)
        if p<0: p=d.find(b'%FDF-',0,1024)
        if p<0 and d[:4]==TNEF_SIG:
            # Outlook TNEF (winmail.dat) konteneres csatolmany: a pdf hossza az attributum fejlecbol ismert, a konteneren
            # beluli tobbi adat (a pdf elott es utan) nem a pdf resze
            m=re.search(rb'\x02\x0f\x80\x06\x00(....)%PDF-',d,re.S)
            if m:
                h=m.end()-5
                L=int.from_bytes(m.group(1),'little')
                if h+L<=len(d):
                    d=self.d=d[:h+L]
                    pend=len(d)
                    print("TNEF: the PDF is an attachment of %d bytes in the container"%(L))
        if p<0:
            # a header az elso 1024 byte-on tul: az Acrobat nem, de mas nezok (pl. a macOS PDFKit) igy is megnyitjak,
            # pl. RTFD csomagba agyazott pdf. A tartalom kinyeres miatt ezt is feldolgozzuk (JUNK hiba).
            p=d.find(b'%PDF-')
            if p<0: return False # "not pdf"
            self.deep_header=True
        hdr=p
        # a header ("%PDF-1.4") vege: innen parsolunk tovabb. A header sor vegeig NEM ugrunk at, mert van
        # ahol az elso obj ugyanabban a sorban kezdodik ("%PDF-1.5 www.opoosoft.com2 0 obj", vagy a binaris
        # komment utan sorvege nelkul: "%\xe1\xfc\xf6\xf34 0 obj"), azt az elso "N G obj" keresese talalja meg.
        p+=5
        while p<pend and d[p] in b'0123456789.': p+=1
        headend=p
        # sorvege-serules visszaalakitasa, ha egyertelmu (szoveges file, a startxref emiatt nem mutat xref-re). Rogton a
        # header utan, es csak a headertol nezve: a header elotti szemet (pl. CRLF-es levelezo fejlec) nem zavar bele.
        # A tovabbiakban a visszaalakitott adattal dolgozunk, igy a hamis xref/stream hibak nem is keletkeznek.
        fixed=self.eol_repair(hdr)
        if fixed:
            kind,cnt,d=fixed
            self.d=d
            pend=len(d)
            self.eol_fixed=(kind,cnt)
        # (a korlatok a headerhez relativak: 1024 byte-on tuli header eseten az abszolut p<1024 sosem teljesult,
        # a binheader hamis lett, es a header sorban a verzio utan allo szoveg hamis "INVALID object type" hibat adott)
        while p<pend and d[p]!=10 and d[p]!=13 and p<hdr+1024: p+=1

        q=p
#   2102 newline: b'\n' 1
#   2449 newline: b'\r' 1
#   1355 newline: b'\r\n' 2
#     18 newline: b'\n\n' 2    BAD!!!
#     17 newline: b'\r\n\r\n' 4  BAD!!!
#    while p<pend and (d[p]==10 or d[p]==13) and d[p]!=d[p-1] and p<1024: p+=1
        if p<pend and d[p]==13: p+=1 # \r
        if p<pend and d[p]==10: p+=1 # \n
        newline=d[q:p]
        if self.debug: print("newline:",newline,len(newline))

        q=p
        if p<pend and d[p]==37:    # skip  %comment:
            while p<pend and d[p]!=10 and d[p]!=13 and p<hdr+1024: p+=1
#            while p<pend and (d[p]==10 or d[p]==13) and p<1024: p+=1
            if p<pend and d[p]==13: p+=1 # \r
            if p<pend and d[p]==10: p+=1 # \n
        else:
            print("bad pdf header! p=%d"%(p))
        if self.debug and p>q: print("comment:",d[q:p],p-q)
        self.binheader=any(c>=128 for c in d[q:p])
        p=headend

        q=d.rfind(b'startxref',p) # len(d)-4096)
        if q>0:
            oend=q
            q+=9
            while q<pend and d[q]<=32: q+=1 # skip whitespace
            o=q
            while q<pend and not d[q] in [10,13]: q+=1
            if self.debug: print('XREF: offset='+str(d[o:q]))
            try:
                o=int(d[o:q])
            except ValueError:
                # hianyzo / nem szam ertek (pl. "startxref\n%%EOF"): celzott hiba, nem kivetel. A %%EOF ellenorzes
                # es az xref keresese (lent) igy is lefut.
                self.err('XREF: invalid startxref value: %s'%(str(d[o:q][:32])))
                q=o
                o=-1
            try:
                while q<pend and d[q]<=32: q+=1 # skip whitespace
                if d[q:q+5]==b'%%EOF':
                    if pend>q+7 and re_structure.search(d,q+5):
                        # az EOF utan meg obj-ek vannak: csonka file (pl. linearizalt, ahol csak az elso oldal
                        # startxref-je maradt meg) -> nem vagjuk le, vegigolvassuk (check_truncated jelzi)
                        print('XREF: %d bytes with objects after EOF'%(pend-(q+5)))
                    else:
                        if pend>q+7 and re_html.search(d,q+5,q+5+4096):
                            # html a pdf utan (webszerver / letolto oldal hozzafuzte). A pdf nezok nem futtatjak, de
                            # bongeszoben a file html-kent is ertelmezheto (poliglott): tartalomkent is kiadjuk.
                            self.err('JUNK: %d bytes after %%%%EOF (HTML)'%(pend-(q+5)))
                            self.add_html(d[q+5:pend])
                        elif pend>q+7 and d[q+5:pend].strip(b'\x00'+WHITESPACE)==b'':
                            print('XREF: %d bytes zero padding after EOF'%(pend-(q+5)))
                        elif pend>q+7:
                            if pend>=q+4096: self.err('XREF: %d bytes left after EOF'%(pend-(q+5)))
                            else: print('XREF: %d bytes left after EOF'%(pend-(q+5)))
                        pend=q+5 # update pend... (shit after EOF, should not be parsed)
                else:
                    self.err('XREF: missing EOF!',5)
                # szemet a %PDF header elott (UTF-8 BOM, HTML, levelezo fejlec...): ilyenkor az offsetek a headerhez
                # relativak (az olvasok is igy kezelik)
                if hdr>0 and d[:hdr].strip(WHITESPACE)==b'':
                    print("JUNK: %d whitespace bytes before the %%PDF header"%(hdr))   # artalmatlan
                    if o>=0 and not self.section_at(o) and self.section_at(o+hdr):
                        self.base=hdr
                        o+=hdr
                elif hdr>0:
                    kind=junk_kind(d[:hdr])
                    if kind=='HTML': self.add_html(d[:hdr])   # (l. az EOF utani html-t)
                    if self.deep_header: kind+=", header beyond the first 1024 bytes"
                    if o>=0 and not self.section_at(o) and self.section_at(o+hdr):
                        self.base=hdr
                        o+=hdr
                        # az offsetek a szemet nelkul stimmelnek: a pdf utolag kerult a szemet moge. Ha a header az elso
                        # 1024 byte-on belul van, a nezok megnyitjak (a szabvany szerint is ott lehet): figyelmeztetes,
                        # barmi van elotte. Serules, ha a header ennel hatrebb van (le nem bontott csomagolas: TNEF, RTFD,
                        # mbox...; ezeket az Acrobat / Chrome meg sem nyitja).
                        w=DAMAGE if self.deep_header else 5
                        self.err("JUNK: %d bytes before the %%PDF header (%s), offsets are relative to the header"%(hdr,kind),w)
                    else:
                        print("JUNK: %d bytes before the %%PDF header (%s)"%(hdr,kind))
                # (a base korrekcio utan: a check_transfer a find_last_xref abszolut poziciojaval hasonlitja ossze)
                if o>=0: self.startxref=(o,oend)
                # parse it!
                if o<p or o>=oend:
                    # invalid offset, find xref...
                    o2=self.rfind_xref(p,oend) # a header vege es a startxref kezdte kozott keresunk visszafele...
                    if o>=0: self.err('XREF: invalid startxref offset %d, xref found at %d'%(o,o2))
                    else: print('XREF: trying xref found at %d'%(o2))   # (a hibat mar szamoltuk)
                    o=o2
                if o>=0: self.parse_xref(o,oend,pend)
            except Exception:
                self.err('XREF: exception!!! '+traceback.format_exc(),10)
        else:
            self.err('XREF: NOT FOUND!!!',2)   # (a csonka file-t a TRUNCATED jelzi)

        self.verify_xref(headend,pend)
        self.check_xref_zero()
        self.check_truncated()
        if self.encrypt: self.setup_crypt()

        # csonka file-nal az xref sem teljes, azt sem jarjuk be
        if self.validate and self.xref and len(self.badxref)*2<=len(self.xref) and not self.truncated:
            # validate modban eleg az xref altal mutatott (ervenyes) obj-eket bejarni: szerkesztett pdf-ben
            # ugyanaz az obj tobbszor is szerepelhet, de csak az utolso ervenyes, az xref arra mutat.
            self.walk_xref(pend)
        else:
            # content kigyujtesnel (vagy ha nincs hasznalhato xref, vagy a fele rossz) vegigolvassuk az egesz file-t,
            # igy az elrejtett, xref-ben nem szereplo obj-eket is megtalaljuk
            self.scan_objs(p,pend)
            self.quiet=False

        self.verify_xref_stm()
        self.resolve_js()
        self.resolve_launch()
        self.resolve_urls()
        self.name_files()

      except Exception:
        self.err("PDFparse-Exception!!! %s" % (traceback.format_exc()),10)

      try:
        if self.eol_fixed:
            kind,cnt=self.eol_fixed
            msg="TRANSFER: %s line ending conversion damage (text mode transfer, e.g. email without base64 / ASCII FTP): text only file, %d line endings reverted (parsed the repaired data), binary header comment: %s"%(kind,cnt,"yes" if self.binheader else "NO")
            print(msg)
            self.errors.insert(0,(5,msg))   # visszaalakitva: a tartalom hianytalan, csak figyelmeztetes
        self.check_transfer()
        if not any(m.startswith('TRANSFER') for w,m in self.errors): self.check_gap()
        # serult tomoritett adat (a tartalom egy resze elveszett), ha mas diagnozis nem magyarazza
        if self.corrupt and not any(w>=DAMAGE for w,m in self.errors):
            msg="CORRUPT: %d streams with corrupt compressed data (content partially lost)"%(self.corrupt)
            print(msg)
            self.errors.insert(0,(DAMAGE,msg))
        self.check_encoded()
        self.check_overwritten()
      except Exception:
        self.err("PDFparse-Exception!!! %s" % (traceback.format_exc()),10)

      if self.debug: print(self.dom)
      print("PDF: %d/%s pages, %d+%d objs"%(self.pagecnt,str(self.pagenum),len(self.dom),self.objsnum))
      return True

    # az xref-ben szereplo obj-ek feldolgozasa, file-beli sorrendben
    def walk_xref(self,pend):
        xref=dict(self.xref)
        starts=self.obj_starts() if self.badxref else {}   # (csak ha van rossz bejegyzes: a teljes file-t atnezi)
        for oid in self.badxref:
            # a rossz pozicioju obj-et megkeressuk a file-ban (az utolso elofordulast), ahogy az olvasok is
            # (a hibat mar szamoltuk). Az obj_starts() egy menetben megvan, nem kell obj-onkent vegigkeresni a file-t.
            gen=xref[oid][1] if type(xref[oid][1])==int else 0
            poss=[x for x in starts.get((oid,gen),[]) if x<pend]
            if not poss: del xref[oid]
            else: xref[oid]=(poss[-1],xref[oid][1])
        noend=[]
        for oid,(pos,gen) in sorted(xref.items(),key=lambda x:x[1][0]):
            p,objs,stream=parse_pdf_obj(self.d,pos,pend,stop=b'endobj',err=self.err,lenref=self.resolve_length)
            if self.debug: print(objs)
            if not objs or objs[-1]!=b'endobj': noend.append(oid)
            self.process_obj(objs,stream,pos,p)
        # (egy iro program tobb obj-nel is kihagyhatja: file-onkent egy hiba)
        if noend: self.err("%d objects without endobj (e.g. #%d)"%(len(noend),noend[0]))

    # a file linearis vegigolvasasa
    def scan_objs(self,p,pend):
        d=self.d
        # ignore garbage before first obj (nem szamit hibanak)
        # nem a kovetkezo sor elejeig ugrunk, hanem az elso "N G obj"-ig, igy a szemettel egy sorban kezdodo obj sem veszik el
        m=re_objstart.search(d,p,min(pend,p+1024))   # (a header vegetol szamitva, 1024-en tuli headernel is)
        if m and m.start()>p:
            g=d[p:m.start()].strip()
            # a szokasos sorvege + binaris komment sor nem szemet
            if g and not (g.startswith(b'%') and not b'\n' in g and not b'\r' in g): print("Ignoring initial garbage:",g)
            p=m.start()

        while p<pend-5:

            while p<pend and d[p]<=0x20: p+=1  # ignore whitespace before obj
            objp=p
            # a %%EOF utani regi adat maradekat is feldolgozzuk (tartalom), de a hibait nem szamoljuk (JUNK)
            self.quiet=self.leftover!=None and objp>=self.leftover

            p,objs,stream=parse_pdf_obj(d,p,pend,stop=b'endobj',err=self.err,lenref=self.resolve_length)
            if not objs: break # EOF
            if self.debug: print(objs)

            # szemet az obj elott? resync az "N G obj"-re
            if len(objs)>=3 and objs[2]!=b'obj' and not objs[0] in [b'xref',b'startxref',b'%%EOF']:
                for k in range(1,len(objs)-2):
                    if objs[k+2]==b'obj' and type(objs[k])==int and type(objs[k+1])==int:
                        self.err("Ignoring garbage before obj: "+str(objs[:k]))
                        objs=objs[k:]
                        break

            self.process_obj(objs,stream,objp,p)

    # egy "N G obj ... endobj" feldolgozasa. objp,p: a kezdete es vege a file-ban
    def process_obj(self,objs,stream,objp,p):
            if len(objs)>=3 and objs[2]==b'obj':
                oid=self.oid
                try:
                    oid=self.oid=int(objs[0])
                    ogen=int(objs[1])
                    self.dom[oid]=(objp,p) #objs
                except Exception:
                    self.err("INVALID object id!")

                if self.encrypt==oid:
                    if self.debug: print("CRYPT: "+str(objs[3:]))
                    print("CRYPT: V="+str(objs_value(objs,b'/V'))+" len="+str(objs_value(objs,b'/Length'))+" cfm="+str(objs_value(objs,b'/CFM')) )

                if self.crypt and oid!=self.encrypt: self.decrypt_obj(oid,objs,stream)
                if stream: self.parse_stream(oid,objs,stream)
                self.analyze_obj(oid,objs)

            elif objs and not objs[0] in [b'xref',b'startxref',b'%%EOF']:
                self.err("INVALID object type: "+str(objs[0]))


    # az utolso 'xref' kulcsszo pozicioja a [start,end) tartomanyban, -1 ha nincs. (A sima rfind a korabbi szekciok
    # 'startxref' szavaban is talalt, ha az utolso szekcio xref stream, ASCII 'xref' nelkul.)
    def rfind_xref(self,start,end):
        x=-1
        for m in re_xrefkw.finditer(self.d,max(0,start),end): x=m.start()
        return x

    # kezdodik-e xref szekcio (ASCII tabla vagy xref stream obj) az 'o' pozicion? (d: mas buffer, pl. a javitott adat)
    def section_at(self,o,d=None):
        if d is None: d=self.d
        if o<0 or o>=len(d): return False
        while o<len(d) and d[o] in WHITESPACE: o+=1
        return d.startswith(b'xref',o) or re_objstart.match(d,o)!=None

    # xref szekciok feldolgozasa (ASCII tabla vagy binaris xref stream), a /Prev lancot is kovetve
    def parse_xref(self,o,oend,pend):
        todo=[(o,oend)]
        seen=set()
        while todo:
            o,end=todo.pop(0)
            if o in seen:
                # tobb uton is el lehet jutni ugyanahhoz a szekciohoz (/XRefStm + /Prev), ez nem hiba
                if self.debug: print("XREF: section at %d already parsed"%(o))
                continue
            seen.add(o)
            q,objs,stream=parse_pdf_obj(self.d,o,end,stop=b'endobj',err=self.err,lenref=self.resolve_length)
            if self.debug: print("XREF: "+str(objs))
            if not objs:
                self.err("XREF: empty xref section at %d"%(o))
                continue
            if not self.encrypt and b'/Encrypt' in objs:
                try:
                    self.encrypt=int(objs_value(objs,b'/Encrypt')[0])
                except Exception:
                    self.encrypt=-1
                if self.debug: print("CRYPT: "+str(self.encrypt))
                i=objs.index(b'/ID')+1 if b'/ID' in objs else len(objs)
                if i+1<len(objs) and objs[i]=='[' and type(objs[i+1])==PDFString: self.fileid=objs[i+1].get()
            if self.root is None and b'/Root' in objs:
                i=objs.index(b'/Root')
                if i+3<len(objs) and type(objs[i+1])==int and objs[i+3]==b'R': self.root=objs[i+1]
            if objs[0]==b'xref':
                self.parse_xref_table(objs)
            elif b'/XRef' in objs and stream:
                if len(objs)<3 or objs[2]!=b'obj' or type(objs[0])!=int:
                    self.err("XREF: offset %d does not point to the start of the xref stream obj: %s"%(o,str(objs[:3])))
                else:
                    self.xref_stream_oids.add(objs[0])
                self.parse_xref_stream(objs,stream)
            else:
                self.err("XREF: invalid xref section at %d: %s"%(o,str(objs[:5])))
                if len(seen)==1:
                    # a startxref rossz helyre mutat: keressuk meg az utolso xref-et visszafele
                    o2=self.rfind_xref(0,oend)
                    if o2>=0 and not o2 in seen:
                        print('XREF: trying xref found at %d'%(o2))
                        todo.append((o2,end))
                continue
            # korabbi (incremental update elotti) xref szekciok:
            for name in [b'/Prev',b'/XRefStm']:
                v=objs_value(objs,name)
                if not v: continue
                if v[0]==0 and name==b'/Prev':
                    print("XREF: /Prev 0 (means no previous section, written by the generator instead of omitting it)")
                    continue
                if type(v[0])!=int or v[0]<0 or v[0]+self.base>=pend:
                    self.err("XREF: invalid %s offset: %s"%(name.decode(),str(v[0])))
                    continue
                todo.append((v[0]+self.base,pend))

    # ASCII xref table!
    # [b'xref', 8, 1,
    #           123239, 0, b'n',
    #           15, 1,
    #           120214, 0, b'n',
    #           17, 13,
    #           120292, 0, b'n',
    #           120460, 0, b'n', 120493, 0, b'n', 120536, 0, b'n', 120645, 0, b'n', 120739, 0, b'n', 120937, 0, b'n', 121185, 0, b'n', 121472, 0, b'n', 121679, 0, b'n', 123128, 0, b'n', 123206, 0, b'n', 123410, 0, b'n',
    # b'trailer', '<', b'/Size', 30, b'/Root', 15, 0, b'R', b'/Info', 16, 0, b'R', b'/ID', '[', bytearray(b'\x9f\xf0\x1e\x89\xfb^r\xed\xbeq{\x8fT\xb8Z('), bytearray(b'\x9f\xf0\x1e\x89\xfb^r\xed\xbeq{\x8fT\xb8Z('), ']', b'/Prev', 119711, '>']
    def parse_xref_table(self,objs):
        i=1
        while i<len(objs) and objs[i]!=b'trailer':
            if i+1>=len(objs) or type(objs[i])!=int or type(objs[i+1])!=int:
                self.err("XREF: error! invalid subsection header: %s"%(str(objs[i:i+2])))
                return
            oid=objs[i]
            objn=objs[i+1]
            if self.debug: print("XREF: parsing oid range %d-%d"%(oid,oid+objn-1))
            i+=2
            for j in range(objn):
                if i+2>=len(objs):
                    self.err("XREF: error! end of buffer before trailer")
                    return
                if objs[i+2]==b'n' and type(objs[i])==int and objs[i]!=0: self.xref.setdefault(oid+j,(objs[i]+self.base,objs[i+1]))
                elif objs[i+2]==b'n' and objs[i]==0: self.xref_zero.add(oid+j)   # "0000000000 00000 n", l. check_xref_zero
                elif objs[i+2]==b'f':
                    if oid==1 and i==3 and objs[i+1]==65535: # first node is free but id #1 instead of #0
                        print("XREF: Warning, bad OID for root node! fixing...")
                        oid=0
                else:
                    self.err("XREF: error! invalid type: i=%d j=%d o: %s"%(i,j,str(objs[i:i+3])))
                i+=3
        if i>=len(objs): self.err("XREF: error! missing trailer")

    # Binary xref table!   /W [1 2 1]  /Index [0 10 ...]  /Size 10
    def parse_xref_stream(self,objs,stream):
        try:
            w=[int(x) for x in objs_value(objs,b'/W')]
            size=int(objs_value(objs,b'/Size')[0])
            index=[int(x) for x in (objs_value(objs,b'/Index') or [0,size])]
            if len(w)!=3 or min(w)<0 or len(index)%2: raise ValueError
        except Exception:
            self.err("XREF: invalid binary xref header: /W=%s /Size=%s /Index=%s"%(str(objs_value(objs,b'/W')),str(objs_value(objs,b'/Size')),str(objs_value(objs,b'/Index'))),2)
            return
        dd=stream.decode(predictor=True)
        if stream.error:
            self.err("XREF: binary xref decoding error: "+stream.error,2)
            if 'ZLIB: Error -3' in stream.error or 'adler32 checksum mismatch' in stream.error: self.corrupt+=1
        if stream.note: print("XREF: binary xref: "+stream.note)
        if self.debug: print("XREF binary: W=%s Index=%s"%(str(w),str(index)),dd.hex(' '))
        rl=sum(w)
        if rl==0:
            self.err("XREF: binary xref: invalid /W %s"%(str(w)))
            return
        def field(row,a,n,default):
            return int.from_bytes(row[a:a+n],'big') if n else default
        pos=0
        for k in range(0,len(index),2):
            for j in range(index[k+1]):
                row=dd[pos:pos+rl]
                pos+=rl
                if len(row)<rl:
                    self.err("XREF: binary xref table too short (%d bytes, oid #%d)"%(len(dd),index[k]+j))
                    return
                t=field(row,0,w[0],1)
                f2=field(row,w[0],w[1],0)
                f3=field(row,w[0]+w[1],w[2],0)
                if t==1 and f2==0: self.xref_zero.add(index[k]+j)
                elif t==1: self.xref.setdefault(index[k]+j,(f2+self.base,f3))
                elif t==2: self.xref_stm.setdefault(index[k]+j,(f2,f3))
        if pos<len(dd): print("XREF: %d bytes left in binary xref table"%(len(dd)-pos))  # elofordul valid file-okban, olvasast nem zavarja

    # verify xref if available:
    def verify_xref(self,pstart,pend):
        d=self.d
        if self.debug and self.xref: print("XREF dom:", self.xref)
        bad=[]
        for oid in self.xref:
          try:
            pos,gen=self.xref[oid]
            if pos<pstart or pos+5>=pend:
                bad.append((oid,pos,"not in range %d - %d"%(pstart,pend)))
                continue
            e=pos
            while e<pend and e<pos+4 and d[e] in WHITESPACE: e+=1
            m=re_objstart.match(d,e)
            if m and int(m.group(1))==oid and int(m.group(2))==gen: continue   # OK!
            bad.append((oid,pos,"data: %s"%(str(d[pos:pos+16]))))
          except Exception:
            bad.append((oid,self.xref[oid],"invalid entry"))
        for oid,pos,why in bad: self.badxref.add(oid)
        if bad: self.report_badxref(bad)

    # a rossz xref bejegyzeseket nem egyenkent szamoljuk (egy iro program hibaja szazakat is okozhat), hanem
    # osszesitve, es ha lehet, a jelleguket is megnevezzuk
    def report_badxref(self,bad):
        d=self.d
        for i,(oid,pos,why) in enumerate(bad):
            if i<5 or self.debug: print("XREF: oid #%s pos=%s BAD! %s"%(str(oid),str(pos),why))
        if len(bad)>5 and not self.debug: print("XREF: ... (%d more)"%(len(bad)-5))
        n=len(bad)
        if n==1:
            oid,pos,why=bad[0]
            self.err("XREF: oid #%s pos=%s BAD! %s"%(str(oid),str(pos),why))
            return
        poss=[pos for oid,pos,why in bad]
        if n>=3 and len(set(poss))==1:
            self.err("XREF: bogus xref table: all %d entries point to offset %s"%(n,str(poss[0])),2)
            return
        other=before=0
        kmax=0
        for oid,pos,why in bad:
            if type(pos)!=int or pos<0 or pos>=len(d): continue
            m=re_objstart.search(d,pos,pos+80)
            if not m: continue
            if int(m.group(1))==oid:
                before+=1
                kmax=max(kmax,m.start()-pos)
            elif m.start()-pos<=4: other+=1
        if n>=3 and other>=n*0.6: self.err("XREF: %d/%d entries point to other objects (misnumbered xref table)"%(n,len(self.xref)),2)
        elif n>=3 and before>=n*0.8: self.err("XREF: %d/%d entries point up to %d bytes before the object"%(n,len(self.xref),kmax),1)
        else: self.err("XREF: %d/%d entries point to wrong positions"%(n,len(self.xref)),2)

    # a binaris xref szerint object streamben levo obj-ek tenyleg ott vannak-e?
    def verify_xref_stm(self):
        if self.opaque(): return  # (vissza nem fejtheto) titkositott file-nal az objstm-eket nem bontjuk ki
        missing={}
        for oid,(stm,idx) in self.xref_stm.items():
            if stm in self.objstm and oid in self.objstm[stm]: continue
            missing[stm]=missing.get(stm,0)+1
        for stm,n in missing.items():
            if stm in self.objstm: self.err("XREF: %d objects not found in object stream #%d"%(n,stm))
            else: self.err("XREF: object stream #%d not found (%d objects)"%(stm,n))

    def parse_stream(self,oid,objs,stream):
        self.check_stream_length(stream)
        if len(objs)>3 and objs[2]==b'obj': resolve_filter(stream,objs_tree(objs,3)[0],self.refval)
        top=top_dict(objs)
        is_file=top.get(b'/Type')==b'/EmbeddedFile'   # (a /Type nelkuli csatolmanyt a Filespec /EF-je alapjan a name_files veszi ki)
        if not is_file: self.filestreams.pop(oid,None)   # (ugyanennek az obj-nek egy korabbi valtozata volt csatolmany)
        # minden streamet kitomoritunk (tomoritesi hibak keresese). titkositott file-nal ennek nincs ertelme,
        # ott csak a csatolmanyt vesszuk ki (ahogy van), es a dekodolasi hibakat nem szamoljuk.
        if self.opaque() and not is_file: return
        if top.get(b'/Type')==b'/XRef': return  # ezt a parse_xref mar kibontotta es ellenorizte
        is_objstm=top.get(b'/Type')==b'/ObjStm'
        # titkositott file-nal a csatolmanyt nyersen adjuk vissza (ugysem tudjuk kibontani)
        dd=stream.data if self.opaque() else stream.decode(predictor=is_objstm or is_file)
        if stream.error and not self.opaque():
            self.err("STREAM: decoding error in obj #%d: %s"%(oid,stream.error))
            self.decerr+=1
            if 'ZLIB: Error -3' in stream.error or 'adler32 checksum mismatch' in stream.error: self.corrupt+=1
        if stream.note and not self.opaque():
            print("STREAM: obj #%d: %s"%(oid,stream.note))

        if is_file:
            print("FILESTREAM.size=%d/%s"%(len(dd),str(top.get(b'/Length'))))
            self.filestreams[oid]=len(self.content)
            self.add_content(dd,"pdfstream.dat")

        if is_objstm and not self.opaque(): # ebben lehet /URI, /JS elrejtve...
            self.parse_objstm(oid,top,dd)

    # adatvesztes (vagy beszurt adat) egy stream belsejeben: az utana kovetkezo osszes xref bejegyzes ugyanannyival
    # csuszik el, es a stream hossza pont ennyivel ter el a /Length-tol (pl. hibas masolas, felbeszakadt es rosszul
    # folytatott letoltes). A hiany helye es merete ismert.
    def check_gap(self):
        if len(self.badxref)<3 or not self.len_mismatch: return
        starts=self.obj_starts()
        rows=[]
        for oid in self.badxref:
            pos,gen=self.xref[oid]
            if type(pos)!=int or type(gen)!=int or not (oid,gen) in starts: return
            P=min(starts[(oid,gen)],key=lambda x:abs(x-pos))
            rows.append((pos,P-pos))
        deltas=set(dl for pos,dl in rows)
        if len(deltas)!=1: return
        dl=deltas.pop()
        first=min(pos for pos,x in rows)
        for spos,diff in self.len_mismatch:
            if spos<first and abs(diff-dl)<=2 and dl!=0:
                msg="GAP: %d bytes %s inside the stream at offset %d (damaged copy?), the rest of the file is shifted (%d xref entries)"%(abs(diff),"missing" if diff<0 else "inserted",spos,len(rows))
                print(msg)
                self.errors.insert(0,(10,msg))
                return

    # a stream tenyleges hossza vs. a /Length: a sorvege-konverzio a streamek hosszat pont a
    # beszurt/torolt CR-ek szamaval valtoztatja meg
    def check_stream_length(self,stream):
        if not stream.declared or stream.endpos==None: return
        region=self.d[stream.pos:stream.endpos]
        L=stream.declared
        # a /Length utan csak whitespace van az endstream-ig: stimmel
        # (az adat maga is vegzodhet sorvegere, es az endstream elotti sorvege el is maradhat)
        if len(region)>=L and len(region)-L<=8 and all(c in WHITESPACE for c in region[L:]):
            self.len_ok+=1
            return
        # az endstream elotti sorvege nem resze az adatnak
        if region.endswith(b'\r\n'): region=region[:-2]
        elif region.endswith(b'\n') or region.endswith(b'\r'): region=region[:-1]
        diff=len(region)-stream.declared
        if diff: self.len_mismatch.append((stream.pos,diff))
        if diff==0: self.len_ok+=1
        elif diff>0 and diff<=region.count(b'\r\n'): self.len_crlf+=1
        elif diff<0 and -diff<=region.count(b'\n'): self.len_lf+=1
        else: self.len_other+=1

    # hol van valojaban az utolso xref szekcio (ASCII 'xref' vagy /Type /XRef obj), a startxref elott?
    def find_last_xref(self,oend):
        d=self.d
        x=self.rfind_xref(0,oend)
        start=max(0,oend-65536)
        m=None
        for m in re_xreftype.finditer(d,start,oend): pass
        if m:
            o=None
            for o in re_objstart.finditer(d,max(0,m.start()-4096),m.start()): pass
            if o: x=max(x,o.start())
        return x

    # LF -> CRLF (vagy CRLF -> LF) serules felismerese: a file-t szoveges modban vittek at
    # (tipikusan base64 nelkul kuldott email, vagy ASCII modu FTP), igy a sorvegek -- a binaris
    # streamekben levo 0A byte-okkal egyutt -- megvaltoztak. Jelek:
    #  - a streamek hossza a /Length-hez kepest pont annyival nagyobb, ahany CRLF van bennuk (legfeljebb)
    #  - a startxref annyival mutat a tenyleges xref ele, ahany CRLF van elotte (legfeljebb)
    #  - az xref bejegyzesek ugyanigy csusznak el (a file-ban elorehaladva monoton novekvo mertekben)
    # A visszaalakitas nem megbizhato (a binaris adatban eredetileg is lehet 0D 0A), ezert csak jelezzuk.
    # a file-ban talalhato obj fejlecek: (oid,gen) -> [poziciok]
    # a hivatkozott /Length ("12 0 R") erteke: a fajlban levo "12 0 obj <szam> endobj" (az utolso elofordulas,
    # incremental update-nel az ervenyes; a rossz ertek nem art, mert csak endstream-mel megerositve hasznaljuk)
    def resolve_length(self,oid,gen):
        # eloszor az xref szerinti helyen (gyors); a teljes file obj_starts() terkepe csak ha ott nincs meg
        x=self.xref.get(oid)
        if x and x[1]==gen and type(x[0])==int:
            p=x[0]
            while p<len(self.d) and p<x[0]+4 and self.d[p] in WHITESPACE: p+=1
            m=re_lenobj.match(self.d,p)
            if m and int(m.group(0).split()[0])==oid: return int(m.group(1))
        for pos in reversed(self.obj_starts().get((oid,gen),[])):
            m=re_lenobj.match(self.d,pos)
            if m: return int(m.group(1))
        return None

    # a hivatkozott obj erteke a file-bol, a feldolgozas kozben (a get_obj meg nem hasznalhato: a kesobbi obj-ek nincsenek meg
    # a dom-ban): az xref szerinti helyen, vagy a file-beli utolso elofordulasa; mas ertek valtozatlan. (/Filter, /DecodeParms)
    def refval(self,v,depth=0):
        if not (type(v)==tuple and len(v)==2 and v[0]=='R') or depth>8: return v
        x=self.xref.get(v[1])
        pos=x[0] if x and type(x[0])==int and re_objstart.match(self.d,x[0]) else None
        if pos is None: pos=self.last_start(v[1])
        if pos is None: return None
        q,objs,s=parse_pdf_obj(self.d,pos,len(self.d),stop=b'endobj',err=lambda m: None,lenref=self.resolve_length)
        if len(objs)<=3 or objs[2]!=b'obj': return None
        return self.refval(objs_tree(objs,3)[0],depth+1)

    def obj_starts(self):
        if self._starts==None:
            self._starts={}
            for mo in re_objstart.finditer(self.d):
                self._starts.setdefault((int(mo.group(1)),int(mo.group(2))),[]).append(mo.start())
        return self._starts

    # egy obj szam utolso fejlecenek pozicioja a file-ban (barmelyik generacio), vagy None. Egyszer epul fel: a refval
    # eddig minden hivatkozasnal vegigment az obj_starts-on, ami sok hivatkozott /Filter-nel negyzetes ido volt
    # (30 000 ilyen stream, 3.7 MB-os file: 25 s).
    def last_start(self,oid):
        if self._last==None:
            self._last={}
            for (o,g),ps in self.obj_starts().items():
                if ps[-1]>self._last.get(o,-1): self._last[o]=ps[-1]
        return self._last.get(oid)

    # "0000000000 00000 n" bejegyzesek: sok iro program (foleg a macOS Quartz) a hasznalaton kivuli obj szamokat
    # "f" helyett igy irja be. A nem letezo obj-re mutato hivatkozas null (spec), az olvasok is igy kezelik,
    # ezert ez nem hiba. (2026-09: a tesztkorpuszban 466 ilyen file, egyikben sem letezett a 0-s obj,
    # es mind megnyilt PDFKit-tel.) Hiba csak akkor, ha az obj megis letezik: akkor tenyleg elveszett az offsetje.
    def check_xref_zero(self):
        # (az xref stream a sajat bejegyzesebe gyakran 0-t ir: a startxref ugyis megtalalja, nem hiba)
        zero=[oid for oid in self.xref_zero if not oid in self.xref and not oid in self.xref_stream_oids]
        if not zero: return
        oids=set(k[0] for k in self.obj_starts())
        found=sorted(oid for oid in zero if oid in oids)
        if found and len(found)==len(zero) and not self.xref and len(zero)>=3:
            self.err("XREF: bogus xref table: all %d entries are 0, the objects exist"%(len(zero)))
        elif found: self.err("XREF: %d/%d entries with offset 0 for existing objects (e.g. #%d)"%(len(found),len(zero),found[0]))
        else: print("XREF: %d unused object numbers marked in use with offset 0 (e.g. macOS Quartz)"%(len(zero)))

    # az xref bejegyzesek elcsuszasa sorvege-konverziora utal-e? return: +1 (LF->CRLF), -1 (CRLF->LF), 0 (nem), bejegyzesek szama
    def check_xref_shift(self):
        if len(self.badxref)<3: return 0,0
        d=self.d
        starts=self.obj_starts()
        rows=[]
        for oid in self.badxref:
            pos,gen=self.xref[oid]
            if type(pos)!=int or type(gen)!=int or not (oid,gen) in starts: continue
            P=min(starts[(oid,gen)],key=lambda x:abs(x-pos))
            rows.append((pos,P-pos,P))
        rows.sort()
        if len(rows)<3: return 0,0
        deltas=[x[1] for x in rows]
        if len(set(deltas))<2: return 0,0   # allando eltolas: nem sorvege (pl. szemet a header elott)
        if all(x>0 for x in deltas) and deltas==sorted(deltas):
            cnt=self.counts_upto(b'\r\n',[P for pos,dl,P in rows])
            if all(dl<=cnt[P] for pos,dl,P in rows): return 1,len(rows)
        if all(x<0 for x in deltas) and deltas==sorted(deltas,reverse=True):
            cnt=self.counts_upto(b'\n',[P for pos,dl,P in rows])
            if all(-dl<=cnt[P] for pos,dl,P in rows): return -1,len(rows)
        return 0,0

    # d.count(needle,0,P) minden megadott P-re, de egy menetben (a bejegyzesenkenti file-eleji szamlalas
    # negyzetes ideju volt sok rossz xref bejegyzesnel). return: {P: darab}
    def counts_upto(self,needle,positions):
        res={}
        n=0
        last=0
        for P in sorted(set(positions)):
            # a hatart atlogo talalatot (pl. '\r' | '\n') az elozo szakasz nem szamolta, itt kell
            if P>last: n+=self.d.count(needle,max(0,last-(len(needle)-1)),P)
            last=max(last,P)
            res[P]=n
        return res

    def check_transfer(self):
        n,m,o=self.len_crlf,self.len_lf,self.len_other
        if n==0 and m==0 and len(self.badxref)<3: return
        d=self.d
        xdelta=0
        xsign=0    # a startxref elcsuszasanak iranya: +1 elore (LF->CRLF), -1 hatra (CRLF->LF)
        xok=None   # a startxref elcsuszasa lehet-e sorvege-konverzio (legfeljebb annyi, ahany sorvege elotte van)
        if self.startxref:
            so,oend=self.startxref
            x=self.find_last_xref(oend)
            if x>=0 and x!=so:
                xdelta=x-so
                xsign=1 if xdelta>0 else -1
                if xdelta>0: xok= xdelta<=d.count(b'\r\n',0,x)
                else: xok= -xdelta<=d.count(b'\n',0,x)
        if self.debug: print("TRANSFER: streams ok=%d crlf=%d lf=%d other=%d  startxref delta=%d %s"%(self.len_ok,n,m,o,xdelta,str(xok)))
        xs,xn=self.check_xref_shift()
        if self.debug: print("TRANSFER: xref entries shift=%d (%d entries)"%(xs,xn))
        # tobb stream egyertelmuen erre utal, vagy egy stream + a startxref is, vagy az xref bejegyzesek
        if n>m and (n>=2 and n>=3*(o+m) or n>=1 and o+m==0 and xok) or xs>0 and m==0:
            kind="LF -> CRLF"
            sign=1
            cnt=n
        elif m>n and (m>=2 and m>=3*(o+n) or m>=1 and o+n==0 and xok) or xs<0 and n==0:
            kind="CRLF -> LF"
            sign=-1
            cnt=m
        else:
            return
        if xs==-sign: return                            # az xref bejegyzesek ellentmondanak
        if xsign and (xsign!=sign or not xok): return   # a startxref ellentmond
        ev=[]
        if cnt: ev.append("%d/%d streams changed by the number of line endings"%(cnt,n+m+o+self.len_ok))
        if xn: ev.append("%d xref entries shifted"%(xn))
        msg="TRANSFER: %s line ending conversion damage (text mode transfer, e.g. email without base64 / ASCII FTP): %s"%(kind,", ".join(ev))
        if xok: msg+=", startxref off by %d"%(xdelta)
        msg+=", binary header comment: %s"%("yes" if self.binheader else "NO")
        # szoveges file-nal (32 alatt csak TAB/CR/LF) a sorvegek valtozasa a tartalmat nem erinti (csak whitespace),
        # akkor sem, ha a vegyes eredeti sorvegek miatt nem alakithato vissza: figyelmeztetes. Binaris adatnal is csak
        # figyelmeztetes, ha a stream adatot nem erte el a konverzio: minden stream hossza stimmel, es mind hibatlanul
        # kibonthato (pl. a Flate streamekben nem volt 0D 0A). Kulonben serules (a streamek tartalma megvaltozott).
        w=DAMAGE
        if not len(d.translate(None,NOT_CTRL)):
            msg+=", text only file (content not affected)"
            w=5
        elif n+m+o==0 and self.decerr==0 and self.len_ok>0:
            msg+=", stream data not affected (all %d stream lengths match, no decoding errors)"%(self.len_ok)
            w=5
        print(msg)
        self.errors.insert(0,(w,msg))

    # a sorvege-serules visszaalakitasa, ha egyertelmu: a startxref nem ervenyes szakaszra mutat (sem a headerhez relativan,
    # sem abszolut), es a %PDF headertol az utolso startxref %%EOF-jaig tarto reszben (hdr: a header pozicioja; az elotte
    # levo szemetet es a %%EOF utani farkat -- nulla padding, html, mas file maradeka -- nem nezzuk es nem is bantjuk)
    # nincs binaris adat (32 alatti byte csak TAB, LF, CR), es
    #  - nincs benne CR, csak LF: LF -> CRLF visszaalakitassal probalkozunk (CRLF -> LF serules)
    #  - pontosan annyi CR van, ahany LF, es mind CRLF par: CRLF -> LF visszaalakitassal (LF -> CRLF serules)
    # Mas esetben (kevert sorvegek, binaris adat) nem kiserletezunk, a check_transfer jelzi a serulest.
    # Ellenorzes: a visszaalakitott adatban a startxref ervenyes szakaszra mutat. return: (kind,db,data) vagy None
    # (A parse() elejen fut, a startxref-et maga olvassa ki; a parse() utana ugyanugy ujraolvassa.)
    def eol_repair(self,hdr):
        d=self.d
        q=d.rfind(b'startxref',hdr)
        m=re.match(rb'startxref[\x00\t\n\x0c\r ]+(\d{1,10})',d[q:q+32]) if q>=0 else None
        if not m: return None
        o=int(m.group(1))
        if self.section_at(hdr+o) or self.section_at(o): return None   # a startxref jo, nincs mit javitani
        # a vizsgalt (es javitott) resz vege: a startxref sora, es ha kozvetlenul utana ott a %%EOF (nem mindig van!),
        # az is a sorvegevel. (NUL nem szamit whitespace-nek: hianyzo %%EOF + nulla padding eseten az mar a farok)
        e=q+m.end()
        e+=re.match(rb'[\t\n\r ]*(?:%%EOF)?(?:\r\n|\r|\n)?',d[e:e+32]).end()
        body=d[hdr:e]
        if len(body.translate(None,NOT_CTRL)): return None   # binaris adat: 0D 0A eredetileg is lehetett benne
        cr=body.count(b'\r')
        lf=body.count(b'\n')
        if cr==0 and lf:
            kind,cnt,body="CRLF -> LF",lf,body.replace(b'\n',b'\r\n')
        elif cr==lf and body.count(b'\r\n')==cr:
            kind,cnt,body="LF -> CRLF",cr,body.replace(b'\r\n',b'\n')
        else:
            return None
        fixed=d[:hdr]+body+d[e:]   # (a header elotti szemet es a farok valtozatlan)
        if self.section_at(hdr+o,fixed) or self.section_at(o,fixed): return kind,cnt,fixed
        return None

    # felulirt file: egy teljes pdf utan (az utolso elotti %%EOF-ig) egy regebbi / masik (hosszabb) valtozat vege all, a
    # sajat xref-jevel es %%EOF-javal (a file-t csonkolas nelkul irtak felul). A maradek egy obj kozepen kezdodik (nem
    # incremental update), es az utolso xref rossz, az elotte levo startxref viszont ervenyes szakaszra mutat. A file
    # vegerol olvaso nezok (Acrobat, PDFKit) a rossz xref-et hasznaljak, es nem nyitjak meg: serules.
    # (Ha a maradek nem er %%EOF-ra, azt a check_truncated jelzi JUNK-kent: ott a nezok a jo xref-et talaljak.)
    def check_overwritten(self):
        d=self.d
        if len(self.badxref)==0: return
        last=d.rfind(b'%%EOF')
        prev=d.rfind(b'%%EOF',0,last)
        if prev<0: return
        t=d[prev+5:last].lstrip(WHITESPACE)
        if not t or re_objstart.match(t) or t.startswith(b'xref'): return   # incremental update / linearizalt file
        q=d.rfind(b'startxref',0,prev)
        m=re.match(rb'startxref[\x00\t\n\x0c\r ]+(\d{1,10})',d[q:q+40]) if q>=0 else None
        if not m: return
        o=int(m.group(1))
        if not (self.section_at(o+self.base) or self.section_at(o)): return
        msg="JUNK: %d bytes of an older / other version's data after the %%%%EOF at %d, with its own xref and %%%%EOF at the end (overwritten without truncation, readers using the last xref fail)"%(len(d)-prev-5,prev)
        print(msg)
        self.errors.insert(0,(DAMAGE,msg))

    # quoted-printable kodolt file (dekodolatlan email csatolmany): a sorok nagy resze "=" soft line break-kel er veget,
    # es sok =XX escape van benne. (Valodi pdf-ben a soft line break-szeru "=" sorvegek aranya legfeljebb par %.)
    def check_encoded(self):
        d=self.d
        soft=d.count(b'=\n')   # (a "=\r\n" is "\n"-re vegzodik, de a "=\r\n" "=\n"-et nem tartalmaz)
        soft+=d.count(b'=\r\n')
        if soft<20 or soft*4<d.count(b'\n'): return
        hx=len(re.findall(rb'=[0-9A-F]{2}',d))
        if hx<20: return
        msg="ENCODED: quoted-printable encoded file (not decoded, e.g. email attachment): %d soft line breaks, %d =XX escapes"%(soft,hx)
        print(msg)
        self.errors.insert(0,(DAMAGE,msg))

    # titkositott, de nem visszafejtheto (felhasznaloi jelszo kell, vagy ismeretlen titkositas): a stringek es a streamek
    # tartalmat nem latjuk, ezeket nem elemezzuk (a csatolmanyt nyersen adjuk vissza)
    def opaque(self):
        return bool(self.encrypt) and not self.crypt

    # a Standard security handler kulcsa ures felhasznaloi jelszoval (ISO 32000-2 7.6.4.3), es annak ellenorzese.
    # Siker eseten self.crypt-be kerul, kulonben a file titkositott marad (opaque).
    def setup_crypt(self):
        if self.encrypt<0:
            print("CRYPT: direct /Encrypt dictionary, not decrypted")
            return
        x=self.xref.get(self.encrypt)
        pos=x[0] if x and type(x[0])==int else None
        if pos is None or not re_objstart.match(self.d,pos):
            st=self.obj_starts().get((self.encrypt,x[1] if x and type(x[1])==int else 0))
            pos=st[-1] if st else None
        if pos is None:
            print("CRYPT: /Encrypt obj #%d not found"%(self.encrypt))
            return
        q,objs,stream=parse_pdf_obj(self.d,pos,len(self.d),stop=b'endobj',lenref=self.resolve_length)
        top=top_dict(objs)
        g=lambda k: top[k].get() if type(top.get(k))==PDFString else b''
        O,U,OE,UE=g(b'/O'),g(b'/U'),g(b'/OE'),g(b'/UE')
        V=top.get(b'/V') if type(top.get(b'/V'))==int else 0
        R=top.get(b'/R') if type(top.get(b'/R'))==int else 0
        P=top.get(b'/P') if type(top.get(b'/P'))==int else 0
        L=top.get(b'/Length') if type(top.get(b'/Length'))==int else 40
        meta=top.get(b'/EncryptMetadata')!=b'false'
        # V4+: a crypt filterek (/CF), mindegyik a sajat /CFM-jevel: /V2 RC4, /AESV2 es /AESV3 AES, /None (vagy ha nincs
        # megadva: ez az alapertelmezes) nincs titkositva. Eddig az elso /CFM dontott, es ami nem AES volt, az RC4: a
        # /CFM /None filterrel irt (titkositatlan) adatot RC4-gyel "visszafejtettuk", szemet lett belole.
        # filters: nev -> (mod, kulcshossz byte-ban vagy None, AESV2-e)
        tree=objs_tree(objs,3)[0] if len(objs)>3 else None
        cf=self.refval(tree.get(b'/CF')) if type(tree)==dict else None
        filters={}
        for name,f in (cf.items() if type(cf)==dict else ()):
            f=self.refval(f)
            if type(f)!=dict or name==b'/Identity': continue
            m,l=self.refval(f.get(b'/CFM')),self.refval(f.get(b'/Length'))
            filters[name]=('aes' if m in (b'/AESV2',b'/AESV3') else 'none' if m in (None,b'/None') else 'rc4',
                           (l if l<=32 else l//8) if type(l)==int and l>0 else None,m==b'/AESV2')
        # (/StmF /StrF alapertelmezese a spec szerint /Identity: nincs titkositva; a /CF-ben nem szereplo nev is az)
        used=[filters.get(top.get(k),('none',None,False)) for k in (b'/StmF',b'/StrF')] if V>=4 else []
        stm=used[0][0] if V>=4 else 'rc4'
        strf=used[1][0] if V>=4 else 'rc4'
        # V4: a kulcshossz a crypt filter /Length-e (byte-ban, egyes irok bitben), ha van; AESV2-nel mindig 16 byte
        # (a felso szintu /Length elmaradhat, az alapertelmezett 40 bit itt rossz lenne)
        cfl=next((u[1] for u in reversed(used) if u[1]),None)
        aesv2=any(u[2] for u in used)
        # /StmF es /StrF is /Identity: titkositva csak az lehet, ami a sajat /Crypt filterevel ker egy crypt filtert
        # (l. crypt_filter), a kulcshossz ilyenkor azoke
        if V==4 and stm=='none' and strf=='none':
            own=[f for f in filters.values() if f[0]!='none']
            cfl=next((u[1] for u in reversed(own) if u[1]),cfl)
            aesv2=aesv2 or any(u[2] for u in own)
        if top.get(b'/Filter')!=b'/Standard' or not R:
            print("CRYPT: unsupported security handler %s R=%s, not decrypted"%(str(top.get(b'/Filter')),str(R)))
            return
        key=None
        n=32
        if R<=4:
            n=5 if R==2 else max(5,min(16,L//8 if L>=40 else L))   # (/Length bitben; egyes irok byte-ban adjak meg)
            if cfl: n=max(5,min(16,cfl))
            if aesv2: n=16
            if self.fileid is None:
                print("CRYPT: missing /ID, not decrypted")
                return
            k=hashlib.md5(PDF_PAD+O[:32]+struct.pack('<I',P&0xFFFFFFFF)+self.fileid+(b'\xff'*4 if R>=4 and not meta else b'')).digest()
            if R>=3:
                for i in range(50): k=hashlib.md5(k[:n]).digest()
            k=k[:n]
            if R==2: ok=rc4(k,PDF_PAD)==U[:32]
            else:
                c=rc4(k,hashlib.md5(PDF_PAD+self.fileid).digest())
                for i in range(1,20): c=rc4(bytes(b^i for b in k),c)
                ok=c==U[:16]
            if ok: key=k
        elif R in (5,6) and len(U)>=48 and len(UE)>=32:
            h=(lambda salt: hashlib.sha256(salt).digest()) if R==5 else (lambda salt: pdf_hash_2b(b'',salt,b''))
            if h(U[32:40])==U[:32]:
                key=aes_cbc_decrypt(h(U[40:48]),b'\0'*16,UE[:32])
            stm=stm if stm=='none' else 'aes'
            strf=strf if strf=='none' else 'aes'
        desc="V%d R%d %s %d bit"%(V,R,'AES' if 'aes' in (stm,strf) else 'RC4',8*n)
        if key is None:
            print("CRYPT: %s, user password needed: strings and streams are not decrypted"%(desc))
            return
        print("CRYPT: %s, empty user password: decrypting"%(desc))
        self.crypt={'key':key,'n':n,'R':R,'stm':stm,'str':strf,'metadata':meta,'filters':{name:f[0] for name,f in filters.items()}}

    # method: a 'stm' / 'str' alapertelmezes helyett ('none', 'rc4', 'aes': a stream sajat /Crypt filtere)
    def decrypt(self,oid,gen,data,kind,method=None):
        c=self.crypt
        m=method or c[kind]
        if m=='none': return data
        if c['R']>=5: k=c['key']
        else:
            k=hashlib.md5(c['key']+struct.pack('<I',oid)[:3]+struct.pack('<I',gen)[:2]+(b'sAlT' if m=='aes' else b'')).digest()[:min(c['n']+5,16)]
        if m=='rc4': return rc4(k,data)
        if len(data)<32: return b''   # (IV + legalabb egy blokk; az ures string / stream is 32 byte)
        d=aes_cbc_decrypt(k,bytes(data[:16]),bytes(data[16:16+(len(data)-16)//16*16]))
        pad=d[-1] if d else 0
        if 1<=pad<=16 and d.endswith(bytes([pad])*pad): d=d[:-pad]
        return d

    # egy (nem objstm-ben levo) obj stringjeinek es streamjenek visszafejtese helyben. Nem titkositott: az xref stream,
    # az alairas /Contents-e, es /EncryptMetadata false eseten a metaadat stream.
    def decrypt_obj(self,oid,objs,stream):
        gen=objs[1] if len(objs)>1 and type(objs[1])==int else 0
        top=top_dict(objs)
        if top.get(b'/Type')==b'/XRef': return
        sig=b'/ByteRange' in objs
        for i,t in enumerate(objs):
            if type(t)==PDFString and not (sig and objs[i-1]==b'/Contents'):
                t.data=bytearray(self.decrypt(oid,gen,t.data,'str'))
        if stream and not (top.get(b'/Type')==b'/Metadata' and not self.crypt['metadata']):
            stream.data=self.decrypt(oid,gen,stream.data,'stm',self.crypt_filter(objs) if b'/Crypt' in objs else None)

    # A stream sajat /Crypt filtere (/Filter /Crypt, a /DecodeParms /Name-je a crypt filter neve a /CF-bol): a modja
    # ('none': /Identity, nincs nev, vagy nincs ilyen filter; 'rc4'; 'aes'), vagy None, ha a streamnek nincs /Crypt
    # filtere (akkor a /StmF szerinti). Eddig az ilyen streamet (sot minden obj-et, amiben barhol /Crypt nev allt)
    # visszafejtes nelkul hagytuk: /StmF /Identity mellett a nevvel kert filterrel titkositott tartalom rejtve maradt.
    def crypt_filter(self,objs):
        t=objs_tree(objs,3)[0] if len(objs)>3 else None
        if type(t)!=dict: return None
        f=self.refval(t.get(b'/Filter'))
        dp=self.refval(t.get(b'/DecodeParms',t.get(b'/DP')))
        if type(f)==list:
            f=[self.refval(x) for x in f]
            if not b'/Crypt' in f: return None
            i=f.index(b'/Crypt')
            dp=self.refval(dp[i]) if type(dp)==list and i<len(dp) else dp if type(dp)==dict and len(f)==1 else None
        elif f!=b'/Crypt': return None
        name=self.refval(dp.get(b'/Name')) if type(dp)==dict else None
        return self.crypt['filters'].get(name,'none')

    # csonka file (felbeszakadt letoltes / masolas): a vege nullakkal van kitoltve, vagy az utolso %%EOF utan
    # meg obj-ek vannak (pl. linearizalt file-nal csak az elso oldal szekcioja teljes)
    def check_truncated(self):
        d=self.d
        why=[]
        stripped=d.rstrip(b'\x00')
        z=len(d)-len(stripped)
        last=stripped.rfind(b'%%EOF')
        # a file a zaro "startxref N" utan er veget, csak a %%EOF (vagy egy resze) hianyzik: nem csonka
        # (ezt a 'missing EOF' hiba jelzi)
        if re_complete_tail.search(stripped[-64:]): return
        # az utolso %%EOF utan pdf szerkezet (obj, xref, trailer...) kovetkezik: felbeszakadt a file
        # (a %%EOF utani kis szemet / nulla padding viszont nem az)
        after=last>=0 and re_structure.search(stripped,last+5)!=None
        # az EOF utan pdf toredek all, de az EOF elotti dokumentum teljes (az xref minden bejegyzese jo, nincs xref
        # hiba): ez egy regi / masik pdf maradeka (pl. nagyobb file-t felulirtak a csonkolasa nelkul, vagy a file
        # merete blokkmeretre kerekedett), nem csonka file. (2026-09: 50 ilyen a 2. lemezen, mind megnyilt PDFKit-tel.)
        # (ha viszont az EOF utan obj hataron kezdodik egy uj resz, az egy felbeszakadt incremental update: csonka)
        t=stripped[last+5:].lstrip(WHITESPACE) if last>=0 else b''
        boundary=re_objstart.match(t)!=None or t.startswith(b'xref')
        if after and not boundary and self.xref and not self.badxref and not any(m.startswith('XREF') for w,m in self.errors):
            msg="JUNK: %d bytes of leftover PDF data after %%%%EOF (older / other file's data%s)"%(len(stripped)-last-5,", file size is a multiple of 512" if len(d)%512==0 else "")
            print(msg)
            self.errors.insert(0,(1,msg))
            self.leftover=last+5
            return
        if z>=64 and (last<0 or after): why.append("%d zero bytes at the end"%(z))
        if after: why.append("%d bytes with PDF structure after the last %%%%EOF"%(len(stripped)-last-5))
        elif last<0: why.append("no %%EOF")
        if not why: return
        self.truncated=True
        # a file a zaro xref tablaban szakad meg (az utolso endobj utan mar csak a csonka xref tabla van): minden obj
        # megvan, csak az xref / trailer hianyzik, a nezok az obj-ekbol ujraepitik (a tartalom helyreallithato, de a
        # file attol meg csonka). (Ha az utolso endobj utan nincs semmi, az nem biztos: a tovabbi obj-ek is hianyozhatnak.)
        e=stripped.rfind(b'endobj')
        tail=stripped[e+6:].lstrip(WHITESPACE) if e>=0 else b''
        if tail.startswith(b'xref') and not b'trailer' in tail and not b'startxref' in tail:
            why.append("only the final xref table / trailer is missing (all objects complete, content recoverable)")
        elif b'/Linearized' in d[:2048]: why.append("linearized, only the first page section is complete")
        msg="TRUNCATED: incomplete file (e.g. interrupted download or copy): "+", ".join(why)
        print(msg)
        self.errors.insert(0,(10,msg))

    # object stream: "oid1 offs1 oid2 offs2 ... " fejlec (/First byte hosszu), utana az obj-ek
    def parse_objstm(self,oid,top,dd):
        offs=top.get(b'/First')
        onum=top.get(b'/N')
        if type(offs)!=int or type(onum)!=int or offs<0 or offs>len(dd):
            self.err("OBJSTREAM #%d: invalid /First=%s /N=%s"%(oid,str(offs),str(onum)))
            offs=0
            onum=0
        if self.debug: print("OBJSTREAM.offset=%d num=%d data:"%(offs,onum),dd[:offs])
        self.objsnum+=onum
        hdr=dd[:offs].split()
        try:
            pairs=[(int(hdr[k]),int(hdr[k+1])) for k in range(0,len(hdr)-1,2)]
        except ValueError:
            pairs=[]
        if len(hdr)%2 or len(pairs)!=onum:
            self.err("OBJSTREAM #%d: invalid header (%d/%d objs)"%(oid,len(pairs),onum))
        self.objstm[oid]=set(x for x,y in pairs)
        if not pairs:
            # fejlec nelkul: az egeszet egyben vizsgaljuk
            pp,oo,ss=parse_pdf_obj(dd,offs,len(dd),err=self.err)
            if self.debug: print("OBJSTREAM->"+str(oo))
            self.analyze_obj(oid,[oid,0,b'obj']+oo)
            return
        # egy obj vege a rakovetkezo (offset szerint nagyobb) obj kezdete, az utolsoe az adat vege. Nem a fejlec
        # kovetkezo parjabol vesszuk: a spec (ISO 32000-1, 7.5.7) novekvo sorrendet ir elo, de a szabalyserto, rendezetlen
        # fejlecet is turjuk: forditott sorrendnel hamis "invalid offset" hiba lett, ill. tobb obj egy tokenlistaba olvadt.
        sorted_offs=sorted(set(o for x,o in pairs))
        nextoff={o:(sorted_offs[i+1] if i+1<len(sorted_offs) else len(dd)-offs) for i,o in enumerate(sorted_offs)}
        for ooid,ooff in pairs:
            s=offs+ooff
            e=offs+nextoff[ooff]
            if s>len(dd) or e<s:
                self.err("OBJSTREAM #%d: invalid offset for obj #%d: %d"%(oid,ooid,ooff))
                continue
            pp,oo,ss=parse_pdf_obj(dd,s,e,err=self.err)
            if self.debug: print("OBJSTREAM #%d -> #%d: %s"%(oid,ooid,str(oo)))
            self.analyze_obj(ooid,[ooid,0,b'obj']+oo)

    # egy obj vizsgalata: URI, JS, csatolmany neve, oldalak
    def analyze_obj(self,oid,objs):
        top=top_dict(objs)

#        if oid==uriobjid and type(objs[3])==PDFString:
        if len(objs)>3 and type(objs[3])==PDFString:
            uri=objs[3].get()
            self.strobjs[oid]=uri
            if oid==self.uriobjid or b'script' in uri or b'http' in uri:
                print("OBJSTREAM.URI.obj="+str(uri))

        # [29, 0, b'obj', '<', b'/Type', b'/Action', b'/S', b'/URI', b'/URI', 30, 0, b'R', '>', b'endobj']
        # find /URI in object:
        i=0
        while not self.opaque():
            try:
                i=objs.index(b'/URI',i)
                i+=1
#                print(type(objs[i]))
#                print(objs[i])
                if type(objs[i])==PDFString:
                    print("OBJSTREAM.URI="+str(objs[i].get()))
                    self.urls.append(objs[i].get())
                if type(objs[i])==int:
                    self.uriobjid=objs[i]
                    if i+2<len(objs) and objs[i+2]==b'R': self.urlrefs.append(objs[i])
            except Exception:
                break

        # filespec obj-ek nevei (a Launch action /F hivatkozasainak feloldasahoz, objstm-ben levoknel is)
        if top.get(b'/Type')==b'/Filespec' or b'/UF' in top:
            self.fsobjs[oid]=[text_bytes(v.get()) for k,v in top.items() if k in (b'/F',b'/UF',b'/DOS',b'/Unix',b'/Mac') and type(v)==PDFString]

        # find FIle attachment in object: a csatolmanyt a Filespec /EF kulcsa jelzi, nem a /Type (az hianyozhat, vagy /F is
        # lehet), es a Filespec nem csak onallo obj lehet, hanem beagyazva is allhat (annotacio /FS, /EmbeddedFiles nevfa).
        # A nev es a hivatkozott streamek feloldasa a vegen (name_files): a sorrendjuk a file-ban tetszoleges.
        if b'/EF' in objs: self.filespecs+=dicts_with(objs,b'/EF')
        # (csatolmany nelkuli Filespec: Launch / GoToR action celja)
        if top.get(b'/Type')==b'/Filespec' and not b'/EF' in top: self.filespec_name(top)

        # find Javascript (minden elofordulast, egy obj-ben tobb action is lehet)
        i=0
        while True:
            try:
                i=objs.index(b'/JS',i)+1
            except ValueError:
                break
            if i>=len(objs): break
            js=objs[i]
            if type(js)==int and i+2<len(objs) and objs[i+2]==b'R':
                print("JSCR: -> obj #%d"%(js))
                self.jsrefs[js]=True  # a hivatkozott obj-et a vegen keressuk meg
                continue
            if type(js)==PDFString: js=js.get()
            print("JSCR: %d bytes: %s"%(len(js) if type(js)==bytes else 0,str(js)[:256]))   # (a content-be a teljes JS kerul)
            if type(js)==bytes: self.add_content(js,"pdfstream.js")

        # Launch action (program / file inditasa): a celjat (/F file, /Win /F /P parameterek...) kinyerjuk, mint a JS-t.
        # Az egesz action dict-et nezzuk (az /F a /S /Launch elott is allhat), a hivatkozott /F-et a vegen oldjuk fel.
        i=0
        while True:
            try:
                i=objs.index(b'/Launch',i)+1
            except ValueError:
                break
            if i<2 or objs[i-2]!=b'/S': continue   # (i<2 csak elvi eset: az objs mindig "oid gen obj"-jal kezdodik)
            start=i-2
            depth=0
            while start>0:
                start-=1
                t=objs[start]
                if t=='>' or t==']': depth+=1
                elif t=='<' or t=='[':
                    if depth==0: break
                    depth-=1
            parts=[]
            refs=[]
            depth=0
            k=start+1
            while k<len(objs):
                t=objs[k]
                if t=='<' or t=='[': depth+=1
                elif t=='>' or t==']':
                    if depth==0: break
                    depth-=1
                elif type(t)==PDFString: parts.append(text_bytes(t.get()))
                elif t in (b'/Win',b'/Unix',b'/Mac',b'/F',b'/P',b'/D',b'/O'):
                    # (beagyazott Filespec: /F << /Type /Filespec /F (x) >> -> "/F x", nem "/F /F x")
                    if not parts or parts[-1]!=t: parts.append(t)
                elif type(t)==int and k+2<len(objs) and type(objs[k+1])==int and objs[k+2]==b'R':
                    if objs[k-1]==b'/F': refs.append(t)
                    k+=2
                k+=1
            target=b' '.join(parts)
            if refs: self.launchrefs.append((target,refs))
            else:
                print("LAUNCH: "+str(target))
                self.add_content(target,"pdfstream.launch")

        if top.get(b'/Type')==b'/Catalog': self.catalog=oid
        if top.get(b'/Type')==b'/Page': self.pagecnt+=1
        if top.get(b'/Type')==b'/Pages' and type(top.get(b'/Count'))==int:
            if self.pagenum==None or top[b'/Count']>self.pagenum: self.pagenum=top[b'/Count']  # a gyoker /Pages-ben van a teljes szam

    # egy Filespec fajlneve (a kiirassal), vagy None (nincs, ures, vagy titkositott)
    def filespec_name(self,fs):
        if self.opaque(): return None
        for k in (b'/UF',b'/F',b'/Unix',b'/Mac',b'/DOS'):
            v=fs.get(k)
            if b'/EF' in fs: v=self.deref(v)   # (/UF 12 0 R; csak a name_files-bol, ott mar megvan minden obj)
            name=decode_filename(v.get()) if type(v)==PDFString else ''
            if name:
                # (A nem ASCII karakterek \uXXXX alakban, igy a kimenet kodolasatol fuggetlen; a tobbi -- a \ is -- valtozatlan,
                # nem repr/ascii, ami megduplazna)
                print("FILESPEC.name=%s%s"%(name.encode('ascii','backslashreplace').decode('ascii'),", embedded file" if b'/EF' in fs else ""))
                return name
        return None

    # a csatolmanyok a Filespec-ek /EF << /F 12 0 R /UF 12 0 R >> (vagy /EF 39 0 R: kulon obj-ban levo dict) hivatkozasai
    # alapjan: a stream megkapja a fajlnevet (nev nelkul pdfstream.dat marad). Ha a streamen nincs /Type /EmbeddedFile
    # (a szabvany szerint elhagyhato), a parse_stream nem ismerte fel csatolmanynak: a tartalmat itt vesszuk ki.
    def name_files(self):
        names={}   # csatolmany stream oid -> fajlnev vagy None
        for fs in self.filespecs:
            ef=self.deref(fs[b'/EF'])
            if type(ef)!=dict: continue
            refs=[ef[k][1] for k in (b'/F',b'/UF',b'/DOS',b'/Mac',b'/Unix') if type(ef.get(k))==tuple]
            if not refs: continue
            name=self.filespec_name(fs)
            for oid in refs:
                if name or not oid in names: names[oid]=name   # a kesobbi (incremental update) gyoz
        for oid,name in names.items():
            if not oid in self.filestreams:
                stream=self.get_obj(oid)[1]
                if stream is None:
                    print("FILESTREAM: obj #%d is not a stream or not found"%(oid))
                    continue
                dd=stream.data if self.opaque() else stream.decode(predictor=True)
                # (a tobbi dekodolasi hibat a parse_stream mar szamolta, de a predictor nelkul bontotta ki)
                if stream.error and stream.error.startswith('Predictor') and not self.opaque():
                    self.err("STREAM: decoding error in obj #%d: %s"%(oid,stream.error))
                print("FILESTREAM.size=%d (obj #%d, without /Type /EmbeddedFile)"%(len(dd),oid))
                self.filestreams[oid]=len(self.content)
                self.add_content(dd,"pdfstream.dat")
            idx=self.filestreams[oid]
            if name: self.content[idx]=(self.content[idx][0],name)

    # a Launch action-ok hivatkozott /F filespec-jei: a benne levo nevek (/F /UF ...)
    def resolve_launch(self):
        for target,refs in self.launchrefs:
            parts=[target] if target else []
            for oid in refs:
                if oid in self.fsobjs: parts+=self.fsobjs[oid]
                elif oid in self.strobjs: parts.append(text_bytes(self.strobjs[oid]))
                elif oid in self.dom:
                    objp,end=self.dom[oid]
                    q,objs,stream=parse_pdf_obj(self.d,objp,end,stop=b'endobj',lenref=self.resolve_length)
                    if self.crypt: self.decrypt_obj(oid,objs,stream)
                    parts+=[text_bytes(t.get()) for t in objs if type(t)==PDFString]
                else: parts.append(b'(obj #%d not found)'%(oid))
            t=b' '.join(parts)
            print("LAUNCH: "+str(t))
            self.add_content(t,"pdfstream.launch")

    # URI action-ok: az URL-lista (pdfstream.urls, soronkent egy, ismetles nelkul), a javascript: URI-k
    # nelkul: azok kodja kulon tetelekben (pdfstream.uri.js: a sema utani resz, a %XX kodolas visszafejtve). Ezek nem PDF
    # JavaScriptek (a nezo a bongeszonek adja at az URI-t), de weboldalbol nyomtatott pdf-ekben gyakoriak, es a JS-t
    # kereso szuronek hasznosak.
    def resolve_urls(self):
        if self.opaque(): return   # (validate modban is fut: a kiirasok kellenek, az add_content ott ugysem tarol adatot)
        for oid in self.urlrefs:
            if oid in self.strobjs: self.urls.append(self.strobjs[oid])
        seen=set()
        urls=[]
        for u in self.urls:
            u=bytes(u).strip()
            if not u or u in seen: continue
            seen.add(u)
            if u[:11].lower()==b'javascript:':
                js=re.sub(rb'%([0-9A-Fa-f]{2})',lambda m: bytes([int(m.group(1),16)]),u[11:]).strip()
                print("JSCR(uri): %d bytes: %s"%(len(js),str(js[:256])))
                self.add_content(js,"pdfstream.uri.js")
            else:
                urls.append(u)
        if urls: self.add_content(b'\n'.join(urls)+b'\n',"pdfstream.urls")

    # --- obj eleres a feldolgozas utan (pl. szoveg / kep kinyereshez): ---
    # egy obj erteke (objs_tree) es streamje (PDFStream, a titkositas mar visszafejtve) az obj szama alapjan: a file-ban
    # levo obj (a dom szerinti, utolso valtozat), vagy egy object stream tagja. Nem talalt obj: (None, None).
    def get_obj(self,oid):
        if oid in self.objcache: return self.objcache[oid]
        # egymasba agyazott olvasas: object stream, aminek a /Filter-e egy masik object streamben levo obj-ra hivatkozik,
        # es igy tovabb. Ezres lancnal RecursionError lett; 64 szint utan nincs obj (nem cache-elve: felulrol kerve megvan)
        if self._loading>=64: return (None,None)
        self.objcache[oid]=(None,None)   # (korkoros hivatkozas ellen)
        r=(None,None)
        self._loading+=1
        try:
            if oid in self.dom:
                objp,end=self.dom[oid]
                q,objs,stream=parse_pdf_obj(self.d,objp,end,stop=b'endobj',err=lambda m: None,lenref=self.resolve_length)
                if self.crypt and oid!=self.encrypt: self.decrypt_obj(oid,objs,stream)
                if len(objs)>3 and objs[2]==b'obj': r=(objs_tree(objs,3)[0],stream)
                if stream is not None: resolve_filter(stream,r[0],self.deref)
            else:
                stm=self.xref_stm.get(oid,(None,))[0]
                if stm is None:
                    stm=next((x for x,ids in self.objstm.items() if oid in ids),None)
                if stm is not None:
                    toks=self.objstm_members(stm).get(oid)
                    if toks: r=(objs_tree(toks,0)[0],None)
        finally:
            self._loading-=1
        self.objcache[oid]=r
        return r

    # egy object stream tagjai: {oid: tokenlista} (a hibakat itt nem szamoljuk, azt a parse_objstm mar megtette)
    def objstm_members(self,stm):
        if stm in self.stmcache: return self.stmcache[stm]
        self.stmcache[stm]={}
        top,stream=self.get_obj(stm)
        if type(top)!=dict or stream is None or self.opaque(): return {}
        dd=bytes(stream.decode(predictor=True))
        first=top.get(b'/First')
        if type(first)!=int or first<0 or first>len(dd): return {}
        hdr=dd[:first].split()
        try: pairs=[(int(hdr[k]),int(hdr[k+1])) for k in range(0,len(hdr)-1,2)]
        except ValueError: return {}
        offs=sorted(set(o for x,o in pairs))
        nxt={o:(offs[i+1] if i+1<len(offs) else len(dd)-first) for i,o in enumerate(offs)}
        res={}
        for x,o in pairs:
            q,toks,ss=parse_pdf_obj(dd,first+o,first+nxt[o],err=lambda m: None)
            res[x]=toks
        self.stmcache[stm]=res
        return res

    # hivatkozas feloldasa: ('R',oid) -> az obj erteke (a lancot is kovetve), mas ertek valtozatlan
    def deref(self,v):
        k=0
        while type(v)==tuple and len(v)==2 and v[0]=='R' and k<32:
            v=self.get_obj(v[1])[0]
            k+=1
        return v

    # a /JS 12 0 R altal hivatkozott obj-ek (stream vagy string) kinyerese
    def resolve_js(self):
        for oid in self.jsrefs:
            if oid in self.strobjs:
                js=self.strobjs[oid]
            elif oid in self.dom:
                objp,end=self.dom[oid]
                q,objs,stream=parse_pdf_obj(self.d,objp,end,stop=b'endobj',lenref=self.resolve_length)
                if self.crypt: self.decrypt_obj(oid,objs,stream)
                if stream:
                    js=bytes(stream.decode(predictor=True))  # a dekodolasi hibat mar szamoltuk
                else:
                    print("JSCR: obj #%d is not a string or stream: %s"%(oid,str(objs[:8])))
                    continue
            else:
                self.err("JSCR: referenced obj #%d not found"%(oid))
                continue
            print("JSCR(#%d): %d bytes: %s"%(oid,len(js),str(js[:256])))
            self.add_content(js,"pdfstream.js")


# return: (content,errcnt,errors)   nem pdf eseten (None,99,[(99,"not pdf")])
def parse_pdf(d,debug=False,validate=False):
    pdf=PDFParser(d,debug,validate)
    if not pdf.parse(): return None,99,[(99,"not pdf")]
    return pdf.content,score(pdf.errors),pdf.errors

# a hibalista pontszama: a serulesek (DAMAGE sulyu hibak) osszege + a figyelmeztetesek osszege (legfeljebb WARN_MAX)
def score(errors):
    return sum(n for n,msg in errors if n>=DAMAGE)+min(WARN_MAX,sum(n for n,msg in errors if n<DAMAGE))


# hasznalat: pdfparse.py [-d] [-v] file|konyvtar ...
#   -d  debug
#   -v  validate: csak ellenorzes, a kibontott adatot nem taroljuk
if __name__ == '__main__':
  debug=False
  validate=False
  fl=[]
  for path in sys.argv[1:]:
    if path=="-d":
      debug=True
    elif path=="-v":
      validate=True
    elif os.path.isfile(path):
      fl.append(path)
    else:
      for n in os.listdir(path): fl.append(path+"/"+n)

  for fn in fl:
    try:
      with open(fn,"rb") as f:
        print("=================== %s ====================="%(fn))
        cont,ret,errs=parse_pdf(f.read(),debug,validate)
        for data,name in cont or []:
          print("CONTENT: %s %s bytes"%(name,"?" if data==None else str(len(data))))
        print("ERRORS=%d"%(ret))
#        if ret: os.rename(fn,"hibas/"+fn.split("/")[-1])
    except Exception:
      print("Exception!!! %s" % (traceback.format_exc()))

#! /usr/bin/env python3

# A pdfparse3.py titkositas-modulja: a Standard security handler (ISO 32000-2 7.6) kulcsa ures felhasznaloi jelszoval,
# es a stringek / streamek visszafejtese. RC4 (40-128 bit, R2-R4), AES-128 (AESV2, R4) es AES-256 (AESV3, R5/R6).
#
# Opcionalis: a pdfparse3.py csak titkositott pdf-nel tolti be (setup_crypt), es ha nem toltheto be, a file titkositott
# marad, mintha felhasznaloi jelszo kellene hozza. Az /Encrypt szotart es a crypt filtereket a pdfparse3.py ertelmezi.
#
#   key=std_key(R,n,O,U,UE,P,fileid,meta)       # a file kulcsa, vagy None: felhasznaloi jelszo kell
#   data=decrypt(key,R,n,method,oid,gen,data)   # egy string vagy stream, method: 'rc4' / 'aes'
#
# Kulso fuggoseg nelkul: az RC4 es az AES (tablazatos, FIPS-197) itt van megirva. Ha elerheto a cryptography csomag vagy a
# rendszer kriptoja (macOS: CommonCrypto, mashol: libcrypto), akkor az vegzi (CPythonnal az AES ~1000x, az RC4 ~100x
# gyorsabb), kulonben a sajat implementacio. Pypy alatt az RC4 mindig a sajat (l. _fast_rc4).
#
# Onalloan futtatva (python3 pdfcrypt.py) kiirja, melyiket hasznalja, es a sebesseguket.

import sys
import struct
import hashlib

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

# puffer a ctypes-os motoroknak: data egy bytes (bemenet), vagy a hossz (kimenet). A bytes kozvetlen atadasa (c_char_p)
# pypy alatt bajtonkent masol, a sajat implementacional is lassabb volt; igy nincs masolas.
def _buf(ct,data):
    b=bytearray(data or 1)   # (ures ne legyen: arra nincs mutato)
    return b,ct.c_char.from_buffer(b)

def _fast_commoncrypto():
    # macOS: a rendszer resze, mindig van
    import ctypes as ct
    f=ct.CDLL('/usr/lib/libSystem.B.dylib').CCCrypt
    f.restype=ct.c_int32
    f.argtypes=[ct.c_uint32]*3+[ct.c_char_p,ct.c_size_t,ct.c_char_p,ct.c_void_p,ct.c_size_t,ct.c_void_p,ct.c_size_t,ct.POINTER(ct.c_size_t)]
    def crypt(op,alg,key,iv,data):
        l=len(data)
        if not l: return b''
        src,s=_buf(ct,data)
        out,o=_buf(ct,l)
        n=ct.c_size_t(0)
        r=f(op,alg,0,key,len(key),iv,ct.byref(s),l,ct.byref(o),l,ct.byref(n))   # options 0: CBC, padding nelkul
        if r!=0 or n.value!=l: raise ValueError("CCCrypt: %d"%r)
        return bytes(out)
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
                            ('EVP_CipherInit_ex',i,[vp,vp,vp,cp,cp,i]),('EVP_CipherUpdate',i,[vp,vp,ct.POINTER(i),vp,i])):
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
        l=len(data)
        if not l: return b''
        src,s=_buf(ct,data)
        out,o=_buf(ct,l)
        n=i(0)
        c=C.EVP_CIPHER_CTX_new()
        if not c: raise MemoryError
        try:
            if C.EVP_CipherInit_ex(c,ciphers[len(key)],None,key,iv,1 if encrypt else 0)!=1: raise ValueError("EVP_CipherInit_ex")
            C.EVP_CIPHER_CTX_set_padding(c,0)
            for p in range(0,l,1<<30):   # (a hossz int: 2 GB alatt)
                k=min(l-p,1<<30)
                if C.EVP_CipherUpdate(c,ct.byref(o,p),ct.byref(n),ct.byref(s,p),k)!=1 or n.value!=k:
                    raise ValueError("EVP_CipherUpdate")
        finally: C.EVP_CIPHER_CTX_free(c)
        return bytes(out)
    # az RC4 az OpenSSL 3-ban az EVP-n at csak a (ritkan betoltott) legacy providerrel megy, a regi RC4() viszont anelkul is
    try:
        C.RC4_set_key.restype=C.RC4.restype=None
        C.RC4_set_key.argtypes=[vp,i,cp]
        C.RC4.argtypes=[vp,ct.c_size_t,vp,vp]
    except AttributeError: return aes,None       # (no-rc4-gyel forditott)
    def rc4(key,data):
        state=ct.create_string_buffer(258*8)     # RC4_KEY: 258 RC4_INT, ami legfeljebb 8 byte-os
        l=len(data)
        if not l: return b''
        src,s=_buf(ct,data)
        out,o=_buf(ct,l)
        C.RC4_set_key(state,len(key),key)
        C.RC4(state,l,ct.byref(s),ct.byref(o))
        return bytes(out)
    return aes,rc4

_FAST_CRYPTO=(_fast_cryptography,_fast_commoncrypto,_fast_libcrypto)

# None: meg nem probaltuk, False: nincs (vagy kikapcsolva: a tesztek False-ra allitjak), kulonben a motor fuggvenye
_fast_aes=None
# pypy: a JIT a sajat RC4-et is jol forditja (400-500 MB/s), a hivasok tobbsege viszont 64 byte alatti, ahol a ctypes
# hivas a lassabb: valos pdf-eken a parse() a sajattal hidegen 23%-kal, bemelegedve 4-6%-kal gyorsabb. Az AES-nel
# (50-100 MB/s) a motor a jobb, es a kis adatra (1 KB alatt) sem eri meg a sajatot hasznalni
_fast_rc4=False if sys.implementation.name=='pypy' else None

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

# a file kulcsa ures felhasznaloi jelszoval (7.6.4.3), es annak ellenorzese. n: a kulcshossz byte-ban, meta:
# /EncryptMetadata. None: a jelszo nem ures (vagy az /U, /UE csonka, a revizio ismeretlen)
def std_key(R,n,O,U,UE,P,fileid,meta):
    if R<=4:
        k=hashlib.md5(PDF_PAD+O[:32]+struct.pack('<I',P&0xFFFFFFFF)+fileid+(b'\xff'*4 if R>=4 and not meta else b'')).digest()
        if R>=3:
            for i in range(50): k=hashlib.md5(k[:n]).digest()
        k=k[:n]
        if R==2: ok=rc4(k,PDF_PAD)==U[:32]
        else:
            c=rc4(k,hashlib.md5(PDF_PAD+fileid).digest())
            for i in range(1,20): c=rc4(bytes(b^i for b in k),c)
            ok=c==U[:16]
        return k if ok else None
    if R in (5,6) and len(U)>=48 and len(UE)>=32:
        h=(lambda salt: hashlib.sha256(salt).digest()) if R==5 else (lambda salt: pdf_hash_2b(b'',salt,b''))
        if h(U[32:40])==U[:32]: return aes_cbc_decrypt(h(U[40:48]),b'\0'*16,UE[:32])
    return None

# egy obj stringjenek / streamjenek visszafejtese (R5 elott objektumonkenti kulccsal). method: 'rc4' vagy 'aes'
def decrypt(key,R,n,method,oid,gen,data):
    if R<5:
        key=hashlib.md5(key+struct.pack('<I',oid)[:3]+struct.pack('<I',gen)[:2]+(b'sAlT' if method=='aes' else b'')).digest()[:min(n+5,16)]
    if method=='rc4': return rc4(key,data)
    if len(data)<32: return b''   # (IV + legalabb egy blokk; az ures string / stream is 32 byte)
    d=aes_cbc_decrypt(key,bytes(data[:16]),bytes(data[16:16+(len(data)-16)//16*16]))
    pad=d[-1] if d else 0
    if 1<=pad<=16 and d.endswith(bytes([pad])*pad): d=d[:-pad]
    return d

# melyik motort hasznaljuk, es a motorok sebessege a sajat implementaciohoz kepest (AES-128-CBC visszafejtes, 128 bites RC4)
def main():
    global _fast_aes,_fast_rc4
    import time
    def speed(f,data):   # MB/s: a legjobb futas 0,3 s alatt (pypy: kozben a JIT is bemelegszik)
        best=0
        end=time.perf_counter()+0.3
        while time.perf_counter()<end:
            t=time.perf_counter()
            f(data)
            best=max(best,len(data)/(time.perf_counter()-t)/1e6)
        return best
    name=lambda f: f.__qualname__.split('.')[0].replace('_fast_','') if f else 'built-in'
    key=bytes(range(16))
    iv=bytes(16)
    big=bytes(range(256))*(4<<12)     # 4 MB
    _fast_load()
    used=name(_fast_aes),name(_fast_rc4)
    print("%s %s, %s"%(sys.implementation.name,sys.version.split()[0],sys.platform))
    print("used for AES: %s, for RC4: %s"%used)
    print("%-14s %12s %12s"%("MB/s","AES-128-CBC","RC4"))
    def row(n,aes,rc):
        cell=lambda f,u: "-" if not f else "%.1f%s"%(speed(*f),"*" if n==u else " ")
        print("%-14s %12s %12s"%(n,cell(aes,used[0]),cell(rc,used[1])))
    for motor in _FAST_CRYPTO:
        try: aes,rc=motor()
        except Exception as e:
            print("%-14s not available: %s"%(name(motor),e))
            continue
        try: row(name(motor),(lambda d: aes(key,iv,d,False),big),rc and (lambda d: rc(key,d),big))
        except Exception as e: print("%-14s error: %r"%(name(motor),e))
    _fast_aes=_fast_rc4=False
    row('built-in',(lambda d: aes_cbc_decrypt(key,iv,d),big[:1<<16]),(lambda d: rc4(key,d),big[:1<<16]))

if __name__=='__main__': main()

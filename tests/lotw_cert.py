"""An invented certificate as LoTW gives them out, only for the tests."""

import datetime

from cryptography import x509
from cryptography.x509.oid import NameOID, ObjectIdentifier as O
from cryptography.hazmat.primitives import hashes, serialization as S
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12

B = "1.3.6.1.4.1.12348.1."  # by the ARRL
D = datetime.datetime
now=D(2026,1,1)
end=D(2036,1,1)
def make(call="OE4JHW",dxcc=206,password=None,first="2020-01-01",last="2036-01-01"):
    def name(cn): return x509.Name([x509.NameAttribute(NameOID.COUNTRY_NAME,"US"),x509.NameAttribute(NameOID.ORGANIZATION_NAME,"Test only"),x509.NameAttribute(NameOID.COMMON_NAME,cn)])
    def cert(subject,issuer,key,by,serial,ca,extra=()):
        b=x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key()).serial_number(serial).not_valid_before(now).not_valid_after(end).add_extension(x509.BasicConstraints(ca,None),True)
        for e in extra: b=b.add_extension(e,False)
        return b.sign(by,hashes.SHA256())
    k=[rsa.generate_private_key(65537,2048) for _ in range(2)]+[rsa.generate_private_key(65537,1024)]
    root=cert(name("Root"),name("Root"),k[0],k[0],1,True); mid=cert(name("Mid"),name("Root"),k[1],k[0],2,True)
    who=x509.Name([x509.NameAttribute(O(B+"1"),call),x509.NameAttribute(NameOID.COMMON_NAME,"Test")])
    ext=[x509.UnrecognizedExtension(O(B+n),v.encode()) for n,v in (("2",first),("3",last),("4",str(dxcc)))]
    user=cert(who,name("Mid"),k[2],k[1],4711,False,ext)
    enc=S.PrivateFormat.PKCS12.encryption_builder().kdf_rounds(2000).key_cert_algorithm(pkcs12.PBES.PBESv1SHA1And3KeyTripleDESCBC).hmac_hash(hashes.SHA1()).build((password or " ").encode()) if password else S.NoEncryption()
    return pkcs12.serialize_key_and_certificates(call.encode(),k[2],user,[mid,root],enc), user

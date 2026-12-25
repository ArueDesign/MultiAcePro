# assets.py [HelixScreen folder] : packs the MultiAce Pro pictures as raw BGRA (magic MPI1, u16 w, u16 h), the form mp_art.cpp reads.
import os,struct,sys
from PIL import Image
H0=os.path.dirname(os.path.abspath(__file__)); HX=os.path.abspath(sys.argv[1] if len(sys.argv)>1 else H0+'/../ref/helixscreen');O=HX+'/assets/images/multiace';os.makedirs(O,exist_ok=True)
for n,s in dict(ace=(548,346),body=(340,435),head=(180,353),carriage=(140,270),spool1=None,spool2=None,spool3=None,spool4=None).items():
    i=Image.open(f'{H0}/../art/{n}.webp').convert('RGBA')
    if s:i=i.resize(s,Image.LANCZOS)
    b,g,r,a=[c.tobytes() for c in (i.getchannel('B'),i.getchannel('G'),i.getchannel('R'),i.getchannel('A'))]
    d=bytearray(4*i.width*i.height);d[0::4]=b;d[1::4]=g;d[2::4]=r;d[3::4]=a
    open(f'{O}/{n}.mpi','wb').write(b'MPI1'+struct.pack('<HH',*i.size)+bytes(d))

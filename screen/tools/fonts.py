# fonts.py [HelixScreen folder, after "npm install" in it] : makes the Archivo faces for the U1 screen (Latin; every other script falls back to the program's own Noto faces).
import subprocess,os,re,sys
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from concurrent.futures import ThreadPoolExecutor
H0=os.path.dirname(os.path.abspath(__file__)); HX=os.path.abspath(sys.argv[1] if len(sys.argv)>1 else H0+'/../ref/helixscreen');H=HX;O=H+'/assets/fonts'
for n,w in(('Medium',500),('SemiBold',600)):
    f=TTFont(H0+'/../art/archivo-latin.woff2');print({a.axisTag:(a.minValue,a.maxValue) for a in f['fvar'].axes})
    f=instantiateVariableFont(f,{'wght':w,'wdth':100});f.flavor=None;f.save(f'{O}/Archivo-{n}.ttf')
cm=set(TTFont(f'{O}/Archivo-SemiBold.ttf').getBestCmap());print(len(cm),'glyphs',0xb0 in cm)
rng=','.join(hex(c) for c in sorted(cm) if c>=0x20 and c not in(0xad,0xfeff,0x200b))
J=[('m',s,'Medium',rng) for s in(12,13,14,15,16,18)]+[('b',s,'SemiBold',rng) for s in(12,13,14,15,16,17,18,20,22,24,26,28)]+[('b',s,'SemiBold','0x20-0x3a,0xb0') for s in(32,44,50,66)]
FB={12:12,13:12,14:14,15:14,16:16,17:16,18:18,20:20,22:20,24:24,26:24,28:24} # 26 and 28 are not in the build for the U1
def go(j):
    k,s,f,r=j;n=f'archivo_{k}_{s}';p=f'{O}/{n}.c'
    subprocess.run(['node_modules/.bin/lv_font_conv','--font',f'assets/fonts/Archivo-{f}.ttf','--size',str(s),'--range',r,'--bpp','4','--format','lvgl','--no-compress','-o',f'assets/fonts/{n}.c'],cwd=H,check=True)
    t=open(p).read();fb=FB.get(s)
    t=re.sub(r'(?:const )?lv_font_t '+n+r' = \{',('extern lv_font_t noto_sans_%d;\n'%fb if fb else '')+f'lv_font_t {n} = {{',t)
    if fb:t=t.replace('.fallback = NULL','.fallback = &noto_sans_%d'%fb)
    open(p,'w').write(t);return n,fb and '.fallback = &noto' in t
with ThreadPoolExecutor(6) as e:print(list(e.map(go,J)))

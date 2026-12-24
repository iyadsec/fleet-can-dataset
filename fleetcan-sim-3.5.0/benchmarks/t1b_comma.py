"""commaCarSegments D1 (calibration), D2, D3 into the plain form of t1_load.py. Never the sealed final folders. usage (opendbc environment): t1b_comma.py WORKERS
Bus of a model: the one with most frames in its first vehicle (the transfer protocol)."""
import sys,os,glob,collections,multiprocessing as mp;import numpy as np
from paths import REFERENCE,WORK;REC=REFERENCE+'comma_car_segments/';W=WORK+'transfer/';sys.path.insert(0,REC+'tools/opendbc')
def read(f):
    from opendbc.car.logreader import LogReader;r=[]
    for m in LogReader(f,only_union_types=True,sort_by_time=True):
        if m.which()=='can':
            t=m.logMonoTime/1e9;r+=[(t,c.address,c.src,bytes(c.dat)) for c in m.can if c.src<128]
    return r
def model(p):
    out=[];bus=None;D=sorted(glob.glob(p+'/*.rlog.zst'));dev=lambda f:os.path.basename(f).split('_')[0]
    if len({dev(f) for f in D})<3:return [f'{os.path.basename(p)},left out: fewer than 3 vehicles']
    first=[read(f) for f in D if dev(f)==dev(D[0])];bus=collections.Counter(x[2] for r in first for x in r).most_common(1)[0][0]
    for f in D:
        assert 'sealed' not in os.path.realpath(f) and 'validation' not in f
        try:r=[x for x in read(f) if x[2]==bus and len(x[3])<=8]
        except Exception as e:out.append(f'{os.path.basename(p)},failed {type(e).__name__}');continue
        if not r:out.append(f'{os.path.basename(f)},no frames on bus {bus}');continue
        t=np.array([x[0] for x in r]);n=f"comma__{os.path.basename(p)}~{dev(f)}~{os.path.basename(f)[:-9].split('__',1)[1]}"
        np.savez(W+f'npz/{n}.npz',t=t-t[0],id=np.array([x[1] for x in r]),dlc=np.array([len(x[3]) for x in r]),data=np.frombuffer(b''.join(x[3].ljust(8,b'\0') for x in r),np.uint64),y=np.zeros(len(r),bool));out.append(f"{n[7:]},{len(r)},{t[-1]-t[0]:.3f},{bus}")
    return out
if __name__=='__main__':
    P=sorted(p for d in('calibration','development_2','development_3') for p in glob.glob(REC+d+'/*') if os.path.isdir(p))
    with mp.get_context('spawn').Pool(int(sys.argv[1])) as ex:R=[x for r in ex.imap_unordered(model,P) for x in r]
    ok=[r for r in R if r.count(',')==3];open(W+'comma_files.csv','w').write('name,frames,seconds,bus\n'+'\n'.join(sorted(ok))+'\n');print('models',len(P),'files',len(ok),'other',[r for r in R if r not in ok][:12])

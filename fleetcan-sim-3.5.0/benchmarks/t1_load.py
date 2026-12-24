"""Turns the real recordings of the transfer protocol into one plain form: t (s from start), id, dlc, data (uint64), y (attack frame). usage: t1_load.py ctt|mirgu|road|hcrl WORKERS
No detector is used here. Writes work/transfer/npz/<target>__<name>.npz and work/transfer/<target>_files.csv."""
import sys,os,io,json,zipfile,glob,hashlib;from concurrent.futures import ProcessPoolExecutor
import numpy as np,pandas as pd
from paths import HERE,WORK,REAL as DS,REFERENCE as REFD;W=WORK+'transfer/'
def pack(s):
    """hex strings -> length in bytes, payload as in the released loader (bytes in order, zero padded)"""
    s=s.fillna('').str.replace(' ','',regex=False);n=(s.str.len()//2).to_numpy().astype(int);u,inv=np.unique(s.to_numpy(str),return_inverse=True);v=np.frombuffer(b''.join(bytes.fromhex(x[:len(x)//2*2])[:8].ljust(8,b'\0') for x in u),np.uint64);return n,v[inv]
def hexid(s):u,i=np.unique(s.to_numpy(str),return_inverse=True);return np.array([int(x,16) for x in u])[i]
def candump(b):
    D=pd.read_csv(io.BytesIO(b) if isinstance(b,bytes) else b,sep=r'\s+',header=None,dtype=str,engine='c',usecols=lambda c:c<4,names=['t','bus','f','y']) if False else pd.read_csv(io.BytesIO(b) if isinstance(b,bytes) else b,sep=' ',header=None,names=['t','bus','f','y'],dtype=str,index_col=False)
    a=D.f.str.split('#',n=1,expand=True);n,x=pack(a[1]);return D.t.str.strip('()').astype(float).to_numpy(),hexid(a[0]),n,x,(D.y=='1').to_numpy() if D.y.notna().any() else np.zeros(len(D),bool)
def load(a):
    tg,name,src=a;extra={}
    if tg=='ctt':
        D=pd.read_csv(src,dtype=str);n,x=pack(D.data_field);t,i,y=D.timestamp.astype(float).to_numpy(),hexid(D.arbitration_id),(D.attack=='1').to_numpy()
    elif tg=='mirgu':t,i,n,x,y=candump(src)
    elif tg=='road':
        z=zipfile.ZipFile(REFD+'road/road.zip');t,i,n,x,y=candump(z.read(src));y[:]=False
        if '/attacks/' in src:
            m=json.loads(z.read('road/attacks/capture_metadata.json'))[name];iv=m['injection_interval']
            if iv:
                e=t-t[0];k=(e>=iv[0])&(e<=iv[1]);y=k if m['injection_id']=='XXX' else k&(i==int(m['injection_id'],16))
    else:
        R=[l.rstrip('\r\n').split(',') for l in open(src,newline=None) if l.strip()];R=[r for r in R if len(r)>=4 and r[0][:1].isdigit()];t=np.array([float(r[0]) for r in R]);i=hexid(pd.Series([r[1] for r in R]));n,x=pack(pd.Series([r[3] for r in R]));y=np.array([len(r)>4 and r[4]=='T' for r in R],bool)
    if not len(t):return dict(target=tg,name=name,frames=0)
    rev=int((np.diff(t)<0).sum());o=np.argsort(t,kind='stable');t,i,n,x,y=t[o]-t[o[0]],i[o],n[o],x[o],y[o];np.savez(W+f'npz/{tg}__{name}.npz',t=t,id=i,dlc=n,data=x,y=y)
    return dict(target=tg,name=name,frames=len(t),seconds=t[-1],attack_frames=int(y.sum()),ids=len(np.unique(i[~y])),reversed=rev,first_attack=float(t[y][0]) if y.any() else np.nan,normal_seconds=int(len(np.unique(t.astype(int)))-len(np.unique(t[y].astype(int)))),same_time=float(np.mean(np.diff(t)==0)))
if __name__=='__main__':
    os.makedirs(W+'npz',exist_ok=True);tg=sys.argv[1]
    if tg=='ctt':
        seen={};J=[]
        for l in open(HERE+'ctt_hashes.txt'):
            h,p=l.rstrip().split('  ',1);seen.setdefault(h,[]).append(p)
        J=[(tg,p[0].replace('/','~')[:-4],DS+'can-train-and-test/'+p[0]) for p in seen.values()]
    elif tg=='mirgu':J=[(tg,os.path.basename(f)[:-4],f) for f in sorted(glob.glob(REFD+'can_mirgu_eval/raw/**/*.log',recursive=True))]
    elif tg=='road':J=[(tg,os.path.basename(f)[:-4],f) for f in sorted(zipfile.ZipFile(REFD+'road/road.zip').namelist()) if f.endswith('.log') and '._' not in f and '__MACOSX' not in f]
    else:J=[(tg,f.split('/')[-2].replace('car_track_','').replace('_train','')+'~'+os.path.basename(f)[:-4],f) for f in sorted(glob.glob(DS+'In-Vehicle Network Intrusion Detection Challenge/*_train/*.csv'))]
    with ProcessPoolExecutor(int(sys.argv[2])) as ex:F=pd.DataFrame(list(ex.map(load,J)))
    F.to_csv(W+tg+'_files.csv',index=False);pd.set_option('display.width',220,'display.max_rows',300,'display.max_columns',20);print(F.drop(columns='target').round(3).to_string() if tg!='ctt' else F.describe().round(2).to_string())

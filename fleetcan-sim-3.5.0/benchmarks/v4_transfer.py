"""Second computation of the primary transfer result. Shares no code with t1 to t4: raw CSV files, own feature formulas, released tool for the forest, own bootstrap."""
import sys,os,glob,hashlib,csv,collections;from concurrent.futures import ProcessPoolExecutor
import numpy as np,pandas as pd
from paths import WORK,REAL,TOOLS;W=WORK+'transfer/';C=REAL+'can-train-and-test/'
def read(p):
    r=[(float(a),b.upper().lstrip('0') or '0',c,d) for a,b,c,d in list(csv.reader(open(p)))[1:]];r.sort(key=lambda x:x[0]);return r
def normal(p):
    last,g=collections.defaultdict(list),{}
    for t,i,_,_ in read(p):last[i].append(t)
    return {i:(np.median(np.diff(v)) if len(v)>2 else np.nan) for i,v in last.items()}
def rule(a):
    p,ref=a;R=read(p);t0=R[0][0];last={};n=collections.Counter();h=collections.Counter();att=set()
    for t,i,_,y in R:
        s=int(t-t0);n[s]+=1
        if y=='1':att.add(s)
        if i not in ref:h[s]+=1
        elif i in last and ref[i]==ref[i] and (t-last[i])/ref[i]<.5:h[s]+=1
        last[i]=t
    ks=sorted(n)[1:-1];return {k:(h[k]/n[k],n[k],k in att) for k in ks if k>=1}
if __name__=='__main__':
    F=pd.read_csv(W+'ctt_roles.csv');E=F[F.role=='evaluation'];P={}
    for f in glob.glob(C+'set_0*/*/*.csv'):P.setdefault(os.path.relpath(f,C).replace('/','~')[:-4],f)
    X=pd.read_parquet(W+'scores_ctt_R_all.parquet');X['n']=X.key.str[5:]
    # 1. rule, raw files, every third evaluation file
    T=E.iloc[::3];car={'Impala':'set_01','Traverse':'set_02','Silverado':'set_03','Forester':'set_04'};refs={c:normal(C+f"{s}/train_01/attack-free-{1 if s<'set_03' else 3}.csv") for c,s in car.items()}
    with ProcessPoolExecutor(5) as ex:O=list(ex.map(rule,[(P[k[5:]],refs[c]) for k,c in zip(T.key,T.car)]))
    d=[];sec=0;lab=0
    for k,o in zip(T.key,O):
        x=X[X.key==k].set_index('sec')
        assert set(x.index)==set(o),k
        d.append(np.abs(x['fleet_d|timing and new-ID rule']-pd.Series({s:v[0] for s,v in o.items()})).max());lab+=(x.attack!=pd.Series({s:v[2] for s,v in o.items()})).sum();sec+=len(o)
    print('rule from raw CSV:',len(T),'files',sec,'seconds, largest difference',max(d),', different labels',lab)
    # 2. forest through the released tool
    sys.path.insert(0,TOOLS);import baseline as B
    V=pd.read_parquet(WORK+'std_seconds_comprehensive_TL.parquet');V[B.FEATURES]=V[B.FEATURES].astype(float).replace([np.inf,-np.inf],np.nan);m=V[V.split=='trainB'][B.FEATURES].median();V[B.FEATURES]=V[B.FEATURES].fillna(m);f=B.detectors(V)['random forest'];v=V[V.split.isin(['validationA','validationB'])&~V.attack];lim=np.sort(f(v))[::-1][int(len(v)*.001)]
    G=pd.read_parquet(W+'ctt_R.parquet').merge(X[['key','sec','unit','car','family','suitable','attack','fleet_d|random forest','fleet_d|timing and new-ID rule','fleet_d|timing and new-ID rule|OP1','real_other|random forest','real_other|random forest|OP1']],on=['key','sec']);z=f(G[B.FEATURES].astype(float).replace([np.inf,-np.inf],np.nan).fillna(m));print('forest scores: largest difference',np.abs(z-G['fleet_d|random forest']).max(),'limit',lim)
    # 3. leakage from file content
    train=set();
    for c,s in car.items():train|={hashlib.sha256(open(f,'rb').read()).hexdigest() for f in glob.glob(C+s+'/train_01/*.csv')}
    print('evaluation files that are also a training file:',sum(hashlib.sha256(open(P[k[5:]],'rb').read()).hexdigest() in train for k in E.key),'of',len(E))
    # 4. decision with another bootstrap and three seeds
    G['a']=z>lim;G['b']=G['fleet_d|timing and new-ID rule']>G['fleet_d|timing and new-ID rule|OP1'];G['c']=G['real_other|random forest']>G['real_other|random forest|OP1'];U=G.groupby(['car','unit']);N=G[~G.attack&G.suitable].groupby(['car','unit']).a.agg(['sum','size'])
    for fam in('flooding','fuzzing','injection'):
        A=G[G.attack&(G.family==fam)].groupby(['car','unit'])[['a','b','c']].agg(['sum','size']);out=[]
        for seed in(11,12,13):
            r=np.random.default_rng(seed);un={c:g.index.tolist() for c,g in G.groupby('car').unit.unique().explode().reset_index().groupby('car')};ul={c:sorted(G.unit[G.car==c].unique()) for c in car};D=[]
            for _ in range(400):
                k=[(c,u) for c in r.choice(list(ul),4) for u in r.choice(ul[c],len(ul[c]))];a=A.reindex(k).sum();n=N.reindex(k).sum();h=a[('a','size')]
                D.append((1000*n['sum']/n['size'],)+((a[('a','sum')]-a[('b','sum')])/h,(a[('a','sum')]-a[('c','sum')])/h) if h else (np.nan,)*3)
            out.append(np.nanquantile(np.array(D),[.025,.975],axis=0).round(3).T.tolist())
        s=A.sum();print(fam,'recall',s[('a','sum')]/s[('a','size')],'false per 1000',1000*N['sum'].sum()/N['size'].sum(),'intervals F, against rule, against real by seed:',out,'=> worse' if all(o[0][0]>2 for o in out) else '=> CHECK')

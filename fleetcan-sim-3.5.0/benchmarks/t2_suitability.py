"""the transfer protocol, sections 2.1 to 2.5: car of every file, suitability of labelled normal seconds, same-recording groups, leakage. No detector is used. usage: t2_suitability.py WORKERS"""
import sys,os;from concurrent.futures import ProcessPoolExecutor
import numpy as np,pandas as pd
from paths import WORK;W=WORK+'transfer/'
CAR={'set_01':'Impala','set_02':'Traverse','set_03':'Silverado','set_04':'Forester'}         # known car of each set (README)
def one(n):
    z=np.load(W+f'npz/ctt__{n}.npz');t,i,x,y=z['t'],z['id'],z['data'],z['y'];k=~y;u,c=np.unique(i[k],return_counts=True)
    h=(i[k].astype(np.uint64)*np.uint64(0x9E3779B97F4A7C15))^(x[k]*np.uint64(0xC2B2AE3D27D4EB4F));h^=h>>np.uint64(29);h*=np.uint64(0xBF58476D1CE4E5B9);h^=h>>np.uint64(32)
    s=np.zeros(max(len(h)-19,0),np.uint64)
    for j in range(20):s=s*np.uint64(0x100000001B3)+h[j:j+len(s)]
    s^=s>>np.uint64(31);s*=np.uint64(0x94D049BB133111EB);s^=s>>np.uint64(30);s=np.unique(s);s=s[s%np.uint64(16)==0]      # every 16th sequence by hash value: the same sample in all files
    b,sec=np.unique(t.astype(int),return_counts=True);a=np.unique(t[y].astype(int));return n,dict(zip(u.tolist(),c.tolist())),s,len(np.setdiff1d(b,a)),int(y.sum())
if __name__=='__main__':
    F=pd.read_csv(W+'ctt_files.csv');
    with ProcessPoolExecutor(int(sys.argv[1])) as ex:R={r[0]:r for r in ex.map(one,F.name)}
    ref={c:[n for n in R if n.startswith(s+'~train_01~attack-free')] for s,c in CAR.items()};ids={c:set().union(*(R[n][1] for n in v)) for c,v in ref.items()};O=[]
    for n,r in R.items():
        own=set(r[1]);sc={c:len(own&v)/max(len(own),1) for c,v in ids.items()};c=max(sc,key=sc.get);st,sub,fam=n.split('~');say=CAR[st] if ('train' in sub or 'test_01' in sub or 'test_03' in sub) else {'set_01':'Silverado','set_02':'Forester','set_03':'Forester','set_04':'Traverse'}[st]
        new=sum(v for k,v in r[1].items() if k not in ids[c])/max(sum(r[1].values()),1);kind=fam.rsplit('-',1)[0]
        O.append(dict(name=n,car=c if sc[c]>=.8 else 'unclear',overlap=sc[c],second=sorted(sc.values())[-2],readme_car=say,folder=sub[:7],type=kind,normal_seconds=r[3],attack_frames=r[4],foreign_share=new))
    O=pd.DataFrame(O).set_index('name');O['suitable']=(O.attack_frames>0)&(O.normal_seconds>=62)&(O.foreign_share<=.01)
    P=[];par={n:n for n in R}
    def root(a):
        while par[a]!=a:a=par[a]
        return a
    N=list(R)
    for a in range(len(N)):
        for b in range(a+1,len(N)):
            A,B=N[a],N[b]
            if O.car[A]!=O.car[B]:continue
            m=min(len(R[A][2]),len(R[B][2]));q=len(np.intersect1d(R[A][2],R[B][2],assume_unique=True))/max(m,1)
            if q>=.05:par[root(A)]=root(B)
            if q>0:P.append((A,B,q))
    O['unit']=[root(n) for n in O.index];O['unit']=O.unit.map({u:f'u{j:03d}' for j,u in enumerate(sorted(O.unit.unique()))});P=pd.DataFrame(P,columns=['a','b','shared']);P.to_csv(W+'ctt_shared.csv',index=False);O.to_csv(W+'ctt_suitability.csv')
    pd.set_option('display.width',230,'display.max_rows',400,'display.max_columns',30)
    print('car against README, distinct files');print(pd.crosstab(O.readme_car,O.car));print(O[O.car!=O.readme_car][['overlap','second','readme_car','car']].head(12).to_string())
    print('shared share, pairs of one car:',pd.cut(P.shared,[0,.001,.01,.05,.2,.5,.9,1.01],right=False).value_counts(sort=False).to_dict());E=O[O.folder!='train_0']
    print('test files',len(E),'with attack frames',(E.attack_frames>0).sum(),'suitable',E.suitable.sum());print(E[~E.suitable].groupby(['car','type']).size().to_dict())
    print(E.groupby('car').agg(files=('type','size'),units=('unit','nunique'),suitable=('suitable','sum')))
    for c in CAR.values():
        g=O[O.car==c].groupby('unit').agg(n=('type','size'),folders=('folder',lambda x:dict(x.value_counts())),types=('type',lambda x:sorted(set(x))));print(c,g[g.n>1].to_string() if (g.n>1).any() else 'no shared units')

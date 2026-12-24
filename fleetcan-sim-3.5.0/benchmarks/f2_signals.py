"""Signal check: decoded signals, three scores (step, range, disagreement). The model is fitted once on standard trainB and then applied car by car.
usage: f2_signals.py fit REF REF_SECONDS_PREFIX MODEL WORKERS | score DATA REF SECONDS_PREFIX MODEL OUT WORKERS"""
import os,sys;os.environ.setdefault('OMP_NUM_THREADS','1')
import functools,pickle;from pathlib import Path;from concurrent.futures import ProcessPoolExecutor
import numpy as np,pandas as pd,cantools,pyarrow.parquet as pq
KEY=['session','vehicle','sec']
@functools.lru_cache
def plan(tab,p):
    d=cantools.database.load_file(Path(tab,'vehicle_definitions',f'{p}.dbc'));M=pd.read_csv(Path(tab,'vehicle_definitions/messages.csv'));skip=set(M[(M.profile==p)&(M.content=='structure_only')].message)
    return {m.frame_id:[(f'{m.name}.{s.name}',s.start,s.length,s.byte_order=='big_endian',s.is_signed,float(s.conversion.scale),float(s.conversion.offset)) for s in m.signals] for m in d.messages if m.name not in skip}
def value(le,be,s):
    _,st,n,big,sg,sc,of=s;k=np.uint64((1<<n)-1);v=((be>>np.uint64(64-(8*(st//8)+7-st%8)-n)) if big else (le>>np.uint64(st)))&k;v=v.astype(float)
    if sg:v=np.where(v>=2.**(n-1),v-2.**n,v)
    return v*sc+of
def car(a):
    data,tab,split,s,v,p=a;o=pq.read_table(Path(data,'frames',split,f'{s}.parquet'),columns=['local_ts_ns','can_id','data'],filters=[('vehicle','==',v)]).to_pandas()
    if len(o)<100:return None
    t=o.local_ts_ns.to_numpy();sec=((t-t[0])//10**9).astype(int);ids=o.can_id.to_numpy().astype(int);raw=b''.join(bytes(x).ljust(8,b'\0')[:8] for x in o.data);le=np.frombuffer(raw,'<u8');be=np.frombuffer(raw,'>u8').astype(np.uint64);n=sec.max()+1;out={}
    for i,S in plan(tab,p).items():
        k=np.flatnonzero(ids==i)
        if not len(k):continue
        for q in S:
            x=value(le[k],be[k],q);y=pd.Series(x).groupby(sec[k]);st=pd.Series(np.abs(np.diff(x,prepend=x[0]))).groupby(sec[k]).max()
            out[q[0]+'|mean']=y.mean();out[q[0]+'|min']=y.min();out[q[0]+'|max']=y.max();out[q[0]+'|step']=st
    X=pd.DataFrame(out).reindex(range(n)).astype('float32').iloc[1:-1];return pd.concat([pd.DataFrame({'session':s,'vehicle':v,'sec':X.index}),X.reset_index(drop=True)],axis=1)
def model(a):
    j,X,y=a;from sklearn.ensemble import HistGradientBoostingRegressor as H;k=np.isfinite(y);return j,H(random_state=0).fit(X[k],y[k])
def errors(m,X):
    s=m['sig'];M=X.reindex(columns=[z+'|mean' for z in s]).to_numpy('float32');E=np.zeros((len(X),len(s)),'float32')
    for j,g in enumerate(m['models']):E[:,j]=np.abs(M[:,j]-g.predict(np.delete(M,j,1)))
    return E
def outside(m,X):
    s=m['sig'];return np.maximum(m['lo']-X.reindex(columns=[z+'|min' for z in s]).to_numpy(),X.reindex(columns=[z+'|max' for z in s]).to_numpy()-m['hi']).clip(0)
@functools.lru_cache
def load(f):return pickle.load(open(f,'rb'))
def score(a):
    f,jobs,keep=a;p=jobs[0][-1];m=load(f)[p];X=[x for x in map(car,jobs) if x is not None]
    if not X:return None
    X=pd.concat(X,ignore_index=True).merge(keep,on=KEY)
    if not len(X):return None
    st=X.reindex(columns=[z+'|step' for z in m['sig']]).to_numpy('float32');R=X[KEY].copy()
    for n,A in(('step',st),('range',outside(m,X)),('disagreement',errors(m,X))):R[n]=np.nan_to_num(A/np.maximum(m['q_'+n],m['floor'])).max(1)
    R['signal check']=R[['step','range','disagreement']].max(axis=1);return R
if __name__=='__main__':
    if sys.argv[1]=='fit':
        REF,SEC,OUT,W=sys.argv[2],sys.argv[3],sys.argv[4],int(sys.argv[5]);Z=pd.concat([pd.read_parquet(f'{SEC}_seconds_{f}.parquet',columns=KEY+['profile','split'],filters=[('split','==','trainB')]) for f in('lightweight','comprehensive_TL')]);G={}
        with ProcessPoolExecutor(W) as ex:
            for p,z in sorted(Z.groupby('profile')):
                C=z[['session','vehicle']].drop_duplicates();X=pd.concat([x for x in ex.map(car,[(REF,REF,'trainB',s,v,p) for s,v in zip(C.session,C.vehicle)],chunksize=2) if x is not None],ignore_index=True).merge(z[KEY],on=KEY)
                ss=sorted(X.session.unique());hold=X.session.isin(ss[2::3]).to_numpy() if len(ss)>=3 else X.vehicle.isin(sorted(X.vehicle.unique())[2::3]).to_numpy();fit=~hold;sig=[c[:-5] for c in X if c.endswith('|mean') and X.loc[fit,c].nunique()>=10];M=X[[s+'|mean' for s in sig]].to_numpy('float32')
                m=dict(sig=sig,models=[g for _,g in sorted(ex.map(model,[(j,np.delete(M[fit],j,1),M[fit,j]) for j in range(len(sig))]),key=lambda u:u[0])],lo=X.loc[fit,[s+'|min' for s in sig]].min().to_numpy(),hi=X.loc[fit,[s+'|max' for s in sig]].max().to_numpy());m['floor']=np.maximum(m['hi']-m['lo'],1e-9)*.001
                H=X[hold]
                for n,A in(('step',H[[s+'|step' for s in sig]].to_numpy('float32')),('range',outside(m,H)),('disagreement',errors(m,H))):m['q_'+n]=np.nanquantile(A,.999,axis=0)
                G[p]=m;print(p,'cars',len(C),'sessions',len(ss),'signals',len(sig),flush=True)
        pickle.dump(G,open(OUT,'wb'))
    else:
        DATA,REF,SEC,MOD,OUT,W=*sys.argv[2:7],int(sys.argv[7]);known=set(load(MOD));J=[]
        for f in('lightweight','comprehensive_TL'):
            if Path(f'{SEC}_seconds_{f}.parquet').exists():
                Z=pd.read_parquet(f'{SEC}_seconds_{f}.parquet',columns=KEY+['profile','split']);Z=Z[Z.profile.isin(known)]
                for (s,p,sp),g in Z.groupby(['session','profile','split']):
                    v=g.vehicle.unique()
                    for i in range(0,len(v),12):J.append((MOD,[(DATA,REF,sp,s,x,p) for x in v[i:i+12]],g.loc[g.vehicle.isin(v[i:i+12]),KEY]))
        with ProcessPoolExecutor(W) as ex:R=pd.concat([r for r in ex.map(score,J) if r is not None],ignore_index=True)
        R.to_parquet(OUT);print('rows',len(R),'jobs',len(J))

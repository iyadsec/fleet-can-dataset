"""Per-second features of every vehicle. The feature code is the released tools/baseline.py, called unchanged; this file only adds columns that detectors never see.
usage: f1_features.py DATA REF SPLITS OUT WORKERS [DROP.parquet]
DATA: package to score. REF: package whose trainB vehicles give the normal references (always standard). SPLITS: comma list. DROP: seconds (session, vehicle, sec) left out of the references (E4 only).
Writes OUT_seconds_<fleet>.parquet, OUT_attackframes.parquet (per attack: frames, resemblance to normal, CAN IDs), OUT_ids.parquet (per vehicle and ID: benign frames, mean gap)."""
import sys,itertools;from pathlib import Path;from concurrent.futures import ProcessPoolExecutor
import numpy as np,pandas as pd
DATA,REF=sys.argv[1],sys.argv[2];sys.path.insert(0,REF+'/tools');import baseline as B
def merge(refs):                                                            # repair 1 (REPAIRS.md): B.merge with the bit masks joined as whole numbers; numpy turned mixed masks into floats and stopped
    out={}
    for i in sorted(set().union(*refs)):
        r=[x[i] for x in refs if i in x];g=[x['gap'] for x in r if x['gap']==x['gap']];b=0
        for x in r:b|=int(x['bits'])
        out[i]={'gap':float(np.median(g)) if g else np.nan,'lengths':set().union(*(x['lengths'] for x in r)),'bits':b,'cars':len(r)/len(refs)}
    return out
ORIGINAL_MERGE,B.merge=B.merge,merge
def ref(a):
    root,s,v,drop=a;t,i,d,x=B.arrays(B.FleetCAN(root),s,v)
    if drop is not None:k=~np.isin(t.astype(int),drop);t,i,d,x=t[k],i[k],d[k],x[k]
    if not len(t):return None,None
    r=B.reference(t,i,d,x);o=np.lexsort((t,i));same=i[o][1:]==i[o][:-1];g=pd.Series(np.diff(t[o])[same]).groupby(i[o][1:][same]).quantile([.01,.99]).unstack();return r,g
def car(a):
    root,s,v,r,q,evd=a;ds=B.FleetCAN(root);x=B.seconds(ds,s,v,r)
    if x is None or not len(x):return None,None,None
    f=ds.frames(s,v,['local_ts_ns','can_id','dlc','data']);l=ds.labels(s,v,['kind','attack','sim_time_ns']);ts=f.local_ts_ns.to_numpy();t=(ts-ts[0])/1e9;sec=t.astype(int);ids=f.can_id.to_numpy().astype(int);dlc=f.dlc.to_numpy().astype(int);y=np.frombuffer(b''.join(bytes(z).ljust(8,b'\0') for z in f.data),np.uint64);att=(l.kind=='attack').to_numpy()
    e=pd.DataFrame({'sec':sec,'sim':l.sim_time_ns.to_numpy()/1e9,'loc':ts,'evd':np.isin(ids,evd)&~att}).groupby('sec').agg(sim0=('sim','min'),sim1=('sim','max'),local0=('loc','min'),event_driven=('evd','any'));x=x.merge(e.reset_index(),on='sec',how='left')
    o=np.lexsort((t,ids));same=np.r_[False,ids[o][1:]==ids[o][:-1]];gap=np.full(len(t),np.nan);xor=np.zeros(len(t),np.uint64);gap[o[1:]]=np.where(same[1:],np.diff(t[o]),np.nan);xor[o[1:]]=np.where(same[1:],y[o][1:]^y[o][:-1],0)
    A=None
    if att.any():
        k=np.flatnonzero(att);i=ids[k];R=r or {};has=r is not None;kn=np.array([z in R for z in i]) if has else np.zeros(len(k),bool);uq=np.unique(i);lo=dict(zip(uq,[q.at[z,.01] if has and z in q.index else np.nan for z in uq]));hi=dict(zip(uq,[q.at[z,.99] if has and z in q.index else np.nan for z in uq]))
        L=np.array([lo[z] for z in i]);H=np.array([hi[z] for z in i]);bits=np.array([R[z]['bits'] if z in R else 0 for z in i],np.uint64);ln=np.array([z in R and int(d) in R[z]['lengths'] for z,d in zip(i,dlc[k])],bool)
        A=pd.DataFrame({'attack':l.attack.astype(str).to_numpy()[k],'id_ok':kn,'time_ok':(gap[k]>=L)&(gap[k]<=H),'payload_ok':kn&ln&((xor[k]&~bits)==0),'can_id':i});A['all_ok']=A.id_ok&A.time_ok&A.payload_ok
        g=A.groupby('attack');A=g[['id_ok','time_ok','payload_ok','all_ok']].mean().assign(frames=g.size(),ids=g.can_id.agg(lambda z:sorted(set(map(int,z)))),has_reference=has).reset_index().assign(session=s,vehicle=v)
    n=~att;ob=np.lexsort((t[n],ids[n]));ib,tb=ids[n][ob],t[n][ob];I=pd.DataFrame({'can_id':ib,'t':tb}).groupby('can_id').t.agg(['size','min','max']);I=pd.DataFrame({'can_id':I.index,'benign_frames':I['size'].to_numpy(),'mean_gap':((I['max']-I['min'])/(I['size']-1).clip(lower=1)).to_numpy()}).assign(session=s,vehicle=v)
    return x,A,I
if __name__=='__main__':
    SPL=sys.argv[3].split(',');OUT=sys.argv[4];W=int(sys.argv[5]);D=pd.read_parquet(sys.argv[6]) if len(sys.argv)>6 else None
    rd,dd=B.FleetCAN(REF),B.FleetCAN(DATA);M=pd.read_csv(REF+'/vehicle_definitions/messages.csv');AA,II=[],[]
    evd={p:[int(z,16) for z in g.can_id] for p,g in M[M.period_ms.isna()].groupby('profile')};drop={k:g.sec.to_numpy() for k,g in D.groupby(['session','vehicle'])} if D is not None else {}
    with ProcessPoolExecutor(W) as ex:
        for fl in sorted(rd.splits.fleet_type.unique()):
            C=rd.profiles().merge(rd.splits[(rd.splits.fleet_type==fl)&(rd.splits.split=='trainB')],on='session');R,Q={},{}
            for p,(r,q) in zip(C.profile,ex.map(ref,[(REF,s,v,drop.get((s,v)) if D is not None else None) for s,v in zip(C.session,C.vehicle)],chunksize=4)):
                if r:R.setdefault(p,[]).append(r);Q.setdefault(p,[]).append(q)
            R={p:B.merge(r) for p,r in R.items()};Q={p:pd.concat(q).groupby(level=0).median() for p,q in Q.items()}
            T=dd.profiles().merge(dd.splits[(dd.splits.fleet_type==fl)&dd.splits.split.isin(SPL)],on='session');X=[]
            key=lambda p:p if p in evd else 'TL'
            for x,a,i in ex.map(car,[(DATA,s,v,R.get(p),Q.get(p),evd.get(key(p),[])) for s,v,p in zip(T.session,T.vehicle,T.profile)],chunksize=4):
                if x is not None:X.append(x);II.append(i)
                if a is not None:AA.append(a)
            X=pd.concat(X,ignore_index=True).merge(T[['session','vehicle','profile','split']],on=['session','vehicle']);X['new_model']=~X.profile.isin(list(R));X['attack']=X.attack_frames>0
            a=dd.truth('attacks').dropna(subset=['attack']).set_index('attack');X['family'],X['mode']=X.attack_id.map(a.family),X.attack_id.map(a['mode']);X.to_parquet(f'{OUT}_seconds_{fl}.parquet');print(fl,'vehicles',len(T),'scored',X[['session','vehicle']].drop_duplicates().shape[0],'rows',len(X),'attacked',int(X.attack.sum()),flush=True)
    pd.concat(AA).to_parquet(f'{OUT}_attackframes.parquet');pd.concat(II).to_parquet(f'{OUT}_ids.parquet')

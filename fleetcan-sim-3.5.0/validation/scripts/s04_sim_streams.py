"""Dataset 3.0 streams in the same form as the commaCarSegments extraction (read-only on the release).
Benign frames of one vehicle in each of 96 sessions (seed 2; one per profile/session, balanced over profiles), first 60 s at least 20 s after
the stream starts, receive times rounded to 10 ms batches. Signals decoded with the instance DBC; per-ID statistics as in s03."""
import sys,os,json,pickle,random,collections,numpy as np,pandas as pd,pyarrow.parquet as pq
from pathlib import Path
P=Path('.'); V3=P/'phase3b'; R=Path('fleetcan-sim-3.0'); OUT=P/'stage0/work_sim'
sys.path.insert(0,str(P)); os.chdir(P)
from src.config import _load_profiles
from src.can_generator import load_dbc
from multiprocessing import Pool
def ext(sig,m):
    n=sig.length
    if sig.byte_order=='little_endian': u=(m.copy().view('<u8')[:,0]>>np.uint64(sig.start))
    else: u=(m.copy().view('>u8')[:,0].astype(np.uint64)>>np.uint64(64-(8*(sig.start//8)+7-sig.start%8)-n))
    u=(u&np.uint64((1<<n)-1)).astype(np.int64)
    if sig.is_signed: u=np.where(u>=1<<(n-1),u-(1<<n),u)
    return u*sig.conversion.scale+sig.conversion.offset
def idstats(key,bus,ad,ix,dat,T,mv,dur):
    n=len(ix); tt=(T[ix]-T[0])/1e9; ln=max(map(len,dat)); x=dict(key=key,bus=bus,id=ad,n=n,dlc=ln,varlen=len(set(map(len,dat)))>1,first=tt[0],last=tt[-1])
    A=np.frombuffer(b''.join(y.ljust(ln,b'\0') for y in dat),np.uint8).reshape(n,ln)
    if n>1:
        ch=(A[1:]!=A[:-1]).any(1); x['change']=ch.mean(); x['distinct']=len(np.unique(A,axis=0)); B=np.unpackbits(A,axis=1); x['const_bits']=(B.min(0)==B.max(0)).mean()
        g=np.diff(tt); x['gap_med']=np.median(g); x['gap_p99']=np.percentile(g,99); x['gap_max']=g.max(); x['gap_min']=g.min(); x['period']=(tt[-1]-tt[0])/(n-1); x['near']=(np.abs(g-x['gap_med'])<=0.25*x['gap_med']+0.0115).mean()
        w=np.bincount(np.minimum((tt/5).astype(int),11),minlength=12)[:int(dur//5)]; x['win_cv']=w.std()/w.mean(); c4=0.
        if n>=20:
            for nb in(A&15,A>>4): c4=max(c4,(((nb[1:].astype(int)-nb[:-1])%16)==1).mean(0).max())
            x['ctr2']=max(((((A>>s)&3)[1:].astype(int)-((A>>s)&3)[:-1])%4==1).mean(0).max() for s in(0,2,4,6))
        x['ctr4']=c4; cb=A[1:]!=A[:-1]; keep=cb.mean(0)<0.95; x['change_core']=cb[:,keep].any(1).mean() if keep.any() else 1.0
        M=mv[ix[1:]]; x['chg_move']=ch[M].mean() if M.sum()>=10 else np.nan; x['chg_still']=ch[~M].mean() if (~M).sum()>=10 else np.nan
    return x
def job(a):
    sid,v=a; s=pickle.load(open(V3/'work/designs'/f'{sid}.pkl','rb')); dp=json.load(open(R/'truth'/sid/'design_plan.json')); g={b:c for c,b in dp['vehicle_map'].items()}[v]
    p=_load_profiles(s['instance_profiles'],P)[s['instances'][g]]; db=load_dbc(p.dbc)
    O=pq.read_table(R/'observable'/sid/f'v_{v}.parquet').to_pandas(); L=pq.read_table(R/'labels'/sid/f'v_{v}.parquet',columns=['kind','sim_time_ns']).to_pandas(); b=(L.kind=='benign').to_numpy(); t=L.sim_time_ns.to_numpy()
    t0=t[b][0]+int(20e9) if t[b][-1]-t[b][0]>=80e9 else t[b][0]; m=b&(t>=t0)&(t<t0+60e9); O=O[m]; t=t[m]; k=((t-t0)//10_000_000).astype(int); N=k.max()+1; T=t0+(np.arange(N)+1)*1e7
    prof=p.name.split('__')[0][-1]; key=f'{sid}_{v}'; D={'t':np.arange(N)*.01}; q2c={'speed_kmh':'v','brake_active':'brkP','pedal_pct':'gas','steering_angle_deg':'steer','yaw_rate_dps':'yaw','engine_rpm':'rpm','accel_mps2':'ax'}
    ids=O.can_id.to_numpy().astype(int); M=np.frombuffer(b''.join(x.ljust(8,b'\0') for x in O.data),np.uint8).reshape(-1,8)
    for sp in p.messages:
        mm=db.get_message_by_name(sp.name); sel=ids==mm.frame_id
        for sg,q in sp.signals.items():
            if q in q2c and q2c[q] not in D and sel.any():
                y=np.full(N,np.nan); y[k[sel]]=ext(mm.get_signal_by_name(sg),M[sel]); D[q2c[q]]=pd.Series(y).ffill().bfill().to_numpy()
    D=pd.DataFrame(D); D['v']/=3.6; D['gasP']=D.gas>1 if 'gas' in D else np.nan
    if 'brkP' in D: D['brkP']=D.brkP>0.5
    D['cruise']=False; D['ctrl']=False; D.to_parquet(OUT/f'signals/{key}.parquet'); mv=D.v.to_numpy()>.5
    rows=[idstats(key,0,i,k[ids==i],list(O.data[ids==i]),T,mv,60.) for i in np.unique(ids)]; pd.DataFrame(rows).to_parquet(OUT/f'ids/{key}.parquet')
    return dict(key=key,platform='profile_'+prof,device=v,partition='dataset_3.0',dur_s=N*.01,wheelbase=p.chassis['wheelbase_m'],steerRatio=p.chassis['steering_ratio'],instance=p.name)
if __name__=='__main__':
    for d in('signals','ids'): (OUT/d).mkdir(parents=True,exist_ok=True)
    rng=random.Random(2); S=sorted(x.name for x in (R/'truth').iterdir()); rng.shuffle(S); need=collections.Counter({p:12 for p in 'ABCDEFGH'}); J=[]
    for sid in S:
        if not sum(need.values()): break
        V=pd.read_csv(R/'truth'/sid/'vehicles.csv',keep_default_na=False); V['len']=V.online.map(lambda o:sum(b-a for a,b in json.loads(o))); V=V[V.len>85]
        c=[p for p in V.profile.str[-1].unique() if need[p]>0]
        if not c: continue
        p=max(c,key=lambda z:(need[z],z)); v=rng.choice(sorted(V[V.profile.str[-1]==p].vehicle)); need[p]-=1; J.append((sid,v))
    with Pool(4) as po: X=po.map(job,J,chunksize=1)
    pd.DataFrame(X).to_csv(OUT/'meta.csv',index=False); print(len(X),pd.DataFrame(X).platform.value_counts().to_dict())

"""Shortcut checks S1, S3, S4, S5 and the joint test (S2 is in a3_fleet.py). usage: a5_shortcuts.py PACKAGE FULLPACKAGE IDS_PARQUET OUT WORKERS [REAL_FOLDER]."""
import sys,glob,os,json,itertools;import numpy as np,pandas as pd,pyarrow.parquet as pq;from concurrent.futures import ProcessPoolExecutor;from stats7 import *
PKG,FULL,IDS,OUT,Wk=*sys.argv[1:5],int(sys.argv[5]);RULES=('new_id','new_dlc','const_bit','fast','ctr')
def rules(t,ids,dlc,M,tr):
    n=len(t);o={k:np.zeros(n,bool) for k in RULES};od=np.argsort(ids,kind='stable');ii=ids[od];know=set(ids[tr])
    for s in np.split(od,np.flatnonzero(np.diff(ii))+1):
        if ids[s[0]] not in know:o['new_id'][s]=True;continue
        b=s[tr[s]];o['new_dlc'][s]=~np.isin(dlc[s],np.unique(dlc[b]));a=np.bitwise_and.reduce(M[b],0);r=np.bitwise_or.reduce(M[b],0);c=~(a^r);o['const_bit'][s]=((M[s]^a)&c).any(1)
        if len(b)>=10:
            g=np.median(np.diff(t[b]));o['fast'][s]=np.diff(t[s],prepend=-1e9)<.5*g;best=None
            for w,shs in((4,(0,4)),(2,(0,2,4,6))):
                for sh in shs:
                    nb=((M[b]>>sh)&(2**w-1)).astype(int);q_=((np.diff(nb,axis=0)%2**w)==1).mean(0);j=q_.argmax()
                    if q_[j]>.9 and best is None:best=(w,sh,j)
            if best:w,sh,j=best;c=((M[s][:,j]>>sh)&(2**w-1)).astype(int);o['ctr'][s]=np.diff(c,prepend=c[0]-1)%2**w!=1
    return o
def row(tag,t,ids,dlc,M,att):
    if not att.any():return None
    t0=t[0];first=t[att][0];tr=(t<min(t0+60,first))
    if t[tr][-1]-t0<15 if tr.any() else True:return None
    r=rules(t,ids,dlc,M,tr);ev=~tr;a=att&ev;n=~att&ev;h=dict(**tag,n_att=int(a.sum()),n_norm=int(n.sum()));ct=r['new_id']|r['new_dlc']|r['const_bit'];al=ct|r['fast']|r['ctr']
    for k,v in{**r,'content':ct,'any':al}.items():h['hit_'+k]=v[a].mean();h['fp_'+k]=v[n].mean() if n.any() else np.nan
    return h
def syn(a):
    s,v,sp,fl,g=a;f=[('vehicle','==',v)];O=pq.read_table(f'{PKG}/frames/{sp}/{s}.parquet',columns=['local_ts_ns','can_id','dlc','data'],filters=f).to_pandas();L=pq.read_table(f'{PKG}/labels/{sp}/{s}.parquet',columns=['kind','attack'],filters=f).to_pandas();M=np.frombuffer(b''.join(bytes(x).ljust(8,b'\0') for x in O.data),np.uint8).reshape(-1,8);out=[]
    for (fam,mode),ids in g.items():at=L.attack.isin(ids).to_numpy();k=at|(L.kind!='attack').to_numpy();out.append(row(dict(src=fl,stream=s+v,session=s,family=fam,mode=mode),O.local_ts_ns.to_numpy()[k]/1e9,O.can_id.to_numpy()[k].astype(int),O.dlc.to_numpy()[k].astype(int),M[k],at[k]))
    return [x for x in out if x]
def real(f):
    D=pd.read_csv(f,dtype=str,keep_default_na=False);t=D.timestamp.astype(float).to_numpy();o=np.argsort(t,kind='stable');h=D.data_field.map(lambda x:x if len(x)%2==0 else '0'+x);M=np.frombuffer(b''.join(bytes.fromhex(x)[:8].ljust(8,b'\0') for x in h),np.uint8).reshape(-1,8);at=(D.attack.astype(float)>0).to_numpy();r=row(dict(src='real (can-train-and-test)',stream=f,session=f,family=os.path.basename(f).rsplit('-',1)[0],mode='all'),t[o],D.arbitration_id.map(lambda x:int(x,16)).to_numpy()[o],(h.str.len()//2).to_numpy()[o],M[o],at[o]);return [r] if r else []
if __name__=='__main__':
    sp=pd.read_csv(PKG+'/splits.csv');A=pd.read_csv(PKG+'/ground_truth/attacks.csv',low_memory=False).merge(sp,on='session');A=A[A.status=='observed'];T=A[A.split.isin(['T1','T2','T3','T4'])];J=[(s,v,g.split.iloc[0],g.fleet_type.iloc[0],{k:list(x.attack) for k,x in g.groupby(['family','mode'])}) for (s,v),g in T.groupby(['session','vehicle'])];D=[]
    with ProcessPoolExecutor(Wk) as ex:
        for r in ex.map(syn,J,chunksize=2):D+=r
        if len(sys.argv)>6:
            for r in ex.map(real,sorted(set(glob.glob(sys.argv[6]+'/set_0[1234]/test_0[13]*/*-3.csv')))):D+=r
    D=pd.DataFrame(D);c=[k for k in D if k.startswith('hit_')];w=D.assign(**{k:D[k]*D.n_att for k in c});o=[]
    for lv in(['src','family'],['src','family','mode']):g=w.groupby(lv);o.append(g[c].sum().div(g.n_att.sum(),axis=0).assign(streams=g.size(),sessions=g.session.nunique(),attack_frames=g.n_att.sum()).reset_index())
    pd.concat(o).to_csv(OUT+'_S1_rules.csv',index=False,float_format='%.6g');f=[k for k in D if k.startswith('fp_')];g=D.assign(**{k:D[k]*D.n_norm for k in f}).groupby('src');g[f].sum().div(g.n_norm.sum(),axis=0).to_csv(OUT+'_S1_false_alarms.csv',float_format='%.6g');print('S1 streams',D.groupby('src').size().to_dict())
    from sklearn.metrics import roc_auc_score as au;R=[];S=pd.read_csv(FULL+'/ground_truth/sessions.csv').merge(pd.read_csv(FULL+'/splits.csv'),on='session').sort_values('session').reset_index(drop=True)
    for ed,Z in(('standard',S[S.session.isin(sp.session)]),('full',S)):
        for lab,y0,k0 in(('session holds a campaign, among sessions with two or more attacked vehicles',Z.scenario.isin(['S3','S4','S5','S6'])|(Z.pair_role=='coordinated'),Z.scenario.str.startswith(('S2','S3','S4','S5','S6'))),('session holds any attack',~Z.scenario.str.startswith('S0'),Z.scenario!='')):
            z=Z[k0];y=y0[k0].to_numpy();n=len(z);W=weights(n);F_={'length':z.duration_s,'fleet size':z.vehicles,'file order':np.arange(n),'clock class':z.clock_class.map({'good':0,'moderate':1,'poor':2}),'vehicles offline':z.dynamic_membership.astype(int),**{f'network {u}':(z.road_network==u).astype(int) for u in sorted(z.road_network.unique())}}
            for k,v in F_.items():v=np.asarray(v,float);r=Ranks(v[y],np.flatnonzero(y),v[~y],np.flatnonzero(~y),n);a=r.auroc(np.ones(y.sum(),bool),W);R.append(dict(edition=ed,label=lab,attribute=k,AUROC=a[0],lo=a[1],hi=a[2],yes=int(y.sum()),no=int((~y).sum())))
    pd.DataFrame(R).to_csv(OUT+'_S3_attributes.csv',index=False,float_format='%.6g')
    I=pd.read_parquet(IDS);M=pd.read_csv(PKG+'/vehicle_definitions/messages.csv');M['can_id']=M.can_id.map(lambda x:int(x,16));V=pd.read_csv(PKG+'/ground_truth/vehicles.csv');I=I.merge(V[['session','vehicle','car','profile']],on=['session','vehicle']);I=I.merge(M[M.period_ms<=200][['profile','can_id']],on=['profile','can_id']);I=I[I.benign_frames>=50];rng=np.random.default_rng(0);r4=[]
    for p,g in I.groupby('profile'):
        X=g.assign(k=g.session+'|'+g.vehicle).pivot(index='k',columns='can_id',values='mean_gap');car=g.assign(k=g.session+'|'+g.vehicle).drop_duplicates('k').set_index('k').car.reindex(X.index).to_numpy();Y=X.to_numpy();b=pd.Series(range(len(car))).groupby(car).apply(list);same=[c for l in b for c in itertools.combinations(l,2)];i=rng.integers(0,len(car),(4000,2));dif=[(a,c) for a,c in i if car[a]!=car[c]]
        for nm,pp in(('same car',same[:4000]),('different cars',dif)):
            if pp:q0=np.array(pp);r4.append(dict(profile=p,pairs=nm,n=len(q0),share_with_all_periods_within_0_1_percent=float((np.nan_to_num(np.abs(Y[q0[:,0]]/Y[q0[:,1]]-1))<1e-3).all(1).mean())))
    pd.DataFrame(r4).to_csv(OUT+'_S4_reidentification.csv',index=False,float_format='%.6g')
    A=A.merge(S[['session','scenario']],on='session');A.groupby(['fleet_type','scenario']).agg(bursts=('burst','size'),median_duration_s=('duration_s','median'),q25=('duration_s',lambda x:x.quantile(.25)),q75=('duration_s',lambda x:x.quantile(.75)),largest_burst_index=('burst','max'),share_repeated=('burst',lambda x:(x>0).mean())).reset_index().to_csv(OUT+'_S5_durations.csv',index=False,float_format='%.6g')
    from sklearn.ensemble import HistGradientBoostingClassifier as H;from sklearn.model_selection import GroupKFold;AF=pd.read_csv(FULL+'/ground_truth/attacks.csv',low_memory=False);E=pd.read_csv(FULL+'/ground_truth/benign_events.csv');N=E.groupby('session').event.nunique();Q=[]
    for x in S[S['pair'].notna()].itertuples():
        a=AF[(AF.session==x.session)&(AF.status=='observed')];f_=a[a.burst==0]
        if len(f_)<2:continue
        z=list(itertools.combinations(f_.to_dict('records')[:20],2));Q.append(dict(pair=x.pair,y=int(x.pair_role=='coordinated'),k=f_.vehicle.nunique(),recipe=np.mean([p['recipe']==r['recipe'] for p,r in z]),dur=np.mean([abs(np.log(max(p['duration_s'],.1)/max(r['duration_s'],.1))) for p,r in z]),dur_mean=np.log(f_.duration_s.clip(lower=.1)).mean(),repeated=(a.burst>0).mean(),ratio=f_.realised_ratio_median.mean(),frames=np.log1p(f_.frames_released).mean(),dropped=f_.frames_dropped_on_bus.mean(),events=N.get(x.session,0),length=x.duration_s))
    Q=pd.DataFrame(Q);Q=Q[Q.groupby('pair').y.transform('nunique')==2].reset_index(drop=True);C=[c for c in Q if c not in('pair','y')];G=pd.factorize(Q['pair'])[0];nn=G.max()+1;W=weights(nn);res=[]
    if nn>=5:
        z=np.zeros(len(Q))
        for tr,te in GroupKFold(5).split(Q[C],Q.y,G):z[te]=H(random_state=0).fit(Q.loc[tr,C],Q.y[tr]).predict_proba(Q.loc[te,C])[:,1]
        y=Q.y.to_numpy(bool)
        for k,v in{'all cues together':z,**{c:Q[c].to_numpy(float) for c in C}}.items():a=Ranks(v[y],G[y],v[~y],G[~y],nn).auroc(np.ones(y.sum(),bool),W);res.append(dict(cue=k,AUROC=a[0],lo=a[1],hi=a[2],pairs=nn,passes=(.45<=a[0]<=.55) or (a[1]<=.5<=a[2])))
    pd.DataFrame(res).to_csv(OUT+'_joint_shortcut.csv',index=False,float_format='%.6g');print('joint test pairs',nn)

"""E4: training with and without benign irregular traffic, at equal volume. usage: a2_ablation.py drops SECONDS_PREFIX PACKAGE OUT | evaluate SECONDS_PREFIX NOIRR_PREFIX CONTROL_PREFIX PACKAGE DROPS OUT
Attacked seconds are kept in every arm. 'without' leaves out every other trainA/trainB second within 5 s of a benign event or anomaly; 'control' leaves out the same number of seconds per session (seed 0) from seconds that are outside all events and margins.
References (trainB), models and alarm limits are rebuilt per arm; validation and test data do not change."""
import sys;import numpy as np,pandas as pd;from stats7 import *;from strata import strata,ORDER,MARGIN
KEY=['session','vehicle','sec'];FL=('lightweight','comprehensive_TL')
if sys.argv[1]=='drops':
    pre,pkg,out=sys.argv[2:5];E=pd.read_csv(pkg+'/ground_truth/benign_events.csv');rng=np.random.default_rng(0);U,C=[],[]
    for fl in FL:
        R=pd.read_parquet(f'{pre}_seconds_{fl}.parquet',columns=KEY+['split','sim0','sim1','attack','event_driven']);R=R[R.split.isin(['trainA','trainB'])].reset_index(drop=True);st=strata(R,pkg);G=R.groupby(['session','vehicle']).indices;near=np.zeros(len(R),bool);a,b=R.sim0.to_numpy(),R.sim1.to_numpy()
        for x in E[E.session.isin(set(R.session))].itertuples():
            i=G.get((x.session,x.vehicle))
            if i is not None:near[i[(b[i]>=x.start_s-MARGIN)&(a[i]<=x.start_s+x.duration_s+MARGIN)]]=True
        near&=~R.attack.to_numpy();pool=np.isin(st,['P-ordinary','E-event','N-attack-session']);short=0
        for s,i in R.groupby('session').indices.items():
            n=near[i].sum();p=i[pool[i]];short+=max(0,n-len(p));C.append(R.loc[rng.choice(p,min(n,len(p)),replace=False),KEY])
        U.append(R.loc[near,KEY]);print(fl,'training seconds',len(R),'irregular left out',int(near.sum()),'share',round(near.mean(),3),'control short by',short)
    pd.concat(U).to_parquet(out+'_without.parquet');pd.concat(C).to_parquet(out+'_control.parquet')
else:
    from d1_score import load,fit,limits
    pre,noi,con,pkg,drops,out=sys.argv[2:8];F=['flooding','fuzzy','malfunction','replay'];A,Df=[],[]
    for fl in FL:
        H={};L={}
        for arm,p,d in(('full',pre,None),('without irregular',noi,drops+'_without.parquet'),('volume control',con,drops+'_control.parquet')):
            X,_=load(p,fl);X=X.sort_values(KEY).reset_index(drop=True)
            if d:X=X[~pd.MultiIndex.from_frame(X[KEY]).isin(pd.MultiIndex.from_frame(pd.read_parquet(d)))].reset_index(drop=True)
            D=fit(X);V=X[X.split.isin(['validationA','validationB'])&~X.attack];T=X[X.split.isin(['T1','T2','T3','T4'])].reset_index(drop=True)
            if arm=='full':st=strata(T,pkg);S,s=np.unique(T.session,return_inverse=True);n=len(S);W=weights(n);y=T.attack.to_numpy();K0=T[KEY]
            assert T[KEY].equals(K0)
            for m,f in D.items():H[arm,m]=f(T)>limits(f(V))['OP1']
        irr=np.isin(st,ORDER);sets={'false alarms, all normal':~y,'false alarms, all irregular':irr,**{f'false alarms, {o}':st==o for o in [*ORDER,'E-event','P-ordinary','N-attack-session']},**{f'recall, {f}':y&(T.family==f).to_numpy() for f in F}}
        for q_,k in sets.items():
            if not k.any():continue
            d=np.bincount(s[k],minlength=n).astype(float);sc=1000 if q_[0]=='f' else 1
            for m in {m for _,m in H}:
                h={arm:np.bincount(s[k],H[arm,m][k],minlength=n) for arm in('full','without irregular','volume control')}
                for arm in h:x=share(h[arm],d,W);A.append(dict(cars=fl,method=m,measure=q_,arm=arm,value=sc*x[0],lo=sc*x[1],hi=sc*x[2],seconds=int(k.sum()),sessions=int((d>0).sum())))
                for a,b in(('without irregular','volume control'),('full','volume control')):
                    t=h[a]-h[b]
                    with np.errstate(all='ignore'):r=q((t@W)/(d@W))
                    Df.append(dict(cars=fl,method=m,measure=q_,difference=f'{a} - {b}',value=sc*t.sum()/d.sum(),lo=sc*r[0],hi=sc*r[1],sessions=int((d>0).sum())))
    pd.DataFrame(A).to_csv(out+'_ablation_arms.csv',index=False,float_format='%.6g');pd.DataFrame(Df).to_csv(out+'_ablation_differences.csv',index=False,float_format='%.6g');print('rows',len(A),len(Df))

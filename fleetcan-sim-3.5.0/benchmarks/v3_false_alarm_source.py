"""Where the random forest's false alarms come from (exploratory, after results; not in the configuration). Same model and limits; one test-time feature group at a time is limited to the range of normal trainA seconds. usage: v3_false_alarm_source.py"""
import pandas as pd,numpy as np;from d1_score import load,fit,limits;from paths import PACKAGES
V=pd.read_csv(PACKAGES+'standard/ground_truth/vehicles.csv')[['session','vehicle','car']]
G=dict(volume=['frames'],identifiers=['ids','entropy','top_share'],timing=['early','very_early','late','rate_max','rate_min','rate_dev','gap_p95'],payload=['changed','flips'])
for fl in('lightweight','comprehensive_TL'):
    X,_=load('std',fl);D=fit(X);R=X[(X.split=='trainA')&~X.attack];N=X[X.split.isin(['T1','T2','T3','T4'])&~X.attack].merge(V,on=['session','vehicle'])
    for m in('random forest','XGBoost'):
        l=limits(D[m](X[X.split.isin(['validationA','validationB'])&~X.attack]))['OP1'];h=D[m](N)>l;g=N.assign(h=h).groupby('car').h.agg(['sum','mean','size']).sort_values('sum',ascending=False)
        print(f'{fl} | {m} | false alarms {h.sum()} = {1000*h.mean():.2f} per 1,000 | cars holding them:',[(c,int(r['sum']),round(r['mean'],3)) for c,r in g.head(4).iterrows()],f'| all others {1000*h[~N.car.isin(g.index[:2])].mean():.2f} per 1,000',flush=True)
        for n,c in list(G.items())+[('all 17 features',sum(G.values(),[]))]:
            Z=N.copy()
            for k in c:Z[k]=Z[k].clip(R[k].min(),R[k].max())
            print('    limited to the training range:',n,'->',round(1000*(D[m](Z)>l).mean(),2),flush=True)

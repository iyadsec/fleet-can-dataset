"""Independent check: the released scoring code (tools/baseline.py task_a, task_b) on the standard edition against results/std_*.csv. Also multi-class confusion matrices.
usage: v1_recompute.py PACKAGE SECONDS_PREFIX RESULTS SCORES_PREFIX"""
import sys,numpy as np,pandas as pd;P,SEC,RES,SC=sys.argv[1:5];sys.path.insert(0,P+'/tools');import baseline as B
B.interval=lambda *a,**k:np.array([np.nan,np.nan]);D=pd.read_csv(RES+'_detection.csv');D=D[(D.set=='standard')&(D.recipes=='all')].set_index(['cars','test','method','family','mode']);G={'T1 to T4 together':'T1 to T4','T1 same distribution':'T1','T2 all vehicles':'T2','T2 new models only':'T2 new models','T3 new roads':'T3','T4 new attack combinations':'T4'};C={'AUROC':'AUROC','recall':'OP1_recall','average precision':'PR_AUC','false alarms per 1000':'OP1_false_per_1000','sessions':'sessions','attacks':'attacks'};n=bad=0;w=0
for fl in('lightweight','comprehensive_TL'):
    X=pd.read_parquet(f'{SEC}_seconds_{fl}.parquet');X=X[X.split!='T5'].copy();X[B.FEATURES]=X[B.FEATURES].astype(float).replace([np.inf,-np.inf],np.nan);X[B.FEATURES]=X[B.FEATURES].fillna(X[X.split=='trainB'][B.FEATURES].median())
    for r in B.task_a(X.reset_index(drop=True),fl):
        m=r['metric'];f,o='all','all'
        for k in sorted(C,key=len,reverse=True):
            if m==k or m.startswith(k+' '):
                if m!=k:
                    t=m[len(k)+1:]
                    if t.split('/')[0] not in B.MODES:continue
                    f,o=(t.split('/')+['all'])[:2]
                v=D.loc[(fl,G[r['test']],r['method'],f,o)]['test_sessions' if m=='sessions' else C[k]];n+=1;d=abs(v-r['value']);w=max(w,d/max(abs(v),1e-9) if d>1e-9 else 0);bad+=d>5e-4*max(1,abs(v))
                if d>5e-4*max(1,abs(v)):print('  differs',fl,r['test'],'|',r['method'],'|',m,'| released',round(r['value'],5),'here',round(v,5))
                break
print('released scoring code against this benchmark: numbers compared',n,'different',bad,'largest relative difference %.2g'%w)
b=B.task_b(B.FleetCAN(P));Q=pd.read_csv(RES+'_campaign_pairs.csv');print([(x['test'],round(x['value'],4)) for x in b],'| here, twins',Q[(Q.comparison=='T5 twins (controlled)')&(Q.method=='start time')].AUROC.round(4).tolist(),'(the released look-alike figure pools training sessions too)')
F=['normal','flooding','fuzzy','malfunction','replay'];O=[]
for s in('standard','hard_attack'):
    for fl in('lightweight','comprehensive_TL'):
        R=pd.read_parquet(f'{SC}_{s}_{fl}.parquet');R=R[R.split.isin(['T1','T2','T3','T4'])];y=R.family.where(R.attack,'normal')
        for m in('random forest','XGBoost'):t=pd.crosstab(y,R[f'family by {m}'].map(dict(enumerate(F)))).reindex(index=F,columns=F,fill_value=0);O.append(t.assign(set=s,cars=fl,method=m).reset_index(names='truth'))
pd.concat(O).to_csv(RES+'_family_confusion.csv',index=False)

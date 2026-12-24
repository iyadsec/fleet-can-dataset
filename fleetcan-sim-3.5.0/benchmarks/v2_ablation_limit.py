"""Why recall drops to 0 in the ablation: alarm limits per arm, share of normal validation seconds with the top score, and AUROC (exploratory, not in the configuration). usage: v2_ablation_limit.py"""
import pandas as pd;from d1_score import load,fit,limits;from sklearn.metrics import roc_auc_score as au
K=['session','vehicle','sec']
for fl in('lightweight','comprehensive_TL'):
    for arm,p,d in(('full','std',None),('volume control','std_control','drop_control.parquet'),('without irregular','std_without','drop_without.parquet')):
        X,_=load(p,fl);X=X[~pd.MultiIndex.from_frame(X[K]).isin(pd.MultiIndex.from_frame(pd.read_parquet(d)))] if d else X
        D=fit(X);V=X[X.split.isin(['validationA','validationB'])&~X.attack];T=X[X.split.isin(['T1','T2','T3','T4'])]
        for m in('random forest','XGBoost'):s=D[m](V);l=limits(s)['OP1'];z=D[m](T);print(fl,'|',arm,'|',m,'| limit %.4f | normal validation seconds at the maximum score %d of %d (%.2f per 1,000) | recall %.3f | recall if limit counted as alarm %.3f, false alarms then %.2f | AUROC %.4f'%(l,(s>=s.max()-1e-12).sum(),len(s),1000*(s>=s.max()-1e-12).mean(),(z[T.attack]>l).mean(),(z[T.attack]>=l).mean(),1000*(z[~T.attack]>=l).mean(),au(T.attack,z)),flush=True)

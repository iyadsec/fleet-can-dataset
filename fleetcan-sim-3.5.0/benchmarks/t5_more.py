"""Real to synthetic (E3), and why the forest fails on real traffic. Writes results/t_synthetic.csv, t_diagnosis.csv"""
import sys,os,json;from paths import WORK,RESULTS;import numpy as np,pandas as pd;from stats7 import weights,share;from sklearn.metrics import roc_auc_score
import t3_score as T,d1_score as D;W=T.W;R=[]
def fast(y,z):
    o=np.argsort(z,kind='stable');s=z[o];r=np.empty(len(z));_,i,c=np.unique(s,return_index=True,return_counts=True);r[o]=np.repeat(i+(c+1)/2,c);p=y.sum();return (r[y].sum()-p*(p+1)/2)/(p*(len(y)-p))
for fl in('comprehensive_TL','lightweight'):
    X=pd.read_parquet(W+f'scores_synthetic_{fl}.parquet');u,s=np.unique(X.session,return_inverse=True);M=weights(len(u));y=X.attack.to_numpy();F={'flooding':X.family.eq('flooding'),'fuzzing':X.family.eq('fuzzy'),'injection':X.family.eq('malfunction')&X['mode'].eq('inject')}
    for d in sorted({c for c in X.columns if c.count('|')==1}):
        for op in('OP1','C OP1'):
            a=(X[d]>X[f'{d}|{op}']).to_numpy();n=np.bincount(s[~y],minlength=len(u)).astype(float);f=share(np.bincount(s[~y&a],minlength=len(u)).astype(float),n,M)
            for k,m in F.items():
                m=m.to_numpy()&y;r=share(np.bincount(s[m&a],minlength=len(u)).astype(float),np.bincount(s[m],minlength=len(u)).astype(float),M);R.append(dict(fleet=fl,trained=d.split('|')[0],detector=d.split('|')[1],limit='source' if op=='OP1' else 'target',family=k,sessions=len(np.unique(s[m])),recall=r[0],r_low=r[1],r_high=r[2],AUROC=fast(y[m|~y],X[d].to_numpy()[m|~y]),false_per_1000=1000*f[0],f_low=1000*f[1],f_high=1000*f[2]))
R=pd.DataFrame(R);R.to_csv(RESULTS+'t_synthetic.csv',index=False)
S=T.sources(T.ALL);d,med,lim=S['FleetCAN detailed'];print('forest limit',lim['random forest'],'| real, other cars:',{k[-9:]:round(v[2]['random forest']['OP1'],3) for k,v in S.items() if 'other' in k})
F,_=T.files('ctt');X=pd.read_parquet(W+'ctt_R.parquet').merge(F,on='key');X=X[X.role.eq('evaluation')&X.suitable&(X.attack_frames==0)].sample(6000,random_state=0);V,_=D.load(WORK+'std','comprehensive_TL');V=V[V.split.isin(['validationA','validationB'])&~V.attack].sample(6000,random_state=0)
z=X[T.ALL].astype(float).replace([np.inf,-np.inf],np.nan).fillna(med);f=d['random forest'];base=f(z);print('forest score, normal seconds: FleetCAN validation median/99.9%',np.quantile(f(V),[.5,.999]).round(3),'real 1%/median/99%',np.quantile(base,[.01,.5,.99]).round(3));o=[]
for c in T.ALL:
    q=z.copy();q[c]=np.random.default_rng(0).choice(V[c].to_numpy(),len(q));o.append(dict(feature=c,fleet_median=V[c].median(),fleet_p01=V[c].quantile(.001),fleet_p999=V[c].quantile(.999),real_median=z[c].median(),real_outside_fleet_range=np.mean((z[c]<V[c].quantile(.001))|(z[c]>V[c].quantile(.999))),mean_score_change=(f(q)-base).mean(),false_after=1000*np.mean(f(q)>lim['random forest']['OP1'])))
o=pd.DataFrame(o).sort_values('mean_score_change');o.to_csv(RESULTS+'t_diagnosis.csv',index=False);pd.set_option('display.width',230,'display.max_columns',30,'display.max_rows',99);print(o.round(3).to_string(index=False))
print(R[R.detector.isin(['timing and new-ID rule','random forest','XGBoost'])].round(3).to_string(index=False))

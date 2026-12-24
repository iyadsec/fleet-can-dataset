"""Fits every baseline once on the standard edition and scores a set. No tuning. usage: d1_score.py TRAIN_PREFIX TRAIN_SIG OUT_PREFIX [NAME=SECONDS_PREFIX:SIG ...]
Writes OUT_<name>_<fleet>.parquet (scores, labels) and OUT_card.json (training rows, limits, times, memory)."""
import sys,time,json,resource;import numpy as np,pandas as pd,xgboost
from sklearn.ensemble import IsolationForest,RandomForestClassifier,HistGradientBoostingClassifier;from sklearn.linear_model import LogisticRegression;from sklearn.pipeline import make_pipeline;from sklearn.preprocessing import StandardScaler
FEATURES=["frames","new_id","early","very_early","late","odd_bits","bad_length","changed","flips","ids","top_share","entropy","rate_max","rate_min","rate_dev","gap_mean","gap_p95"]
KEY=['session','vehicle','sec'];FAM=['normal','flooding','fuzzy','malfunction','replay'];OPS={'OP1':.001,'OP2':.0001,'OP3':.01}
def load(pre,fl,med=None):
    X=pd.read_parquet(f'{pre}_seconds_{fl}.parquet');X[FEATURES]=X[FEATURES].astype(float).replace([np.inf,-np.inf],np.nan)
    if med is None:med=X[X.split=='trainB'][FEATURES].median()
    X[FEATURES]=X[FEATURES].fillna(med);return X,med
def supervised():return {'logistic regression':make_pipeline(StandardScaler(),LogisticRegression(max_iter=2000)),'random forest':RandomForestClassifier(random_state=0,n_jobs=-1),'gradient boosting':HistGradientBoostingClassifier(random_state=0),'XGBoost':xgboost.XGBClassifier(tree_method='hist',random_state=0,n_jobs=-1)}
def fit(X,card=None):
    """Same detectors and settings as tools/baseline.py, plus XGBoost with library defaults."""
    b,a=X[X.split=='trainB'][FEATURES],X[X.split=='trainA'];t=time.time();f=IsolationForest(random_state=0).fit(b);c={'isolation forest':dict(rows=len(b),fit_s=time.time()-t)}
    D={'timing and new-ID rule':lambda Z:(Z.new_id+Z.early).to_numpy(),'known-ID list alone':lambda Z:Z.new_id.to_numpy(),'timing alone':lambda Z:Z.early.to_numpy(),'isolation forest':lambda Z:-f.score_samples(Z[FEATURES])}
    for n,m in supervised().items():t=time.time();m.fit(a[FEATURES],a.attack);c[n]=dict(rows=len(a),attacked=int(a.attack.sum()),fit_s=time.time()-t);D[n]=lambda Z,m=m:m.predict_proba(Z[FEATURES])[:,1].astype(float)
    if card is not None:card.update(c)
    return D
def limits(v):s=np.sort(v)[::-1];return {k:float(s[int(len(s)*q)]) for k,q in OPS.items()}
if __name__=='__main__':
    TR,TS,OUT=sys.argv[1:4];sets=dict(a.split('=') for a in sys.argv[4:]);card={}
    for fl in('lightweight','comprehensive_TL'):
        X,med=load(TR,fl);C=card[fl]={};D=fit(X,C);A=X[X.split=='trainA'];y=A.family.where(A.attack,'normal').map(FAM.index).to_numpy();cl,yc=np.unique(y,return_inverse=True);M={}
        for n,m in(('random forest',RandomForestClassifier(random_state=0,n_jobs=-1)),('XGBoost',xgboost.XGBClassifier(tree_method='hist',random_state=0,n_jobs=-1))):M[n]=m.fit(A[FEATURES],yc)
        V=X[X.split.isin(['validationA','validationB'])&~X.attack];S=pd.read_parquet(TS,columns=KEY+['signal check']);vs=V[KEY].merge(S,on=KEY,how='left')['signal check'].dropna().to_numpy();L={n:limits(f(V)) for n,f in D.items()};L['signal check']=limits(vs);C['limits']=L;C['validation_normal_seconds']=len(V)
        for name,spec in {'train':f'{TR}:{TS}',**sets}.items():
            pre,sg=spec.split(':');Z=load(pre,fl,med)[0];Z=Z[Z.split.isin(['T1','T2','T3','T4','T5','validationA','validationB'] if name=='train' else ['T1','T2','T3','T4','T5'])].reset_index(drop=True)
            if not len(Z):continue
            R=Z[KEY+['split','profile','new_model','attack','attack_id','family','mode','event','event_driven','sim0','sim1','local0']].copy()
            for n,f in D.items():
                t=time.time();R[n]=f(Z)
                if name=='train':C.setdefault(n,{})['score_s_per_million']=(time.time()-t)/len(Z)*1e6
            R=R.merge(pd.read_parquet(sg,columns=KEY+['signal check']),on=KEY,how='left')
            for n,m in M.items():R[f'family by {n}']=cl[m.predict(Z[FEATURES]).astype(int)].astype('int8')
            R.to_parquet(f"{OUT}_{'standard' if name=='train' else name}_{fl}.parquet");print(fl,name,len(R),flush=True)
        C['peak_memory_GB']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1e9
    json.dump(card,open(OUT+'_card.json','w'),indent=1)

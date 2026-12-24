"""E2 step 2 (AutoHack environment): runs AutoHack's observation1.py unmodified on the prepared files and reads its predictions; also its XGBoost with the parameters of observation3.py. usage: e2_run.py ROOT with_id|without_id AUTOHACK_CODE OUT"""
import sys,shutil,runpy,json;from pathlib import Path;import numpy as np,pandas as pd,matplotlib;matplotlib.use('Agg')
from sklearn.metrics import roc_auc_score,precision_recall_fscore_support,confusion_matrix
ROOT,ARM,CODE,OUT=Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]),sys.argv[4];d=ROOT/ARM/'observation_code';d.mkdir(exist_ok=True);shutil.copy(CODE/'observation_code/observation1.py',d);g=runpy.run_path(str(d/'observation1.py'),run_name='__main__')
M=pd.read_parquet(ROOT/'test_meta.parquet');y=g['test_y'].to_numpy();pr={'random forest':(g['predict_S'],g['predict_S_prob'],list(g['clf_S'].classes_))}
import xgboost,re,ast
src=(CODE/'observation_code/observation3.py').read_text();ns={'Dict':dict,'N_JOBS':8};i=src.index('XGB_PARAMS: Dict = dict(');body=src[i:src.index('\n)',i)+2];import os;ns.update(os=os,np=np)
for m in re.findall(r'^([A-Z_]+)\s*(?::[^=]+)?=\s*(\d+)\s*(?:#.*)?$',src,re.M):ns.setdefault(m[0],int(m[1]))
exec(body,ns);par=ns['XGB_PARAMS'];cl,yt=np.unique(g['train_y'].to_numpy(),return_inverse=True);x=xgboost.XGBClassifier(**par).fit(g['train_x'],yt);p=x.predict_proba(g['test_x']);pr['XGBoost']=(cl[p.argmax(1)],p,list(cl));NM={0:'Normal',1:'DoS',2:'Spoofing',3:'Replay',4:'Fuzzing'};rows=[];S,s=np.unique(M.session,return_inverse=True);n=len(S);W=np.stack([np.bincount(r,minlength=n) for r in np.random.default_rng(0).integers(0,n,(1000,n))],1).astype(float)
q=lambda v:np.nanquantile(v,[.025,.975])
for m,(yp,pb,c) in pr.items():
    P,R,F,N=precision_recall_fscore_support(y,yp,labels=c,zero_division=0)
    for j,k in enumerate(c):
        h=np.bincount(s,(y==k)&(yp==k),minlength=n);t=np.bincount(s,y==k,minlength=n).astype(float);z=np.bincount(s,yp==k,minlength=n).astype(float)
        with np.errstate(all='ignore'):a,b,f=q((h@W)/(t@W)),q((h@W)/(z@W)),q(2*(h@W)/((t+z)@W))
        rows.append(dict(level='class',model=m,arm=ARM,name=NM[k],mode='all',precision=P[j],precision_lo=b[0],precision_hi=b[1],recall=R[j],recall_lo=a[0],recall_hi=a[1],F1=F[j],F1_lo=f[0],F1_hi=f[1],AUC=roc_auc_score(y==k,pb[:,j]),frames=int(N[j]),sessions=int((t>0).sum())))
    rows.append(dict(level='class',model=m,arm=ARM,name='macro average',mode='all',precision=P.mean(),recall=R.mean(),F1=F.mean(),frames=len(y),sessions=n))
    al=yp!=0
    for (f,o),i in M[M.attack.notna()].groupby([pd.Series(y,index=M.index).map(NM),'mode']).groups.items():
        i=np.asarray(i);t=np.bincount(s[i],minlength=n).astype(float);e=np.bincount(s[i],al[i],minlength=n);v=np.bincount(s[i],(yp==y)[i],minlength=n)
        with np.errstate(all='ignore'):a=q((e@W)/(t@W))
        rows.append(dict(level='mode',model=m,arm=ARM,name=f,mode=o,recall=v.sum()/t.sum(),flagged_as_any_attack=e.sum()/t.sum(),recall_lo=a[0],recall_hi=a[1],frames=len(i),attacks=M.attack[i].nunique(),sessions=int((t>0).sum())))
    for nm,k in(('normal frames',y==0),('harmless event frames',M.event.to_numpy()&(y==0))):
        t=np.bincount(s[k],minlength=n).astype(float);e=np.bincount(s[k],al[k],minlength=n)
        with np.errstate(all='ignore'):a=q((e@W)/(t@W))
        rows.append(dict(level='false alarms',model=m,arm=ARM,name=nm,mode='',flagged_as_any_attack=e.sum()/t.sum(),recall_lo=a[0],recall_hi=a[1],frames=int(k.sum()),sessions=int((t>0).sum())))
    pd.DataFrame(confusion_matrix(y,yp,labels=c),index=[NM[k] for k in c],columns=[NM[k] for k in c]).to_csv(f'{OUT}_{ARM}_{m.replace(" ","_")}_confusion.csv')
pd.DataFrame(rows).to_csv(f'{OUT}_{ARM}.csv',index=False,float_format='%.6g');pd.DataFrame({m:v[0].astype('int8') for m,v in pr.items()}).to_parquet(ROOT/f'pred_{ARM}.parquet');json.dump({k:str(v) for k,v in par.items()},open(f'{OUT}_xgb_params.json','w'));print(ARM,'done; same confusion matrix as observation1.py:',(confusion_matrix(y,pr['random forest'][0])==g['cm']).all())

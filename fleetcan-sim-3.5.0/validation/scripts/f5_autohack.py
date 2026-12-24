"""Timing, bursts and structure against AutoHack (one 2023 Hyundai). The columns are known from the dataset's own README and code; no row was read to write this.
usage: f5_autohack.py test | train     real files; need OPEN_ONCE.txt and the written results of sealed A and B
       f5_autohack.py file CSV NAME    any file in the same layout, for rehearsals
Rules fixed here, before opening:
 1 Only frames labelled Normal. A recording is cut where the bus is silent for more than 0.5 s. Windows of 60 s. Clean window = no attack frame on any bus. With fewer than 3 clean windows on a bus, windows with attack frames removed are used and named so.
 2 C-CAN is the main result (present in all sessions), P-CAN second; B-CAN is shown only as description.
 3 Time stamps are unsuitable if more than 5% of neighbouring frames on one bus are closer than 0.094 ms (shortest possible frame at 500 kbit/s: 47 bits), or if time steps are coarser than 0.05 ms. Then: 'timing not validated'.
 4 Yardstick: how far single real cars lie from each other (ratio), from the four calibration cars whose time stamps pass rule 3; ROAD and CAN-MIRGU do not (evidence/c2_stamps.txt) and are shown in the range only. 'Within the normal difference between cars' if the simulator's ratio to AutoHack is no larger than the 90% point of those ratios.
 5 One car: this shows agreement or disagreement with this car, not general validity."""
import sys,os,io,zipfile,itertools,numpy as np,pandas as pd
ST=os.path.expanduser('~/validation/');S4=ST+'stage4/';sys.path[:0]=[ST+'stage1/scripts',ST+'stage2/scripts',ST+'stage0/scripts'];from metrics31 import per_id,burst,cls,CLASS;from struct32 import table,M16;from metrics32 import frames
src=open(ST+'stage0/scripts/s04_sim_streams.py').read();ns={'np':np,'pd':pd};exec(src[src.index('def ext('):src.index('def job(')],ns);idstats=ns['idstats']
B=ST+'stage3b/work/pilot5/str/';ORDER=[c for *_,c in CLASS]
def sim():
    M=pd.concat([pd.read_csv(B+f'meta_{l}.csv') for l in('P4l','P4c')]);M=M[~M.platform.str.contains('HL')];M['type']=np.where(M.platform.str.startswith('compr'),'detailed','lightweight');J=[];S=[]
    for r in M.itertuples():
        h=pd.read_parquet(B+f'hires/{r.key}.parquet');h=h[h.cyclic.astype(bool)];J.append(h.assign(type=r.type));S.append(dict(type=r.type,**table(pd.read_parquet(B+f'ids/{r.key}.parquet'),60.),**{k[2:]:getattr(r,k) for k in r._fields if k.startswith('f_')},cv_1s=r.cv_1s,cv_10ms=r.cv_10ms))
    J=pd.concat(J);J['c']=J.period_mean.map(cls);return J.groupby(['type','c']).jitter_ms.median().unstack(0),pd.DataFrame(S).groupby('type').median(numeric_only=True)
def real():
    A=pd.read_csv(ST+'stage1/evidence/c01_per_id.csv');A=A[A.cyclic.astype(bool)];A['car']=A.src.map(lambda s:' '.join(s.split()[:2]) if s.startswith('CTT') else s.split()[0]);A['c']=A.period_mean.map(cls);J=A.groupby(['car','c']).jitter_ms.median().unstack(0)
    C=pd.read_csv(ST+'stage1/evidence/c01_streams.csv');C['car']=C.src.map(lambda s:' '.join(s.split()[:2]) if s.startswith('CTT') else s.split()[0]);return J,C.groupby('car')[['cv_1s','cv_10ms']].median().T
def load(arg):
    if arg[0]=='file':f=open(arg[1],'rb');name=arg[2]
    else:
        if not os.path.exists(S4+'OPEN_ONCE.txt'):sys.exit('AutoHack refused: locked')
        if not all(os.path.exists(S4+f'evidence/final_{p}.txt') for p in('sealedA','sealedB')):sys.exit('AutoHack refused: results of the sealed cars come first')
        name=arg[0];f=zipfile.ZipFile(ST+'reference_data/autohack/Autohack2025_Dataset.zip').open(f'Autohack2025_Dataset/Interface/{name}/autohack_{name}_both_interface.csv')
    X=pd.read_csv(f,dtype=dict(Interface='category',Arbitration_ID=str,Data=str,Label='category',Timestamp=float));X['id']=X.Arbitration_ID.str.strip().map({v:int(str(v).strip(),16) for v in X.Arbitration_ID.str.strip().unique()});return X,name
def ratio(a,b):return np.exp(np.abs(np.log(a/b)))
if __name__=='__main__':
    X,name=load(sys.argv[1:]);pd.set_option('display.width',240);print('file',name,'rows',len(X),'time runs backwards',int((X.Timestamp.diff()<0).sum()),X.Interface.value_counts().to_dict(),X.Label.value_counts().to_dict());X=X.sort_values('Timestamp',kind='stable');simJ,simS=sim();RJ,RC=real();sp=pd.read_csv(ST+'stage2/evidence/k3_spread.csv',index_col=0).iloc[:,0]
    att=np.sort(X.Timestamp[X.Label.astype(str)!='Normal'].to_numpy());lim={c:np.quantile([ratio(a,b) for a,b in itertools.combinations(RJ.loc[c,[x for x in RJ if x.startswith('CTT')]].dropna(),2)],.9) for c in RJ.index};limb={c:np.quantile([ratio(a,b) for a,b in itertools.combinations(RC.loc[c,[x for x in RC if x.startswith('CTT')]],2)],.9) for c in RC.index}
    for bus in('C-CAN','P-CAN','B-CAN'):
        Y=X[X.Interface==bus]
        if len(Y)<1000:print('\n==',bus,'not present');continue
        t=Y.Timestamp.to_numpy();g=np.diff(t);short=(g<.094e-3).mean();u=np.round(t*1e6).astype(np.int64);coarse=next((q for q in(1000,500,100,50) if (u%q==0).mean()>.9),0);ok=short<=.05 and coarse<=50;print(f'\n== {bus}: {len(Y)} frames; neighbours closer than possible {100*short:.2f}%; time step {coarse or "below 50"} us; time stamps','SUITABLE' if ok else 'UNSUITABLE -> timing not validated')
        cut=np.r_[0,np.flatnonzero(g>.5)+1,len(t)];W=[]
        for a,b in zip(cut[:-1],cut[1:]):
            for s in np.arange(t[a],t[b-1]-60+1e-6,60):W.append((s,np.searchsorted(att,s+60)-np.searchsorted(att,s)))
        clean=[s for s,n in W if n==0];use,kind=(clean,'clean') if len(clean)>=3 else ([s for s,_ in W],'attack frames removed');print('recordings',len(cut)-1,'windows',len(W),'clean',len(clean),'| used:',len(use),kind)
        if not use:continue
        N=Y[Y.Label.astype(str)=='Normal'];tn=N.Timestamp.to_numpy();J=[];S=[]
        for s in use:
            a,b=np.searchsorted(tn,[s,s+60]);w=N.iloc[a:b];x=w.Timestamp.to_numpy();i=w.id.to_numpy()
            if len(x)<1000:continue
            D=per_id(x,i);J.append(D[D.cyclic.astype(bool)]);d=[bytes.fromhex(str(h).replace(' ','')) if str(h)!='nan' else b'' for h in w.Data];k=((x-s)/.01).astype(int);T=(s+(np.arange(k.max()+1)+1)*.01)*1e9;mv=np.zeros(len(T),bool)
            I=pd.DataFrame([idstats('x',0,q,k[i==q],[d[z] for z in np.flatnonzero(i==q)],T,mv,60.) for q in np.unique(i)]);S.append(dict(**table(I,60.),**frames(x-s,i,d),**{c:v for c,v in burst(x,i,D).items() if c!='noncyclic_frames'}))
        S=pd.DataFrame(S).median(numeric_only=True);J=pd.concat(J);J['c']=J.period_mean.map(cls);j=J.groupby('c').jitter_ms.median()
        if ok:
            R=pd.DataFrame(dict(identifiers=J.groupby('c').id.nunique(),this_car=j,real_min=RJ.min(axis=1),real_max=RJ.max(axis=1),detailed=simJ['detailed'],lightweight=simJ['lightweight'],limit=pd.Series(lim))).reindex([c for c in ORDER+['slower'] if c in j.index])
            for y in('detailed','lightweight'):R['ratio '+y]=ratio(R[y],R.this_car);R['within '+y]=np.where(R['ratio '+y].isna(),'',np.where(R['ratio '+y]<=R.limit,'yes','NO'))
            print('median jitter by period, ms');print(R.round(3).to_string());Q=pd.DataFrame([dict(measure=c,this_car=S[c],real_min=RC.loc[c].min(),real_max=RC.loc[c].max(),limit=limb[c],**{f'{w}{y}':v for y in('detailed','lightweight') for w,v in(('',simS[c][y]),('ratio ',ratio(simS[c][y],S[c])))}) for c in('cv_1s','cv_10ms')]);print('variation of load');print(Q.round(3).to_string())
        O=pd.DataFrame({k:dict(this_car=S.get(k),detailed=simS[k]['detailed'],lightweight=simS[k]['lightweight']) for k in M16 if k!='context_ids'}).T
        for y in('detailed','lightweight'):O['distance '+y]=(O.this_car-O[y]).abs()/sp
        print('structure, one car, description only (context measure needs speed and is left out)');print(O.astype(float).round(3).to_string());print('closer: detailed on',int((O['distance detailed']<O['distance lightweight']).sum()),'of',len(O),'| median distance',O[['distance detailed','distance lightweight']].median().round(2).to_dict(),'| identifiers',S.ids,'frames per second',round(S.rate))

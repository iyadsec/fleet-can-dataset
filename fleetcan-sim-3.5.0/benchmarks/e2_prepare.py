"""E2 step 1 (AutoHack environment): FleetCAN detailed vehicles -> AutoHack's preprocessed format, with AutoHack's own processing() called unmodified, vehicle by vehicle.
usage: e2_prepare.py PACKAGE AUTOHACK_CODE OUTROOT WORKERS TRAINSPLITS TESTSPLITS. Vehicles per session: the 2 attacked and the 1 not attacked with the lowest SHA-256 of session+vehicle."""
import sys,os,hashlib,importlib.util;from pathlib import Path;from concurrent.futures import ProcessPoolExecutor;import pandas as pd,pyarrow.parquet as pq
PKG,CODE,OUT,Wk=sys.argv[1],sys.argv[2],Path(sys.argv[3]),int(sys.argv[4]);LAB={'flooding':'DoS','malfunction':'Spoofing','replay':'Replay','fuzzy':'Fuzzing'}
def one(a):
    s,v,sp,fam=a;import contextlib,io;sp_=importlib.util.spec_from_file_location('ahp',CODE+'/preprocess/preprocess.py');m=importlib.util.module_from_spec(sp_);sp_.loader.exec_module(m);m.tqdm.__init__.__defaults__
    f=[('vehicle','==',v)];O=pq.read_table(f'{PKG}/frames/{sp}/{s}.parquet',columns=['local_ts_ns','can_id','dlc','data'],filters=f).to_pandas();L=pq.read_table(f'{PKG}/labels/{sp}/{s}.parquet',columns=['kind','attack'],filters=f).to_pandas();at=L.attack.astype(object).where(L.kind=='attack')
    D=pd.DataFrame({'Timestamp':O.local_ts_ns/1e9,'Arbitration_ID':O.can_id.map(lambda x:format(x,'X')),'DLC':O.dlc.astype(int),'Data':O.data.map(lambda b:b.hex(' ')),'Interface':'C-CAN','Label':at.map(fam).map(LAB).fillna('Normal'),'attack':at,'event':(L.kind=='event')})
    with contextlib.redirect_stderr(io.StringIO()):P=m.processing(D)
    M=P[['attack','event']].assign(session=s,vehicle=v);return P.drop(columns=['attack','event']),M
if __name__=='__main__':
    sp=pd.read_csv(PKG+'/splits.csv');sp=sp[sp.fleet_type=='comprehensive_TL'];A=pd.read_csv(PKG+'/ground_truth/attacks.csv',low_memory=False);A=A[A.status=='observed'];hit=set(zip(A.session,A.vehicle));V=pd.read_csv(PKG+'/operator_metadata/vehicle_profiles.csv').merge(sp,on='session');V['h']=[hashlib.sha256((a+b).encode()).hexdigest() for a,b in zip(V.session,V.vehicle)];V['hit']=[x in hit for x in zip(V.session,V.vehicle)];V=V.sort_values('h')
    C=pd.concat([V[V.hit].groupby('session').head(2),V[~V.hit].groupby('session').head(1)]).sort_values(['session','vehicle']);src=OUT/'with_id/preprocess/source/AutoHack';src2=OUT/'without_id/preprocess/source/AutoHack'
    for d in(src,src2):d.mkdir(parents=True,exist_ok=True)
    for name,spl in(('train',sys.argv[5].split(',')),('test',sys.argv[6].split(','))):
        c=C[C.split.isin(spl)]
        with ProcessPoolExecutor(Wk) as ex:R=list(ex.map(one,[(s,v,p,A[(A.session==s)&(A.vehicle==v)].set_index('attack').family.to_dict()) for s,v,p in zip(c.session,c.vehicle,c.split)]))
        X=pd.concat([r[0] for r in R],ignore_index=True);M=pd.concat([r[1] for r in R],ignore_index=True).merge(A[['attack','mode']],on='attack',how='left').merge(sp[['session','split']],on='session',how='left');assert len(X)==len(M)
        X.to_csv(src/f'{name}_proc.csv',index=False);X.drop(columns='Arbitration_ID').to_csv(src2/f'{name}_proc.csv',index=False);M.to_parquet(OUT/f'{name}_meta.parquet');print(name,'sessions',c.session.nunique(),'vehicles',len(c),'frames',len(X),'labels',X.Label.value_counts().to_dict(),flush=True)

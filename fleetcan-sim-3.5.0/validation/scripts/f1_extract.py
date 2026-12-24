"""Stage 0 extraction and Stage 2 frame measures, unchanged, applied to D3. Run with the opendbc environment. usage: g1_extract.py OPENDBC extract|frames development_3 [WORKERS]"""
import sys,os,csv,json,importlib.util;ST=os.path.expanduser('~/validation/');sys.path[:0]=[sys.argv[1],ST+'stage2/scripts',ST+'stage4/final'];import f0_data as G
def mod(n,f):s=importlib.util.spec_from_file_location(n,f);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
S03=mod('s03',ST+'stage0/scripts/s03_extract.py')
def ex(a):return S03.job(a)
MAIN={'BRAKE_MODULE':[0x226,0x28d],'VSA_STATUS':[0x1a4],'ESP12':[0x220],'ESP_STATUS':[0x60],'BrakeSnData_4':[0x7d],'EBCMBrakePedalPosition':[0xf1]}
def fr(a):
    r,part=a;import pandas as pd;from metrics32 import frames;from opendbc.car.logreader import LogReader;d,_,rec=G.where(part);k=r['key'];I=pd.read_parquet(d+f'ids/{k}.parquet');c=I[I.id.isin(MAIN.get(r['sig_brkp'].split('/')[0],[]))].sort_values('n');b=int(c.bus.iloc[-1]) if len(c) else int(I.groupby('bus').n.sum().idxmax());p=rec+f"{r['platform']}/{k}.rlog.zst";G.gate(part);T=[];X=[];D=[]
    for m in LogReader(p,only_union_types=True,sort_by_time=True):
        if m.which()=='can':
            for c in m.can:
                if c.src==b:T.append(m.logMonoTime/1e9);X.append(c.address);D.append(bytes(c.dat))
    return dict(key=k,platform=r['platform'],device=r['device'],**frames(T,X,D))
if __name__=='__main__':
    import multiprocessing as mp;mode,part=sys.argv[2:4];W=int(sys.argv[4]) if len(sys.argv)>4 else 8;d,ff,rec=G.where(part)
    with mp.get_context('spawn').Pool(W,maxtasksperchild=20) as P:
        if mode=='extract':
            G.prepare(part);R=G.rows(part);bad=0
            for s in('signals','ids','meta'):os.makedirs(d+s,exist_ok=True)
            for ok,k,e in P.imap_unordered(ex,[(r,os.path.dirname(rec.rstrip('/')),d) for r in R]):
                if not ok:bad+=1;print('FAIL',k,e[:160],flush=True)
            print('extracted',len(R),'failed',bad)
        else:
            import pandas as pd;M=G.metas(part);M=M[:24] if part=='calibration' else M;X=pd.DataFrame(P.map(fr,[(m,part) for m in M],chunksize=2)).sort_values('key');out=ff if part!='calibration' else ST+'stage3b/work/rehearsal_frames.csv';X.to_csv(out,index=False);print(out,len(X))
            if part=='calibration':O=pd.read_csv(ff).set_index('key').loc[X.key].reset_index();n=X.select_dtypes('number').columns;print('same as Stage 2:',bool((X[n].round(9).fillna(-1).to_numpy()==O[n].round(9).fillna(-1).to_numpy()).all()))

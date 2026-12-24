"""The 16 decision measures of Amendment 4, section 5, for a real or simulated stream, and the distance used for the decision.
Spread of a measure = median absolute difference between the platform medians of all pairs of calibration platforms. Fixed before any development value was used."""
import os,sys,glob,json,itertools,numpy as np,pandas as pd;ST=os.path.expanduser('~/validation/');sys.path[:0]=[ST+'stage0/scripts',ST+'stage1/scripts',ST+'stage2/scripts'];import metrics;from metrics import structure;from grid31 import EXTRA;from metrics32 import frames
OLD=metrics.GRID.copy();NEW=np.sort(np.r_[OLD,EXTRA])
def table(I,dur):
    metrics.GRID=OLD;s=structure(I,dur);metrics.GRID=NEW;s['period_extended_list']=structure(I,dur)['period_within_0.5pct'];metrics.GRID=OLD;return s
MAIN={'BRAKE_MODULE':[0x226,0x28d],'VSA_STATUS':[0x1a4],'ESP12':[0x220],'ESP_STATUS':[0x60],'BrakeSnData_4':[0x7d],'EBCMBrakePedalPosition':[0xf1]}
def real(part):
    assert part in('calibration','development_validation');o=[]
    X=pd.read_csv(ST+f'stage2/evidence/x01_frames_{part}.csv').set_index('key')
    for f in sorted(glob.glob(ST+'stage0/work/meta/*.json')):
        r=json.load(open(f));k=os.path.basename(f)[:-5]
        if r['partition']!=part or not r.get('ok',True):continue
        I=pd.read_parquet(ST+f'stage0/work/ids/{k}.parquet');c=I[I.id.isin(MAIN.get(r['sig_brkp'].split('/')[0],[]))].sort_values('n');b=int(c.bus.iloc[-1]) if len(c) else int(I.groupby('bus').n.sum().idxmax());o.append(dict(platform=r['platform'],**table(I[I.bus==b],r['dur_s']),**X.loc[k].drop(['platform','device']).to_dict()))
    return pd.DataFrame(o)
M16=dict(entropy_norm='normalised entropy',gini='Gini',top10pct_share='top 10% share',noncyclic_frames='non-cyclic frames',n_period_classes='period classes',period_extended_list='periods on list',static_ids='static IDs',slow_ids='slow IDs',every_frame_ids='every-frame IDs',const_bits_med='constant bits',dlc8_ids='8-byte IDs',context_ids='context IDs',cooc_bound='co-occurrence bound',next_id_entropy='next-ID uncertainty',cochange_mean_abs='co-change',distinct_per_frame='distinct payloads')
def spread():
    A=real('calibration').groupby('platform').median(numeric_only=True);return pd.Series({m:np.nanmedian([abs(a-b) for a,b in itertools.combinations(A[m],2)]) for m in M16})
def decide(comp,light,refs,sp):
    """comp, light: medians per measure; refs: DataFrame platform x measure. Distance = mean over reference platforms of |difference| / spread."""
    d=lambda s:(refs[list(M16)]-s[list(M16)]).abs().mean()/sp
    T=pd.DataFrame(dict(reference=refs[list(M16)].mean(),light=light[list(M16)],comp=comp[list(M16)],d_light=d(light),d_comp=d(comp)));T['closer']=T.d_comp<T.d_light;return T,dict(median_light=T.d_light.median(),median_comp=T.d_comp.median(),closer=int(T.closer.sum()),kept=bool(T.d_comp.median()<T.d_light.median() and T.closer.sum()>=9))

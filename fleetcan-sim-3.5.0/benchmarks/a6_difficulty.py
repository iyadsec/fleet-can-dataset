"""Difficulty classes (see docs/09_BENCHMARK_RESULTS.md) and resemblance of attack frames to normal traffic. usage: a6_difficulty.py DETECTION.csv OUT NAME=FRAMES_PREFIX[,..]:PACKAGE ..."""
import sys;import numpy as np,pandas as pd;from a4_lib import frames
D=pd.read_csv(sys.argv[1],keep_default_na=True);OUT=sys.argv[2];R=[]
def cls(r):
    if r.OP1_recall_lo>=.90 and r.OP1_false_hi<=2:return 'readily detected'
    if r.OP1_recall_hi<.50:return 'challenging'
    return 'intermediate'
T=D[(D.test=='T1 to T4')&(D.recipes=='all')&(D['mode']!='all')]
for (st,c,f,m),g in T.groupby(['set','cars','family','mode'],sort=False):
    a,b=(g[g.method==x].iloc[0] for x in('timing and new-ID rule','random forest'));k=(cls(a),cls(b)) if a.seconds>0 else ('','');R.append(dict(set=st,cars=c,family=f,mode=m,sessions=int(a.sessions),attacks=int(a.attacks),seconds=int(a.seconds),rule=k[0],random_forest=k[1],difficulty='no attack in the set' if a.seconds==0 else 'not classified (fewer than 10 sessions)' if a.sessions<10 else k[0] if k[0]==k[1] else 'detector-dependent',rule_recall=a.OP1_recall,rule_lo=a.OP1_recall_lo,rule_hi=a.OP1_recall_hi,rule_false=a.OP1_false_per_1000,rule_false_hi=a.OP1_false_hi,rf_recall=b.OP1_recall,rf_lo=b.OP1_recall_lo,rf_hi=b.OP1_recall_hi,rf_false=b.OP1_false_per_1000,rf_false_hi=b.OP1_false_hi))
R=pd.DataFrame(R);Q=[]
for e in sys.argv[3:]:
    n,r=e.split('=');p,pkg=r.split(':');A=frames(p.split(','),pkg);A=A[A.split.isin(['T1','T2','T3','T4'])&A.has_reference]
    for k in('id_ok','time_ok','payload_ok','all_ok'):A[k]=A[k]*A.frames
    g=A.groupby(['fleet_type','family','mode'])[['id_ok','time_ok','payload_ok','all_ok','frames']].sum();g=g.div(g.frames,axis=0).assign(attack_frames=g.frames).drop(columns='frames').reset_index().rename(columns={'fleet_type':'cars'});Q.append(g.assign(set=n))
R=R.merge(pd.concat(Q),on=['set','cars','family','mode'],how='left');R.to_csv(OUT+'_difficulty.csv',index=False,float_format='%.6g');print(R.groupby(['set','cars']).difficulty.value_counts().to_string())

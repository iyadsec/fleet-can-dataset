"""Driving on real cars of one partition against both generator versions. Distances are divided by real-to-real distances of the CALIBRATION cars, fixed before D3. usage: g3_drive.py calibration|development_3"""
import sys,os;sys.path.insert(0,os.path.expanduser('~/validation/stage3b/scripts'));from b1_select import *;sys.path.insert(0,ST+'stage4/final');import f0_data as G;from bands import bands
def real_of(part):
    d=G.where(part)[0];o=[];skip=[]
    for m in G.metas(part):
        D=pd.read_parquet(d+f"signals/{m['key']}.parquet")
        if 'FORD' in m['platform']:D['yaw']=np.degrees(D.yaw)
        if 'SILVERADO' in m['platform'] and 'yaw' in D:D=D.drop(columns='yaw')
        o.append((m['platform'],m['device'],pre(prep(D,m))))
    return o
if __name__=='__main__':
    part=sys.argv[1];pd.set_option('display.width',260,'display.max_columns',60);RC=real_of('calibration');chk=real('calibration');assert len(RC)==len(chk) and abs(np.nansum([x['km'] for *_,x in RC])-np.nansum([x['km'] for *_,x in chk]))<1e-6
    sc,wid=scale7(RC),ctx(RC)[1];R=RC if part=='calibration' else real_of(part);OUT=pd.read_pickle(ST+'stage3b/work/g2_drive.pkl');plat=collections.defaultdict(lambda:collections.defaultdict(list));[plat[p][d].append(x) for p,d,x in R];pl=list(plat);rng=np.random.default_rng(20261221)
    print(part,'recordings',len(R),'platforms',len(pl),'vehicles',sum(len(v) for v in plat.values()));n=48;B=500;rows={c:[] for c in OUT};bb={c:[] for c in OUT}
    for _ in range(B):
        ii=rng.integers(0,n,n);pp=[pl[i] for i in rng.integers(0,len(pl),len(pl))];RR=[]
        for k,p in enumerate(pp):ds=list(plat[p]);RR+=[(str(k),0,x) for j in rng.integers(0,len(ds),len(ds)) for x in plat[p][ds[j]]]
        c9=(ctx(RR)[0],wid)
        rb=bands([x for *_,x in RR])
        for c,O in OUT.items():s,d=score9(S([O[i] for i in ii]),[x for *_,x in RR],sc,c9);rows[c].append(dict(score=s,**d));bb[c].append({'d_'+k:abs(np.log(bands(S([O[i] for i in ii]))[k]/rb[k])) for k in('town','fast')})
    A={c:dict(zip(('score','d'),score9(S(O),[x for *_,x in R],sc,(ctx(R)[0],wid)))) for c,O in OUT.items()};D={c:pd.DataFrame(r) for c,r in rows.items()};T=[]
    for k in D['g331']:
        v={c:(A[c]['score'] if k=='score' else A[c]['d'][k]) for c in OUT};d=D['g340'][k]-D['g331'][k];lo,hi=np.nanquantile(d,[.025,.975]);T.append(dict(measure={'score':'SCORE (mean of nine)','a':'acceleration','j':'jerk','st':'braking to a stop','la':'launch','tl':'lateral per turn','bd':'brake length','bkm':'brakes per km','still':'time stationary','stops':'stops per km'}[k],g331=v['g331'],g340=v['g340'],change_lo=lo,change_hi=hi,verdict='improved' if hi<0 else 'worse' if lo>0 else 'no clear change'))
    print('distance to real cars, 1 = typical distance between two real platforms');print(pd.DataFrame(T).round(2).to_string());print(pd.DataFrame({'real':describe([x for *_,x in R]),**{c:describe(S(O)) for c,O in OUT.items()}}).T.round(2).to_string());m=ctx(R)[0];print('platform medians: time stationary %.3f, stops per km %.3f | simulated'%(m.still,m.stops),{c:(round(still(S(O)),3),round(stops_km(S(O)),3)) for c,O in OUT.items()})

    RB=bands([x for *_,x in R]);print('\nAmendment 10 section 3.4: brake applications per km by speed at which braking began (below / above 60 km/h)');print(pd.DataFrame({'real':RB,**{c:bands(S(O)) for c,O in OUT.items()}}).T.round(2).to_string())
    for k in('town','fast'):
        a={c:abs(np.log(bands(S(O))[k]/RB[k])) for c,O in OUT.items()};e=np.array([y['d_'+k]-x['d_'+k] for x,y in zip(bb['g331'],bb['g340'])]);lo,hi=np.nanquantile(e,[.025,.975]);print(k,'distance |log ratio| 3.3.1 %.2f, 3.4.0 %.2f, change interval %.2f to %.2f'%(a['g331'],a['g340'],lo,hi),'improved' if hi<0 else 'worse' if lo>0 else 'no clear change')

"""Stage 0 extraction from commaCarSegments (calibration + development_validation ONLY; final-test files are never opened).
Per segment: decoded driving signals (100 Hz batches), per-bus per-ID traffic statistics, log metadata.
usage: s03_extract.py <opendbc> <ref dir> <out dir> <workers> [limit]"""
import sys,os,csv,json,warnings,collections,hashlib,traceback,logging
sys.path.insert(0,sys.argv[1]); warnings.filterwarnings('ignore')
import numpy as np, pandas as pd
from opendbc.car import gen_empty_fingerprint, Bus
from opendbc.car.can_definitions import CanData
from opendbc.car.car_helpers import FRAME_FINGERPRINT, interfaces
from opendbc.car.logreader import LogReader
from opendbc.car.carlog import carlog
carlog.setLevel(logging.CRITICAL)
EXTRA={ # platform family signal names in the public definitions: first existing message seen on the bus wins
'rpm':[('ENGINE_RPM','RPM'),('POWERTRAIN_DATA','ENGINE_RPM'),('EMS11','N'),('EMS_366','N'),('ECM_1','ENGINE_RPM'),('EngVehicleSpThrottle','EngAout_N_Actl'),('ECMEngineStatus','EngineRPM')],
'gas':[('GAS_PEDAL','GAS_PEDAL_USER'),('GAS_PEDAL','GAS_PEDAL'),('GAS_PEDAL_HYBRID','GAS_PEDAL'),('POWERTRAIN_DATA','PEDAL_GAS'),('EMS12','PV_AV_CAN'),('E_EMS11','Accel_Pedal_Pos'),('ACCELERATOR','ACCELERATOR_PEDAL'),('ACCELERATOR_ALT','ACCELERATOR_PEDAL'),('ECM_5','Accelerator_Position'),('EngVehicleSpThrottle','ApedPos_Pc_ActlArb'),('AcceleratorPedal2','AcceleratorPedal2')],
'brkp':[('VSA_STATUS','USER_BRAKE'),('BRAKE_MODULE','BRAKE_PRESSURE'),('ESP12','CYL_PRES'),('ESP_STATUS','BRAKE_PRESSURE'),('ESP_8','BRK_PRESSURE'),('BrakeSnData_4','BrkTot_Tq_Actl'),('EBCMBrakePedalPosition','BrakePedalPosition')],
'yaw':[('KINEMATICS','YAW_RATE'),('ESP12','YAW_RATE'),('IMU_01_10ms','IMU_YawRtVal'),('ESC_02_10ms','ESC_YawRtVal'),('Yaw_Data_FD1','VehYaw_W_Actl'),('EBCMVehicleDynamic','YawRate')],
'ax':[('KINEMATICS','LONG_ACCEL'),('VEHICLE_DYNAMICS','LONG_ACCEL'),('ESP12','LONG_ACCEL'),('Accel_Data_FD1','VehLong2_A_Actl'),('KINEMATICS','ACCEL_X')]}
def job(a):
    r,ref,out=a; assert not r['partition'].startswith('final')
    f=f"{ref}/{r['partition']}/{r['platform']}/{r['device']}__{r['route']}__{r['segment']}.rlog.zst"
    key=os.path.basename(f)[:-9]; o=dict(partition=r['partition'],platform=r['platform'],device=r['device'],route=r['route'],segment=int(r['segment']))
    try:
        ev=[];fw=[];fp=gen_empty_fingerprint();meta={};panda=[];busT=set()
        for m in LogReader(f,only_union_types=True,sort_by_time=True):
            w=m.which()
            if w=='can':
                L=[CanData(c.address,c.dat,c.src) for c in m.can]; busT.update(c.busTimeDEPRECATED for c in m.can); ev.append((m.logMonoTime,L))
                if len(ev)<=FRAME_FINGERPRINT:
                    for c in L:
                        if c.src<64: fp[c.src][c.address]=len(c.dat)
            elif w=='carParams' and not meta:
                c=m.carParams; fw=c.carFw; meta=dict(fingerprint=c.carFingerprint,opLong=c.openpilotLongitudinalControl,pcmCruise=c.pcmCruise,vin_prefix_hash=hashlib.sha256(c.carVin[:11].encode()).hexdigest()[:10])
            elif w=='pandaStates': panda.append((m.logMonoTime,any(p.controlsAllowed for p in m.pandaStates),max(p.rxBufferOverflow for p in m.pandaStates)))
        o.update(meta); t0=ev[0][0]; T=np.array([e[0] for e in ev],float); o['dur_s']=(T[-1]-T[0])/1e9; d=np.diff(T)/1e6
        o.update(n_batches=len(ev),batch_ms_p50=np.median(d),batch_ms_p99=np.percentile(d,99),batch_ms_max=d.max(),bus_time_values=len(busT),rx_overflow=panda[-1][2]-panda[0][2] if panda else None)
        # ---- traffic: received frames only (src<64)
        K=collections.defaultdict(lambda:[[],[]])
        sent=collections.Counter()
        for i,(t,L) in enumerate(ev):
            for c in L:
                if c.src<64: q=K[(c.src,c.address)]; q[0].append(i); q[1].append(c.dat)
                else: sent[c.src]+=1
        o['echo_or_sent_frames']=sum(sent.values())
        # ---- signals
        CI=interfaces[r['platform']]; CP=CI.get_params(r['platform'],fp,fw,bool(meta.get('opLong')) and not bool(meta.get('pcmCruise')),False,docs=False); ci=CI(CP)
        raw={(c.address,c.src) for _,L in ev for c in L if c.src<128}
        seen={(s,a) for s,a in K}; ex={}
        for q,lst in EXTRA.items():
            for cp in ci.can_parsers.values():
                for msg,sg in lst:
                    mm=cp.dbc.name_to_msg.get(msg)
                    if q not in ex and mm is not None and sg in mm.sigs and (cp.bus,mm.address) in seen: _=cp.vl[msg]; ex[q]=(cp,msg,sg)
        pt=np.array([p[0] for p in panda],float); pa=np.array([p[1] for p in panda],bool)
        S=[]
        for t,L in ev:
            cs=ci.update((t,[CanData(c.address,c.dat,c.src%128) for c in L if c.src<128 or (c.address,c.src%128) not in raw]))
            S.append((t,cs.vEgoRaw,cs.gasPressed,cs.brakePressed,cs.cruiseState.enabled,cs.standstill,cs.steeringAngleDeg,cs.canValid,cs.gearShifter.raw if hasattr(cs.gearShifter,'raw') else int(cs.gearShifter),cs.leftBlinker or cs.rightBlinker,*[ex[q][0].vl[ex[q][1]][ex[q][2]] if q in ex else np.nan for q in EXTRA]))
        D=pd.DataFrame(S,columns=['t','v','gasP','brkP','cruise','still','steer','valid','gear','blink',*EXTRA]); D['ctrl']=pa[np.clip(np.searchsorted(pt,D.t.values)-1,0,len(pt)-1)] if len(pt) else False
        D['t']=(D.t-t0)/1e9; o['wheelbase']=CP.wheelbase; o['steerRatio']=CP.steerRatio
        for q in EXTRA: o['sig_'+q]='/'.join(ex[q][1:]) if q in ex else ''
        D.astype({c:'float32' for c in D.columns if D[c].dtype!=bool and c!='t'}).to_parquet(f'{out}/signals/{key}.parquet')
        # ---- per-ID statistics
        mv=D.v.values>0.5; rows=[]; dur=o['dur_s']
        for (b,ad),(ix,dat) in K.items():
            n=len(ix); ix=np.array(ix); tt=(T[ix]-T[0])/1e9; ln=max(map(len,dat)); x=dict(key=key,bus=b,id=ad,n=n,dlc=ln,varlen=len(set(map(len,dat)))>1,first=tt[0],last=tt[-1])
            A=np.frombuffer(b''.join(y.ljust(ln,b'\0') for y in dat),np.uint8).reshape(n,ln) if ln else np.zeros((n,0),np.uint8)
            if n>1:
                ch=(A[1:]!=A[:-1]).any(1) if ln else np.zeros(n-1,bool); x['change']=ch.mean(); x['distinct']=len(np.unique(A,axis=0)) if ln else 1
                B=np.unpackbits(A,axis=1) if ln else np.zeros((n,0)); x['const_bits']=(B.min(0)==B.max(0)).mean() if ln else 1.0
                g=np.diff(tt); x['gap_med']=np.median(g); x['gap_p99']=np.percentile(g,99); x['gap_max']=g.max(); x['gap_min']=g.min(); x['period']=(tt[-1]-tt[0])/(n-1)
                P=x['period']; x['near']=(np.abs(g-x['gap_med'])<=0.25*x['gap_med']+0.0115).mean()
                w=np.bincount(np.minimum((tt/5).astype(int),11),minlength=12)[:int(dur//5)]; x['win_cv']=w.std()/w.mean() if len(w) and w.mean()>0 else np.nan
                c4=0.
                if n>=20 and ln:
                    for nb in (A&15,A>>4):
                        dd=(nb[1:].astype(int)-nb[:-1])%16; c4=max(c4,(dd==1).mean(0).max()); 
                    q2=max((((A>>s)&3)[1:].astype(int)-((A>>s)&3)[:-1]).__mod__(4).__eq__(1).mean(0).max() for s in (0,2,4,6)); x['ctr2']=q2
                x['ctr4']=c4
                # payload change after removing counter/checksum-like bytes: bytes that change in >95% of frames
                if ln:
                    cb=(A[1:]!=A[:-1]); keep=cb.mean(0)<0.95; x['change_core']=cb[:,keep].any(1).mean() if keep.any() else 1.0
                    M=mv[ix[1:]]; x['chg_move']=ch[M].mean() if M.sum()>=10 else np.nan; x['chg_still']=ch[~M].mean() if (~M).sum()>=10 else np.nan
            rows.append(x)
        pd.DataFrame(rows).to_parquet(f'{out}/ids/{key}.parquet'); o['ok']=True; o['err']=''
    except Exception as e: o['ok']=False; o['err']=repr(e)[:200]+traceback.format_exc()[-300:]
    json.dump(o,open(f'{out}/meta/{key}.json','w'),default=float); return o['ok'],key,o.get('err','')
if __name__=='__main__':
    import multiprocessing as mp
    ref,out,W=sys.argv[2],sys.argv[3],int(sys.argv[4])
    for s in('signals','ids','meta'): os.makedirs(f'{out}/{s}',exist_ok=True)
    rows=[r for r in csv.DictReader(open(ref+'/../../stage0/evidence/partition_segments.csv')) if not r['partition'].startswith('final')]
    rows=[r for r in rows if not os.path.exists(f"{out}/meta/{r['device']}__{r['route']}__{r['segment']}.json")]
    if len(sys.argv)>5: rows=rows[::len(rows)//int(sys.argv[5])]
    bad=0
    with mp.get_context('spawn').Pool(W,maxtasksperchild=20) as p:
        for i,(ok,k,e) in enumerate(p.imap_unordered(job,[(r,ref,out) for r in rows])):
            if not ok: bad+=1; print('FAIL',k,e,flush=True)
            if i%50==0: print(i,len(rows),flush=True)
    print('done',len(rows),'failed',bad)

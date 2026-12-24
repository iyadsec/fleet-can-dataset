"""Data access for the final validation. Final sets open only if the lock file stage4/OPEN_ONCE.txt exists. 'rehearsal' = the spent development set D3, read through the same route.
The recordings are reached through links named sealedA / sealedB / rehearsal, so that the Stage 0 extraction runs unchanged."""
import os,glob,json,csv;ST=os.path.expanduser('~/validation/');S4=ST+'stage4/';E3=S4+'evidence/'
SETS=dict(sealedA='final_test_A_unseen_model',sealedB='final_test_B_unseen_manufacturer',rehearsal='development_3')
def gate(part):
    if part.startswith('sealed') and not os.path.exists(S4+'OPEN_ONCE.txt'):raise SystemExit(f'{part} refused: the final sets may be opened only once')
def rows(part):
    gate(part);f=ST+('stage3b/evidence/partition_D3_segments.csv' if part=='rehearsal' else 'stage0/evidence/partition_segments.csv');return [dict(r,partition=part) for r in csv.DictReader(open(f)) if r['partition']==SETS[part]]
def prepare(part):
    gate(part);w=S4+'work/final/';[os.makedirs(w+part+'/'+s,exist_ok=True) for s in('signals','ids','meta')];os.makedirs(w+'links',exist_ok=True);l=w+'links/'+part
    if not os.path.islink(l):os.symlink(ST+'reference_data/comma_car_segments/'+('development_3' if part=='rehearsal' else 'sealed_final_test'),l)
def where(part):
    if part=='calibration':return ST+'stage0/work/',ST+'stage2/evidence/x01_frames_calibration.csv',ST+'reference_data/comma_car_segments/calibration/'
    if part in SETS:gate(part);return S4+f'work/final/{part}/',E3+f'f1_frames_{part}.csv',S4+f'work/final/links/{part}/'
    raise SystemExit(f'partition {part} refused')
def metas(part):
    o=[]
    for f in sorted(glob.glob(where(part)[0]+'meta/*.json')):
        r=json.load(open(f))
        if r['partition']==part and r.get('ok',True):o.append(dict(r,key=os.path.basename(f)[:-5]))
    return o

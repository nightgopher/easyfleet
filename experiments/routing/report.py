"""Compare recorded outputs offline. No inference requests."""
import csv, math, statistics
from pathlib import Path
from compare import CASES, HOLDOUT, eligible, route, hybrid

def report(rows):
    for method in ('rules','jev','hybrid'):
        right=bad=defer=hits=calls=0
        timings=[]
        for r in rows:
            ms=float(r['jev_ms'] or 0)
            if method=='hybrid':
                pred,ask=hybrid(r['task'],r['rules'],r['jev'],float(r['confidence'] or 0),ms)
                calls+=ask
            else:
                pred=r[method]
                if method=='jev':calls+=1
                timings.append(float(r['rule_us'])/1000 if method=='rules' else ms)
            outcome=route(pred,eligible())
            right+=pred==r['expected']
            hits+=outcome==r['expected_host']
            defer+=outcome=='hold'
            bad+=outcome not in ('hold',r['expected_host'])
        print(method, 'class',right,'host',hits,'wrong',bad,'defer',defer,'calls',calls)
        if timings:
            print('median/p95/max ms',*[round(t,4) for t in (statistics.median(timings),sorted(timings)[math.ceil(.95*len(rows))-1],max(timings))])

if __name__=='__main__':
    all_rows=[]
    for file,items in [('run1.csv',CASES),('run2.csv',HOLDOUT)]:
        with Path(__file__).with_name(file).open(encoding='utf8') as f:
            rows=list(csv.DictReader(f))
        assert [(r['task'],r['expected']) for r in rows]==items
        print(file,len(rows))
        report(rows)
        all_rows.extend(rows)
    print('total',len(all_rows))
    report(all_rows)

import csv, json, math, re, collections, sys
from math import comb
import pathlib; D=str(pathlib.Path(__file__).parent / "v3_eval")
def load(f): return list(csv.DictReader(open(f"{D}/{f}.csv")))
def wilson(k,n,z=1.96):
    p=k/n; den=1+z*z/n; c=(p+z*z/(2*n))/den; h=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return round(100*p,1), round(100*max(0,c-h),1), round(100*min(1,c+h),1)
def mcnemar(b,c):
    n=b+c
    if n==0: return 1.0
    k=min(b,c); return min(1.0, 2*sum(comb(n,i) for i in range(k+1))/2**n)
def pstatus(raw):
    m=re.search(r'"status"\s*:\s*"(\w+)"', raw or ""); return m.group(1) if m else None
def full(r): return all(int(r[k]) for k in ("json_ok","status_ok","selection_exact","values_ok"))
out={}
for split in ("test","unseen"):
    b,f=load(f"base_{split}"),load(f"ft_{split}")
    assert [(x["section"],x["utterance"],x["lang"]) for x in b]==[(x["section"],x["utterance"],x["lang"]) for x in f], "rows not paired"
    res={}
    for name,rows in (("base",b),("ft",f)):
        m={k:wilson(sum(int(r[k]) for r in rows),len(rows))+(sum(int(r[k]) for r in rows),) for k in ("json_ok","status_ok","selection_exact","values_ok","findings_exact")}
        fk=sum(full(r) for r in rows); m["full"]=wilson(fk,len(rows))+(fk,)
        m["full_plus_findings"]=wilson(sum(full(r) and int(r["findings_exact"]) for r in rows),len(rows))
        m["confident_wrong"]=sum(1 for r in rows if r["gold_status"]=="answered" and pstatus(r["raw"])=="answered" and int(r["json_ok"]) and not int(r["selection_exact"]))
        bylang={}
        for L in ("en","hi","mr","es"):
            rr=[r for r in rows if r["lang"]==L]; k=sum(full(r) for r in rr); bylang[L]=(k,len(rr),round(100*k/len(rr),1))
        m["bylang"]=bylang
        m["gold_status"]=dict(collections.Counter(r["gold_status"] for r in rows))
        m["findings_rows"]=sum(1 for r in rows if r["gold"] and json.loads(r["gold"]).get("other_findings"))
        res[name]=m
    bb=sum(1 for x,y in zip(b,f) if full(x) and not full(y)); cc=sum(1 for x,y in zip(b,f) if full(y) and not full(x))
    res["discordant"]=(bb,cc); res["p"]=round(mcnemar(bb,cc),4)
    out[split]=res
# pooled
b=load("base_test")+load("base_unseen"); f=load("ft_test")+load("ft_unseen")
bb=sum(1 for x,y in zip(b,f) if full(x) and not full(y)); cc=sum(1 for x,y in zip(b,f) if full(y) and not full(x))
out["pooled"]={"base":wilson(sum(map(full,b)),300)+(sum(map(full,b)),),"ft":wilson(sum(map(full,f)),300)+(sum(map(full,f)),),"discordant":(bb,cc),"p":round(mcnemar(bb,cc),4),
  "cw_base":out["test"]["base"]["confident_wrong"]+out["unseen"]["base"]["confident_wrong"],"cw_ft":out["test"]["ft"]["confident_wrong"]+out["unseen"]["ft"]["confident_wrong"]}
out["pooled"]["cw_base_ci"]=wilson(out["pooled"]["cw_base"],300); out["pooled"]["cw_ft_ci"]=wilson(out["pooled"]["cw_ft"],300)
# per-language pooled ft
for L in ("en","hi","mr","es"):
    for nm,rows in (("base",b),("ft",f)):
        rr=[r for r in rows if r["lang"]==L]; k=sum(map(full,rr)); out["pooled"][f"{nm}_{L}"]=wilson(k,len(rr))+(k,len(rr))
json.dump(out,open(str(pathlib.Path(__file__).parent / "v3_stats.json"),"w"),indent=1)
print(json.dumps(out,indent=1))

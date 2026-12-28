"""Peringkat semua strategi yang pernah dicoba dengan hitungan yang sama (development 2020–2024, risiko 1%)."""
import sys; from dataclasses import replace; from pathlib import Path
D=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(D/"src"),str(D/"scripts")]
import pandas as pd
import research_v4_sweep_fvg as r, research_v4_volatility as v
from research_v4_circuit_breaker import circuit_breaker
from xau.modes import MODES, build_mode_candidates, simulate_mode
df,m15,ev,end=r.load_dev(); feat=v.vol_features(df); base=MODES["v3_reference"]; intr=MODES["intraday"]
def sim(x,m,s,var=None):
    c,_=build_mode_candidates(x,m,slippage_usd=s,events=ev)
    if var: c=c.loc[v.keep_mask(feat.iloc[c.sig_idx.to_numpy(int)].reset_index(drop=True),var)].reset_index(drop=True)
    t,_=simulate_mode(x,c,m,slippage_usd=s)
    return t[(t.entry_time<end-pd.Timedelta(minutes=5*m.max_hold_bars))&(t.exit_time<end)].reset_index(drop=True)
both=replace(base,improve={**base.improve,"long_only":False})
rows=[]
for s in (.1,.2):
    b=sim(df,base,s)
    S={"v3":b,"v3 BELI+SELL":sim(df,both,s),"v3+vol A1.5":sim(df,base,s,"A1.5"),"v3+vol A2.0":sim(df,base,s,"A2.0"),"v3+batas harian":circuit_breaker(b),
       "intraday":sim(df,intr,s),"scalping":sim(df,MODES["scalping"],s),"sweep":sim(r.sweep_signals(r.add_m15_low(df,m15)),base,s),"fvg":sim(r.fvg_signals(df,m15),base,s)}
    for n,t in S.items():
        w=t[t.entry_time>="2023"]; rows.append({"slip":s,"strategi":n,**r.account(t,1.0),"ret_2023_24":r.account(w,1.0)["return_pct"],"n_2023_24":len(w)})
print(pd.DataFrame(rows).sort_values(["slip","return_pct"],ascending=[True,False]).drop(columns="worst_day_pct").round(2).to_string(index=False))
g=pd.read_csv(D/"reports/snr_v3_grid.csv"); g["sumR"]=g[[f"sumR_{y}" for y in range(2020,2025)]].sum(axis=1)
print(g.sort_values("sumR",ascending=False)[["config","trades","expectancy_R","sumR","exp_selection","exp_validation","rank_selection"]].head(6).round(3).to_string(index=False)); print("peringkat sumR konfigurasi terpilih:",int((g.sumR>g.sumR[0]).sum())+1,"dari",len(g))

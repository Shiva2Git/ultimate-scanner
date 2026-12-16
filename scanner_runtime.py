from time import monotonic
import io, json, sqlite3, time
from datetime import datetime
import requests
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from engine import RESEARCH, IST, MINUTES, batches, detect, universe

def signature(cfg):
    return json.dumps({k:v for k,v in cfg.items() if k!="enabled"},sort_keys=True)

def saved_rows(raw,cfg):
    record=json.loads(raw)
    if isinstance(record,dict) and record.get("key")==signature(cfg):
        return record["rows"]
    return []

DEFAULT={"strategy":"sweep","sweep_mode":"Confirmed","timeframe":"5m","min_price":100,"max_price":3000,"volume":20000,"enabled":False}
def db():
    c=sqlite3.connect("scanner_v2.sqlite",timeout=30)
    c.execute("create table if not exists settings (id integer primary key, value text)")
    c.execute("create table if not exists alerts (day text,symbol text, primary key(day,symbol))")
    c.execute("create table if not exists runs (slot text primary key)")
    c.execute("create table if not exists results (id integer primary key,value text)")
    c.execute("create table if not exists cursors (day text, config text, symbol text, stamp text, primary key(day,config,symbol))")
    c.execute("create table if not exists failures (day text,symbol text, reason text,primary key(day,symbol))")
    return c
def settings():
    with db() as c:
        r=c.execute("select value from settings where id=1").fetchone()
    return resolve_settings(json.loads(r[0]) if r else {})


def resolve_settings(saved):
    cfg={**DEFAULT,**saved}
    # Older settings predate the mode picker. Subsequent explicit saves win.
    if "sweep_mode" not in saved:
        cfg["strategy"]="sweep"
        if cfg["timeframe"] not in ("5m","15m"):
            cfg["timeframe"]="5m"
    return cfg


def chart(f,res):
    f=f.tail(60)
    fig,ax=plt.subplots(figsize=(9,4))
    for i,(_,r) in enumerate(f.iterrows()):
        color="green" if r.Close>=r.Open else "red"
        ax.vlines(i,r.Low,r.High,color=color)
        ax.bar(i,max(abs(r.Close-r.Open),.001),bottom=min(r.Open,r.Close),color=color,width=.65)
    ax.plot(range(len(f)),f.EMA9,label="EMA9")
    ax.plot(range(len(f)),f.EMA20,label="EMA20")
    if "VWAP" in f.columns:
        for _, session in f.groupby(f.index.date):
            ax.plot(f.index.get_indexer(session.index),session.VWAP,color="#e6a23c",linewidth=1.5,label="VWAP" if session.index[0]==f.index[0] else "_nolegend_")
    ax.axhline(res["Resistance"],linestyle="--")
    ax.legend()
    buf=io.BytesIO()
    fig.savefig(buf,format="png",bbox_inches="tight")
    plt.close(fig)
    return buf.getvalue()
def send(token,chat,text,picture=None):
    method="sendPhoto" if picture else "sendMessage"
    data={"chat_id":chat,"caption" if picture else "text":text}
    r=requests.post(f"https://api.telegram.org/bot{token}/{method}",data=data,files={"photo":("chart.png",picture)} if picture else None,timeout=30)
    r.raise_for_status()
    if not r.json().get("ok"):
        raise ValueError("Telegram rejected request")

DAILY_LIMIT=5


def prioritize(candidates, claimed):
    # Process close times in sequence. Never use exit prices or later signals to rank.
    seen=set(claimed)
    for stamp,row,history in sorted(candidates,key=lambda item: (
            item[0],-item[1].get("Quality points",0),
            -item[1].get("Volume multiple",0),item[1]["Symbol"])):
        if len(seen)>=DAILY_LIMIT: break
        if row["Symbol"] in seen: continue
        seen.add(row["Symbol"])
        yield stamp,row,history


def deliver(symbol,day,credentials,h,res,tf):
    key=(str(day),symbol)
    with db() as c:
        if not c.execute("""insert or ignore into alerts(day,symbol)
                select ?,? where (select count(*) from alerts where day=?) < ?""",
                (*key,str(day),DAILY_LIMIT)).rowcount:
            return True
    try:
        picture=chart(h,res)
    except Exception:
        picture=None
    for attempt in range(3):
        try:
            send(*credentials,f"BUY {symbol} | {tf}\n{res}",picture)
        except Exception as exc:
            reason=type(exc).__name__
            response=getattr(exc,"response",None)
            status=getattr(response,"status_code",None)
            if status:
                reason=f"HTTP {status}"
            # A lost response may mean Telegram already accepted this message.
            if isinstance(exc,requests.RequestException) and not status and not isinstance(exc,requests.ConnectTimeout):
                with db() as c:
                    c.execute("insert or replace into failures values (?,?,?)",(*key,"Delivery unknown; slot reserved"))
                return True
            if status==429 or (status in (400,401,403) and picture is None): break
            picture=None
            if attempt<2: time.sleep(2**attempt)
        else:
            with db() as c:
                c.execute("delete from failures where day=? and symbol=?",key)
            return True
    with db() as c:
        c.execute("delete from alerts where day=? and symbol=?",key)
        c.execute("insert or replace into failures values (?,?,?)",(*key,reason))
    return False


def scan(cfg,day,live=False,credentials=None,progress=None):
    if live and cfg["strategy"] in RESEARCH:
        raise ValueError("Research strategies are historical only")
    rows=[]
    candidates=[]
    tf=cfg["timeframe"]
    now=datetime.now(IST)
    symbols=universe()
    total=len(symbols)
    key=(str(day),signature(cfg))
    cursors={}
    updates=[]
    if live:
        with db() as c:
            c.execute("delete from cursors where day<?",(str(day),))
            cursors=dict(c.execute("select symbol,stamp from cursors where day=? and config=?",key))

    completed=successful=failed=0
    started=monotonic()
    last_update=started
    if progress: progress(total,completed,successful,failed,0.0,"")
    for symbol,f in batches(day,tf,symbols):
        completed+=1
        valid=f is not None and not f.empty
        successful+=int(valid)
        failed+=int(not valid)
        tick=monotonic()
        if progress and (tick-last_update>=0.75 or completed==total):
            progress(total,completed,successful,failed,tick-started,symbol)
            last_update=tick
        if not valid: continue
        if tf=="1d":
            ends=f.index.normalize()+pd.Timedelta(hours=15,minutes=30)
        else:
            ends=f.index+pd.Timedelta(minutes=MINUTES[tf])
            close=f.index.normalize()+pd.Timedelta(hours=15,minutes=30)
            ends=ends.where(ends<=close,close)
        f=f.loc[ends<=now]
        start=f.index.searchsorted(pd.Timestamp(day,tz=IST))
        end=f.index.searchsorted(pd.Timestamp(day,tz=IST)+pd.Timedelta(days=1))
        if start>=end: continue
        last=end-1
        if live:
            # On first use avoid sending stale intraday alerts. Replay gaps thereafter.
            stamp=cursors.get(symbol)
            start=min(last,f.index.searchsorted(pd.Timestamp(stamp),side="right")) if stamp else last
        for i in range(start,end):
            h=f.iloc[:i+1]
            res=detect(h,cfg)
            if not res or (live and i<last and res["Status"]!="BUY"): continue
            res=dict(res,Symbol=symbol)
            res["Strategy"]=cfg["strategy"]
            if not live and res["Status"]=="BUY":
                if i+1>=len(f) or (tf!="1d" and i==last):
                    res["Outcome"]="Awaiting next session" if tf=="1d" else "No same-session entry"
                    candidates.append((f.index[i],res,None))
                    break
                exit_index=i+1 if tf=="1d" else last
                res["Entry time"]=str(f.index[i+1])
                entry=float(f.Open.iloc[i+1])
                res["Next open"]=entry
                res["Session return %"]=round(100*(float(f.Close.iloc[exit_index])/entry-1),2)
                stop=float(res["Stop reference"])
                if entry>stop>0:
                    multiple=cfg.get("research_target",2) if cfg["strategy"] in RESEARCH else 2
                    target=entry+multiple*(entry-stop)
                    exit_price=float(f.Close.iloc[exit_index])
                    outcome="Session close"
                    for j in range(i+1,exit_index+1):
                        bar=f.iloc[j]
                        if bar.Open<=stop:
                            exit_price=float(bar.Open);outcome="Stop gap";break
                        if bar.Open>=target:
                            exit_price=target;outcome="Target";break
                        if bar.Low<=stop:
                            exit_price=stop;outcome="Stop";break
                        if bar.High>=target:
                            exit_price=target;outcome="Target";break
                    res.update({"Stop loss":stop,f"{multiple}R target":round(target,3),"Exit price":round(exit_price,3),"Outcome":outcome,"Net return %":round(100*(exit_price/entry-1)-0.2,3),"Net R":round((exit_price-entry-entry*.002)/(entry-stop),3)})
                else:
                    res["Outcome"]="Invalid entry risk"
            if res["Status"]=="BUY":
                history=h.tail(60).copy() if live and credentials else None
                candidates.append((f.index[i],res,history))
                if not live: break
            else:
                rows.append(res)
        if live:
            updates.append((*key,symbol,str(f.index[last])))
    claimed=set()
    if live:
        with db() as c:
            claimed={r[0] for r in c.execute("select symbol from alerts where day=?",(str(day),))}
    for stamp,res,history in prioritize(candidates,claimed):
        rows.append(res)
        if live and credentials:
            if settings()!=cfg: return []
            symbol=res["Symbol"]
            if not deliver(symbol,day,credentials,history,res,tf):
                updates.append((*key,symbol,str(stamp-pd.Timedelta(seconds=1))))
    if updates:
        with db() as c:
            c.executemany("insert or replace into cursors values (?,?,?,?)",updates)
    if progress: progress(total,completed,successful,failed,monotonic()-started,"Complete")
    return rows


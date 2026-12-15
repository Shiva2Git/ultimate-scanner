import streamlit as st
from datetime import datetime, time, timedelta
import sqlite3,json,threading,io
from time import monotonic
import pandas as pd
import requests
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from engine import IST, MINUTES, batches, detect, universe

st.set_page_config(page_title="Ultimate Scanner",layout="wide")
DEFAULT={"timeframe":"5m","min_price":0,"max_price":3000,"volume":20000,"enabled":False}
def db():
    c=sqlite3.connect("scanner_v2.sqlite",timeout=30)
    c.execute("create table if not exists settings (id integer primary key, value text)")
    c.execute("create table if not exists alerts (day text,symbol text, primary key(day,symbol))")
    c.execute("create table if not exists runs (slot text primary key)")
    c.execute("create table if not exists results (id integer primary key,value text)")
    return c
def settings():
    with db() as c:
        r=c.execute("select value from settings where id=1").fetchone()
    return {**DEFAULT,**(json.loads(r[0]) if r else {})}
def chart(f,res):
    f=f.tail(60)
    fig,ax=plt.subplots(figsize=(9,4))
    for i,(_,r) in enumerate(f.iterrows()):
        color="green" if r.Close>=r.Open else "red"
        ax.vlines(i,r.Low,r.High,color=color)
        ax.bar(i,max(abs(r.Close-r.Open),.001),bottom=min(r.Open,r.Close),color=color,width=.65)
    ax.plot(range(len(f)),f.EMA9,label="EMA9")
    ax.plot(range(len(f)),f.EMA20,label="EMA20")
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
def scan(cfg,day,live=False,credentials=None,progress=None):
    rows=[]
    tf=cfg["timeframe"]
    now=datetime.now(IST)
    total=len(universe())
    completed=successful=failed=0
    started=monotonic()
    if progress: progress(total,completed,successful,failed,0.0,"")
    for symbol,f in batches(day,tf):
        completed+=1
        valid=f is not None and not f.empty
        successful+=int(valid)
        failed+=int(not valid)
        if progress: progress(total,completed,successful,failed,monotonic()-started,symbol)
        if not valid: continue
        if tf=="1d":
            ends=f.index.normalize()+pd.Timedelta(hours=15,minutes=30)
        else:
            ends=f.index+pd.Timedelta(minutes=MINUTES[tf])
            close=f.index.normalize()+pd.Timedelta(hours=15,minutes=30)
            ends=ends.where(ends<=close,close)
        f=f.loc[ends<=now]
        indices=[i for i,t in enumerate(f.index) if t.date()==day]
        for i in (indices[-1:] if live else indices):
            h=f.iloc[:i+1]
            res=detect(h,cfg)
            if not res: continue
            res["Symbol"]=symbol
            if not live and res["Status"]=="BUY" and i+1<len(f) and f.index[i+1].date()==day:
                entry=float(f.Open.iloc[i+1])
                res["Next open"]=entry
                res["Session return %"]=round(100*(float(f.Close.iloc[indices[-1]])/entry-1),2)
            rows.append(res)
            if live and res["Status"]=="BUY" and credentials:
                with db() as c:
                    claimed=c.execute("insert or ignore into alerts values (?,?)",(str(day),symbol)).rowcount
                if claimed:
                    try: send(*credentials,f"BUY {symbol} | {tf}\n{res}",chart(h,res))
                    except Exception:
                        with db() as c: c.execute("delete from alerts where day=? and symbol=?",(str(day),symbol))
            if not live and res["Status"]=="BUY": break
    if progress: progress(total,completed,successful,failed,monotonic()-started,"Complete")
    return rows

def progress_panel():
    st.subheader("Scanning all NSE EQ stocks")
    bar=st.progress(0.0)
    metrics=st.empty()
    detail=st.empty()
    def duration(seconds):
        m,s=divmod(int(max(0,seconds)),60)
        return f"{m:02d}m {s:02d}s"
    def update(total,done,success,failed,elapsed,symbol):
        fraction=done/total if total else 1.0
        bar.progress(fraction,text=f"{done:,}/{total:,} processed ({fraction:.1%})")
        with metrics.container():
            cols=st.columns(4)
            for col,label,value in zip(cols,["Total stocks","Downloaded","Pending","Failed / no data"],[total,success,total-done,failed]):
                col.metric(label,f"{value:,}")
            a,b=st.columns(2)
            a.metric("Elapsed time",duration(elapsed))
            b.metric("Estimated remaining",duration(elapsed*(total-done)/done) if done else "Calculating…")
        detail.caption(f"Batch {(done+39)//40} of {(total+39)//40} · 40 stocks per batch · {symbol or 'Preparing download'} · Includes download and analysis time")
    return update
@st.cache_resource
def lock(): return threading.Lock()
def credentials():
    try: return str(st.secrets["TELEGRAM_BOT_TOKEN"]),str(st.secrets["TELEGRAM_CHAT_ID"])
    except Exception: return None
@st.cache_resource
def scheduler(creds):
    def loop():
        import time as clock
        while True:
            try:
                cfg=settings()
                now=datetime.now(IST)
                start=now.replace(hour=9,minute=15,second=0,microsecond=0)
                elapsed=(now-start).total_seconds()/60
                n=MINUTES[cfg["timeframe"]]
                slot=min(375,int(elapsed//n)*n)
                if elapsed>=375: slot=375
                if cfg["enabled"] and now.weekday()<5 and n<=elapsed<=390 and slot>0 and lock().acquire(False):
                    try:
                        key=f"{now.date()}:{cfg['timeframe']}:{slot}"
                        with db() as c: exists=c.execute("select 1 from runs where slot=?",(key,)).fetchone()
                        if not exists:
                            rows=scan(cfg,now.date(),True,creds)
                            with db() as c:
                                c.execute("insert or replace into results values (1,?)",(json.dumps(rows),))
                                c.execute("insert or ignore into runs values (?)",(key,))
                    finally: lock().release()
            except Exception as e: print("Scheduler:",e)
            clock.sleep(20)
    t=threading.Thread(target=loop,daemon=True)
    t.start()
    return t
scheduler(credentials())
page=st.sidebar.radio("Page",["Dashboard","Global Settings","Historical Backtesting"])
cfg=settings()
st.title(page)
if page=="Global Settings":
    with st.form("settings"):
        tf=st.selectbox("Timeframe",list(MINUTES),index=list(MINUTES).index(cfg["timeframe"]))
        lo=st.number_input("Minimum price",min_value=0,value=int(cfg["min_price"]))
        hi=st.number_input("Maximum price",min_value=1,value=int(cfg["max_price"]))
        vol=st.number_input("Minimum session volume",min_value=0,value=int(cfg["volume"]))
        enabled=st.checkbox("Enable scheduler",cfg["enabled"])
        if st.form_submit_button("Save"):
            if hi<lo: st.error("Invalid price range")
            else:
                with db() as c: c.execute("insert or replace into settings values (1,?)",(json.dumps(dict(timeframe=tf,min_price=lo,max_price=hi,volume=vol,enabled=enabled)),))
                st.success("Saved")
    if st.button("Test Telegram"):
        try: send(*credentials(),"Ultimate Scanner test");st.success("Sent")
        except Exception: st.error("Check Telegram secrets and connection")
elif page=="Dashboard":
    st.write("Active timeframe:",cfg["timeframe"],"| Scheduler:",cfg["enabled"])
    if st.button("Scan now"):
        if lock().acquire(False):
            try:
                with st.spinner("Scanning NSE EQ"):
                    rows=scan(cfg,datetime.now(IST).date(),True,credentials(),progress=progress_panel())
                with db() as c: c.execute("insert or replace into results values (1,?)",(json.dumps(rows),))
            finally: lock().release()
        else: st.warning("Scan already running")
    with db() as c: r=c.execute("select value from results where id=1").fetchone()
    st.dataframe(json.loads(r[0]) if r else [])
else:
    day=st.date_input("Trading date",max_value=datetime.now(IST).date())
    st.write("Timeframe:",cfg["timeframe"])
    if st.button("Run backtest"):
        with st.spinner("Scanning all NSE EQ stocks"):
            st.session_state["backtest"]=scan(cfg,day,progress=progress_panel())
    rows=st.session_state.get("backtest",[])
    st.dataframe(rows)
    st.download_button("CSV",pd.DataFrame(rows).to_csv(index=False),"backtest.csv")

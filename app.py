import streamlit as st
from datetime import datetime, time, timedelta
import sqlite3,json,threading,io
from time import monotonic
import pandas as pd
import requests
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from engine import IST, MINUTES, batches, detect, universe, STRATEGIES

st.set_page_config(page_title="Ultimate Scanner",page_icon="📈",layout="wide")
st.markdown("""
<style>
.block-container {max-width: 1500px; padding-top: 2rem;}
[data-testid="stMetric"] {border: 1px solid rgba(128,140,160,.25); border-radius: 14px; padding: 16px; background: rgba(128,140,160,.045);}
[data-testid="stMetricValue"] {font-size: 1.8rem;}
[data-testid="stSidebar"] {border-right: 1px solid rgba(128,140,160,.2);}
.scanner-hero {background: linear-gradient(115deg,#10243e,#123e46); color:#f3f8fc; border-radius:18px; padding:26px 30px; margin-bottom:20px;}
.scanner-hero h1 {color:#fff; font-size:2rem; margin:0;}
.scanner-hero p {color:#b9d6df; margin:8px 0 0;}
</style>
""",unsafe_allow_html=True)
DEFAULT={"strategy":"continuation","timeframe":"5m","min_price":0,"max_price":3000,"volume":20000,"enabled":False}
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
def scan(cfg,day,live=False,credentials=None,progress=None):
    rows=[]
    tf=cfg["timeframe"]
    now=datetime.now(IST)
    total=len(universe())
    completed=successful=failed=0
    started=monotonic()
    last_update=started
    if progress: progress(total,completed,successful,failed,0.0,"")
    for symbol,f in batches(day,tf):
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
        indices=[i for i,t in enumerate(f.index) if t.date()==day]
        for i in (indices[-1:] if live else indices):
            h=f.iloc[:i+1]
            res=detect(h,cfg)
            if not res: continue
            res["Symbol"]=symbol
            res["Strategy"]=cfg["strategy"]
            if not live and res["Status"]=="BUY" and i+1<len(f) and f.index[i+1].date()==day:
                entry=float(f.Open.iloc[i+1])
                res["Next open"]=entry
                res["Session return %"]=round(100*(float(f.Close.iloc[indices[-1]])/entry-1),2)
                stop=float(res["Stop reference"])
                if entry>stop>0:
                    target=entry+2*(entry-stop)
                    exit_price=float(f.Close.iloc[indices[-1]])
                    outcome="Session close"
                    for j in range(i+1,indices[-1]+1):
                        bar=f.iloc[j]
                        if bar.Open<=stop:
                            exit_price=float(bar.Open);outcome="Stop gap";break
                        if bar.Open>=target:
                            exit_price=target;outcome="Target";break
                        if bar.Low<=stop:
                            exit_price=stop;outcome="Stop";break
                        if bar.High>=target:
                            exit_price=target;outcome="Target";break
                    res.update({"Stop loss":stop,"2R target":round(target,3),"Exit price":round(exit_price,3),"Outcome":outcome,"Net return %":round(100*(exit_price/entry-1)-0.2,3),"Net R":round((exit_price-entry-entry*.002)/(entry-stop),3)})
                else:
                    res["Outcome"]="Invalid entry risk"
            rows.append(res)
            if live and res["Status"]=="BUY" and credentials and settings()==cfg:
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
                        key=f"{now.date()}:{cfg['strategy']}:{cfg['timeframe']}:{slot}"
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
st.sidebar.title("Ultimate Scanner")
st.sidebar.caption("NSE EQUITY • BULLISH PATTERNS")
page=st.sidebar.radio("Navigation",["Dashboard","Global Settings","Historical Backtesting"])
cfg=settings()
if page!="Dashboard": st.title(page)
if page=="Global Settings":
    st.caption("Select one strategy. Liquidity Sweep uses pure price action on 5m or 15m only.")
    with st.form("settings"):
        strategy=st.selectbox("Strategy",list(STRATEGIES),index=list(STRATEGIES).index(cfg["strategy"]),format_func=STRATEGIES.get)
        tf=st.selectbox("Timeframe",list(MINUTES),index=list(MINUTES).index(cfg["timeframe"]))
        lo=st.number_input("Minimum price",min_value=0,value=int(cfg["min_price"]))
        hi=st.number_input("Maximum price",min_value=1,value=int(cfg["max_price"]))
        vol=st.number_input("Minimum session volume",min_value=0,value=int(cfg["volume"]))
        enabled=st.checkbox("Enable scheduler",cfg["enabled"])
        if st.form_submit_button("Save"):
            if strategy=="sweep" and tf not in ("5m","15m"): st.error("Liquidity Sweep requires 5m or 15m")
            elif hi<lo: st.error("Invalid price range")
            else:
                with db() as c:
                    c.execute("insert or replace into settings values (1,?)",(json.dumps(dict(strategy=strategy,timeframe=tf,min_price=lo,max_price=hi,volume=vol,enabled=enabled)),))
                    c.execute("delete from results")
                st.success("Saved")
                st.rerun()
    if st.button("Test Telegram"):
        try: send(*credentials(),"Ultimate Scanner test");st.success("Sent")
        except Exception: st.error("Check Telegram secrets and connection")
elif page=="Dashboard":
    st.markdown('<div class="scanner-hero"><small>NSE EQUITY / MARKET SCANNER</small><h1>Market overview</h1><p>Selected bullish strategy · Yahoo Finance</p></div>',unsafe_allow_html=True)
    a,b,c,d=st.columns(4)
    a.metric("NSE EQ universe",f"{len(universe()):,}")
    b.metric("Active timeframe",cfg["timeframe"].upper())
    c.metric("Scheduler","Enabled" if cfg["enabled"] else "Disabled")
    d.metric("Telegram","Configured" if credentials() else "Not configured")
    st.write("Active strategy:",STRATEGIES[cfg["strategy"]])
    st.caption("Scheduler status indicates configuration, not guaranteed background availability.")
    st.divider()
    if st.button("Scan now"):
        if lock().acquire(False):
            try:
                with st.spinner("Scanning NSE EQ"):
                    rows=scan(cfg,datetime.now(IST).date(),True,credentials(),progress=progress_panel())
                with db() as c: c.execute("insert or replace into results values (1,?)",(json.dumps(rows),))
            finally: lock().release()
        else: st.warning("Scan already running")
    with db() as c: r=c.execute("select value from results where id=1").fetchone()
    rows=[x for x in json.loads(r[0]) if x.get("Strategy","continuation")==cfg["strategy"]] if r else []
    frame=pd.DataFrame(rows)
    buys=sum(x.get("Status")=="BUY" for x in rows)
    forming=sum(x.get("Status")=="FORMING" for x in rows)
    a,b,c=st.columns(3)
    a.metric("Latest scan matches",len(rows))
    b.metric("BUY signals",buys)
    c.metric("Forming patterns",forming)
    st.subheader("Pattern intelligence")
    if frame.empty:
        st.info("No saved matches. Run a scan to populate the dashboard.")
    else:
        left,right=st.columns([2,1])
        with left:
            st.caption("Pattern distribution · latest saved scan")
            st.bar_chart(frame["Pattern"].value_counts(),horizontal=True)
        with right:
            st.caption("Signal distribution")
            st.bar_chart(frame["Status"].value_counts())
        st.subheader("Stock watchlist")
        search=st.text_input("Search stock",placeholder="e.g. TATA")
        status=st.radio("Signal status",["All","BUY","FORMING"],horizontal=True)
        filtered=frame.copy()
        if search: filtered=filtered[filtered["Symbol"].str.contains(search,case=False,regex=False)]
        if status!="All": filtered=filtered[filtered["Status"]==status]
        columns=["Symbol","Strategy","Support","Sweep time","Status","Pattern","Price","Resistance","Volume","Time","Impulse bars","Base bars","EMA9","EMA20","VWAP","Relative volume","Stop reference","Quality passed"]
        st.dataframe(filtered[[x for x in columns if x in filtered]],hide_index=True,use_container_width=True,column_config={"Price":st.column_config.NumberColumn(format="₹%.2f"),"Resistance":st.column_config.NumberColumn(format="₹%.2f"),"Volume":st.column_config.NumberColumn(format="%d")})
        st.download_button("Download watchlist CSV",filtered.to_csv(index=False),"watchlist.csv","text/csv")
    st.caption("Results reflect the latest saved scan, which may predate the current settings.")
else:
    day=st.date_input("Trading date",max_value=datetime.now(IST).date())
    st.write("Timeframe:",cfg["timeframe"])
    st.write("Active strategy:",STRATEGIES[cfg["strategy"]])
    if st.button("Run backtest",type="primary"):
        with st.spinner("Scanning all NSE EQ stocks"):
            rows=scan(cfg,day,progress=progress_panel())
            st.session_state["backtest"]={"date":str(day),"settings":dict(cfg),"rows":rows}
    saved=st.session_state.get("backtest")
    if isinstance(saved,dict) and saved.get("date")==str(day) and saved.get("settings")==cfg:
        rows=saved["rows"]
        frame=pd.DataFrame(rows)
        buys=frame[frame["Status"]=="BUY"].copy() if not frame.empty else frame.copy()
        forming=frame[frame["Status"]=="FORMING"].copy() if not frame.empty else frame.copy()
        a,b,c=st.columns(3)
        a.metric("Confirmed BUY stocks",len(buys))
        b.metric("Forming stocks",forming["Symbol"].nunique() if not forming.empty else 0)
        c.metric("Total matched stocks",frame["Symbol"].nunique() if not frame.empty else 0)
        if "Net return %" in buys:
            trades=buys.dropna(subset=["Net return %"])
            if not trades.empty:
                a,b,c=st.columns(3)
                a.metric("Simulated trades",len(trades))
                b.metric("Net win rate",f"{100*(trades['Net return %']>0).mean():.1f}%")
                c.metric("Average net R",f"{trades['Net R'].mean():.2f}")
                st.caption("Simulation: next open entry, strategy-specific stop, 2R target, session close fallback, 0.20% round-trip cost assumption. Stop first when both levels touch in one candle.")
        buy_tab,forming_tab=st.tabs(["Confirmed BUY signals","Forming patterns (not trades)"])
        with buy_tab:
            st.caption("All applicable confirmations passed at the completed signal candle. Entry uses next candle open when available.")
            if buys.empty: st.info("No confirmed BUY signals for this date and settings.")
            else: st.dataframe(buys,hide_index=True,use_container_width=True)
            st.download_button("Download confirmed BUY CSV",buys.to_csv(index=False),"backtest_buy.csv","text/csv")
        with forming_tab:
            st.caption("Historical forming observations; these are not confirmed trades and may later become BUY signals.")
            st.dataframe(forming,hide_index=True,use_container_width=True)
            st.download_button("Download forming CSV",forming.to_csv(index=False),"backtest_forming.csv","text/csv")
    else:
        st.info("Run backtest for the selected date and current settings.")

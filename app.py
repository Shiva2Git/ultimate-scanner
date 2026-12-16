import streamlit as st
from datetime import datetime, time, timedelta
import json,threading

import pandas as pd
from engine import RESEARCH, IST, MINUTES, STRATEGIES, universe
from scanner_runtime import db, settings, send, scan, signature, saved_rows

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
                        key=f"{now.date()}:{signature(cfg)}:{slot}"
                        with db() as c: exists=c.execute("select 1 from runs where slot=?",(key,)).fetchone()
                        if not exists:
                            rows=scan(cfg,now.date(),True,creds)
                            with db() as c:
                                c.execute("insert or replace into results values (1,?)",(json.dumps(dict(key=signature(cfg),rows=rows)),))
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
with db() as conn:
    used=conn.execute("select count(*) from alerts where day=?",(str(datetime.now(IST).date()),)).fetchone()[0]
st.sidebar.metric("BUY slots used today",f"{used} / 5")
st.sidebar.caption("Five unique stocks per IST day across strategies. Each candle is ranked by quality points, then volume multiple. Backtests start with five slots.")
if page!="Dashboard": st.title(page)
if page=="Global Settings":
    st.caption("Select one strategy. Liquidity Sweep uses pure price action on 5m or 15m only. Eight completed bars required. Earliest signal 09:55 IST (5m) or 11:15 IST (15m), latest 14:30 IST.")
    st.caption("Confirmed requires higher highs and higher lows across the last two completed 15m bars, a bullish body of at least 50% of the signal range and volume at least the median of the previous six bars. Also requires two of three points — body ≥60%, close in the top 20%, volume ≥1.25× median. Original keeps the previous sweep rules.")
    with st.form("settings"):
        strategy=st.selectbox("Strategy",list(STRATEGIES),index=list(STRATEGIES).index(cfg["strategy"]),format_func=STRATEGIES.get)
        mode=st.selectbox("Strategy 2 confirmation",["Confirmed","Original"],index=int(cfg["sweep_mode"]=="Original"))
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
                    c.execute("insert or replace into settings values (1,?)",(json.dumps(dict(strategy=strategy,sweep_mode=mode,timeframe=tf,min_price=lo,max_price=hi,volume=vol,enabled=enabled)),))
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
    if cfg["strategy"]=="sweep": st.write("Sweep mode",cfg["sweep_mode"])
    st.caption("Scheduler status indicates configuration, not guaranteed background availability.")
    st.divider()
    if st.button("Scan now"):
        if lock().acquire(False):
            try:
                with st.spinner("Scanning NSE EQ"):
                    rows=scan(cfg,datetime.now(IST).date(),True,credentials(),progress=progress_panel())
                with db() as c: c.execute("insert or replace into results values (1,?)",(json.dumps(dict(key=signature(cfg),rows=rows)),))
            finally: lock().release()
        else: st.warning("Scan already running")
    with db() as c: r=c.execute("select value from results where id=1").fetchone()
    rows=saved_rows(r[0],cfg) if r else []
    with db() as c:
        failures=c.execute("select symbol,reason from failures where day=?",(str(datetime.now(IST).date()),)).fetchall()
    if failures:
        st.error("Telegram delivery issues · "+", ".join(f"{sym} ({reason})" for sym,reason in failures))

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
        columns=["Symbol","Strategy","Mode","Quality points","Volume multiple","Support","Sweep time","Status","Pattern","Price","Resistance","Volume","Time","Impulse bars","Base bars","EMA9","EMA20","VWAP","Relative volume","Stop reference","Quality passed"]
        st.dataframe(filtered[[x for x in columns if x in filtered]],hide_index=True,use_container_width=True,column_config={"Price":st.column_config.NumberColumn(format="₹%.2f"),"Resistance":st.column_config.NumberColumn(format="₹%.2f"),"Volume":st.column_config.NumberColumn(format="%d")})
        st.download_button("Download watchlist CSV",filtered.to_csv(index=False),"watchlist.csv","text/csv")
    st.caption("Results reflect the latest saved scan, which may predate the current settings.")
else:
    day=st.date_input("Trading date",max_value=datetime.now(IST).date())
    options={cfg["strategy"]:STRATEGIES[cfg["strategy"]], **RESEARCH}
    choice=st.selectbox("Historical strategy", list(options), format_func=options.get)
    if choice in RESEARCH:
        target=st.radio("Research target (R)",[1,2],index=int(choice=="drive"),horizontal=True)
        cfg=dict(cfg,strategy=choice,timeframe="5m",research_target=target)
        st.warning("Research only. Both setups lost money after simulated costs in the initial sample. Live alerts are unchanged.")
        st.caption("Bullish close above VWAP, 09:35–12:00 IST. Stop 0.1% below the last three bars’ low. Ties use relative volume.")
        st.caption("Close above all prior session highs and at least 1% above the open." if choice=="drive" else "Previous close at or below VWAP, then close above the previous high.")
    st.write("Timeframe:",cfg["timeframe"])
    if cfg["strategy"]=="sweep":
        mode=st.radio("Backtest only",["Confirmed","Original"],index=int(cfg["sweep_mode"]=="Original"),horizontal=True)
        cfg=dict(cfg,sweep_mode=mode)
    if cfg["timeframe"]=="1d":
        st.caption("Daily BUY trades enter at the next session open and exit by that session close. Unavailable entries are excluded from returns.")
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
                st.metric("Average net return per trade",f"{trades['Net return %'].mean():+.3f}%")
                st.caption(f"Simulation: next open entry, strategy-specific stop, {cfg.get('research_target',2)}R target, session close fallback, 0.20% round-trip cost assumption. Stop first when both levels touch in one candle.")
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


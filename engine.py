import pandas as pd
import yfinance as yf
from datetime import timedelta, datetime
import sqlite3
import io
import zlib
import logging

BATCH_SIZE = 40
DOWNLOAD_THREADS = 8
log = logging.getLogger(__name__)
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
MINUTES = {"5m":5,"15m":15,"1h":60,"1d":375}

def universe():
    f = pd.read_csv("equity_l.csv")
    f.columns = f.columns.str.strip()
    return sorted(set(f.loc[f["SERIES"].str.strip()=="EQ","SYMBOL"].str.strip()))

def indicators(f, timeframe="5m"):
    f = f.copy()
    for n in (9,20):
        f[f"EMA{n}"] = f.Close.ewm(span=n,adjust=False,min_periods=n).mean()
    f["ATR"] = pd.concat([f.High-f.Low,(f.High-f.Close.shift()).abs(),(f.Low-f.Close.shift()).abs()],axis=1).max(axis=1).rolling(14).mean()
    if timeframe != "1d":
        session = f.index.date
        typical = (f.High + f.Low + f.Close) / 3
        cumulative_volume = f.Volume.groupby(session).cumsum()
        f["VWAP"] = (typical * f.Volume).groupby(session).cumsum() / cumulative_volume.where(cumulative_volume > 0)
    return f

STRATEGIES={"continuation":"Existing EMA / VWAP Pattern","sweep":"Liquidity Sweep + Structure Shift + Retest"}

RESEARCH = {"drive": "Opening momentum", "reclaim": "VWAP reclaim"}


def research_signal(f, settings):
    if f.empty or settings["timeframe"] != "5m":
        return None
    end = f.index[-1]
    start = end.normalize() + pd.Timedelta(hours=9, minutes=15)
    count = int((end-start) / pd.Timedelta(minutes=5)) + 1
    if not 4 <= count <= 33:
        return None
    bars = f.tail(count)
    if not bars.index.equals(pd.date_range(start, periods=count, freq="5min")):
        return None
    x = bars.iloc[-1]
    volume = int(bars.Volume.sum())
    if volume < settings["volume"] or not settings["min_price"] <= x.Close <= settings["max_price"]:
        return None
    if x.Close <= x.Open or not x.Close > x.VWAP:
        return None
    previous = bars.iloc[-2]
    strategy = settings["strategy"]
    if strategy == "drive":
        level = bars.High.iloc[:-1].max()
        if x.Close < bars.Open.iloc[0] * 1.01:
            return None
    else:
        level = previous.High
        if not previous.Close <= previous.VWAP:
            return None
    if x.Close <= level:
        return None
    median = bars.Volume.iloc[-7:-1].median()
    return {"Pattern": RESEARCH[strategy], "Status": "BUY", "Time": str(end),
            "Price": float(x.Close), "Volume": volume, "VWAP": float(x.VWAP),
            "Resistance": float(level), "Stop reference": round(float(bars.Low.tail(3).min())*.999,4),
            "Volume multiple": round(float(x.Volume)/max(1,float(median)),3)}


def detect(f, settings):
    if settings.get("strategy") in RESEARCH:
        return research_signal(f, settings)
    if settings.get("strategy","sweep")=="sweep":
        return detect_sweep(f,settings)
    return detect_continuation(f,settings)

def bullish_structure(session, tf):
    """Compare the two latest fully closed 15m bars using only available data."""
    step = pd.Timedelta(minutes=MINUTES[tf])
    boundary = (session.index[-1] + step).floor("15min")
    count = 15 // MINUTES[tf]
    stop = session.index.searchsorted(boundary)
    if stop < 2 * count:
        return False
    bars = session.iloc[stop-2*count:stop]
    expected = pd.date_range(end=boundary-step, periods=2*count, freq=step)
    if not bars.index.equals(expected):
        return False
    previous, latest = bars.iloc[:count], bars.iloc[count:]
    return (latest.High.max() > previous.High.max()
            and latest.Low.min() > previous.Low.min())


def detect_sweep(f,settings):
    tf=settings["timeframe"]
    if tf not in ("5m","15m") or f.empty: return None
    session=f.loc[f.index.date==f.index[-1].date()]
    x=session.iloc[-1]
    end=x.name+pd.Timedelta(minutes=MINUTES[tf])
    if end.hour*60+end.minute > 870: return None
    vol=session.Volume.sum()
    if len(session)<8 or vol<settings["volume"] or not settings["min_price"]<=x.Close<=settings["max_price"]: return None
    if not (x.Close>x.Open and x.Close>x.Low+.6*(x.High-x.Low)): return None
    mode=settings.get("sweep_mode","Confirmed")
    quality={}
    if mode=="Confirmed":
        if x.Close-x.Open < .5*(x.High-x.Low): return None
        if x.Volume < session.Volume.iloc[-7:-1].median(): return None
        spread=x.High-x.Low
        baseline=session.Volume.iloc[-7:-1].median()
        if spread<=0 or not baseline>0: return None
        ratio=x.Volume/baseline
        score=sum(map(int,((x.Close-x.Open)>=.60*spread,
                           x.High-x.Close<=.20*spread, ratio>=1.25)))
        if score<2 or not bullish_structure(session,tf): return None
        quality={"Quality points":score,"Volume multiple":round(float(ratio),3)}
    for i in range(len(session)-3,max(3,len(session)-20),-1):
        sweep=session.iloc[i]
        prior=session.iloc[max(0,i-12):i]
        lows=[j for j in range(1,len(prior)-1) if prior.Low.iloc[j]<prior.Low.iloc[j-1] and prior.Low.iloc[j]<prior.Low.iloc[j+1]]
        if not lows: continue
        j=lows[-1]
        support=prior.Low.iloc[j]
        resistance=prior.High.iloc[j+1:].max()
        if not (sweep.Low<support<sweep.Close and resistance>support): continue
        after=session.iloc[i+1:-1]
        breaks=[k for k in range(len(after)) if after.Close.iloc[k]>resistance]
        if not breaks: continue
        b=breaks[0]
        retest=after.iloc[b+1:]
        if retest.empty: continue
        tolerance=resistance*.002
        if (after.Low<=sweep.Low).any() or x.Low<=sweep.Low: continue
        if (retest.Close<resistance-tolerance).any(): continue
        if not ((retest.Low<=resistance+tolerance)&(retest.Low>=resistance-tolerance)&(retest.Close>=resistance)).any(): continue
        if not x.Close>max(resistance,session.High.iloc[-2]): continue
        stop=float(sweep.Low)*.999
        return {**quality,"Mode":mode,"Pattern":STRATEGIES["sweep"],"Status":"BUY","Price":round(float(x.Close),2),"Resistance":round(float(resistance),3),"Support":round(float(support),3),"Volume":int(vol),"Time":str(x.name),"Sweep time":str(sweep.name),"Stop reference":round(stop,4)}
    return None

def detect_continuation(f, settings):
    if len(f)<30: return None
    x=f.iloc[-1]
    if not (settings["min_price"]<=x.Close<=settings["max_price"] and x.Close>x.EMA9>x.EMA20): return None
    if f.iloc[-4].EMA20>=x.EMA20: return None
    intraday = settings["timeframe"] != "1d"
    if intraday and not (pd.notna(x.get("VWAP")) and x.Close > x["VWAP"]): return None
    vol=f.loc[f.index.date==f.index[-1].date(),"Volume"].sum()
    if vol<settings["volume"]: return None
    candle_range=x.High-x.Low
    avg_volume=f.Volume.iloc[-21:-1].mean()
    rvol=x.Volume/avg_volume if avg_volume>0 else 0
    quality_ok=(candle_range>0 and x.Close>x.Open and
        (x.Close-x.Open)>=.60*candle_range and
        (x.High-x.Close)<=.20*candle_range and
        rvol>=1.5 and pd.notna(x.ATR) and x.ATR>0 and
        x.Close-x.EMA9<=1.5*x.ATR and x.EMA9>f.iloc[-4].EMA9)
    # Base and impulse searches touch only the last 19 bars.
    tail=f.tail(19)
    opens,highs,lows,closes,emas,atrs=(tail[c].to_numpy() for c in ("Open","High","Low","Close","EMA20","ATR"))
    vwap=tail["VWAP"].to_numpy() if intraday else None
    for confirmed in (True,False):
        if confirmed and not quality_ok: continue
        end=len(tail)-int(confirmed)
        for n in range(2,9):
            start=end-n
            base_low=lows[start:end]
            base_close=closes[start:end]
            if (base_close<emas[start:end]).any(): continue
            if intraday and (pd.isna(vwap[start:end]).any() or (base_close<vwap[start:end]).any()): continue
            floor=base_low.min()
            base_high=highs[start:end].max()
            for k in range(1,11):
                first=start-k
                if intraday and tail.index[first].date()!=x.name.date(): break
                gain=closes[start-1]-opens[first]
                atr=atrs[first]
                if not (gain>=1.5*atr and gain>0 and (closes[first:start]>opens[first:start]).mean()>=0.6): continue
                level=closes[start-1]-.382*gain
                resistance=max(highs[first:start].max(),base_high)
                if base_close.min()<level or resistance-floor>.55*gain: continue
                if confirmed and not (x.Close>resistance and x.Close>x.Open): continue
                if not confirmed and x.Close>=resistance: continue
                base=tail.iloc[start:end]
                rising=base.Low.iloc[-1]>base.Low.iloc[0]+.1*atr
                narrowing=(base.High-base.Low).iloc[-1]<(base.High-base.Low).iloc[0]*.65
                pattern="Ascending base" if rising else "Compression" if narrowing else "Staircase" if k>=5 else "Impulse flag"
                return {"Pattern":pattern,"Status":"BUY" if confirmed else "FORMING","Price":round(float(x.Close),2),"Resistance":round(float(resistance),2),"Volume":int(vol),"Time":str(x.name),"Impulse bars":k,"Base bars":n,"EMA9":round(float(x.EMA9),3),"EMA20":round(float(x.EMA20),3),"VWAP":round(float(x["VWAP"]),3) if intraday else None,"Relative volume":round(float(rvol),2),"Stop reference":round(float(base.Low.min()),3),"Quality passed":bool(quality_ok)}
    return None

def batches(day,tf,symbols=None):
    symbols=universe() if symbols is None else symbols
    historical=day<datetime.now(IST).date()
    # Daily simulations need the next completed session. Avoid stale snapshots.
    horizon=min(day+timedelta(days=15),datetime.now(IST).date()+timedelta(days=1)) if tf=="1d" else day+timedelta(days=1)
    cache=None
    if historical and tf!="1d":
        try:
            cache=sqlite3.connect("historical_candles.sqlite",timeout=30)
            cache.execute("CREATE TABLE IF NOT EXISTS candles (day TEXT, tf TEXT, symbol TEXT, data BLOB, PRIMARY KEY(day,tf,symbol))")
        except sqlite3.Error:
            if cache is not None: cache.close()
            cache=None
    try:
        for i in range(0,len(symbols),BATCH_SIZE):
            names=symbols[i:i+BATCH_SIZE]
            frames={}
            if cache is not None:
                try:
                    marks=",".join("?" for _ in names)
                    for symbol,blob in cache.execute(f"SELECT symbol,data FROM candles WHERE day=? AND tf=? AND symbol IN ({marks})",(str(day),tf,*names)):
                        try:
                            f=pd.read_json(io.StringIO(zlib.decompress(blob).decode()),orient="split",convert_dates=False)
                            f.index=pd.to_datetime(f.index,utc=True).tz_convert(IST)
                            frames[symbol]=f
                        except Exception:
                            log.warning("Invalid cached candles for %s",symbol)
                except sqlite3.Error:
                    log.warning("Historical cache read failed")
            missing=[s for s in names if s not in frames]
            if missing:
                try:
                    raw=yf.download([s+".NS" for s in missing],start=day-timedelta(days=90 if tf=="1d" else 30 if tf=="1h" else 10),end=horizon,interval=tf,group_by="ticker",auto_adjust=False,threads=DOWNLOAD_THREADS,progress=False,timeout=15)
                except Exception:
                    raw=pd.DataFrame()
                writes=[]
                for symbol in missing:
                    try:
                        f=raw[symbol+".NS"].dropna(subset=["Open","High","Low","Close","Volume"]).copy()
                        if f.index.tz is None: f.index=f.index.tz_localize(IST)
                        else: f.index=f.index.tz_convert(IST)
                        f=f.sort_index()
                        frames[symbol]=f
                        if cache is not None and not f.empty and day in f.index.date:
                            writes.append((str(day),tf,symbol,zlib.compress(f.to_json(orient="split",date_format="iso",double_precision=15).encode())))
                    except (KeyError,ValueError,AttributeError):
                        frames[symbol]=None
                if cache is not None and writes:
                    try:
                        cache.executemany("INSERT OR REPLACE INTO candles VALUES (?,?,?,?)",writes)
                        cache.commit()
                    except sqlite3.Error:
                        cache.rollback()
            for symbol in names:
                f=frames.get(symbol)
                yield symbol,indicators(f,tf) if f is not None and not f.empty else None
    finally:
        if cache is not None: cache.close()


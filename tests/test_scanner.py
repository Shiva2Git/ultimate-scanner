import json
import tempfile
import unittest
from unittest.mock import patch
import sqlite3
import pandas as pd
import scanner_runtime as rt
import engine


class ScannerTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        connect=sqlite3.connect
        self.mock("sqlite3.connect",side_effect=lambda *a,**k: connect(folder.name+"/state.db"))
        self.mock("universe",return_value=["EQ"])
        self.cfg=dict(rt.DEFAULT)
        self.mock("settings",return_value=self.cfg)
        self.data=self.mock("batches")
        self.detect=self.mock("detect",return_value={"Status":"BUY","Stop reference":95})
        self.frame=pd.DataFrame(dict(Open=[100]*4,Close=[101]*4,Low=[98]*4,High=[111]*4),
            index=pd.date_range("2025-01-03 09:15",periods=4,freq="5min",tz=rt.IST))
        self.day=self.frame.index[0].date()
        self.data.return_value=[("EQ",self.frame)]

    def mock(self,name,**kw):
        p=patch("scanner_runtime."+name,**kw)
        self.addCleanup(p.stop)
        return p.start()

    def test_daily_weekend_and_stop_first(self):
        self.cfg["timeframe"]="1d"
        self.frame.index=pd.bdate_range("2025-01-03",periods=4,tz=rt.IST)
        self.frame.iloc[1,2]=94
        result=rt.scan(self.cfg,self.day)[0]
        self.assertTrue(result["Entry time"].startswith("2025-01-06"))
        self.assertEqual(result["Outcome"],"Stop")
        self.assertEqual(len(self.detect.call_args.args[0]),1)

    def test_daily_missing_next(self):
        self.cfg["timeframe"]="1d"
        self.data.return_value=[("EQ",self.frame.head(1))]
        self.assertNotIn("Net return %",rt.scan(self.cfg,self.day)[0])

    def test_catchup(self):
        self.data.return_value=[("EQ",self.frame.head(1))]
        rt.scan(self.cfg,self.day,True)
        self.data.return_value=[("EQ",self.frame)]
        self.detect.side_effect=lambda f,c: {"Status":"BUY"} if len(f)==2 else None
        self.assertEqual(len(rt.scan(self.cfg,self.day,True)),1)
        self.assertEqual(rt.scan(self.cfg,self.day,True),[])

    def test_delivery_failure_recovery_and_dedup(self):
        self.mock("chart",return_value=b"png")
        self.mock("time.sleep")
        send=self.mock("send",side_effect=[ValueError()]*3+[None])
        for _ in range(3):
            rt.scan(self.cfg,self.day,True,("bot","chat"))
        self.assertEqual(send.call_count,4)
        with rt.db() as c:
            self.assertEqual(c.execute("select count(*) from failures").fetchone()[0],0)
            self.assertEqual(c.execute("select count(*) from alerts").fetchone()[0],1)

    def test_settings(self):
        raw=json.dumps(dict(key=rt.signature(self.cfg),rows=[1]))
        self.assertEqual(rt.saved_rows(raw,self.cfg),[1])
        self.assertEqual(rt.saved_rows(raw,dict(self.cfg,timeframe="15m")),[])
        self.assertEqual(rt.saved_rows("[]",self.cfg),[])

    def test_continuation(self):
        self.cfg["strategy"]="continuation"
        c=[150.]*31+[153.,156.,156.,156.,157.]
        f=pd.DataFrame({"Close":c,"Open":[150.]*31+[150.,153.,156.,156.,156.1],
            "Volume":[21000]*35+[50000],"ATR":1.0,"VWAP":149.,
            "EMA9":[150.]*35+[156.],"EMA20":[149.]*35+[152.]},
            index=pd.date_range("2025-01-03 09:15",periods=len(c),freq="5min",tz=rt.IST))
        f["High"]=f.Close+.1
        f["Low"]=f.Open-.1
        self.assertEqual(engine.detect(f,self.cfg)["Status"],"BUY")
        f.loc[f.index[-1],"Volume"]=100
        self.assertNotEqual((engine.detect(f,self.cfg) or {}).get("Status"),"BUY")

    def test_sweep(self):
        f=pd.DataFrame(dict(Open=[104.,103,104,105,102,105,107,107.0],
            High=[105,104,106,105,105,108,107,110],Low=[102,100,103,102,99,104,106,106.2],
            Close=[103,102,105,103,104,107,106.5,109.5],Volume=25000),
            index=pd.date_range("2025-01-03 09:15",periods=8,freq="15min",tz=rt.IST))
        cfg=dict(self.cfg,strategy="sweep",timeframe="15m")
        self.assertIsNone(engine.detect(f.iloc[:-1],cfg))
        self.assertEqual(engine.detect(f,cfg)["Status"],"BUY")
        f.loc[f.index[-1],"Volume"]=100
        self.assertIsNone(engine.detect(f,cfg))
        self.assertEqual(engine.detect(f,dict(cfg,sweep_mode="Original"))["Status"],"BUY")
        f.loc[f.index[-1],"Volume"]=25000
        f.loc[f.index[-1],"Open"]=108.5
        self.assertIsNone(engine.detect(f,cfg))

    def test_incomplete_quarter_hour(self):
        f=pd.DataFrame(dict(High=[3,4,5,6,7,8,1,2],Low=[1,2,2,3,4,5,0,0]),
            index=pd.date_range("2025-01-03 09:15",periods=8,freq="5min",tz=rt.IST))
        self.assertTrue(engine.bullish_structure(f,"5m"))
        self.assertFalse(engine.bullish_structure(f.drop(f.index[4]),"5m"))
        f.iloc[4,1]=0
        self.assertFalse(engine.bullish_structure(f,"5m"))

    def test_defaults(self):
        self.assertEqual(rt.resolve_settings({})["strategy"],"sweep")
        saved=rt.resolve_settings(dict(strategy="continuation",timeframe="1h",volume=30000))
        self.assertEqual((saved["strategy"],saved["timeframe"],saved["volume"]),("sweep","5m",30000))
        saved["strategy"]="continuation"
        self.assertEqual(rt.resolve_settings(saved)["strategy"],"continuation")

    def test_rank_by_close_then_quality(self):
        pool=[(1,{"Symbol":str(i),"Quality points":2,"Volume multiple":i},None) for i in range(9)]
        pool.extend([(1,{"Symbol":"A","Quality points":3},None),
                     (2,{"Symbol":"B","Quality points":3},None)])
        self.assertEqual([r["Symbol"] for _,r,_ in rt.prioritize(pool,{"8"})],["A","7","6","5"])

    def test_daily_limit(self):
        self.mock("chart",return_value=None)
        send=self.mock("send")
        for day in [self.day,self.day+pd.Timedelta(days=1)]:
            for i in range(9):
                rt.deliver(str(i),day,("bot","chat"),None,{},"5m")
        self.assertEqual(send.call_count,10)

    def test_backtest_limit(self):
        self.data.return_value=[(str(i),self.frame) for i in range(12)]
        self.assertEqual(len(rt.scan(self.cfg,self.day)),5)

    def test_research(self):
        f=self.frame.copy()
        f["High"]=[101,101,101,103]
        f["Close"]=[100,100,100,102]
        f["VWAP"]=100.5
        f["Volume"]=25000
        for strategy in ["drive","reclaim"]:
            cfg=dict(self.cfg,strategy=strategy)
            self.assertEqual(engine.detect(f,cfg)["Status"],"BUY")
            self.assertIsNone(engine.detect(f.drop(f.index[1]),cfg))
            with self.assertRaises(ValueError):
                rt.scan(cfg,self.day,True)
        f.loc[f.index[-2],"VWAP"]=99
        self.assertIsNone(engine.detect(f,cfg))

    def test_research_target(self):
        result=rt.scan(dict(self.cfg,strategy="drive",research_target=1),self.day)[0]
        self.assertEqual(result["1R target"],105)
        self.assertEqual(result["Net return %"],4.8)

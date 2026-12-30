#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
创业板每日信号（企稳 + 风格轮动比值）-> 企业微信群机器人推送
数据源：同花顺金融数据 API（创业板指/创业板50，失败回退腾讯/新浪）+ 东财（红利低波100/涨跌停池）
用法：
  WECOM_WEBHOOK=<webhook> python3 check_chinext.py   # 真实推送
  python3 check_chinext.py                            # dry-run
仅依赖标准库；涨跌家数需可选安装 akshare。
"""
import os
import sys
import json
import datetime as dt
import time
import subprocess
import urllib.request

WEBHOOK = os.environ.get("WECOM_WEBHOOK", "").strip()

# ---------------- 右侧企稳（创业板指 399006） ----------------
CONF = {
    "code": "sz399006",      # 创业板指
    "kline_count": 120,
    "ma_confirm_days": 3,    # 站上MA20需连续N日不回破
    "vol_surge_mult": 1.5,   # 放量倍数
    "zt_healthy": 50,
    "dt_healthy": 10,
}

# ---------------- 风格轮动比值（创业板50 / 红利低波100） ----------------
RATIO_CONF = {
    "cy50_sina": "sz399673",   # 创业板50（新浪）
    "div_secid": "2.930955",   # 中证红利低波100（东财）
    "hist_days": 1500,          # 分位窗口
    "buy_low": 0.17,            # 比值<=0.17 低区（阶梯买入）
    "switch_high": 0.28,        # 比值>=0.28 高区（换红利低波）
    "ladders": [0.17, 0.15, 0.13],  # 阶梯买入档
    "ladder_amount": 3.55,      # 每档金额(万)
}


# ---------------- 网络 ----------------
def http_get(url, referer=None, timeout=20, retries=4):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    if referer:
        headers["Referer"] = referer
    last_err = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "ignore")
        except Exception as e:
            last_err = e
            time.sleep(2.0 * (i + 1))
    raise last_err


# ---------------- 同花顺 Financial-API ----------------
def hithink_history(thscode, years=4):
    """取同花顺指数日线历史（需已安装 hithink-finance CLI 并配置 API Key）"""
    tz = dt.timezone(dt.timedelta(hours=8))
    now = dt.datetime.now(tz)
    start = dt.datetime(now.year - years, 1, 1, tzinfo=tz)
    end = now + dt.timedelta(days=1)
    cmd = ["hithink-finance", "index", "history", "--thscode", thscode,
           "--start-ms", str(int(start.timestamp() * 1000)),
           "--end-ms", str(int(end.timestamp() * 1000)), "--format", "json"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
    if proc.returncode != 0:
        raise Exception("hithink CLI exit {}: {}".format(
            proc.returncode, (proc.stderr or proc.stdout or "")[:200]))
    j = json.loads(proc.stdout)
    if not j.get("ok"):
        raise Exception("hithink error: {}".format((j.get("error") or {}).get("message")))
    items = (j.get("data") or {}).get("item") or []
    rows = []
    for it in items:
        d = dt.datetime.fromtimestamp(it["date_ms"] / 1000.0, tz=tz).strftime("%Y-%m-%d")
        rows.append({"date": d, "open": it["open_price"], "high": it["high_price"],
                     "low": it["low_price"], "close": it["close_price"], "vol": it["volume"]})
    rows.sort(key=lambda x: x["date"])
    return rows


# ---------------- 腾讯K线（创业板指，备用） ----------------
def fetch_kline():
    try:
        rows = hithink_history("399006.SZ")
        if rows:
            print("[kline] 同花顺创业板指 OK rows={}".format(len(rows)))
            return rows[-CONF["kline_count"]:]
    except Exception as e:
        print("[kline] 同花顺创业板指失败，回退腾讯: {}".format(e))
    code = CONF["code"]
    url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
           f"?param={code},day,,,{CONF['kline_count']},qfq")
    j = json.loads(http_get(url))
    node = j["data"][code]
    raw = node.get("day") or node.get("qfqday") or []
    rows = []
    for r in raw:
        rows.append({
            "date": r[0], "open": float(r[1]), "close": float(r[2]),
            "high": float(r[3]), "low": float(r[4]), "vol": float(r[5]),
        })
    return rows


# ---------------- 东财K线（用于比值） ----------------
def em_kline(secid, n=1700):
    hosts = ["push2his.eastmoney.com", "push2delay.eastmoney.com", "push2.eastmoney.com"]
    last_err = None
    for host in hosts:
        url = (f"https://{host}/api/qt/stock/kline/get"
               f"?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
               "&fields2=f51,f52,f53,f54,f55,f56,f57,f58"
               f"&klt=101&fqt=0&beg=0&end=20500101&lmt={n}")
        try:
            j = json.loads(http_get(url, referer="https://quote.eastmoney.com/"))
            data = j.get("data") or {}
            klines = data.get("klines") or []
            if not klines:
                raise Exception("empty klines")
            rows = []
            for k in klines:
                p = k.split(",")
                rows.append((p[0], float(p[2])))  # (date, close)
            rows.sort(key=lambda x: x[0])
            return rows
        except Exception as e:
            last_err = e
    raise last_err


def sina_kline(symbol, n=1600):
    url = ("https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData"
           f"?symbol={symbol}&scale=240&ma=no&datalen={n}")
    j = json.loads(http_get(url, referer="https://finance.sina.com.cn/"))
    rows = [(it["day"], float(it["close"])) for it in j]
    rows.sort(key=lambda x: x[0])
    return rows


# ---------------- 涨停/跌停池 ----------------
def fetch_zt_pool(date_str):
    url = ("https://push2ex.eastmoney.com/getTopicZTPool"
           "?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt"
           f"&Pageindex=0&pagesize=200&sort=fbt%3Aasc&date={date_str}")
    j = json.loads(http_get(url, referer="https://quote.eastmoney.com/"))
    data = j.get("data") or {}
    pool = data.get("pool") or []
    count = data.get("tc", len(pool))
    max_lb = max((p.get("lbc", 0) or 0) for p in pool) if pool else 0
    return count, max_lb


def fetch_dt_pool(date_str):
    url = ("https://push2ex.eastmoney.com/getTopicDTPool"
           "?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt"
           f"&Pageindex=0&pagesize=200&sort=fund%3Aasc&date={date_str}")
    j = json.loads(http_get(url, referer="https://quote.eastmoney.com/"))
    data = j.get("data") or {}
    pool = data.get("pool") or []
    return data.get("tc", len(pool))


def fetch_up_down_count():
    try:
        import akshare as ak
        df = ak.stock_zh_a_spot_em()
        return {"up": int((df["涨跌幅"] > 0).sum()),
                "down": int((df["涨跌幅"] < 0).sum()),
                "flat": int((df["涨跌幅"] == 0).sum()),
                "total": len(df)}
    except Exception:
        return None


# ---------------- 风格轮动比值 ----------------
def fetch_ratio():
    try:
        cy_rows = hithink_history("399673.SZ")
        cy = [(r["date"], r["close"]) for r in cy_rows]
        print("[ratio] 同花顺创业板50 OK rows={}".format(len(cy)))
    except Exception as e:
        print("[ratio] 同花顺创业板50 失败，回退新浪: {}".format(e))
        try:
            cy = sina_kline(RATIO_CONF["cy50_sina"])
            print("[ratio] 新浪创业板50 OK rows={}".format(len(cy)))
        except Exception as e2:
            cy = []
            print("[ratio] 新浪创业板50 失败: {}".format(e2))
    try:
        dv = em_kline(RATIO_CONF["div_secid"])
        print("[ratio] 东财红利低波100 OK rows={}".format(len(dv)))
    except Exception as e:
        dv = []
        print("[ratio] 东财红利低波100 失败: {}".format(e))
    if not cy or not dv:
        return None
    dmap = dict(dv)
    ratios = [(d, c / dmap[d]) for d, c in cy if d in dmap]
    if not ratios:
        return None
    cur_date, cur_ratio = ratios[-1]
    win = ratios[-RATIO_CONF["hist_days"]:]
    pct = sum(1 for _, x in win if x <= cur_ratio) / len(win) * 100.0

    if cur_ratio >= RATIO_CONF["switch_high"]:
        zone = "高区"
    elif cur_ratio <= RATIO_CONF["buy_low"]:
        zone = "低区"
    else:
        zone = "中间区"

    ladders = [(lv, (1 - lv / cur_ratio) * 100.0) for lv in RATIO_CONF["ladders"]]
    return {"date": cur_date, "ratio": cur_ratio, "pct": pct,
            "zone": zone, "ladders": ladders, "window": len(win)}


# ---------------- 右侧企稳指标 ----------------
def ma(vals, n):
    if len(vals) < n:
        return None
    return sum(vals[-n:]) / n


def evaluate(rows):
    closes = [r["close"] for r in rows]
    lows = [r["low"] for r in rows]
    vols = [r["vol"] for r in rows]
    last = rows[-1]
    today_close = last["close"]
    prev_close = closes[-2] if len(closes) >= 2 else today_close

    m5, m20, m60 = ma(closes, 5), ma(closes, 20), ma(closes, 60)
    low20 = min(lows[-21:-1]) if len(lows) >= 21 else min(lows)
    low60 = min(lows[-61:-1]) if len(lows) >= 61 else min(lows)
    vol5 = sum(vols[-6:-1]) / 5.0 if len(vols) >= 6 else None
    vol_ratio = last["vol"] / vol5 if vol5 else None

    n = CONF["ma_confirm_days"]
    ma20_confirm = (m20 is not None) and all(c > m20 for c in closes[-n:])

    sig = {
        "守20日低点": today_close > low20,
        "守60日低点": today_close > low60,
        "站上MA20": m20 is not None and today_close > m20,
        f"MA20连续{n}日不回破": ma20_confirm,
        "站上MA60": m60 is not None and today_close > m60,
        "MA20>MA60": m20 is not None and m60 is not None and m20 > m60,
        "放量(1.5x)": vol_ratio is not None and vol_ratio >= CONF["vol_surge_mult"],
    }

    return {
        "date": last["date"], "close": today_close,
        "chg_pct": (today_close / prev_close - 1) * 100 if prev_close else 0.0,
        "ma5": m5, "ma20": m20, "ma60": m60,
        "low20": low20, "low60": low60, "vol_ratio": vol_ratio, "sig": sig,
    }


def right_verdict(sig):
    if sig.get("站上MA60") and sig.get("MA20>MA60"):
        return "🟢 企稳确认"
    if sig.get(f"MA20连续{CONF['ma_confirm_days']}日不回破") or sig.get("站上MA20"):
        return "🟡 第一层触发"
    return "🔴 左侧观察区"


def combined_verdict(sig, ratio):
    if ratio:
        z = ratio["zone"]
        if z == "高区":
            return "🔁 比值高区 → 换红利低波"
        if z == "低区":
            if sig.get("站上MA60") or sig.get(f"MA20连续{CONF['ma_confirm_days']}日不回破"):
                return "🟢 低区+右侧确认 → 加仓创业板50"
            return "🟡 低区但右侧未确认 → 轻仓阶梯试探"
        return "🔴 中间区 → 持币等待（等比值进低区或右侧企稳）"
    return right_verdict(sig)


# ---------------- 组装消息 ----------------
def fmt(v, nd=2, dash="—"):
    if v is None:
        return dash
    return f"{v:.{nd}f}"


def build_message(r, ratio, zt, zt_lb, dtc, ud):
    c = r["close"]
    sig = r["sig"]
    L = []
    L.append(f"**📊 创业板每日信号 · {r['date']}**")
    L.append("")
    L.append(f"创业板指 **<font color=\"info\">{c:.2f}</font>**（{r['chg_pct']:+.2f}%）")
    L.append("MA20 {} / MA60 {}（距 {}% / {}%）".format(
        fmt(r["ma20"]), fmt(r["ma60"]),
        fmt((c / r["ma20"] - 1) * 100 if r["ma20"] else None, 1),
        fmt((c / r["ma60"] - 1) * 100 if r["ma60"] else None, 1)))
    L.append("")
    L.append("**右侧企稳**：{}".format(right_verdict(sig)))
    marks = "".join("✅" if ok else "❌" for ok in sig.values())
    L.append("{}".format(marks))
    if r["vol_ratio"] is not None:
        L.append("量能比 {:.2f}x".format(r["vol_ratio"]))
    L.append("")
    if ratio:
        lv_str = " / ".join(f"{lv:.2f}" for lv, _ in ratio["ladders"])
        need_str = " / ".join(f"{nd:.1f}%" for _, nd in ratio["ladders"])
        L.append("**风格轮动比值**：{} · 近{}日分位 {:.1f}%".format(
            ratio["zone"], ratio.get("window", RATIO_CONF["hist_days"]), ratio["pct"]))
        L.append("创业板50/红利低波100 = **{:.4f}**".format(ratio["ratio"]))
        L.append("阶梯 {}（还需跌 {}）".format(lv_str, need_str))
        L.append("破 {} 换红利低波".format(RATIO_CONF["switch_high"]))
    else:
        L.append("**风格轮动比值**：数据获取失败")
    L.append("")
    L.append("涨停 **{}** / 跌停 **{}** / 最高 **{}** 板".format(zt, dtc, zt_lb))
    if ud:
        L.append("涨跌家数：{} 涨 / {} 跌".format(ud["up"], ud["down"]))
    L.append("")
    L.append("**综合：{}**".format(combined_verdict(sig, ratio)))
    L.append("")
    L.append("> 失效：创业板指收盘跌破20日低点 {} 则撤。数据：同花顺金融数据 API + 东财（红利低波100）。".format(fmt(r["low20"])))
    return "\n".join(L)


def send_wecom(content):
    if not WEBHOOK:
        print("[dry-run] 未配置 WECOM_WEBHOOK，仅打印：\n")
        print(content)
        return False
    payload = json.dumps({"msgtype": "markdown", "markdown": {"content": content}}).encode("utf-8")
    req = urllib.request.Request(WEBHOOK, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        res = json.loads(resp.read().decode("utf-8", "ignore"))
    ok = res.get("errcode") == 0
    print("[wecom] 推送{} -> {}".format("成功" if ok else "失败", res))
    return ok


# ---------------- 主流程 ----------------
def main():
    tz = dt.timezone(dt.timedelta(hours=8))
    now = dt.datetime.now(tz)
    today = now.strftime("%Y-%m-%d")
    if now.weekday() >= 5:
        print("[skip] {} 周末，跳过".format(today))
        return

    try:
        rows = fetch_kline()
    except Exception as e:
        print("[error] 拉取创业板指K线失败：", e)
        sys.exit(1)
    if not rows:
        print("[error] K线为空")
        sys.exit(1)

    r = evaluate(rows)
    if r["date"] != today:
        print("[warn] 最新K线日期 {} != 今日 {}（休市或未更新）".format(r["date"], today))

    date8 = r["date"].replace("-", "")
    zt = zt_lb = dtc = 0
    try:
        zt, zt_lb = fetch_zt_pool(date8)
    except Exception as e:
        print("[warn] 涨停池失败：", e)
    try:
        dtc = fetch_dt_pool(date8)
    except Exception as e:
        print("[warn] 跌停池失败：", e)

    try:
        ratio = fetch_ratio()
    except Exception as e:
        print("[warn] 比值轮动失败：", e)
        ratio = None

    ud = fetch_up_down_count()
    msg = build_message(r, ratio, zt, zt_lb, dtc, ud)
    send_wecom(msg)


if __name__ == "__main__":
    main()

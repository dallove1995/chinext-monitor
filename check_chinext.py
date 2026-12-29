#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
创业板指(399006) 企稳回升每日检测脚本
数据源：腾讯K线 + 东方财富涨停/跌停池（公开免鉴权接口）
推送：企业微信群机器人 webhook
用法：
  WECOM_WEBHOOK=<完整webhook地址> python3 check_chinext.py   # 真实推送
  python3 check_chinext.py                                    # dry-run，仅打印
仅依赖标准库；涨跌家数需可选安装 akshare，缺了不影响其余信号。
"""
import os
import sys
import json
import datetime as dt
import urllib.request

# ---------------- 配置 ----------------
WEBHOOK = os.environ.get("WECOM_WEBHOOK", "").strip()

CONF = {
    "code": "sz399006",      # 创业板指
    "kline_count": 120,      # 拉取K线条数
    "ma_confirm_days": 3,    # 站上MA20需连续N个交易日不回破
    "vol_surge_mult": 1.5,   # 放量倍数（相对前5日均量）
    "zt_healthy": 50,        # 涨停家数健康下限
    "dt_healthy": 10,        # 跌停家数健康上限
}


# ---------------- 网络 ----------------
def http_get(url, referer=None, timeout=20):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", "ignore")


# ---------------- 数据获取 ----------------
def fetch_kline():
    code = CONF["code"]
    url = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
           f"?param={code},day,,,{CONF['kline_count']},qfq")
    j = json.loads(http_get(url))
    node = j["data"][code]
    raw = node.get("day") or node.get("qfqday") or []
    rows = []
    for r in raw:
        # 格式: [date, open, close, high, low, volume]
        rows.append({
            "date": r[0],
            "open": float(r[1]),
            "close": float(r[2]),
            "high": float(r[3]),
            "low": float(r[4]),
            "vol": float(r[5]),
        })
    return rows


def fetch_zt_pool(date_str):
    """涨停池 -> (涨停数, 最高连板数)"""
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
    """跌停池 -> 跌停数"""
    url = ("https://push2ex.eastmoney.com/getTopicDTPool"
           "?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt"
           f"&Pageindex=0&pagesize=200&sort=fund%3Aasc&date={date_str}")
    j = json.loads(http_get(url, referer="https://quote.eastmoney.com/"))
    data = j.get("data") or {}
    pool = data.get("pool") or []
    return data.get("tc", len(pool))


def fetch_up_down_count():
    """涨跌家数（可选，依赖 akshare）"""
    try:
        import akshare as ak
        df = ak.stock_zh_a_spot_em()
        up = int((df["涨跌幅"] > 0).sum())
        down = int((df["涨跌幅"] < 0).sum())
        flat = int((df["涨跌幅"] == 0).sum())
        return {"up": up, "down": down, "flat": flat, "total": len(df)}
    except Exception:
        return None


# ---------------- 指标 ----------------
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
        "date": last["date"],
        "close": today_close,
        "chg_pct": (today_close / prev_close - 1) * 100 if prev_close else 0.0,
        "ma5": m5, "ma20": m20, "ma60": m60,
        "low20": low20, "low60": low60,
        "vol_ratio": vol_ratio,
        "sig": sig,
    }


def verdict(sig):
    if sig.get("站上MA60") and sig.get("MA20>MA60"):
        return "🟢 企稳确认 · 可加仓"
    if sig.get(f"MA20连续{CONF['ma_confirm_days']}日不回破") or sig.get("站上MA20"):
        return "🟡 第一层触发 · 可轻仓试多"
    return "🔴 左侧观察区 · 未企稳"


# ---------------- 组装消息 ----------------
def fmt(v, nd=2, dash="—"):
    if v is None:
        return dash
    return f"{v:.{nd}f}"


def build_message(r, zt, zt_lb, dtc, ud):
    c = r["close"]
    sig = r["sig"]
    L = []
    L.append(f"**📊 创业板指企稳检测 · {r['date']}**")
    L.append("")
    L.append(f"收盘 **<font color=\"info\">{c:.2f}</font>**（{r['chg_pct']:+.2f}%）")
    L.append("")
    L.append("**均线**：MA5 {} / MA20 {} / MA60 {}".format(fmt(r["ma5"]), fmt(r["ma20"]), fmt(r["ma60"])))
    L.append("距MA20 {}% · 距MA60 {}% · 距20日低点 {}%".format(
        fmt((c / r["ma20"] - 1) * 100 if r["ma20"] else None, 1),
        fmt((c / r["ma60"] - 1) * 100 if r["ma60"] else None, 1),
        fmt((c / r["low20"] - 1) * 100 if r["low20"] else None, 1)))
    L.append("")
    L.append("**价格 / 量能信号**")
    for k, ok in sig.items():
        L.append("{} {}".format("✅" if ok else "❌", k))
    if r["vol_ratio"] is not None:
        L.append("量能比(今/5日均) = {:.2f}x".format(r["vol_ratio"]))
    L.append("")
    L.append("**市场情绪**")
    L.append("涨停 **{}** / 跌停 **{}** / 最高 **{}** 板".format(zt, dtc, zt_lb))
    if ud:
        L.append("涨跌家数：{} 涨 / {} 跌 / {} 平".format(ud["up"], ud["down"], ud["flat"]))
    L.append("")
    L.append("**综合判定：{}**".format(verdict(sig)))
    L.append("")
    L.append("> 失效条件：收盘跌破20日低点则撤。数据源：腾讯K线 + 东财涨跌停池（公开接口）。")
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
        print("[error] 拉取K线失败：", e)
        sys.exit(1)

    if not rows:
        print("[error] K线为空")
        sys.exit(1)

    r = evaluate(rows)
    if r["date"] != today:
        print("[warn] 最新K线日期 {} != 今日 {}（休市或数据未更新）".format(r["date"], today))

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

    ud = fetch_up_down_count()

    msg = build_message(r, zt, zt_lb, dtc, ud)
    send_wecom(msg)


if __name__ == "__main__":
    main()

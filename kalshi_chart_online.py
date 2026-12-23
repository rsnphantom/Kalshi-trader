"""Kalshi chart viewer. Run:  python kalshi_chart.py   (view only, never places bets)"""
import json, os, re, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import urlparse, parse_qs, urlencode
from urllib.request import Request, urlopen

API = "https://external-api.kalshi.com/trade-api/v2"


def get(path, **q):
    url = API + path + ("?" + urlencode(q) if q else "")
    with urlopen(Request(url, headers={"User-Agent": "chart-viewer"}), timeout=15) as r:
        return json.load(r)


def find(code):
    """Accept a market ticker or an event ticker."""
    try:
        return [get(f"/markets/{code}")["market"]]
    except HTTPError as e:
        if e.code != 404:
            raise
        return get("/markets", event_ticker=code)["markets"]


def data(ticker, minutes):
    market = get(f"/markets/{ticker}")["market"]
    series = market["event_ticker"].split("-")[0]
    now = int(time.time())
    span = {1: 6 * 3600, 60: 14 * 86400, 1440: 365 * 86400}[minutes]
    raw = get(f"/series/{series}/markets/{ticker}/candlesticks",
              start_ts=now - span, end_ts=now, period_interval=minutes)["candlesticks"]
    candles = []
    for c in raw:
        p = c.get("price") or {}
        try:  # periods with no trades have no price, so skip them
            candles.append({"time": c["end_period_ts"], **{
                k: round(float(p[k + "_dollars"]) * 100, 1)
                for k in ("open", "high", "low", "close")}})
        except (KeyError, TypeError):
            pass
    trades = get("/markets/trades", ticker=ticker, limit=1000)["trades"]
    return {"title": market.get("title", ticker),
            "side": market.get("yes_sub_title", ""),
            "candles": candles, "trades": trades}


PAGE = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Kalshi chart</title>
<script src="https://cdn.jsdelivr.net/npm/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js"></script>
<style>
body{font:17px/1.5 Verdana,sans-serif;background:#10243a;color:#eef4fb;max-width:960px;margin:auto;padding:16px}
input,select,button{font:inherit;padding:10px;border-radius:6px;border:1px solid #6d89a8}
input{width:min(100%,420px)} button{background:#ffd166;color:#10243a;font-weight:bold;cursor:pointer}
#price{font-size:56px;font-weight:bold;color:#ffd166} #chart{height:420px}
li{padding:6px 0;border-bottom:1px solid #2c4866}
</style>
<h1>Kalshi chart</h1>
<p>Paste a Kalshi link or ticker, then press Show.</p>
<input id="code" placeholder="Link or ticker"> <button id="go">Show</button>
<p><select id="pick" hidden></select>
<select id="step"><option value="1">1 minute bars</option><option value="60" selected>1 hour bars</option><option value="1440">1 day bars</option></select></p>
<h2 id="title"></h2><div id="price"></div><p id="msg"></p><div id="chart"></div>
<h2>Big trades</h2>
<p>Show trades of at least $<input id="min" type="number" value="500" style="width:110px"></p>
<ul id="trades"></ul>
<script>
const $=id=>document.getElementById(id);
const chart=LightweightCharts.createChart($("chart"),{autoSize:true,
 layout:{background:{color:"#10243a"},textColor:"#eef4fb"},
 grid:{vertLines:{color:"#1e3955"},horzLines:{color:"#1e3955"}},timeScale:{timeVisible:true}});
const series=chart.addCandlestickSeries();
let ticker="",busy=false;
async function api(u){const r=await fetch(u),j=await r.json();if(!r.ok)throw Error(j.error);return j}
async function load(fit){
 if(!ticker||busy)return; busy=true;
 try{
  const t=ticker,d=await api(`/data?ticker=${encodeURIComponent(t)}&step=${$("step").value}`);
  $("title").textContent=d.title+(d.side?" (Yes = "+d.side+")":"");
  series.setData(d.candles); if(fit)chart.timeScale().fitContent();
  const last=d.candles.at(-1);
  $("price").textContent=last?last.close+"¢":"";
  $("msg").textContent=last?"Last bar price for Yes. Updated "+new Date().toLocaleTimeString():"No trades in this time range. Try 1 day bars.";
  $("trades").replaceChildren(...d.trades.map(x=>{
    const side=x.taker_outcome_side||x.taker_side;
    const price=Number(side==="no"?x.no_price_dollars:x.yes_price_dollars);
    return {side,price,usd:price*Number(x.count_fp??x.count),when:new Date(x.created_time)}
  }).filter(x=>x.usd>=Number($("min").value)).slice(0,30).map(x=>{
    const li=document.createElement("li");
    li.textContent=`$${Math.round(x.usd)} on ${String(x.side).toUpperCase()} at ${Math.round(x.price*100)}¢, ${x.when.toLocaleString()}`;
    return li}));
  if(!$("trades").children.length)$("trades").textContent="None that big in the latest 1,000 trades.";
 }catch(e){$("msg").textContent="Could not load: "+e.message}
 busy=false;
}
$("go").onclick=async()=>{
 const code=$("code").value.trim().split(/[?#]/)[0].replace(/\\/+$/,"").split("/").pop().toUpperCase();
 try{
  const list=await api("/find?code="+encodeURIComponent(code));
  if(!list.length)throw Error("nothing found for "+code);
  $("pick").replaceChildren(...list.map(m=>new Option(m.yes_sub_title||m.ticker,m.ticker)));
  $("pick").hidden=list.length<2; ticker=list[0].ticker; load(true);
 }catch(e){$("msg").textContent="Could not find it: "+e.message}
};
$("pick").onchange=()=>{ticker=$("pick").value;load(true)};
$("step").onchange=()=>load(true);
$("min").onchange=()=>load();
setInterval(load,10000);
</script>"""


class App(BaseHTTPRequestHandler):
    def send(self, code, body, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/":
            return self.send(200, PAGE, "text/html")
        try:
            code = q.get("code") or q.get("ticker") or ""
            if not re.fullmatch(r"[A-Z0-9._-]+", code):
                raise ValueError("that doesn't look like a ticker")
            if url.path == "/find":
                out = find(code)
            else:
                out = data(code, int(q.get("step", 60)))
            self.send(200, json.dumps(out))
        except Exception as e:
            self.send(400, json.dumps({"error": str(e)}))

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    online = os.environ.get("PORT")  # web hosts set this
    port = int(online or 8000)
    server = ThreadingHTTPServer(("0.0.0.0" if online else "127.0.0.1", port), App)
    print(f"Running on port {port}")
    if not online:
        webbrowser.open(f"http://127.0.0.1:{port}")
    server.serve_forever()

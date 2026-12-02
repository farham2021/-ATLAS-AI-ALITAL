(() => {
  const panel = document.getElementById('liquidity-feed');
  if (!panel) return;
  const select = panel.querySelector('select'), out = panel.querySelector('[role=status]');
  let request = 0;
  async function refresh() {
    const id = ++request, tf = select.value, en = document.documentElement.lang === 'en';
    try {
      const res = await fetch('https://onnyytvtfcvlzkagijzz.supabase.co/rest/v1/rpc/atlas_liquidity_latest', {
        method:'POST', headers:{apikey:'sb_publishable_AHQ4m_CkIrq5nZk_WJbnkQ_KwxMDnE6', 'Content-Type':'application/json'},
        body:JSON.stringify({p_timeframe:tf}),signal:AbortSignal.timeout(10000),cache:'no-store'
      });
      let rows;
      const fallback=res.status===402;
      if (fallback) {
        const feed=await fetch('https://raw.githubusercontent.com/farham2021/-ATLAS-AI-ALITAL/atlas-market-feed/latest.json',{cache:'no-store',signal:AbortSignal.timeout(10000)});
        if (!feed.ok) throw Error();
        rows=(await feed.json()).filter(row=>row.timeframe===tf);
      } else {
        if (!res.ok) throw Error();
        rows=await res.json();
      }
      if (id !== request) return;
      out.replaceChildren();
      if (fallback) out.textContent=en?'Backup market feed · Telegram delivery unverified':'دادهٔ پشتیبان بازار · ارسال تلگرام تأیید نشده است';
      for (const r of rows) {
        const d = r.details, line = document.createElement('p');
        const age = Date.now()-Date.parse(r.candle_close);
        const fresh = age>=0 && age<(tf==='1h'?1:4)*3600000;
        const stamp = new Intl.DateTimeFormat(en?'en-GB':'fa-IR',{dateStyle:'short',timeStyle:'short',timeZone:en?'UTC':'Asia/Tehran'}).format(new Date(r.candle_close));
        line.textContent = [r.symbol, r.venue, stamp, fresh?r.status:(en?'Stale':'قدیمی'),r.direction,
          'Quant '+(r.quant_score??'—'), 'VWAP '+(d.vwap?.value?.toPrecision(6)??'—'),d.event,
          d.trigger_level, fresh && r.alert ? (en?d.action:r.direction==='LONG'?'تثبیت بالای سطح را پیگیری کن':'ریسک افت را بررسی کن'):null].filter(x=>x!=null).join(' · ');
        out.append(line);
      }
      if (!rows.length) out.textContent=en?'No recent observations':'مشاهدهٔ تازه‌ای ثبت نشده است';
    } catch { if(id===request) out.textContent=en?'Feed unavailable':'دریافت داده ممکن نشد'; }
  }
  select.onchange=refresh;
  new MutationObserver(refresh).observe(document.documentElement,{attributes:true,attributeFilter:['lang']});
  refresh();
  setInterval(()=>{if(!document.hidden) refresh()},90000);
})();

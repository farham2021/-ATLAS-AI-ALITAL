# ATLAS JEV Core (JSON Event state, not TypeSafe/Jev)
The public snapshot generator is deterministic Python; no LLM or Supabase calls. CoinGecko spot ranking and OKX SWAP 4H research are separate products. Missing or stale data is explicitly unavailable; do not promote research to a trade. Existing production signal, risk, paper, Telegram, Iran and private journal contracts remain unchanged.
- `atlas_core.py --self-test`: offline deterministic fixtures. `atlas_core.py --output _site/atlas_state.jev.json`: public state. SHA-256 covers the exact UTF-8 payload, not a signature; browser verifies the same bytes. JSON is deployed as an artifact, not committed every cycle.
- `assets/atlas-ui.js`: verified same-origin JSON loader, market research view, legacy asset bridge and macro view.
- Existing Pages workflow runs every four hours and builds only the explicit public site. PR runs offline tests without API secrets or deployment. No provider data is invented.
- OOS evidence stays separate; existing 18-month workflow checks coverage and funding; scenario costs never count as empirical acceptance. No fake baseline on first launch.
- Only independent public JEV sections have zero DB reads; existing canonical Top50 API is retained with JEV fallback and other existing live/public views still use their APIs. No private information is placed in the public JSON.
- Do not delete operational files until import, workflow, data and UI contracts have passed. Git history retains rollback. All execution remains PAPER.

- The independent public zero-database view is /jev/ (source index.html). The existing complete root and /desk/ views remain available during migration. The TypeSafe remote adapter is removed, not merely disabled.

- Browser CI validates a synthetic fixture only in a local test server: exactly 50 spot rows, calculator binding, zero external requests, and rejection of altered/stale JSON. Live external API health remains a separate requirement; fixture results are not live market evidence.

- Global metal fallback: Yahoo Finance GC=F, SI=F, HG=F closed hourly observations, explicit COMEX futures proxy units and actual timestamps, no substitution for Iran retail or XAU/XAG spot. Legacy metals UI falls back to public hashed JEV when Supabase returns an error. Live API health remains a separate failing check when blocked.

- /desk/ public routes use explicit local adapter over verified JEV only; no Supabase requests on public tabs. Private authenticated portfolio action remains separate. News RSS is provider-attributed; US market is chart catalog only. OKX XAU/XAG perpetual closed 4H candles primary, COMEX proxy fallback; neither is spot. Unsupported public datasets explicitly unavailable, not zero or confirmed. Liquidity public branch is sanitized into JEV. No OOS claims absent actual evidence.

- JEV Iran: reuse BRSAPI AllSymbols (primary) and direct TSETMC (fallback); up to 250 active symbols; explicit IRR to Toman, source and retrieval timestamp. Public BRSAPI Gold/Currency once per run; no raw provider data or credentials in snapshot. ETF names and market quotes only, NAV unqueried. Do not equate retrieval time to exchange trade time. Private data is not a public missing-source warning. Historical reports and confirmed signals remain unavailable unless independently verified.

- JEV radar scores are uncalibrated RSI deviation or observed price movement, not probability or volatility. Reports are generated snapshot views, not fabricated historical cycle receipts. Scope warnings to affected tabs. Historical OOS is loaded only from an actual main-branch research artifact with matching strategy fingerprint and recomputed metrics; scenario and empirical evidence distinguished. Weekly research and push-triggered refresh, not repeated heavy backtests on every scan.

- Publish one identical hashed state at root and desk paths. Fallback only on 404, never after invalid hash or stale payload. Validate both paths before deployment and in scheduled public JEV health. Public root and Desk are database independent; only explicit authenticated private operations use Supabase. Private auth probe is manual and separately fails on 402; no blanket quota recovery claim. US index observations use hourly Yahoo chart bars, not live index quotes. CI uses synthetic offline fixtures and denies external network.

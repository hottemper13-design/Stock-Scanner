# Stock Scanner

```
STOCK SCANNER - Windows desktop app
===================================

WHAT'S IN THIS FOLDER
  scanner_app.py     The desktop app (window, chart, settings, alerts)
  stock_scanner.py   The scanning engine (also still runs on its own in a terminal)
  updater.py         Auto-update from GitHub Releases
  theme.py           Donut-shop look (colors, donuts, sprinkles)
  assets/            Fredoka + Nunito fonts (SIL Open Font License)
  build_exe.bat      Builds StockScanner.exe and puts a shortcut on your desktop
  run_app.bat        Runs the app straight from Python, no build needed
  requirements.txt   Python packages the app needs
  app.ico            App icon

FIRST-TIME SETUP
  1. Install Python 3.10+ from python.org. On the first installer screen, tick
     "Add Python to PATH".
  2. Unzip this folder somewhere permanent, e.g. Documents\StockScanner.

OPTION A - BUILD A REAL .EXE (recommended)
  Double-click build_exe.bat. It takes 3-5 minutes.
  When it finishes, double-click "Stock Scanner" on your desktop.
  (The .exe is in the dist folder. You can move it anywhere.)

  The first time you open it, Windows may show "Windows protected your PC",
  because the .exe isn't code-signed. Click "More info" then "Run anyway".
  Some antivirus tools also flag PyInstaller apps by mistake. If yours does,
  add an exception or use Option B.

OPTION B - RUN WITHOUT BUILDING
  Double-click run_app.bat.

PHONE ALERTS (ntfy, free, no account)
  1. Install "ntfy" from the App Store or Google Play.
  2. In the scanner: Settings > Alerts. Copy the ntfy topic shown there
     (a random name like scanner-1a2b3c4d5e).
  3. In the ntfy app, tap +, enter that topic, then Subscribe.
  4. Back in the scanner, tick "Send push notifications to my phone",
     click "Send test notification", then OK.
  Anyone who knows your topic name can read it, so keep the random name.

  The app has to be running on your PC to send alerts. If you'll be away,
  stop the PC from sleeping (Settings > System > Power > Sleep: Never while
  plugged in), and turn on "Keep running in the system tray when closed"
  under Settings > Data & App.

5 PILLARS STRATEGY (default)
  The "5 Pillars | Classic" switch picks how stocks are chosen.
  5 Pillars follows Ross Cameron's stock selection for momentum day trades:
    1. Price $2-$20 (sweet spot $5-$10)
    2. Up 10%+ on the day
    3. Relative volume 5x+
    4. News catalyst today (headline from Yahoo, within 24 hours)
    5. Low float: under 20M shares, ideally under 10M
  Market mode searches US small-cap gainers ($1.50-$25, up 5%+) and grades
  each one; the Pillars column shows five donuts (frosted = met). Stocks at
  5/5 trigger the alert, sound, pop-up and phone push with the headline.
  The setup score still shows entry timing (VWAP, EMAs, RSI, opening range).
  ATR % = average daily range over 14 days as % of price (volatility).
  It's highlighted at 8%+, and ranking boosts naturally volatile stocks:
  pillars met first, then today's move x (ATR % / 5%), capped at 2x.
  Tune every threshold in Settings > 5 Pillars. A * after a float means Yahoo
  only had shares outstanding. Classic mode is the original scanner.

FUTURES TAB
  "Stocks | Futures" at the top left switches tabs. Futures are scanned every
  refresh in the background, so futures alerts arrive whichever tab is open.
  5 Pillars adapted for futures (they have no float or $2-$20 price band):
    1. Liquid           20K+ contracts a day on average
    2. Big move         today's move is 1+ ATR (average daily range), up or down
    3. Relative volume  2x+ for this time of the Globex session (6 PM-5 PM ET)
    4. News catalyst    a headline on the contract within 12 hours
    5. Vol expanding    5-day range 1.2x+ the 20-day range
  ~39 contracts: index, energy, metals, grains, softs, livestock, rates, FX,
  crypto (Yahoo continuous front-month, e.g. CL=F). Edit the list and every
  threshold in Settings > Futures. Futures alerts only fire on live data while
  Globex is open (holiday schedules aren't modelled).

SCANNING THE ENTIRE MARKET
  The "Scan:" box on the toolbar switches between:
    Entire market (default) - every Nasdaq, NYSE and NYSE American stock.
        Each refresh, Yahoo's screener searches the whole market for stocks
        moving on volume (using your Filters: price, % move, avg volume),
        ranks them by move x volume, and the top 80 get the full 5-minute
        analysis (RVOL, VWAP, EMAs, RSI, opening range, score).
        Before the open it pulls EVERY stock matching the filters (about
        2,000+ small caps in 5 Pillars mode) and ranks them by pre-market gap,
        because Yahoo can't search on pre-market moves directly. The full list
        is re-pulled every 2 minutes; the movers it finds are re-analyzed every
        scan. The status bar shows the coverage, e.g. "checked 2,300 of 2,300".
    My watchlist - only your own tickers.
  Tune it in Settings > Market scan. 50-120 movers is the sweet spot;
  much higher gets slow and can hit Yahoo's rate limits. ETFs and OTC
  stocks aren't included in market mode; add ETFs like SPY to your
  watchlist and tick "Always include my watchlist too".
  Hover a ticker to see the company name.

USING THE APP
  - The table refreshes automatically (60s default). F5 = scan now.
  - Sort by any column: % Chg for the biggest movers, Volume for the most
    traded, RVOL for the most unusual volume, Score for the best setups.
  - Click any column header to sort. Type in "Filter ticker..." to search.
  - Click a row to see its 5-minute chart: candles, VWAP (orange),
    EMA 9/21 (blue/pink), opening range (dashed green), previous close
    (dotted gray). Pre-market and after-hours are shaded.
  - A star and a green (LONG) or red (SHORT) row mark a brand-new setup
    at or above your alert score. You also get a sound, a Windows pop-up
    and (if enabled) a phone push.
  - Watchlist: add/remove tickers, import or export .txt lists.
  - Alert history: every alert is saved; "Open in Excel" opens the CSV.
  - Settings: every filter and indicator threshold, alert options,
    refresh rate, and data provider (yfinance, Alpaca, Polygon).

AUTO-UPDATE
  The app checks GitHub for a new version 20 seconds after it starts and
  every 6 hours. When it finds one, it downloads it in the background,
  verifies its SHA-256 checksum, and shows an orange button at the top.
    - Click the button to restart into the new version right away, or
    - leave it: the app installs the update by itself the next time the
      market is CLOSED (overnight or on the weekend), restarts, and sends
      you a phone notification that it updated.
  It never restarts itself during pre-market, market hours or after-hours.
  "Check for updates" on the toolbar checks right now.
  Turn either behaviour off in Settings > Data & App.
  (Auto-install works for StockScanner.exe. If you run from source with
  run_app.bat, the button opens the download page instead.)

LOOK & FEEL
  Donut-shop theme: chocolate background, sprinkles, frosted banner,
  donut-ring score gauges. Donuts wear Santa hats in December.
  Rename the banner in Settings > Data & App > Banner title.

WHERE YOUR DATA LIVES
  %APPDATA%\StockScanner\   (toolbar > "Data folder" opens it)
    settings.json        your settings and watchlist
    alert_history.csv    every alert
    scanner_errors.log   network/data errors, for troubleshooting

NOTES
  - The first scan after opening takes longer (it loads 20 days of 5-minute
    history per stock to build the relative-volume baseline), and so does
    the first scan of any stock that newly joins the market movers list.
    Expect 20-40 seconds at first in market mode; later scans are faster.
  - Alerts aren't logged or pushed while the market is CLOSED, so restarting
    on a weekend won't spam your phone.
  - Push cooldown (default 30 min) stops the same setup re-alerting
    if it drops below the alert score and comes back.

```

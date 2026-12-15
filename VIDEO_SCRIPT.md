# 🎬 Demo video script (target 9½ minutes, hard limit 10)

**Live app:** https://ai-backtester-rs.streamlit.app · **Code:** https://github.com/rs9260/ai-backtester

How to read this: **[SCREEN]** is what to show, and the indented text is what to say. Say it in your own words:
these lines are a guide, not something to read word for word. Times are cumulative. Lines marked ✏️ are for you to
make personal.

| Part | Time | Length |
|---|---|---|
| 1. Intro | 0:00–0:45 | 0:45 |
| 2. Live demo | 0:45–5:15 | 4:30 |
| 3. How GenAI was used (prompts + architecture) | 5:15–7:30 | 2:15 |
| 4. Challenges | 7:30–8:45 | 1:15 |
| 5. Reflection | 8:45–9:30 | 0:45 |

---

## ✅ Before you hit record (10 minutes before)
1. **Wake the app:** open https://ai-backtester-rs.streamlit.app. If it says "gone to sleep", click the button and
   wait about 30 s. Then **reload the page** so you start a fresh session (AI counter at 0 / 30, empty chat).
2. **Do one practice run** of the demo strategy below. This also warms the price cache, so the live run is fast.
   Then reload again.
3. Open these tabs in this order:
   1. The live app
   2. GitHub repo → README (scrolled to the **How it works** diagram)
   3. GitHub → `ai.py` (scrolled to `INTERPRET_SYSTEM_PROMPT`)
   4. GitHub → `PROMPT_LOG.md`
4. Zoom the browser to **110–125%** so the text is readable in the recording. Close other tabs and turn off
   notifications.
5. Copy the demo sentence (below) to your clipboard, so you can paste it instead of typing on camera.
6. Optional: have VS Code with a terminal ready to show `python -m pytest` → **49 passed**.

**Demo sentence (tested, works):**
```
Buy Microsoft when the 14-day RSI drops below 35 while the price is above its 200-day moving average. Sell when RSI rises above 65. Use a 10% stop-loss, from 2012 to 2024.
```

---

## 1. Intro (0:00–0:45)
**[SCREEN]** The live app, top of the page.

> Hi, I'm ✏️ *[name]*. For my GenAI final project I built the **AI Strategy Backtester**. You describe a trading
> strategy in plain English, and the app tests it on real historical prices and tells you honestly whether it
> would have worked.
>
> The question I wanted to answer: *can AI help a regular investor test an idea, without the AI making things
> up?* So the key design rule is that **the AI never runs code and never calculates results.** It only translates
> and reviews. A Python engine does all the math.
>
> I built it with Claude Code as my coding assistant, and the app itself uses Google's Gemini. It's live on
> Streamlit Cloud, so let me show you.

---

## 2. Live demo (0:45–5:15)

### 2a. English → rules (0:45–1:45)
**[SCREEN]** Paste the demo sentence → click **🔍 Interpret**.

> I'll type a strategy the way I'd explain it to a friend: buy Microsoft on a dip when RSI drops below 35, but
> only while it's in an uptrend above the 200-day average, sell when RSI gets back above 65, with a 10% stop.

**[SCREEN]** The **"Here's what I understood"** card. Point at the bullets, then **"Assumptions the AI made"**,
then open **"Show the strategy as JSON"**.

> Gemini translated that into strict rules in about two seconds. Notice it turned "Microsoft" into the ticker MSFT
> and **told me** it made that assumption. This summary isn't written by the AI: my code generates it from the
> JSON, so what I read is exactly what will run.
>
> Here's the actual JSON. It has to pass a fixed schema. If Gemini returns anything invalid, the app sends the
> error back and gives it one retry. Nothing runs until I click **Run backtest**.

### 2b. Results + benchmarks (1:45–2:45)
**[SCREEN]** Click **▶ Run backtest**. Point at the metric cards and their red/green deltas, then scroll to the
equity chart and the price chart with buy/sell triangles.

> These numbers come from the Python engine, not the AI. Trades happen at the **next day's open** after a signal,
> so there's no peeking into the future, and every trade pays slippage.
>
> The result: about **+37%**, which sounds fine, until you compare it with just buying and holding Microsoft:
> **about +1,900%**. The strategy was only in the market about 17% of the time, and it missed the whole rally.
> The chart makes that obvious.

### 2c. The AI critic (2:45–3:45)
**[SCREEN]** Scroll to **🤖 AI review**. Point at the **🔴 Weak** badge, then **Automatic checks**, then
**💡 Ideas to test next**.

> After every run, the AI critic reviews the results. It only gets the metrics, never raw prices. Here it says
> **Weak**, and it's honest about why.
>
> These "automatic checks" are calculated by my code, not the AI: only 14 trades, lost to buy-and-hold, lost to the
> S&P 500, overfitting risk. So the AI can't sugar-coat the hard facts; it has to write its verdict around them.
>
> It also suggests changes. I'll click **Apply & rerun**…

**[SCREEN]** Click **Apply & rerun** on the first idea and show the new numbers. (In testing, loosening the RSI
entry gave about +179% with 40 trades.)

> …better, but still far behind buy-and-hold. And notice the warning under the ideas: if you keep tweaking until
> something looks good on old data, you're just overfitting.

### 2d. Chat tweak + a guardrail (3:45–4:15)
**[SCREEN]** In **💬 Tweak the strategy**, type: `change the stop-loss to 5%` → it reruns. Then type:
`make it short the stock instead`.

> I can also just chat. "Change the stop-loss to 5%": it edits the JSON and reruns. If I ask for something the
> engine can't do, like short selling, it says so instead of making something up.

### 2e. Multi-ticker + Compare + downloads (4:15–5:15)
**[SCREEN]** Click a preset (e.g. **📈 SMA crossover**), open the **🌍 Multi-ticker** tab and click **Run on all
tickers**. Point at "Beat buy-and-hold on **1 of 8** tickers".

> One stock can be luck, so this tab runs the same rules on eight stocks and ETFs. The classic golden-cross
> strategy beat buy-and-hold on only **one of eight**, though it did have smaller drawdowns on seven.

**[SCREEN]** **⚖️ Compare** tab: pick **📈 SMA crossover** for A and **🙈 Deliberately bad** for B (preset
pickers, no AI) → **Compare**. Then briefly show the **⬇️ Download** buttons back in the Backtest tab.

> The Compare tab puts two strategies head to head. Strategy B is my deliberately bad preset: it trades on every
> tiny wiggle, hundreds of trades, and the costs eat it alive. You can also download a one-page summary or the
> trades as a spreadsheet.

---

## 3. How GenAI was used (5:15–7:30)

### 3a. Architecture (5:15–6:00)
**[SCREEN]** GitHub README → the **How it works** diagram.

> Generative AI shows up in two places. **Inside the app**, Gemini does two jobs: translating English into JSON,
> and critiquing the results. Everything between those two (data, indicators, trades, metrics, the automatic
> checks) is plain Python I can test.
>
> The safety design has two layers: Gemini's JSON mode is forced to follow my schema, and then pydantic
> validates it again with one retry. There's also a limit of 30 AI calls per visitor, so nobody can burn through
> my free quota.

### 3b. The prompts inside the app (6:00–6:40)
**[SCREEN]** GitHub → `ai.py` → `INTERPRET_SYSTEM_PROMPT`, then scroll to `CRITIC_SYSTEM_PROMPT`.

> These are the actual system prompts. The interpreter prompt tells Gemini exactly what the engine can do and to
> list every assumption. If it can't build the strategy, it has to set `understood` to false and explain. The
> critic prompt says: be honest, not hype-y, use only the numbers you're given, and round them like a person
> would.

### 3c. Building it with an AI coding assistant (6:40–7:30)
**[SCREEN]** GitHub → `PROMPT_LOG.md`: scroll past the phase headings. Optional: VS Code terminal running
`python -m pytest` → **49 passed**.

> **To build it**, I used Claude Code. I started with one detailed brief and had it work in six phases, stopping
> after each one so I could test it and approve. I have very little Python experience, so my job was product
> owner and tester: deciding what to build, checking the results, and pushing back.
>
> Everything is documented in this prompt log: what I asked for, the system prompts, and every problem we hit.
> There are also 49 automated tests, including tests on tiny hand-made price series where I know the right
> answer, so I don't have to trust the math blindly.

---

## 4. Challenges (7:30–8:45)
**[SCREEN]** Stay on `PROMPT_LOG.md` and scroll to each "Problems and fixes" as you mention it.

> Three challenges stood out.
>
> **One: the app looked frozen for 40 seconds.** Gemini wasn't actually slow. We were hitting **rate limits**, and
> Google's library was silently waiting and retrying. Then we discovered the free tier only allowed **20 requests
> a day** for that model. We checked the real limits in Google AI Studio and switched to Flash Lite, which allows
> 500 a day. That broke every call with an error 400 at first, because the new model rejected one setting, and we
> found and fixed that too. Now limits show a clear message instead of freezing.
>
> **Two: keeping the AI honest.** Early verdicts quoted numbers like "685.95%" and could put a positive spin on bad
> results. So the hard facts, like "too few trades" or "lost to buy-and-hold", are computed by code and handed to
> the AI, and the prompt requires plain, rounded numbers.
>
> **Three: not cheating in the backtest.** It's easy to accidentally use information you wouldn't have had
> yet. The engine trades at the next day's open, and there's a test that proves it.

---

## 5. Reflection (8:45–9:30)
**[SCREEN]** Back to the live app, maybe the Multi-ticker result.

> ✏️ *Make this part your own. Some ideas:*
>
> The biggest lesson for me: **AI is great as a translator and a reviewer, but you shouldn't let it be the
> calculator.** Keeping the AI in a narrow role is what made this trustworthy.
>
> As a finance student, the results were humbling. **All six of my preset strategies lost to just buying and
> holding** from 2010 to 2024. That's the point of a tool like this: test an idea before you put money on it.
>
> If I kept going, I'd add short selling, multi-stock portfolios and walk-forward testing to fight overfitting.
> Thanks for watching. The link is on screen.

---

## 🛟 Backup plan (if something goes wrong while recording)
- **"AI is busy" or "quota" message:** that's the app working as designed. Say: *"Here you can see the rate-limit
  handling: it tells you clearly instead of freezing."* Then continue with a **preset** (presets need no AI).
- **The AI's wording or suggestions differ from this script:** expected, since AI output varies a bit run to run.
  Describe what's on screen. The numbers from the engine are always the same for the same rules.
- **Interpret misreads the sentence:** use the chat to fix it ("change the RSI sell level to 65"). That shows off
  the chat feature, and it's a good honest moment about checking the preview before running.
- **The app is asleep or slow to load:** wake it before recording (see the checklist). Never wake it on camera.
- **Running long:** cut 2e (Compare and downloads) first, then 3c's test run.

//+------------------------------------------------------------------+
//| FtmoMirror.mq5 - mirror the live Intraday book onto an FTMO MT5   |
//| account. NOT COMPILED HERE: compile in MetaEditor and fix errors.  |
//+------------------------------------------------------------------+
// What it does
//   Every PollSeconds it downloads ftmo_targets.json (written by src/ftmo_mirror.py from the Alpaca "Intraday" paper
//   account: noise band SPY/QQQ + crypto momentum) and sets one net position per symbol to
//     volume = equity x SizeL x frac / (price x SYMBOL_TRADE_CONTRACT_SIZE)
//   rounded toward zero to SYMBOL_VOLUME_STEP (0 below SYMBOL_VOLUME_MIN, capped at SYMBOL_VOLUME_MAX).
//   A resize smaller than NoTradeBand x equity is skipped; entries, exits and flips always go.
//   FTMO MT5 accounts are usually HEDGING: it never holds both sides. Exits and flips close its positions first
//   (PositionClose), reductions use PositionClosePartial, then it opens the new side. (Netting accounts: a reduction
//   is an opposite deal, since CTrade::PositionClosePartial is hedging-only.)
//   Only positions with this EA's magic number are managed; the guards close EVERY position on the account.
// Symbols (FTMO US / OANDA): US500.sim, US100.sim, BTCUSD.sim. No ETH or SOL there, so the targets file omits them.
//   Only symbols listed in the targets file are resized or closed by it; a position in any other symbol is left alone
//   (the guards still close it).
// Guards (values PROPOSED, need Josh's OK; FTMO server time = Prague, so the server day = FTMO's day):
//   day start balance = balance at the first check of each server day (stored in terminal global variables).
//   equity <= day start - DailyGuardPct% of InitialBalance -> close all, no entries until the next server day.
//   equity <= InitialBalance x (1 - OverallGuardPct/100)    -> close all, stopped until the EA is re-attached
//                                                              with ResetOverallStop = true.
//   Refuses to run on a REAL account unless AllowReal = true.
// Targets file and caching
//   raw.githubusercontent.com caches for up to ~5 minutes, so changes can arrive ~5 minutes late and an older copy can
//   briefly reappear. The EA skips a file whose seq is not newer than the last one applied (unless the last apply had
//   failures, then it retries). If `generated` is older than MaxAgeMinutes it makes NO trades (no entries, no
//   resizes) but still enforces the guards. Faster option for later (not built): a read-only Supabase endpoint.
// Josh's setup
//   1. Open the FTMO MT5 terminal, press F4 (MetaEditor). File > New > Expert Advisor, name it FtmoMirror, replace the
//      text with this file (or copy it to MQL5\Experts via File > Open Data Folder). Compile (F7): 0 errors expected.
//   2. MT5: Tools > Options > Expert Advisors > tick "Allow WebRequest for listed URL", add
//      https://raw.githubusercontent.com
//   3. Attach FtmoMirror to any one chart (e.g. US500.sim). Inputs: InitialBalance = FTMO account size (required),
//      DryRun = true, AllowReal = false. Turn on Algo Trading.
//   4. Read Toolbox > Experts: every decision is printed. Set DryRun = false only after the dry run looks right and
//      Josh has OK'd the guard values.
//   The live jobs publish the targets file after each run (Josh's OK, 2026-12-18).
#property copyright "backtest-lab"
#property version   "1.01"

#include <Trade\Trade.mqh>

input string TargetsURL        = "https://raw.githubusercontent.com/JC-Cola/backtest-lab/main/agent_memory/ftmo_targets.json";
input double SizeL             = 1.5;      // book size L (Study 38; was 3)
input double NoTradeBand       = 0.02;     // skip a resize smaller than this share of equity
input double DailyGuardPct     = 4.0;      // PROPOSED: % of InitialBalance below the day start balance
input double OverallGuardPct   = 9.0;      // PROPOSED: stop at InitialBalance x (1 - this/100)
input double InitialBalance    = 0;        // REQUIRED: the FTMO account size (e.g. 100000)
input int    MaxAgeMinutes     = 90;       // targets older than this: no trades (guards still run)
input int    PollSeconds       = 60;
input bool   DryRun            = true;     // true: print what it would do, send nothing
input bool   AllowReal         = false;    // refuse REAL accounts unless true
input bool   ResetOverallStop  = false;    // re-attach with true to clear the overall (max loss) stop
input long   Magic             = 20261218;

CTrade   trade;
string   gvPrefix = "";
bool     gReady = false;          // account connected and checked (REAL refusal, state prefix)
bool     gHedging = true;         // ACCOUNT_MARGIN_MODE_RETAIL_HEDGING
bool     gFirstTimer = true;      // the first timer fires after 1 s, then every PollSeconds
bool     gWaitPrinted = false;
long     lastSeq = -1;
string   lastGenerated = "";
bool     lastApplyOk = false;

//------------------------------------------------------------------ global-variable state
string GV(const string name) { return gvPrefix + name; }
double GVGet(const string name, const double dflt)
  {
   if(!GlobalVariableCheck(GV(name))) return dflt;
   return GlobalVariableGet(GV(name));
  }
void GVSet(const string name, const double v)
  {
   GlobalVariableSet(GV(name), v);   // dry runs use their own prefix, so they never touch the live state
  }

// TimeTradeServer() keeps running between ticks (TimeCurrent() freezes at the last quote, e.g. over a weekend)
long ServerDay() { return (long)(TimeTradeServer() / 86400); }

//------------------------------------------------------------------ init
int OnInit()
  {
   if(InitialBalance <= 0)
     {
      Print("REFUSED: set InitialBalance to the FTMO account size");
      return(INIT_PARAMETERS_INCORRECT);
     }
   if(SizeL <= 0 || NoTradeBand < 0 || PollSeconds < 5 || MaxAgeMinutes <= 0 ||
      DailyGuardPct <= 0 || DailyGuardPct >= 100 || OverallGuardPct <= 0 || OverallGuardPct >= 100)
     {
      Print("REFUSED: bad inputs (SizeL > 0, NoTradeBand >= 0, PollSeconds >= 5, MaxAgeMinutes > 0, guard % in (0, 100))");
      return(INIT_PARAMETERS_INCORRECT);
     }
   trade.SetExpertMagicNumber((ulong)Magic);
   trade.SetDeviationInPoints(50);
   gReady = false;
   gFirstTimer = true;
   gWaitPrinted = false;
   EnsureReady();                    // may still be offline at terminal start; then the timer retries
   if(!EventSetTimer(1))             // first poll from the timer, not from OnInit
     {
      Print("REFUSED: EventSetTimer failed, error ", GetLastError());
      return(INIT_FAILED);
     }
   return(INIT_SUCCEEDED);
  }

// Account checks need a connected terminal: at terminal start OnInit can run before the login is known, when
// ACCOUNT_TRADE_MODE reads 0 (= DEMO) and equity reads 0. Returns true once the account is checked.
bool EnsureReady()
  {
   if(gReady) return true;
   long login = AccountInfoInteger(ACCOUNT_LOGIN);
   if(!TerminalInfoInteger(TERMINAL_CONNECTED) || login == 0 || AccountInfoDouble(ACCOUNT_BALANCE) <= 0)
     {
      if(!gWaitPrinted) Print("Waiting for the trade server connection / account data");
      gWaitPrinted = true;
      return false;
     }
   ENUM_ACCOUNT_TRADE_MODE mode = (ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE);
   if(mode == ACCOUNT_TRADE_MODE_REAL && !AllowReal)
     {
      Print("REFUSED: this is a REAL account and AllowReal = false; removing the EA");
      ExpertRemove();
      return false;
     }
   gvPrefix = "FM_" + IntegerToString(login) + (DryRun ? "_dry_" : "_");
   if(ResetOverallStop)
     {
      if(GlobalVariableCheck(GV("halt_all")))
        {
         GlobalVariableDel(GV("halt_all"));
         Print("Overall stop cleared by ResetOverallStop = true");
        }
      Print("NOTE: set ResetOverallStop back to false, or every re-init (restart, timeframe change) clears the stop");
     }
   gHedging = AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING;
   lastSeq = (long)GVGet("seq", -1);  // survives restarts, so a cached older file is not applied after one
   lastApplyOk = false;               // re-check the last seq once after a restart (moves are idempotent)
   Print("FtmoMirror start: login ", login, ", mode ", EnumToString(mode), ", hedging ", gHedging,
         ", DryRun ", DryRun, ", SizeL ", SizeL, ", band ", NoTradeBand, ", daily guard ", DailyGuardPct,
         "%, overall guard ", OverallGuardPct, "%, initial ", InitialBalance, ", last seq ", lastSeq, ", URL ", TargetsURL);
   if(!TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) && !DryRun)
      Print("WARNING: Algo Trading is off in the terminal; orders will fail");
   gReady = true;
   return true;
  }

void OnDeinit(const int reason) { EventKillTimer(); }
void OnTimer()
  {
   if(gFirstTimer)
     {
      gFirstTimer = false;
      EventKillTimer();
      EventSetTimer(PollSeconds);
     }
   Poll();
  }
void OnTick()  { if(!DryRun && EnsureReady()) Guards(false); }   // quick guard check on every tick of the chart symbol

//------------------------------------------------------------------ guards
void CloseAll(const string why)
  {
   int n = PositionsTotal();
   if(n == 0) return;
   Print("CLOSE ALL (", why, "): ", n, " positions", DryRun ? " [DRY RUN: not sent]" : "");
   if(DryRun) return;
   for(int i = n - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      CTrade t;                               // any magic: the guard flattens the whole account
      t.SetDeviationInPoints(50);
      t.SetTypeFillingBySymbol(sym);
      bool ok = t.PositionClose(ticket);
      Print("  close ", sym, " #", ticket, ok ? " ok" : " FAILED", " retcode ", t.ResultRetcode());
     }
  }

// Returns true when trading is blocked (a guard is active or account data is missing). verbose = print the guard state.
bool Guards(const bool verbose)
  {
   if(!gReady) return true;
   long day = ServerDay();
   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity  = AccountInfoDouble(ACCOUNT_EQUITY);
   if(balance <= 0 || equity <= 0)
     {
      // disconnected: zeros here must not record a day start or trip the overall stop
      if(verbose) Print("Guard: no account data (balance ", balance, ", equity ", equity, "), no trading");
      return true;
     }
   if((long)GVGet("day", -1) != day)
     {
      GVSet("day", (double)day);
      GVSet("day_start", balance);
      Print("New server day ", TimeToString(TimeTradeServer(), TIME_DATE), ": day start balance ", DoubleToString(balance, 2));
     }
   double dayStart = GVGet("day_start", balance);
   double dailyFloor = dayStart - DailyGuardPct / 100.0 * InitialBalance;
   double overallFloor = InitialBalance * (1.0 - OverallGuardPct / 100.0);
   if(verbose)
      Print("Guard: equity ", DoubleToString(equity, 2), ", daily floor ", DoubleToString(dailyFloor, 2),
            ", overall floor ", DoubleToString(overallFloor, 2));
   if(GVGet("halt_all", 0) > 0)
     {
      if(verbose) Print("Overall stop active: no trading until re-attached with ResetOverallStop = true");
      CloseAll("overall stop active");
      return true;
     }
   if(equity <= overallFloor)
     {
      GVSet("halt_all", 1);
      Print("OVERALL GUARD HIT: equity ", DoubleToString(equity, 2), " <= ", DoubleToString(overallFloor, 2));
      CloseAll("overall guard");
      return true;
     }
   if((long)GVGet("halt_day", -1) == day)
     {
      if(verbose) Print("Daily stop active until the next server day");
      CloseAll("daily stop active");
      return true;
     }
   if(equity <= dailyFloor)
     {
      GVSet("halt_day", (double)day);
      Print("DAILY GUARD HIT: equity ", DoubleToString(equity, 2), " <= ", DoubleToString(dailyFloor, 2));
      CloseAll("daily guard");
      return true;
     }
   return false;
  }

//------------------------------------------------------------------ tiny JSON reader (only what the targets file needs)
int SkipWs(const string s, int i)
  {
   int n = StringLen(s);
   while(i < n)
     {
      ushort c = StringGetCharacter(s, i);
      if(c == ' ' || c == '\n' || c == '\r' || c == '\t') i++;
      else break;
     }
   return i;
  }

bool IsDigit(const ushort c) { return c >= '0' && c <= '9'; }

// JSON number: -?digits[.digits][(e|E)[+-]digits]. Parsed by hand (no reliance on StringToDouble for "1e-06").
bool ReadNumber(const string s, int i, double &v, int &end)
  {
   int n = StringLen(s);
   i = SkipWs(s, i);
   double sign = 1.0;
   if(i < n && StringGetCharacter(s, i) == '-') { sign = -1.0; i++; }
   double mant = 0.0;
   int digits = 0, fracDigits = 0;
   while(i < n && IsDigit(StringGetCharacter(s, i)))
     { mant = mant * 10.0 + (double)(StringGetCharacter(s, i) - '0'); digits++; i++; }
   if(i < n && StringGetCharacter(s, i) == '.')
     {
      i++;
      while(i < n && IsDigit(StringGetCharacter(s, i)))
        { mant = mant * 10.0 + (double)(StringGetCharacter(s, i) - '0'); digits++; fracDigits++; i++; }
     }
   if(digits == 0) return false;
   int ex = 0;
   if(i < n && (StringGetCharacter(s, i) == 'e' || StringGetCharacter(s, i) == 'E'))
     {
      i++;
      int es = 1, ed = 0;
      if(i < n && StringGetCharacter(s, i) == '+') i++;
      else if(i < n && StringGetCharacter(s, i) == '-') { es = -1; i++; }
      while(i < n && IsDigit(StringGetCharacter(s, i)))
        { if(ex < 10000) ex = ex * 10 + (int)(StringGetCharacter(s, i) - '0'); ed++; i++; }
      if(ed == 0) return false;
      ex *= es;
     }
   v = sign * mant * MathPow(10.0, (double)(ex - fracDigits));
   if(!MathIsValidNumber(v)) return false;
   end = i;
   return true;
  }

// position just after the ':' that follows "key" (skips occurrences of the text that are not a key)
int AfterColon(const string s, const string key)
  {
   string q = "\"" + key + "\"";
   int from = 0;
   while(true)
     {
      int p = StringFind(s, q, from);
      if(p < 0) return -1;
      int c = SkipWs(s, p + StringLen(q));
      if(c < StringLen(s) && StringGetCharacter(s, c) == ':') return c + 1;
      from = p + 1;
     }
   return -1;
  }

bool JsonNumber(const string s, const string key, double &v)
  {
   int p = AfterColon(s, key);
   int e = 0;
   return p >= 0 && ReadNumber(s, p, v, e);
  }

bool JsonString(const string s, const string key, string &out)
  {
   int p = AfterColon(s, key);
   if(p < 0) return false;
   p = SkipWs(s, p);
   if(p >= StringLen(s) || StringGetCharacter(s, p) != '"') return false;
   int q = StringFind(s, "\"", p + 1);
   if(q < 0) return false;
   out = StringSubstr(s, p + 1, q - p - 1);
   return true;
  }

// {"SYM": number, ...}. Fails on anything else, including a truncated body (no closing '}').
bool ParseTargets(const string s, string &syms[], double &fracs[])
  {
   ArrayResize(syms, 0);
   ArrayResize(fracs, 0);
   int p = AfterColon(s, "targets");
   if(p < 0) return false;
   p = SkipWs(s, p);
   int n = StringLen(s);
   if(p >= n || StringGetCharacter(s, p) != '{') return false;
   p++;
   bool closed = false;
   while(p < n)
     {
      p = SkipWs(s, p);
      if(p >= n) break;
      ushort c = StringGetCharacter(s, p);
      if(c == '}') { closed = true; break; }
      if(c == ',') { p++; continue; }
      if(c != '"') return false;
      int q = StringFind(s, "\"", p + 1);
      if(q < 0) return false;
      string key = StringSubstr(s, p + 1, q - p - 1);
      int colon = SkipWs(s, q + 1);
      if(colon >= n || StringGetCharacter(s, colon) != ':') return false;
      double v = 0.0;
      int e = 0;
      if(!ReadNumber(s, colon + 1, v, e)) return false;
      int after = SkipWs(s, e);
      if(after >= n) return false;
      ushort nc = StringGetCharacter(s, after);
      if(nc != ',' && nc != '}') return false;
      int k = ArraySize(syms);
      ArrayResize(syms, k + 1);
      ArrayResize(fracs, k + 1);
      syms[k] = key;
      fracs[k] = v;
      p = after;
     }
   return closed && ArraySize(syms) > 0;
  }

int Digits2(const string s, const int at) { return (int)StringToInteger(StringSubstr(s, at, 2)); }

// "2026-12-18T15:00:05Z" (optionally ".fff" before Z, or "+00:00") -> datetime (UTC). 0 = not understood.
datetime ParseIsoUtc(const string g)
  {
   int n = StringLen(g);
   if(n < 20) return 0;
   if(StringGetCharacter(g, 4) != '-' || StringGetCharacter(g, 7) != '-' || StringGetCharacter(g, 10) != 'T' ||
      StringGetCharacter(g, 13) != ':' || StringGetCharacter(g, 16) != ':') return 0;
   for(int i = 0; i < 19; i++)
      if(i != 4 && i != 7 && i != 10 && i != 13 && i != 16 && !IsDigit(StringGetCharacter(g, i))) return 0;
   string tz = StringSubstr(g, 19);
   if(StringGetCharacter(tz, 0) == '.')
     {
      int k = 1;
      while(k < StringLen(tz) && IsDigit(StringGetCharacter(tz, k))) k++;
      tz = StringSubstr(tz, k);
     }
   if(tz != "Z" && tz != "+00:00") return 0;     // only UTC stamps are accepted
   MqlDateTime t;
   ZeroMemory(t);
   t.year = (int)StringToInteger(StringSubstr(g, 0, 4));
   t.mon  = Digits2(g, 5);
   t.day  = Digits2(g, 8);
   t.hour = Digits2(g, 11);
   t.min  = Digits2(g, 14);
   t.sec  = Digits2(g, 17);
   if(t.year < 2020 || t.mon < 1 || t.mon > 12 || t.day < 1 || t.day > 31 || t.hour > 23 || t.min > 59 || t.sec > 59)
      return 0;
   return StructToTime(t);
  }

//------------------------------------------------------------------ volumes and positions
int StepDigits(const double step)
  {
   if(step <= 0) return 2;
   return (int)MathMax(0.0, MathCeil(-MathLog10(step) - 1e-9));
  }

// signed raw volume -> signed volume on the symbol's step, toward zero; 0 below min; capped at max
double RoundVol(const string sym, const double raw)
  {
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   double vmax = SymbolInfoDouble(sym, SYMBOL_VOLUME_MAX);
   if(step <= 0) step = 0.01;
   double v = MathFloor(MathAbs(raw) / step + 1e-9) * step;
   if(v < vmin - 1e-12) v = 0;
   if(vmax > 0 && v > vmax) v = MathFloor(vmax / step + 1e-9) * step;
   v = NormalizeDouble(v, StepDigits(step));
   return raw < 0 ? -v : v;
  }

// net volume of this EA's positions on sym (buy +, sell -); hasBuy / hasSell tell if both sides are open
double NetVolume(const string sym, bool &hasBuy, bool &hasSell)
  {
   double net = 0;
   hasBuy = false; hasSell = false;
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != sym || PositionGetInteger(POSITION_MAGIC) != Magic) continue;
      double v = PositionGetDouble(POSITION_VOLUME);
      if(PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY) { net += v; hasBuy = true; }
      else { net -= v; hasSell = true; }
     }
   return net;
  }

bool CloseMine(const string sym, const string why)
  {
   bool ok = true;
   int dg = StepDigits(SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP));
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != sym || PositionGetInteger(POSITION_MAGIC) != Magic) continue;
      double v = PositionGetDouble(POSITION_VOLUME);
      Print("  ", sym, ": close #", ticket, " ", DoubleToString(v, dg), " (", why, ")", DryRun ? " [DRY RUN]" : "");
      if(DryRun) continue;
      trade.SetTypeFillingBySymbol(sym);
      if(!trade.PositionClose(ticket)) { ok = false; Print("  close FAILED retcode ", trade.ResultRetcode(), " ", trade.ResultRetcodeDescription()); }
     }
   return ok;
  }

// Hedging accounts only (CTrade::PositionClosePartial refuses netting accounts; ApplyOne handles those).
bool ReduceMine(const string sym, double reduce)
  {
   bool ok = true;
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   if(step <= 0) step = 0.01;
   int dg = StepDigits(step);
   for(int i = PositionsTotal() - 1; i >= 0 && reduce > step / 2; i--)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(PositionGetString(POSITION_SYMBOL) != sym || PositionGetInteger(POSITION_MAGIC) != Magic) continue;
      double pv = PositionGetDouble(POSITION_VOLUME);
      double v = NormalizeDouble(MathMin(pv, reduce), dg);
      bool full = v >= pv - step / 2;
      if(!full && v < vmin - 1e-12)
        {
         Print("  ", sym, ": remaining reduce ", DoubleToString(v, dg), " below SYMBOL_VOLUME_MIN, left as is");
         break;
        }
      Print("  ", sym, full ? ": close #" : ": partial close #", ticket, " ", DoubleToString(v, dg), DryRun ? " [DRY RUN]" : "");
      reduce -= v;
      if(DryRun) continue;
      trade.SetTypeFillingBySymbol(sym);
      bool r = full ? trade.PositionClose(ticket) : trade.PositionClosePartial(ticket, v);
      if(!r) { ok = false; Print("  partial close FAILED retcode ", trade.ResultRetcode(), " ", trade.ResultRetcodeDescription()); }
     }
   return ok;
  }

bool Open(const string sym, const double signedVol)
  {
   if(signedVol == 0) return true;
   double v = MathAbs(signedVol);
   Print("  ", sym, ": ", signedVol > 0 ? "BUY " : "SELL ", DoubleToString(v, StepDigits(SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP))),
         DryRun ? " [DRY RUN]" : "");
   if(DryRun) return true;
   trade.SetTypeFillingBySymbol(sym);
   bool ok = signedVol > 0 ? trade.Buy(v, sym, 0, 0, 0, "ftmo_mirror") : trade.Sell(v, sym, 0, 0, 0, "ftmo_mirror");
   uint rc = trade.ResultRetcode();
   if(!ok || (rc != TRADE_RETCODE_DONE && rc != TRADE_RETCODE_PLACED))
     {
      Print("  open FAILED retcode ", rc, " ", trade.ResultRetcodeDescription());
      return false;
     }
   return true;
  }

// Move this EA's position on sym to the target fraction. Returns false if an order failed (retried next poll).
bool ApplyOne(const string sym, const double frac, const double equity)
  {
   if(!SymbolSelect(sym, true)) { Print(sym, ": symbol not found on this server, skipped"); return true; }
   if(SymbolInfoInteger(sym, SYMBOL_TRADE_MODE) == SYMBOL_TRADE_MODE_DISABLED)
     { Print(sym, ": trading disabled for this symbol, skipped"); return true; }
   if(SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT) != AccountInfoString(ACCOUNT_CURRENCY))
     {
      Print(sym, ": profit currency ", SymbolInfoString(sym, SYMBOL_CURRENCY_PROFIT), " != account currency ",
            AccountInfoString(ACCOUNT_CURRENCY), ", sizing would be wrong, skipped");
      return true;
     }
   double bid = SymbolInfoDouble(sym, SYMBOL_BID), ask = SymbolInfoDouble(sym, SYMBOL_ASK);
   double price = (bid + ask) / 2.0;
   double cs = SymbolInfoDouble(sym, SYMBOL_TRADE_CONTRACT_SIZE);
   double step = SymbolInfoDouble(sym, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(sym, SYMBOL_VOLUME_MIN);
   if(step <= 0) step = 0.01;
   int dg = StepDigits(step);
   bool hasBuy, hasSell;
   double cur = NormalizeDouble(NetVolume(sym, hasBuy, hasSell), dg);
   if(bid <= 0 || ask <= 0 || cs <= 0) { Print(sym, ": no price or contract size, skipped"); return false; }
   double target = frac == 0 ? 0.0 : RoundVol(sym, equity * SizeL * frac / (price * cs));
   double delta = NormalizeDouble(target - cur, dg);
   string head = sym + ": frac " + DoubleToString(frac, 4) + " x L " + DoubleToString(SizeL, 1) + " -> target " +
                 DoubleToString(target, dg) + " lots (price " + DoubleToString(price, 2) + ", contract " +
                 DoubleToString(cs, 2) + "), current " + DoubleToString(cur, dg);
   if(hasBuy && hasSell)
     {
      Print(head, ": both sides open, closing all and reopening the target");
      if(!CloseMine(sym, "both sides")) return false;   // never add to a book that may still hold both sides
      return Open(sym, target);
     }
   if(MathAbs(delta) < step / 2) { Print(head, ": no change"); return true; }
   if(frac != 0 && target == 0 && cur == 0) { Print(head, ": target below SYMBOL_VOLUME_MIN, nothing to do"); return true; }
   bool sameSide = cur != 0 && target != 0 && (cur > 0) == (target > 0);
   if(sameSide && MathAbs(delta) * price * cs < NoTradeBand * equity)
     {
      Print(head, ": change ", DoubleToString(MathAbs(delta) * price * cs, 0), " inside the no-trade band, skipped");
      return true;
     }
   if(cur == 0) { Print(head, ": entry"); return Open(sym, target); }
   if(!sameSide)
     {
      Print(head, target == 0 ? ": exit" : ": flip");
      bool ok = CloseMine(sym, target == 0 ? "exit" : "flip");
      if(!ok) return false;              // never open the other side while the old one may still be there
      return Open(sym, target);
     }
   if(MathAbs(delta) < vmin - 1e-12)
     {
      Print(head, ": change ", DoubleToString(delta, dg), " below SYMBOL_VOLUME_MIN, skipped");
      return true;
     }
   if(MathAbs(target) > MathAbs(cur)) { Print(head, ": increase"); return Open(sym, delta); }
   if(!gHedging) { Print(head, ": reduce (netting: opposite deal)"); return Open(sym, delta); }
   Print(head, ": reduce");
   return ReduceMine(sym, MathAbs(delta));
  }

//------------------------------------------------------------------ main loop
void Poll()
  {
   if(!EnsureReady()) return;
   if(Guards(true)) return;
   char post[], result[];
   string respHeaders;
   ResetLastError();
   int status = WebRequest("GET", TargetsURL, "", 10000, post, result, respHeaders);
   if(status == -1)
     {
      int err = GetLastError();
      Print("WebRequest failed, error ", err, err == 4014 ? " (add https://raw.githubusercontent.com in Tools > Options > Expert Advisors > Allow WebRequest)" : "");
      return;
     }
   if(status != 200) { Print("Targets download HTTP ", status, ", no trades"); return; }
   string body = CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
   double seqD = 0.0;
   string generated = "";
   string syms[];
   double fracs[];
   if(!JsonNumber(body, "seq", seqD) || !JsonString(body, "generated", generated) || !ParseTargets(body, syms, fracs))
     {
      Print("Targets file could not be parsed, no trades");
      return;
     }
   if(seqD < 0 || seqD != MathFloor(seqD)) { Print("Targets seq ", seqD, " is not a whole number, no trades"); return; }
   long seq = (long)seqD;
   datetime gen = ParseIsoUtc(generated);
   long ageMin = (long)(TimeGMT() - gen) / 60;
   if(gen <= 0 || ageMin > MaxAgeMinutes || ageMin < -10)
     {
      Print("Targets seq ", seq, " generated ", generated, " are ", ageMin, " min old (max ", MaxAgeMinutes,
            ", or unreadable / in the future): stale, no trades");
      return;
     }
   if(seq < lastSeq) { Print("Targets seq ", seq, " older than applied seq ", lastSeq, " (cached copy), ignored"); return; }
   if(seq == lastSeq && lastApplyOk) { Print("Targets seq ", seq, " already applied, nothing to do"); return; }
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   Print("Applying targets seq ", seq, " generated ", generated, " (", ageMin, " min old), equity ", DoubleToString(equity, 2),
         DryRun ? " [DRY RUN]" : "");
   bool ok = true;
   for(int i = 0; i < ArraySize(syms); i++)
      if(!ApplyOne(syms[i], fracs[i], equity)) ok = false;
   lastSeq = seq;
   GVSet("seq", (double)seq);
   lastGenerated = generated;
   lastApplyOk = ok;
   if(!ok) Print("Some orders failed; the same targets will be retried at the next poll");
  }
//+------------------------------------------------------------------+

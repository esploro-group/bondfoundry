import BondDayCount.Thirty360

namespace BondDayCount

private def ymd (y : Int) (m d : Nat) : YMD := ⟨y, m, d⟩

/-
The five pinned cases are already used by the Python test suite:
packages/bondfoundry_engine/tests/unit/test_engines.py,
`test_30_360_month_end_rules`.

The test comments cite the 2006 ISDA Definitions §4.16(f)/(g) and
<https://www.isda.org/2008/12/22/30-360-day-count-conventions/>.
Each pair below repeats the source recorded in `day_count_cases.json` so this
file remains self-explanatory when read on its own.
-/

-- Source: 2006 ISDA Definitions §4.16(f)/(g);
-- BondFoundry test_engines.py
example : thirty360 (ymd 2007 1 15) (ymd 2007 3 31) = 76 := by decide
example : thirty360E (ymd 2007 1 15) (ymd 2007 3 31) = 75 := by decide

-- Source: ISDA 30/360 example spreadsheet, Comparison sheet row 17;
-- BondFoundry test_engines.py
example : thirty360 (ymd 2007 2 28) (ymd 2007 3 31) = 33 := by decide
example : thirty360E (ymd 2007 2 28) (ymd 2007 3 31) = 32 := by decide

-- Source: 2006 ISDA Definitions §4.16(f)/(g);
-- BondFoundry test_engines.py
example : thirty360 (ymd 2007 1 31) (ymd 2007 3 31) = 60 := by decide
example : thirty360E (ymd 2007 1 31) (ymd 2007 3 31) = 60 := by decide

-- Source: 2006 ISDA Definitions §4.16(f): D1=30 causes D2=30;
-- BondFoundry test_engines.py
example : thirty360 (ymd 2007 3 30) (ymd 2007 3 31) = 0 := by decide
example : thirty360E (ymd 2007 3 30) (ymd 2007 3 31) = 0 := by decide

-- Source: ISDA 30/360 example spreadsheet, Comparison sheet row 18;
-- BondFoundry test_engines.py
example : thirty360 (ymd 2006 8 31) (ymd 2007 2 28) = 178 := by decide
example : thirty360E (ymd 2006 8 31) (ymd 2007 2 28) = 178 := by decide

/-
End-of-February note: the current Python transcription has no special
last-day-of-February rule. A rule that treats a February start as day 30
could change the 2007-02-28 → 2007-03-31 count from the pinned 33/32 values;
this file deliberately proves current behavior rather than choosing a market
convention. See issue #11 for the practitioner-rule decision.
-/

end BondDayCount

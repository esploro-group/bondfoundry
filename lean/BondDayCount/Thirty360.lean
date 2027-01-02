/-
  30/360 and 30E/360 day counts, transcribed from
  packages/bondfoundry_engine/src/bondfoundry/engines/cashflow.py.

  This model intentionally omits an end-of-February adjustment, matching the
  Python implementation pinned by issue #120.
-/

namespace BondDayCount

structure YMD where
  y : Int
  m : Nat
  d : Nat
  deriving DecidableEq, Repr

structure Valid (x : YMD) : Prop where
  m_lo : 1 ≤ x.m
  m_hi : x.m ≤ 12
  d_lo : 1 ≤ x.d
  d_hi : x.d ≤ 31

/-- Lexicographic order on year, month and day. -/
def YMD.le (s e : YMD) : Prop :=
  s.y < e.y ∨
  (s.y = e.y ∧
    (s.m < e.m ∨
      (s.m = e.m ∧ s.d ≤ e.d)))

instance : LE YMD := ⟨YMD.le⟩

/-- Python: `d1 = min(start_date.day, 30)`. -/
def startDay (s : YMD) : Nat :=
  min s.d 30

/--
Python (30/360 branch):
`d2 = min(end_date.day, 30) if d1 == 30 else end_date.day`
-/
def endDay360 (s e : YMD) : Nat :=
  if startDay s = 30 then min e.d 30 else e.d

/-- Python (30E/360 branch): `d2 = min(end_date.day, 30)`. -/
def endDayE (e : YMD) : Nat :=
  min e.d 30

/-- 30/360 day count. -/
def thirty360 (s e : YMD) : Int :=
  360 * (e.y - s.y)
  + 30 * (e.m - s.m)
  + ((endDay360 s e : Int) - (startDay s : Int))

/-- 30E/360 day count. -/
def thirty360E (s e : YMD) : Int :=
  360 * (e.y - s.y)
  + 30 * (e.m - s.m)
  + ((endDayE e : Int) - (startDay s : Int))

private theorem startDay_bounds (s : YMD) (hs : Valid s) :
    1 ≤ startDay s ∧ startDay s ≤ 30 := by
  unfold startDay
  constructor
  · exact Nat.le_min.mpr ⟨hs.d_lo, by omega⟩
  · exact Nat.min_le_right _ _

private theorem endDay360_bounds (s e : YMD) (hs : Valid s) (he : Valid e) :
    1 ≤ endDay360 s e ∧ endDay360 s e ≤ 31 := by
  unfold endDay360
  split
  · constructor
    · exact Nat.le_min.mpr ⟨he.d_lo, by omega⟩
    · exact Nat.le_trans (Nat.min_le_right _ _) (by omega)
  · exact ⟨he.d_lo, he.d_hi⟩

private theorem endDayE_bounds (e : YMD) (he : Valid e) :
    1 ≤ endDayE e ∧ endDayE e ≤ 30 := by
  unfold endDayE
  constructor
  · exact Nat.le_min.mpr ⟨he.d_lo, by omega⟩
  · exact Nat.min_le_right _ _

private theorem day360_diff_lower_bound (s e : YMD) (hs : Valid s) (he : Valid e) :
    -29 ≤ (endDay360 s e : Int) - (startDay s : Int) := by
  have h1 := startDay_bounds s hs
  have h2 := endDay360_bounds s e hs he
  omega

private theorem dayE_diff_lower_bound (s e : YMD) (hs : Valid s) (he : Valid e) :
    -29 ≤ (endDayE e : Int) - (startDay s : Int) := by
  have h1 := startDay_bounds s hs
  have h2 := endDayE_bounds e he
  omega

private theorem same_year_month_day_order_360
    (s e : YMD) (hs : Valid s) (he : Valid e)
    (hy : s.y = e.y) (hm : s.m = e.m) (hd : s.d ≤ e.d) :
    startDay s ≤ endDay360 s e := by
  unfold endDay360
  unfold startDay
  have hcond : (min s.d 30 = 30) ↔ 30 ≤ s.d := by
    constructor <;> intro h <;> simp [Nat.min_def] at h ⊢ <;> omega
  by_cases h30 : 30 ≤ s.d
  · rw [if_pos (hcond.mpr h30)]
    have hed : 30 ≤ e.d := by omega
    have hsmin : min s.d 30 = 30 := by simp [Nat.min_def, h30]
    have hemin : min e.d 30 = 30 := by simp [Nat.min_def, hed]
    rw [hsmin, hemin]
    omega
  · have hsd_lt : s.d < 30 := by omega
    have hnot : ¬ min s.d 30 = 30 := by
      intro h
      exact h30 (hcond.mp h)
    rw [if_neg hnot]
    have hsmin : min s.d 30 = s.d := by
      simp [Nat.min_def, Nat.le_of_lt hsd_lt]
    rw [hsmin]
    exact hd

private theorem same_year_month_day_order_E
    (s e : YMD) (hs : Valid s) (he : Valid e)
    (hy : s.y = e.y) (hm : s.m = e.m) (hd : s.d ≤ e.d) :
    startDay s ≤ endDayE e := by
  unfold startDay endDayE
  by_cases hsd : s.d ≤ 30 <;> by_cases hed : e.d ≤ 30 <;>
    simp [Nat.min_def, hsd, hed] <;> omega

theorem thirty360_nonneg (s e : YMD) (hs : Valid s) (he : Valid e)
    (h : s.le e) : 0 ≤ thirty360 s e := by
  rcases hs with ⟨hsm_lo, hsm_hi, hsd_lo, hsd_hi⟩
  rcases he with ⟨hem_lo, hem_hi, hed_lo, hed_hi⟩
  have hday := day360_diff_lower_bound s e
    ⟨hsm_lo, hsm_hi, hsd_lo, hsd_hi⟩
    ⟨hem_lo, hem_hi, hed_lo, hed_hi⟩
  unfold thirty360
  rcases h with hy | ⟨hy, hm | ⟨hm, hd⟩⟩
  · omega
  · omega
  · have hday_order := same_year_month_day_order_360 s e
      ⟨hsm_lo, hsm_hi, hsd_lo, hsd_hi⟩
      ⟨hem_lo, hem_hi, hed_lo, hed_hi⟩ hy hm hd
    omega

theorem thirty360E_nonneg (s e : YMD) (hs : Valid s) (he : Valid e)
    (h : s.le e) : 0 ≤ thirty360E s e := by
  rcases hs with ⟨hsm_lo, hsm_hi, hsd_lo, hsd_hi⟩
  rcases he with ⟨hem_lo, hem_hi, hed_lo, hed_hi⟩
  have hday := dayE_diff_lower_bound s e
    ⟨hsm_lo, hsm_hi, hsd_lo, hsd_hi⟩
    ⟨hem_lo, hem_hi, hed_lo, hed_hi⟩
  unfold thirty360E
  rcases h with hy | ⟨hy, hm | ⟨hm, hd⟩⟩
  · omega
  · omega
  · have hday_order := same_year_month_day_order_E s e
      ⟨hsm_lo, hsm_hi, hsd_lo, hsd_hi⟩
      ⟨hem_lo, hem_hi, hed_lo, hed_hi⟩ hy hm hd
    omega

theorem thirty360_whole_months (s e : YMD) (hs : Valid s) (he : Valid e)
    (hday : s.d = e.d) (hle30 : s.d ≤ 30) :
    thirty360 s e =
      360 * (e.y - s.y) + 30 * (e.m - s.m) := by
  have hed : e.d = s.d := hday.symm
  unfold thirty360 endDay360 startDay
  by_cases h30 : s.d = 30
  · have he30 : e.d = 30 := by omega
    have hmin_s : min s.d 30 = 30 := by simp [h30]
    have hmin_e : min e.d 30 = 30 := by simp [he30]
    rw [if_pos hmin_s, hmin_s, hmin_e]
    omega
  · have hlt : s.d < 30 := by omega
    have hmin_s : min s.d 30 = s.d := by simp [Nat.min_def, Nat.le_of_lt hlt]
    have hcond : ¬ min s.d 30 = 30 := by omega
    rw [if_neg hcond, hmin_s, hed]
    omega

theorem thirty360E_whole_months (s e : YMD) (hs : Valid s) (he : Valid e)
    (hday : s.d = e.d) (hle30 : s.d ≤ 30) :
    thirty360E s e =
      360 * (e.y - s.y) + 30 * (e.m - s.m) := by
  have hed : e.d = s.d := hday.symm
  unfold thirty360E endDayE startDay
  rw [hed]
  have hmin : min s.d 30 = min s.d 30 := rfl
  omega

private theorem end360_eq_E_of_not_different
    (s e : YMD) (hs : Valid s) (he : Valid e)
    (h : ¬(s.d < 30 ∧ e.d = 31)) :
    endDay360 s e = endDayE e := by
  unfold endDay360 endDayE startDay
  by_cases h30 : min s.d 30 = 30
  · rw [if_pos h30]
  · rw [if_neg h30]
    have hsd_lt : s.d < 30 := by
      by_cases hlt : s.d < 30
      · exact hlt
      · have hge : 30 ≤ s.d := by omega
        have hm : min s.d 30 = 30 := by simp [Nat.min_def, hge]
        exact False.elim (h30 hm)
    have hed_ne31 : e.d ≠ 31 := by
      intro hed31
      exact h ⟨hsd_lt, hed31⟩
    have hed_le30 : e.d ≤ 30 := by
      have := he.d_hi
      omega
    have hmin_e : min e.d 30 = e.d := by
      simp [Nat.min_def, hed_le30]
    rw [hmin_e]

theorem variants_differ_iff (s e : YMD) (hs : Valid s) (he : Valid e) :
    thirty360 s e ≠ thirty360E s e ↔ s.d < 30 ∧ e.d = 31 := by
  constructor
  · intro hne
    by_cases hdiff : s.d < 30 ∧ e.d = 31
    · exact hdiff
    · have hend : endDay360 s e = endDayE e :=
        end360_eq_E_of_not_different s e hs he hdiff
      have hcount : thirty360 s e = thirty360E s e := by
        unfold thirty360 thirty360E
        rw [hend]
      exact False.elim (hne hcount)
  · rintro ⟨hsd_lt, hed31⟩
    have hmin_s : min s.d 30 = s.d := by
      simp [Nat.min_def, Nat.le_of_lt hsd_lt]
    have hcond : ¬ startDay s = 30 := by
      unfold startDay
      rw [hmin_s]
      omega
    have hend360 : endDay360 s e = e.d := by
      unfold endDay360
      rw [if_neg hcond]
    have hendE : endDayE e = 30 := by
      unfold endDayE
      rw [hed31]
      decide
    unfold thirty360 thirty360E startDay
    rw [hend360, hendE, hmin_s, hed31]
    omega

private theorem endDay360_same (s : YMD) (hs : Valid s) :
    endDay360 s s = startDay s := by
  unfold endDay360 startDay
  by_cases h30 : min s.d 30 = 30
  · rw [if_pos h30, h30]
  · rw [if_neg h30]
    have hlt : s.d < 30 := by
      by_cases h : s.d < 30
      · exact h
      · have hge : 30 ≤ s.d := by omega
        have hm : min s.d 30 = 30 := by simp [Nat.min_def, hge]
        exact False.elim (h30 hm)
    have hm : min s.d 30 = s.d := by
      simp [Nat.min_def, Nat.le_of_lt hlt]
    rw [hm]

theorem thirty360_same_date_zero (s : YMD) (hs : Valid s) :
    thirty360 s s = 0 := by
  have hend := endDay360_same s hs
  unfold thirty360
  rw [hend]
  omega

theorem thirty360E_same_date_zero (s : YMD) (hs : Valid s) :
    thirty360E s s = 0 := by
  unfold thirty360E endDayE startDay
  have hmin : min s.d 30 = min s.d 30 := rfl
  omega

end BondDayCount

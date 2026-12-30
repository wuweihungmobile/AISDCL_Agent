# ADR-XPLAT-019：測試行數帳退役，改由合入工具自動記帳

- **狀態**：Accepted（2026-12-30，主控核准；OI-20261207-005）
- **回到**：ADR-XPLAT-002 §4.3 的原裁決（護欄層行數只報表、不設上限，否決零餘裕棘輪）。
- **取代**：ADR-XPLAT-002 §8 第 15 項的逐批重釘；ADR-XPLAT-012 條文五與七；ADR-XPLAT-013 條文三與四中與
  行數帳、分桶棘輪有關的部分。

## 1. 脈絡

`tools/tests/*.py` 的逐檔行數凍結表與重釘日誌，任何測試行數變動都要人工改九個地方。查證結果
（R213 起的提交、缺陷帳本含歸檔、207 份合入全套紀錄）：

- 30 天 156 筆提交動到鎖檔，其中 57 筆純記帳。
- 成長上限 515 行，實際累加到 107,151；連三輪只長不縮的那一款，輪號停在 R214 之後已不會響。
- 沒有一次抓到壞事；2026-12-24 一批少了 126 支測試，帳上只是一列「+2904」。

## 2. 決定

1. 行數帳整組退役：凍結表、重釘日誌、回歸鎖軌、改寫帳、各式淨額上限、兩份文件抄的總數、分桶棘輪。
2. 合入工具（`tools/lib/autopilot/repin.py`、`testdelta.py`）在合入當下比對 main 頂點與候選的實際
   收集結果，以「模組.類別」計支數；同名方法出現在別的類別就抵掉。
3. 有類別變少而該批提交訊息沒有一行 `移除測試：<理由，至少 10 字>` ⇒ `repin_blocked`，逐類點名。
4. 該跟著變的數字全由工具寫：`MIN_TESTS`＝實收數（有交代才往下）、檔數下限、ONBOARDING §7 表①。
   紀錄就是工具自己那筆提交（`git log --grep 合入紀錄`），不另開資料檔。
5. 「長太快」只看分片時間（`test_suite_shard.py` 的每片負載上限；CI 實測分鐘屬後續工作包），不看行數。
6. 留下的兩條：`tools/tests` 子目錄逃逸檢查、AutoClaude 行數基準與現行計價尺版本一致
   （`test_adr_xplat001_c1c2_lock.py::TestSurvivingGuardInvariants`）。
7. 成熟度 M1 第二半改為「最重片實測不超過上限 75%，且沒有沒交代的測試變少」。
8. 寫過重釘步驟的舊 PRD／TCS 與交棒書不逐份改：它們描述的是各階段當時的收尾步驟，以本 ADR 為準。

## 3. 放寬了什麼、為什麼可以

| 不再擋的情形 | 為什麼可以 | 再開的症狀 |
|---|---|---|
| 測試行數變多、沒寫理由列 | 上限早已失效；本機全套中位時間一直在 23 分上下 | 最重片超過上限 75% 而片數加不上去 |
| 同一類別內換掉測試、支數沒少（只記不擋） | 連這也擋，被擋批次多一倍，多半只是改名 | 事後發現某個保護是被換掉弄丟的 |
| 刪掉一支、別的不相干類別剛好新增同名方法（互相抵銷） | 抵銷是為了讓搬檔不必交代；一萬多支裡只有 198 支方法名與別的類別重複，且同名那支要剛好在同一批新增 | 事後發現某支測試是這樣不見的 |
| 測試名還在、斷言被掏空 | 舊帳也看不到；靠獨立 QA 的突變測試 | QA 一個月內抓到兩支空殼測試 |
| 直接提交在 main 的「刪一支補一支」 | 30 天只有 8／615 筆不經合入工具；淨變少仍會紅 | 這種提交超過 5% |
| 守文件的鎖變多 | 舊鎖量到的是說明文字怎麼寫 | 一個月三次以上 CI 紅是這類鎖造成 |
| 舊帳被改寫 | git 歷史就是憑據，main 只快轉 | main 被強制改寫 |

## 4. 舊表在哪

不搬進歷史檔。退役前的鎖檔：`git show 407e756a:tools/tests/test_adr_xplat001_c1c2_lock.py`。

## 退役名冊

下表是隨本 ADR 移除的符號與檔案。歷史文件仍可指名它們（文件新鮮度的幽靈符號／路徑鎖讀本表放行，
`test_doc_loc_baseline_freshness_r60.py`）；刪掉任何一列，仍有人指名的那一筆就會轉紅。

| 名稱 | 原住處 |
|---|---|
| `tools/lib/guard_bucket_policy.py` | 檔案 |
| `tools/probe/guard_layer_bucket_census.py` | 檔案 |
| `_GUARD_FILE_PATTERN` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `guard_files_in_worktree` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_GUARD_LINE_PATTERN` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_TRANSIENT_PREFIX` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_GUARD_LINE_STALE_SLACK` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_GUARD_LINES` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_GUARD_LINES_REPIN_LOG` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_NET_DELTA_ACCOUNTING_SINCE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_NET_CAP_SCHEDULE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_ROUND_CAP_SINCE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_ROUND_NET_CAP` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_REPIN_NET_CAP_SCHEDULE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_REPIN_ROUND_CAP_SINCE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_REPIN_ROUND_NET_CAP` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_REPIN_MAX_CONSECUTIVE_RISING_ROUNDS` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_APPROVED_ROUND_OVERAGE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_APPROVED_ROUND_OVERAGE_MAX_ENTRIES` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_APPROVED_ROUND_OVERAGE_MIN_REASON_LEN` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REGRESSION_LANE_LOG` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REGRESSION_LANE_SINCE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_REGRESSION_LANE_SINCE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REGRESSION_LANE_ROUND_CAP` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_REGRESSION_LANE_ROUND_CAP` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REGRESSION_LANE_APPROVED_OVERAGE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REGRESSION_LANE_APPROVED_OVERAGE_MAX_ENTRIES` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REGRESSION_LANE_APPROVED_OVERAGE_MIN_REASON_LEN` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_LANE_FULL_FUNCTIONAL_TOKEN` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_regression_lane_cap_basis` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `net_cap_for_round` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `net_cap_schedule_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_NET_CAP_DUE_ROUND` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_NET_CAP_DUE_TARGET` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_DUE_ROUND_MAX_LOOKAHEAD` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_REPIN_DUE_ROUND_MAX_LOOKAHEAD` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_NET_SUBTRACTION_DUE_ROUND` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_DELETION_CLAIM_RE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_NOT_NET_SUBTRACTION_TOKEN` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_PER_FILE_LIST_RE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_GUARD_TOTAL_DOC_MARK` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_GUARD_TOTAL_MARK_RE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_GUARD_TOTAL_TRIPLE_RE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `guard_total_triple` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_GUARD_TOTAL_DOC_MIN_SITES` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_GUARD_TOTAL_DOC_GLOBS` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_HANDOFF_ROUND_RE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_HANDOFF_RECONCILE_SINCE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_GUARD_LINE_DRIFT_TOLERANCE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_LOG_FROZEN_PREFIX_LEN` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_LOG_MAX_UNFROZEN_TAIL` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_LOG_HISTORY_SHA256` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `repin_log_history_digest` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_PREFIX_REWRITE_LEDGER` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_PREFIX_REWRITE_LAUNCH_SHA` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_def_id_exists_in_ledger` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `frozen_prefix_rewrite_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `repin_round_nets` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `repin_growth_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `repin_cost_ratchet_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `regression_lane_round_nets` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `lane_split_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `repin_log_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `doc_guard_total_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `handoff_guard_total_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `guard_total_docs_in_worktree` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `guard_baseline_gaps` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `guard_lines_in_worktree` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `glc_growth_problem` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `guard_line_drift` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `guard_line_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `TestGuardLayerRatchet` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `TestApprovedRoundOverageIsScoped` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_DISPATCHED_FLAGS` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_SELF_INVOCATION_RE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `self_invocation_flag_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_PRICING_CHANGE_EXEMPT_ROUND` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_PRICING_CHANGE_EXEMPT_ROUND` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_PHASE2_OUTCOMES` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_PHASE2_REVIEW_WINDOW` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_PHASE2_REVIEW_WINDOW` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_PHASE2_MAX_CONSECUTIVE_DEFERRALS` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_FROZEN_PHASE2_MAX_CONSECUTIVE_DEFERRALS` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_PHASE2_REVIEW_LOG` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_PHASE2_DUE_ROUND` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `live_repin_round` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `pricing_exemption_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `phase2_review_problems` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_loc_pricing_facts` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_current_policy_version` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `TestPricingChangeExemptionExpiresOnItsOwn` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `TestPhase2FiveRoundDeadlineIsMechanical` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `guard_line_composition` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `repin_prefix_len_after_append` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_print_guard_lines` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `TestRegressionLaneSplit` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `TestObservationColumnsAreDisplayOnly` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `TestRepinCommandIsReal` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_REASON_CAP_SINCE` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `_REPIN_REASON_MAX_CHARS` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `TestRepinReasonStaysAnIndexNotAReport` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `TestGuardBucketRatchet` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_worktree_enumerator_is_not_vacuous` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_counted_surface_is_the_root_gate_pattern` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_line_ratchet_took_over_and_has_teeth` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_net_zero_swap_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_drift_criterion_does_not_fire_on_a_matching_table` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_repin_command_shows_the_drift_even_at_net_zero` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_repin_log_accounts_for_the_frozen_table` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_repinning_without_logging_a_reason_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_positive_repin_without_a_deletion_account_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_real_repin_log_stays_inside_the_cost_envelope` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_third_consecutive_rising_round_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_round_that_exceeds_the_net_cap_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_effective_round_anchor_is_the_widest_escape_hatch` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_cost_constants_can_only_be_tightened` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_net_cap_schedule_can_only_grow_tighter_and_never_be_rewritten` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_net_cap_carries_a_due_date_that_turns_red_on_its_own` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_due_round_itself_cannot_be_postponed` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_docs_cite_the_live_guard_total` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_stale_total_in_the_real_docs_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_broken_arithmetic_in_the_real_docs_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_removing_the_marker_is_red_and_history_rounds_do_not_count` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_extended_doc_surface_covers_the_handoff_without_false_reds` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_round_handoff_reconciles_its_guard_triplet` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_wrong_triplet_in_the_real_handoff_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_handoff_criterion_is_deliberately_not_retroactive` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_marked_line_without_the_triple_is_red_and_the_judgment_is_not_always_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_two_marks_in_one_file_are_still_one_site` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_criterion_is_deliberately_not_retroactive` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_every_per_file_list_named_by_a_real_row_exists_on_disk` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_collapsing_the_whole_history_into_one_row_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_editing_an_existing_row_in_place_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_coordinated_rewrite_defeats_the_digest_alone` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_frozen_prefix_rewrite_ledger_chains_and_validates_def_ids` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_appending_one_row_keeps_the_history_digest_stable` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_letting_the_unfrozen_tail_grow_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_frozen_prefix_covers_every_row_this_round` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_miscomputed_net_or_a_broken_chain_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_an_empty_or_unreasoned_log_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_correct_repin_is_green` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_two_surfaces_have_no_coverage_gap` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_gap_detector_is_not_vacuous` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_an_override_suppresses_only_the_named_round` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_override_requires_an_exact_delta_match` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_short_reason_does_not_count_as_approval` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_override_also_breaks_the_rising_streak` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_registry_stays_a_one_time_exception` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_removing_the_live_entry_reproduces_the_original_deadlock` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_exemption_is_green_only_inside_its_own_round` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_next_round_cannot_reuse_the_exemption` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_repinning_the_baseline_is_a_real_exit` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_postponing_the_exemption_round_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_an_unmeasurable_surface_fails_loud` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_live_log_is_green_and_the_due_round_is_derived` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_running_past_the_due_round_without_a_decision_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_appending_a_decision_rearms_the_window` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_two_consecutive_deferrals_are_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_two_cost_constants_only_shrink` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_malformed_row_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_non_increasing_round_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_real_tables_pass_the_split_guard` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_1_empty_table_past_since_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_1_green_before_since` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_2_unreported_lane_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_2_green_with_full_functional_marker` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_2_green_with_lane_entry` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_3_lane_exceeding_parent_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_3_green_when_lane_equals_parent` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_3_negative_main_round_skips_the_subset_bound` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_4_lane_over_cap_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_4_green_when_pinned_to_the_cap` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_4_approved_overage_is_the_named_escape` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_5_since_decreased_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_5_since_increased_or_same_is_green` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_5_cap_increased_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_5_cap_decreased_or_same_is_green` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_6_pre_since_lane_declaration_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_clause_6_green_at_or_after_since` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_split_does_not_widen_the_functional_lane` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_split_cannot_be_used_by_its_own_landing_round` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_regression_lane_cap_is_taken_from_measurement_not_invention` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_adversarial_probe_functional_code_written_as_test_method_is_not_a_free_pass` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_adversarial_probe_round_and_lane_split_combo_is_caught` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_adversarial_probe_exec_docstring_arbitrage_is_a_known_gap` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_composition_reports_plausible_numbers_for_this_file` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_print_guard_lines_includes_the_observation_line` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_printed_prefix_len_matches_the_value_the_lock_demands_on_clean_head` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_observation_line_does_not_gate_anything` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_every_flag_this_file_tells_you_to_run_is_dispatched` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_flag_scanner_is_not_vacuous` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_a_dead_command_in_a_red_message_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_an_undocumented_dispatched_flag_is_red` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_another_tools_flag_is_not_this_locks_business` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_repin_command_emits_a_pastable_table` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_new_rows_are_bounded_and_point_at_the_findings_doc` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_cap_only_binds_forward_and_grandfathers_the_frozen_prefix` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_transient_modules_of_parallel_tests_are_not_read` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_shrink_only_buckets_did_not_grow` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_ratchet_actually_bites_when_a_prose_bucket_grows` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_classifier_discriminates_prose_growth_from_code_growth` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_growth_allowed_buckets_are_the_code_guarding_ones` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `test_the_probe_default_grain_equals_the_ratchet_basis` | `tools/tests/test_adr_xplat001_c1c2_lock.py` |
| `GUARD_SURFACE_REL` | `tools/lib/guard_bucket_policy.py` |
| `GUARD_LINE_GLOB` | `tools/lib/guard_bucket_policy.py` |
| `WIDE_SURFACE_SPEC` | `tools/lib/guard_bucket_policy.py` |
| `BUCKET_TREES` | `tools/lib/guard_bucket_policy.py` |
| `BUCKET_PRIORITY` | `tools/lib/guard_bucket_policy.py` |
| `GROWTH_ALLOWED_BUCKETS` | `tools/lib/guard_bucket_policy.py` |
| `SHRINK_ONLY_BUCKETS` | `tools/lib/guard_bucket_policy.py` |
| `_TOKEN_RE` | `tools/lib/guard_bucket_policy.py` |
| `Verdict` | `tools/lib/guard_bucket_policy.py` |
| `reference_counts` | `tools/lib/guard_bucket_policy.py` |
| `Chunk` | `tools/lib/guard_bucket_policy.py` |
| `split_chunks` | `tools/lib/guard_bucket_policy.py` |
| `dead_tree_prefixes` | `tools/lib/guard_bucket_policy.py` |
| `classify` | `tools/lib/guard_bucket_policy.py` |
| `CACHE_PARTS` | `tools/lib/guard_bucket_policy.py` |
| `guard_surface_files` | `tools/lib/guard_bucket_policy.py` |
| `classify_units` | `tools/lib/guard_bucket_policy.py` |
| `bucket_lines` | `tools/lib/guard_bucket_policy.py` |
| `measure_shrink_only` | `tools/lib/guard_bucket_policy.py` |
| `_FROZEN_SHRINK_ONLY_BUCKET_LINES` | `tools/lib/guard_bucket_policy.py` |
| `GUARD_BUCKET_RATCHET_BASIS` | `tools/lib/guard_bucket_policy.py` |
| `_GROWTH_BUCKET_SNAPSHOT` | `tools/lib/guard_bucket_policy.py` |
| `BUCKET_STALE_SLACK` | `tools/lib/guard_bucket_policy.py` |
| `bucket_ratchet_problems` | `tools/lib/guard_bucket_policy.py` |
| `_ROOT` | `tools/probe/guard_layer_bucket_census.py` |
| `_lines` | `tools/probe/guard_layer_bucket_census.py` |
| `_wide_files` | `tools/probe/guard_layer_bucket_census.py` |
| `census` | `tools/probe/guard_layer_bucket_census.py` |
| `_pct` | `tools/probe/guard_layer_bucket_census.py` |
| `_print_summary` | `tools/probe/guard_layer_bucket_census.py` |
| `main` | `tools/probe/guard_layer_bucket_census.py` |
| `C1C2` | `tools/lib/autopilot/repin.py` |
| `UNSUPPORTED` | `tools/lib/autopilot/repin.py` |
| `guard_table` | `tools/lib/autopilot/repin.py` |
| `apply_guard_table` | `tools/lib/autopilot/repin.py` |

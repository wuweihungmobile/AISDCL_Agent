# PRD 全功能 E2E 對照表

> **程式產生、勿手改**：`python tools/realverify.py coverage --write`（TCS-WorkProgress REQ-WP-81）。
> 來源＝`docs/06_quality/RealVerify_Protocol/prd_population.json`（母體）＋`cases.json`（案例登記）＋
> `docs/06_quality/RealVerify_Result_Ledger.md`（結果帳，判讀規則 REQ-WP-82）＋
> `docs/06_quality/OpenItems_Event_Ledger.jsonl`（long／soak／observe 的 OIR 對帳）。
> 手改會被 `coverage --check` 與 CI 鎖 `tools/tests/test_realverify_prd_coverage.py` 擋下。


條目 330（normal 326、例外 4）｜**未覆蓋 0**｜**未 PASS 301**｜PASS 25

> 證據時效：過期 210 條（計未 PASS）。狀態「證據過期」＝PASS 帳列早於受測程式／案例的最後實質提交，重跑該案例即解。
> 證據時效：RV-A1（PASS 2026-12-29T23:44:10Z）⇐ tools/lib/realverify/cases/autoresume.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-C1（PASS 2026-12-29T21:24:53Z）⇐ tools/lib/realverify/cases/sessionctl_converge.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-C2（PASS 2026-12-29T21:35:11Z）⇐ tools/lib/realverify/cases/sessionctl_converge.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-C3（PASS 2026-12-29T23:47:50Z）⇐ tools/lib/realverify/cases/sessionctl_converge.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-C4（PASS 2026-12-29T21:40:22Z）⇐ tools/lib/realverify/cases/sessionctl_converge.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-CM1（PASS 2026-12-29T21:26:41Z）⇐ tools/lib/realverify/cases/sessionctl_costmodel.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-CM2（PASS 2026-12-29T21:25:46Z）⇐ tools/lib/realverify/cases/sessionctl_costmodel.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-CM3（PASS 2026-12-29T22:27:13Z）⇐ tools/lib/realverify/cases/sessionctl_costmodel.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-CM4（PASS 2026-12-29T21:27:18Z）⇐ tools/lib/realverify/cases/sessionctl_costmodel.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-CT07（PASS 2026-12-30T02:31:09Z）⇐ tools/lib/realverify/cases/ctxthreshold_census.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-CT11（PASS 2026-12-29T21:16:35Z）⇐ tools/sessionctl.py 於 2026-12-30T14:41:30+08:00 改動
> 證據時效：RV-F1（PASS 2026-12-29T21:34:07Z）⇐ tools/lib/sessionctl/handoff.py 於 2026-12-30T14:41:38+08:00 改動
> 證據時效：RV-F2（PASS 2026-12-29T21:32:42Z）⇐ tools/lib/sessionctl/handoff.py 於 2026-12-30T14:41:38+08:00 改動
> 證據時效：RV-F3（PASS 2026-12-29T21:27:32Z）⇐ tools/lib/sessionctl/handoff.py 於 2026-12-30T14:41:38+08:00 改動
> 證據時效：RV-H1（PASS 2026-12-29T21:14:59Z）⇐ tools/lib/realverify/cases/sessionctl_handoff.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-H2（PASS 2026-12-29T21:19:54Z）⇐ tools/lib/realverify/cases/sessionctl_handoff.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-H3（PASS 2026-12-30T00:10:53Z）⇐ tools/lib/realverify/cases/sessionctl_handoff.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-H4（PASS 2026-12-29T21:21:58Z）⇐ tools/lib/realverify/cases/sessionctl_handoff.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-H5（PASS 2026-12-29T21:24:48Z）⇐ tools/lib/realverify/cases/sessionctl_handoff.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-K1（PASS 2026-12-30T05:42:28Z）⇐ tools/lib/realverify/cases/sessionctl_park.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-K2（PASS 2026-12-30T05:42:28Z）⇐ tools/lib/realverify/cases/sessionctl_park.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-K3（PASS 2026-12-30T05:42:28Z）⇐ tools/lib/realverify/cases/sessionctl_park.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-K4（PASS 2026-12-30T05:42:28Z）⇐ tools/lib/realverify/cases/sessionctl_park.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-K5（PASS 2026-12-30T05:42:28Z）⇐ tools/lib/realverify/cases/sessionctl_park.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-K6（PASS 2026-12-30T05:42:28Z）⇐ tools/lib/realverify/cases/sessionctl_park.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-K7（PASS 2026-12-30T05:42:28Z）⇐ tools/lib/realverify/cases/sessionctl_park.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-KW1（PASS 2026-12-29T21:37:54Z）⇐ tools/lib/realverify/cases/sessionctl_keepwarm.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-KW3（PASS 2026-12-29T21:17:38Z）⇐ tools/lib/realverify/cases/sessionctl_keepwarm.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-KW4（PASS 2026-12-29T21:17:46Z）⇐ tools/lib/realverify/cases/sessionctl_keepwarm.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-KW5（PASS 2026-12-29T21:22:23Z）⇐ tools/lib/realverify/cases/sessionctl_keepwarm.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-KW6（PASS 2026-12-30T05:59:58Z）⇐ tools/lib/realverify/cases/sessionctl_keepwarm.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-KW8（PASS 2026-12-09T17:09:04Z）⇐ tools/lib/sessionctl/keepwarm_run.py 於 2026-12-26T12:48:42+08:00 改動
> 證據時效：RV-L3（PASS 2026-12-30T00:02:14Z）⇐ tools/lib/realverify/cases/wp_claude.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-LW1（PASS 2026-12-29T21:22:20Z）⇐ tools/sessionctl.py 於 2026-12-30T14:41:30+08:00 改動
> 證據時效：RV-LW2（PASS 2026-12-29T21:18:33Z）⇐ tools/sessionctl.py 於 2026-12-30T14:41:30+08:00 改動
> 證據時效：RV-LW4（PASS 2026-12-29T21:25:47Z）⇐ tools/sessionctl.py 於 2026-12-30T14:41:30+08:00 改動
> 證據時效：RV-N1（PASS 2026-12-29T21:25:41Z）⇐ tools/lib/sessionctl/no_main_window.py 於 2026-12-30T14:41:48+08:00 改動
> 證據時效：RV-N2（PASS 2026-12-29T21:20:54Z）⇐ tools/lib/sessionctl/no_main_window.py 於 2026-12-30T14:41:48+08:00 改動
> 證據時效：RV-N3（PASS 2026-12-29T18:45:15Z）⇐ tools/lib/sessionctl/no_main_window.py 於 2026-12-30T14:41:48+08:00 改動
> 證據時效：RV-N4（PASS 2026-12-29T21:32:55Z）⇐ tools/lib/sessionctl/no_main_window.py 於 2026-12-30T14:41:48+08:00 改動
> 證據時效：RV-N5（PASS 2026-12-29T21:34:51Z）⇐ tools/lib/sessionctl/no_main_window.py 於 2026-12-30T14:41:48+08:00 改動
> 證據時效：RV-OB4（PASS 2026-12-25T15:58:26Z）⇐ tools/lib/realverify/cases/wp_ob4.py 於 2026-12-26T03:59:46+08:00 改動
> 證據時效：RV-P1（PASS 2026-12-29T21:24:45Z）⇐ .claude/hooks/check_pending_handoff.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-P2（PASS 2026-12-29T21:32:10Z）⇐ .claude/hooks/check_pending_handoff.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-PB1（PASS 2026-12-29T21:28:15Z）⇐ tools/lib/realverify/cases/wp_claude.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-PR1（PASS 2026-12-30T05:45:37Z）⇐ tools/lib/realverify/cases/quotawall_park_window.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-PR2（PASS 2026-12-30T05:45:37Z）⇐ tools/lib/realverify/cases/quotawall_park_window.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-PR3（PASS 2026-12-29T19:02:30Z）⇐ tools/lib/realverify/cases/quotawall_park_window.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-PX01（PASS 2026-12-29T21:14:32Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX04（PASS 2026-12-29T21:14:20Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX05（PASS 2026-12-29T21:13:27Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX07（PASS 2026-12-29T21:13:28Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX08（PASS 2026-12-29T21:28:44Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX09（PASS 2026-12-29T19:05:45Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX10（PASS 2026-12-29T19:06:17Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX11（PASS 2026-12-29T19:09:02Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX12（PASS 2026-12-30T00:03:23Z）⇐ tools/lib/realverify/cases/prd_px_run.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-PX13（PASS 2026-12-29T21:22:33Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX14（PASS 2026-12-29T21:13:37Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX15（PASS 2026-12-29T21:26:24Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX18（PASS 2026-12-29T18:49:16Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX20（PASS 2026-12-29T21:14:04Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX21（PASS 2026-12-29T21:21:46Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX22（PASS 2026-12-29T21:15:54Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX23（PASS 2026-12-29T21:27:44Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX24（PASS 2026-12-29T21:14:16Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX25（PASS 2026-12-29T21:13:40Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX28（PASS 2026-12-29T21:14:18Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX29（PASS 2026-12-29T21:19:02Z）⇐ tools/lib/realverify/cases/prd_px_run.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-PX30（PASS 2026-12-29T21:14:34Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX32（PASS 2026-12-29T18:47:17Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX33（PASS 2026-12-29T21:38:37Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX34（PASS 2026-12-29T21:23:39Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX35（PASS 2026-12-29T21:15:52Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX38（PASS 2026-12-29T21:22:55Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX40（PASS 2026-12-29T21:14:07Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX41（PASS 2026-12-29T21:13:40Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX42（PASS 2026-12-29T21:16:29Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX43（PASS 2026-12-29T21:14:08Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX44（PASS 2026-12-29T21:40:52Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX45（PASS 2026-12-29T21:13:45Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX46（PASS 2026-12-29T21:26:25Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX47（PASS 2026-12-29T21:20:50Z）⇐ AutoClaude/autoclaude 於 2026-12-30T14:41:31+08:00 改動
> 證據時效：RV-PX48（PASS 2026-12-29T21:13:43Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-PX49（PASS 2026-12-29T21:29:14Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-QW01（PASS 2026-12-29T21:29:45Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-QW02（PASS 2026-12-30T00:48:06Z）⇐ tools/sessionctl.py 於 2026-12-30T14:41:30+08:00 改動
> 證據時效：RV-QW03（PASS 2026-12-29T21:42:47Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-QW04（PASS 2026-12-29T21:42:46Z）⇐ tools/ci_wait.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-QW05（PASS 2026-12-29T21:47:04Z）⇐ tools/lib/sessionctl/handoff.py 於 2026-12-30T14:41:38+08:00 改動
> 證據時效：RV-QW09（PASS 2026-12-30T02:03:02Z）⇐ tools/sessionctl.py 於 2026-12-30T14:41:30+08:00 改動
> 證據時效：RV-QW10（PASS 2026-12-29T21:50:32Z）⇐ tools/ci_wait.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-QW11（PASS 2026-12-29T21:33:43Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-QW16（PASS 2026-12-29T21:51:10Z）⇐ tools/lib/sessionctl/handoff.py 於 2026-12-30T14:41:38+08:00 改動
> 證據時效：RV-QW19（PASS 2026-12-30T02:55:57Z）⇐ tools/lib/realverify/cases/quotawall_replay_census.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-QW25（PASS 2026-12-29T16:07:48Z）⇐ tools/lib/sessionctl/no_main_window.py 於 2026-12-30T14:41:48+08:00 改動
> 證據時效：RV-QW29（PASS 2026-12-29T21:36:12Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-QW31（PASS 2026-12-29T21:24:00Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-QW32（PASS 2026-12-29T22:17:14Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-QW33（PASS 2026-12-29T22:27:56Z）⇐ tools/sessionctl.py 於 2026-12-30T14:41:30+08:00 改動
> 證據時效：RV-QW34（PASS 2026-12-29T21:38:09Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-QW35（PASS 2026-12-29T21:36:52Z）⇐ tools/realverify.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-QW36（PASS 2026-12-29T21:20:20Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-QW90（PASS 2026-12-29T21:17:20Z）⇐ tools/sessionctl.py 於 2026-12-30T14:41:30+08:00 改動
> 證據時效：RV-QW91（PASS 2026-12-29T22:37:36Z）⇐ tools/sessionctl.py 於 2026-12-30T14:41:30+08:00 改動
> 證據時效：RV-R1（PASS 2026-12-29T21:17:04Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-R2（PASS 2026-12-29T21:14:53Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-S1（PASS 2026-12-30T05:51:07Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-S2（PASS 2026-12-30T05:51:07Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-SE02（PASS 2026-12-30T01:40:13Z）⇐ tools/lib/realverify/cases/sideeffect_sweep.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-SE04（PASS 2026-12-30T02:55:57Z）⇐ tools/lib/realverify/cases/sideeffect_gate.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-SE05（PASS 2026-12-30T05:24:51Z）⇐ tools/lib/realverify/cases/sideeffect_gate.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-SE06（PASS 2026-12-29T21:39:39Z）⇐ tools/lib/realverify/cases/sideeffect_sites.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-SE07（PASS 2026-12-29T21:20:35Z）⇐ tools/lib/realverify/cases/sideeffect_sites.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-SE08（PASS 2026-12-29T21:17:33Z）⇐ tools/lib/realverify/cases/sideeffect_sites.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-SE09（PASS 2026-12-30T04:11:38Z）⇐ tools/lib/realverify/cases/sideeffect_prod.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-SE10（PASS 2026-12-30T02:22:28Z）⇐ tools/lib/realverify/cases/sideeffect_gate.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-SE12（PASS 2026-12-29T21:18:50Z）⇐ tools/lib/realverify/cases/sideeffect_sweep.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-SE13（PASS 2026-12-29T23:58:34Z）⇐ tools/lib/realverify/cases/sideeffect_sweep.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-SE14（PASS 2026-12-29T22:27:21Z）⇐ tools/lib/realverify/cases/sideeffect_misc.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-SE15（PASS 2026-12-29T21:14:46Z）⇐ tools/lib/realverify/cases/sideeffect_sweep.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-SE16（PASS 2026-12-29T21:18:01Z）⇐ tools/lib/realverify/cases/sideeffect_misc.py 於 2026-12-30T14:41:47+08:00 改動
> 證據時效：RV-SE17（PASS 2026-12-30T02:37:53Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-SE18（PASS 2026-12-30T00:40:44Z）⇐ tools/lib/realverify/cases/sideeffect_sweep.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-T1（PASS 2026-12-29T21:34:17Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-T3（PASS 2026-12-29T21:14:25Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-T4（PASS 2026-12-29T23:49:57Z）⇐ tools/lib/realverify/cases/wp_roster.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-T5（PASS 2026-12-29T21:23:50Z）⇐ tools/lib/realverify/cases/wp_roster.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-UI1（PASS 2026-12-29T21:20:19Z）⇐ tools/lib/realverify/interactive.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-W1（PASS 2026-12-30T05:51:07Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-W2（PASS 2026-12-30T05:51:07Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-W3（PASS 2026-12-30T05:51:07Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-W4（PASS 2026-12-30T05:51:07Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-W5（PASS 2026-12-30T05:51:07Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-W7（PASS 2026-12-30T05:51:07Z）⇐ tools/lib/sessionctl/watch.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WB1（PASS 2026-12-29T23:49:11Z）⇐ tools/lib/realverify/cases/wp_claude.py 於 2026-12-30T14:41:41+08:00 改動
> 證據時效：RV-WP01（PASS 2026-12-29T21:13:30Z）⇐ tools/lib/realverify/cases/wp_e2e_batch.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-WP02（PASS 2026-12-30T01:18:50Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-WP03（PASS 2026-12-30T01:43:55Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-WP04（PASS 2026-12-30T01:13:09Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-WP05（PASS 2026-12-30T00:10:41Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-WP06（PASS 2026-12-29T21:32:08Z）⇐ .claude/hooks/check_pending_handoff.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP09（PASS 2026-12-29T21:19:15Z）⇐ tools/lib/openitems/driver_run.py 於 2026-12-30T14:41:33+08:00 改動
> 證據時效：RV-WP13（PASS 2026-12-29T23:44:45Z）⇐ tools/lib/realverify/cases/wp_e2e_window.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-WP19（PASS 2026-12-29T21:39:30Z）⇐ tools/lib/realverify/cases/wp_e2e_keepwarm.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-WP20（PASS 2026-12-29T21:36:41Z）⇐ tools/lib/realverify/cases/wp_e2e_keepwarm.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-WP21（PASS 2026-12-29T21:22:45Z）⇐ .claude/hooks/check_pending_handoff.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP22（PASS 2026-12-29T21:13:48Z）⇐ tools/lib/openitems/driver_run.py 於 2026-12-30T14:41:33+08:00 改動
> 證據時效：RV-WP23（PASS 2026-12-30T00:01:55Z）⇐ tools/lib/rv_coverage_ledger.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP24（PASS 2026-12-29T21:30:29Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-WP25（PASS 2026-12-30T02:39:19Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-WP26（PASS 2026-12-29T22:28:30Z）⇐ tools/lib/realverify/cases/wp_e2e_batch.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-WP27（PASS 2026-12-29T22:28:49Z）⇐ tools/lib/realverify/cases/wp_e2e_batch.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-WP31（PASS 2026-12-29T23:44:08Z）⇐ tools/lib/realverify/cases/wp_e2e_cov.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP32（PASS 2026-12-29T19:27:28Z）⇐ tools/lib/realverify/cases/wp_e2e_cov.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP33（PASS 2026-12-29T19:40:07Z）⇐ tools/lib/realverify/cases/wp_e2e_cov.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP34（PASS 2026-12-29T19:17:06Z）⇐ tools/lib/realverify/cases/wp_e2e_cov.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP40（PASS 2026-12-29T21:16:33Z）⇐ tools/lib/realverify/cases/wp_e2e_batch.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-WP41（PASS 2026-12-29T21:27:29Z）⇐ .claude/hooks/check_pending_handoff.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP44（PASS 2026-12-29T21:13:53Z）⇐ tools/lib/realverify/cases/wp_e2e_batch.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-WP45（PASS 2026-12-29T21:19:29Z）⇐ .claude/hooks/check_pending_handoff.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP46（PASS 2026-12-29T23:51:22Z）⇐ tools/session_resume_planner.py 於 2026-12-30T14:41:45+08:00 改動
> 證據時效：RV-WP47（PASS 2026-12-30T02:06:24Z）⇐ tools/lib/realverify/cases/wp_e2e_sched.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-WP48（PASS 2026-12-29T22:14:47Z）⇐ tools/lib/realverify/cases/wp_e2e_sched.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-WP49（PASS 2026-12-29T21:13:53Z）⇐ tools/lib/realverify/cases/wp_e2e_batch.py 於 2026-12-30T14:41:40+08:00 改動
> 證據時效：RV-WP52（PASS 2026-12-29T21:27:26Z）⇐ tools/lib/sessionctl/handoff.py 於 2026-12-30T14:41:38+08:00 改動
> 證據時效：RV-WP53（PASS 2026-12-29T22:16:54Z）⇐ tools/lib/sessionctl/handoff.py 於 2026-12-30T14:41:38+08:00 改動
> 證據時效：RV-WP54（PASS 2026-12-29T21:16:21Z）⇐ tools/lib/sessionctl/handoff.py 於 2026-12-30T14:41:38+08:00 改動
> 證據時效：RV-WP55（PASS 2026-12-29T21:22:49Z）⇐ .claude/hooks/check_pending_handoff.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP62（PASS 2026-12-29T23:47:23Z）⇐ tools/lib/realverify/cases/wp_e2e_window.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-WP69（PASS 2026-12-29T21:29:30Z）⇐ tools/lib/realverify/cases/quotawall_park_window.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-WP70（PASS 2026-12-26T00:07:50Z）⇐ tools/lib/realverify/cases/quotawall_park_window.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-WP73（PASS 2026-12-30T00:50:31Z）⇐ tools/lib/realverify/cases/wp_e2e_sched.py 於 2026-12-30T14:41:43+08:00 改動

狀態：PASS＝該條目每個 E2E 最近一次有效結果皆 PASS；未PASS＝有案例但缺有效 PASS（含 planned）；未覆蓋＝`e2e` 為空或含 `cases.json` 沒有的 id；例外＝`coverage_params.json` 白名單。

| 條目 | PRD 座標 | E2E id | 最近一次 PASS 帳列 | 最近一次結果 | 狀態 |
|---|---|---|---|---|---|
| A01 | §4.1.1-T5 | RV-PX01 | 2026-12-29T21:14:32Z RV-PX01 | pass | 證據過期 |
| A02 | §4.1.3 | RV-PX02 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX02（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| A03 | §4.1.4 | RV-PX03 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX03（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| A04 | §4.1.5 | RV-PX04 | 2026-12-29T21:14:20Z RV-PX04 | pass | 證據過期 |
| A05 | §4.2.3a | RV-PX05 | 2026-12-29T21:13:27Z RV-PX05 | pass | 證據過期 |
| A06 | §4.2.4 | RV-PX06 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| A07 | §4.2.8 | RV-PX07 | 2026-12-29T21:13:28Z RV-PX07 | pass | 證據過期 |
| A08 | §4.5.5 | RV-PX08 | 2026-12-29T21:28:44Z RV-PX08 | pass | 證據過期 |
| A09 | §4.5.6 | RV-PX09 | 2026-12-29T19:05:45Z RV-PX09 | pass | 證據過期 |
| A10 | §4.5.7 | RV-PX10 | 2026-12-29T19:06:17Z RV-PX10 | pass | 證據過期 |
| A11 | §4.5.8 | RV-PX11 | 2026-12-29T19:09:02Z RV-PX11 | pass | 證據過期 |
| A12 | §4.5.9 | RV-PX12 | 2026-12-30T00:03:23Z RV-PX12 | pass | 證據過期 |
| A13 | §6.2-3 | RV-PX13 | 2026-12-29T21:22:33Z RV-PX13 | pass | 證據過期 |
| A14 | §8-1b | RV-PX14 | 2026-12-29T21:13:37Z RV-PX14 | pass | 證據過期 |
| A15 | §8-4 | RV-PX15 | 2026-12-29T21:26:24Z RV-PX15 | pass | 證據過期 |
| A16 | §8-6 | RV-PX16 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX16（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| A17 | §8-8 | RV-PX12 | 2026-12-30T00:03:23Z RV-PX12 | pass | 證據過期 |
| A18 | §8-10 | RV-PX18 | 2026-12-29T18:49:16Z RV-PX18 | pass | 證據過期 |
| A19 | §8-14 | RV-PX13 | 2026-12-29T21:22:33Z RV-PX13 | pass | 證據過期 |
| A20 | §12-憑證 | RV-PX20 | 2026-12-29T21:14:04Z RV-PX20 | pass | 證據過期 |
| A21 | §12-命令執行 | RV-PX21 | 2026-12-29T21:21:46Z RV-PX21 | pass | 證據過期 |
| A22 | §13-禁令 | RV-PX22 | 2026-12-29T21:15:54Z RV-PX22 | pass | 證據過期 |
| A23 | §11.4 | RV-PX23 | 2026-12-29T21:27:44Z RV-PX23 | pass | 證據過期 |
| A24 | A1 | RV-PX24 | 2026-12-29T21:14:16Z RV-PX24 | pass | 證據過期 |
| A25 | A2 | RV-PX25 | 2026-12-29T21:13:40Z RV-PX25 | pass | 證據過期 |
| A26 | A5a | RV-PX26 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX26（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| A27 | A6 | RV-PX27 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX27（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| A28 | A8 | RV-PX28 | 2026-12-29T21:14:18Z RV-PX28 | pass | 證據過期 |
| A29 | A9 | RV-PX29 | 2026-12-29T21:19:02Z RV-PX29 | pass | 證據過期 |
| A30 | §4.1.1 T3（statusLine 回寫） | RV-PX30 | 2026-12-29T21:14:34Z RV-PX30 | pass | 證據過期 |
| A31 | §4.3 上下文壓縮策略（三 AND） | RV-PX31 | 2026-12-29T21:23:48Z RV-PX31 | pass | PASS |
| A32 | §4.5.4 喚醒策略 AUTO／RESUME／FRESH | RV-PX32 | 2026-12-29T18:47:17Z RV-PX32 | pass | 證據過期 |
| A33 | §4.5.10 醒來確認額度 E1～E5 | RV-PX33 | 2026-12-29T21:38:37Z RV-PX33 | pass | 證據過期 |
| A34 | §6.2 R-6.2-2 CLI 版本相容＋DRY_RUN | RV-PX34 | 2026-12-29T21:23:39Z RV-PX34 | pass | 證據過期 |
| A35 | §8 列 1 非預期 429（推論端） | RV-PX35 | 2026-12-29T21:15:52Z RV-PX35 | pass | 證據過期 |
| A36 | §8 列 12 Prompt injection | RV-PX36 | 2026-12-29T21:15:25Z RV-PX36 | pass | PASS |
| A37 | §8 列 13 CLI 版本升級 | RV-PX34 | 2026-12-29T21:23:39Z RV-PX34 | pass | 證據過期 |
| A38 | §12 權限旗標（不預設 skip-permissions／bypass 需容器偵測） | RV-PX38 | 2026-12-29T21:22:55Z RV-PX38 | pass | 證據過期 |
| A39 | §12 寫入範圍／治理檔禁寫 | RV-PX39 | 2026-12-29T21:20:05Z RV-PX39 | pass | PASS |
| A40 | §12 日誌遮蔽 | RV-PX40 | 2026-12-29T21:14:07Z RV-PX40 | pass | 證據過期 |
| A41 | §11.2 離線模擬器＋性質測試 | RV-PX41 | 2026-12-29T21:13:40Z RV-PX41 | pass | 證據過期 |
| A42 | §11.3 凍結與喚醒（5s／kill -9／喚醒成本／FRESH） | RV-PX42 | 2026-12-29T21:16:29Z RV-PX42 | pass | 證據過期 |
| A43 | §11.7 多實例配額 | RV-PX43 | 2026-12-29T21:14:08Z RV-PX43 | pass | 證據過期 |
| A44 | §15.5 紅線 1～12 | RV-PX44 | 2026-12-29T21:40:52Z RV-PX44 | pass | 證據過期 |
| A45 | 施工圖 A4：R108 BurnDown 增補（擬 §4.2.9 清倉模式） | RV-PX45 | 2026-12-29T21:13:45Z RV-PX45 | pass | 證據過期 |
| A46 | §4.4.3 Agent 硬性預算（turns／wall／quota_pp／×0.5） | RV-PX46 | 2026-12-29T21:26:25Z RV-PX46 | pass | 證據過期 |
| A47 | §3.2 10 態 FSM＋單向鎖存＋轉移圖 | RV-A1 | 2026-12-29T23:44:10Z RV-A1 | pass | 證據過期 |
| A48 | §4.5.2 分片休眠＋時鐘跳躍偵測 | RV-A1 | 2026-12-29T23:44:10Z RV-A1 | pass | 證據過期 |
| A49 | §6.1 啟動自檢不變式 1～13 | RV-BC1 | 2026-12-29T21:23:07Z RV-BC1 | pass | PASS |
| A50 | §8 列 3 git index.lock 陳舊檢查 | RV-IL1 | 2026-12-29T21:14:18Z RV-IL1 | pass | PASS |
| A51 | §11.1 零 Token 遙測 6h 驗證 | RV-SK1 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| A52 | §11.8 24h 端到端 | RV-SK2 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| A53 | §13 使用條款人工檢核 | — | — | — | 例外(human) |
| A54 | 施工圖 A7：R121 無人續跑受控 commit／push（擬 §4.5.11） | — | — | — | 例外(human) |
| B01 | §16.6 2026-10-10 | RV-PX47 | 2026-12-29T21:20:50Z RV-PX47 | pass | 證據過期 |
| B02 | §16.6 2026-10-11 | RV-PX48 | 2026-12-29T21:13:43Z RV-PX48 | pass | 證據過期 |
| B03 | §16.6 2026-10-14 | RV-PX49 | 2026-12-29T21:29:14Z RV-PX49 | pass | 證據過期 |
| C01 | REQ-SS-01 | RV-CM1 | 2026-12-29T21:26:41Z RV-CM1 | pass | 證據過期 |
| C02 | REQ-SS-02 | — | — | — | 例外(decision_retired) |
| C03 | REQ-SS-03 | RV-KW1 | 2026-12-29T21:37:54Z RV-KW1 | pass | 證據過期 |
|  |  | RV-KW6 | 2026-12-30T05:59:58Z RV-KW6 | pass |  |
| C03b | REQ-SS-03 | RV-KW8 | 2026-12-09T17:09:04Z RV-KW8 | pass | 證據過期 |
| C04 | REQ-SS-04 | RV-KW1 | 2026-12-29T21:37:54Z RV-KW1 | pass | 證據過期 |
| C05 | REQ-SS-05 | RV-C4 | 2026-12-29T21:40:22Z RV-C4 | pass | 證據過期 |
| C06 | REQ-SS-06 | RV-KW5 | 2026-12-29T21:22:23Z RV-KW5 | pass | 證據過期 |
| C07 | REQ-SS-07 | RV-C2 | 2026-12-29T21:35:11Z RV-C2 | pass | 證據過期 |
|  |  | RV-C4 | 2026-12-29T21:40:22Z RV-C4 | pass |  |
| C08 | REQ-SS-08 | RV-W6 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-W6（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| C08b | REQ-SS-08 | RV-LW3 | 2026-12-08T13:48:33Z RV-LW3 | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-LW3（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| C09 | REQ-SS-09 | RV-KW3 | 2026-12-29T21:17:38Z RV-KW3 | pass | 證據過期 |
|  |  | RV-KW4 | 2026-12-29T21:17:46Z RV-KW4 | pass |  |
| C10 | REQ-SS-10 | RV-LW1 | 2026-12-29T21:22:20Z RV-LW1 | pass | 證據過期 |
| C11 | REQ-SS-11 | RV-LW1 | 2026-12-29T21:22:20Z RV-LW1 | pass | 證據過期 |
| C12 | REQ-SS-12 | RV-LW2 | 2026-12-29T21:18:33Z RV-LW2 | pass | 證據過期 |
|  |  | RV-LW4 | 2026-12-29T21:25:47Z RV-LW4 | pass |  |
|  |  | RV-CT11 | 2026-12-29T21:16:35Z RV-CT11 | pass |  |
| C13 | REQ-SS-13 | RV-CM1 | 2026-12-29T21:26:41Z RV-CM1 | pass | 證據過期 |
|  |  | RV-C1 | 2026-12-29T21:24:53Z RV-C1 | pass |  |
| C14 | REQ-SS-14 | — | — | — | 例外(decision_retired) |
| C15 | REQ-SS-15 | RV-CM2 | 2026-12-29T21:25:46Z RV-CM2 | pass | 證據過期 |
| C16 | REQ-SS-16 | RV-CM1 | 2026-12-29T21:26:41Z RV-CM1 | pass | 證據過期 |
| C17 | REQ-SS-17 | RV-CM3 | 2026-12-29T22:27:13Z RV-CM3 | pass | 證據過期 |
| C18 | REQ-SS-18 | RV-CM4 | 2026-12-29T21:27:18Z RV-CM4 | pass | 證據過期 |
|  |  | RV-F1 | 2026-12-29T21:34:07Z RV-F1 | pass |  |
| C19 | REQ-SS-19 | RV-PR1 | 2026-12-30T05:45:37Z family=sessionctl_parkroute | pass | 證據過期 |
|  |  | RV-PR2 | 2026-12-30T05:45:37Z family=sessionctl_parkroute | pass |  |
|  |  | RV-PR3 | 2026-12-29T19:02:30Z RV-PR3 | pass |  |
| C20 | REQ-SS-20 | RV-SC1 | 2026-12-30T07:54:52Z RV-SC1 | pass | 證據過期 |
|  |  | RV-SC2 | 2026-12-30T07:54:35Z RV-SC2 | pass |  |
|  |  | RV-OB4 | 2026-12-25T15:58:26Z RV-OB4 | pass |  |
| C21 | REQ-SS-21 | RV-SC3 | 2026-12-29T21:26:48Z RV-SC3 | pass | PASS |
| D01 | ADR-XPLAT-004 §2.10 | RV-N1 | 2026-12-29T21:25:41Z RV-N1 | pass | 證據過期 |
|  |  | RV-N2 | 2026-12-29T21:20:54Z RV-N2 | pass |  |
|  |  | RV-N3 | 2026-12-29T18:45:15Z RV-N3 | pass |  |
| D02 | ADR-XPLAT-004 §2.11 | RV-N3 | 2026-12-29T18:45:15Z RV-N3 | pass | 證據過期 |
|  |  | RV-N5 | 2026-12-29T21:34:51Z RV-N5 | pass |  |
| D03 | ADR-XPLAT-004 §2.12 | RV-PB1 | 2026-12-29T21:28:15Z RV-PB1 | pass | 證據過期 |
| D04 | ADR-XPLAT-004 §2.13.2 | RV-CM3 | 2026-12-29T22:27:13Z RV-CM3 | pass | 證據過期 |
| D05 | ADR-XPLAT-004 §2.13.3 | RV-N4 | 2026-12-29T21:32:55Z RV-N4 | pass | 證據過期 |
| D06 | ADR-XPLAT-004 §2.13.4-5 | RV-H1 | 2026-12-29T21:14:59Z RV-H1 | pass | 證據過期 |
|  |  | RV-H2 | 2026-12-29T21:19:54Z RV-H2 | pass |  |
|  |  | RV-H3 | 2026-12-30T00:10:53Z RV-H3 | pass |  |
|  |  | RV-H4 | 2026-12-29T21:21:58Z RV-H4 | pass |  |
|  |  | RV-H5 | 2026-12-29T21:24:48Z RV-H5 | pass |  |
|  |  | RV-WP13 | 2026-12-29T23:44:45Z RV-WP13 | pass |  |
| D07 | ADR-XPLAT-004 §2.13.6 D6 | RV-M1 | 2026-12-29T21:34:20Z RV-M1 | pass | PASS |
| D08 | ADR-XPLAT-004 §2.13.6 D7 | RV-T1 | 2026-12-29T21:34:17Z RV-T1 | pass | 證據過期 |
|  |  | RV-T4 | 2026-12-29T23:49:57Z RV-T4 | pass |  |
|  |  | RV-T5 | 2026-12-29T21:23:50Z RV-T5 | pass |  |
|  |  | RV-WP27 | 2026-12-29T22:28:49Z RV-WP27 | pass |  |
| D09 | ADR-XPLAT-004 §2.13.7 | RV-T3 | 2026-12-29T21:14:25Z RV-T3 | pass | 證據過期 |
| D10 | ADR-XPLAT-004 §2.14 | RV-M2 | 2026-12-29T21:34:15Z RV-M2 | pass | 證據過期 |
|  |  | RV-C3 | 2026-12-29T23:47:50Z RV-C3 | pass |  |
| D11 | ADR-XPLAT-004 §2.14 G3 | RV-LW3 | 2026-12-08T13:48:33Z RV-LW3 | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-LW3（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-LW2 | 2026-12-29T21:18:33Z RV-LW2 | pass |  |
| D12 | ADR-XPLAT-004 §2.14 推送快層 | RV-PP1 | 2026-12-30T07:55:46Z RV-PP1 | pass | PASS |
| D13 | ADR-XPLAT-004 §2.15 | RV-R1 | 2026-12-29T21:17:04Z RV-R1 | pass | 證據過期 |
|  |  | RV-R2 | 2026-12-29T21:14:53Z RV-R2 | pass |  |
|  |  | RV-R2 | 2026-12-29T21:14:53Z RV-R2 | pass |  |
| D14 | ADR-XPLAT-004 §2.16 | RV-WB1 | 2026-12-29T23:49:11Z RV-WB1 | pass | 證據過期 |
| D15 | ADR-XPLAT-004 §2.17 | RV-K1 | 2026-12-30T05:42:28Z family=sessionctl_park | pass | 未PASS |
|  |  | RV-K2 | 2026-12-30T05:42:28Z family=sessionctl_park | pass |  |
|  |  | RV-K3 | 2026-12-30T05:42:28Z family=sessionctl_park | pass |  |
|  |  | RV-K4 | 2026-12-30T05:42:28Z family=sessionctl_park | pass |  |
|  |  | RV-K5 | 2026-12-30T05:42:28Z family=sessionctl_park | pass |  |
|  |  | RV-K6 | 2026-12-30T05:42:28Z family=sessionctl_park | pass |  |
|  |  | RV-K7 | 2026-12-30T05:42:28Z family=sessionctl_park | pass |  |
|  |  | RV-N5 | 2026-12-29T21:34:51Z RV-N5 | pass |  |
|  |  | RV-OB5 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）） |  |
| D16 | ADR-XPLAT-004 §2.18 D1 | RV-S1 | 2026-12-30T05:51:07Z family=sessionctl_watch | pass | 未PASS |
|  |  | RV-S2 | 2026-12-30T05:51:07Z family=sessionctl_watch | pass |  |
|  |  | RV-W1 | 2026-12-30T05:51:07Z family=sessionctl_watch | pass |  |
|  |  | RV-W2 | 2026-12-30T05:51:07Z family=sessionctl_watch | pass |  |
|  |  | RV-W3 | 2026-12-30T05:51:07Z family=sessionctl_watch | pass |  |
|  |  | RV-W4 | 2026-12-30T05:51:07Z family=sessionctl_watch | pass |  |
|  |  | RV-W5 | 2026-12-30T05:51:07Z family=sessionctl_watch | pass |  |
|  |  | RV-W6 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-W6（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-W7 | 2026-12-30T05:51:07Z family=sessionctl_watch | pass |  |
| D17 | ADR-XPLAT-004 §2.18 D2 | RV-C1 | 2026-12-29T21:24:53Z RV-C1 | pass | 證據過期 |
| D18 | ADR-XPLAT-004 §2.18 D3-4 | RV-F1 | 2026-12-29T21:34:07Z RV-F1 | pass | 證據過期 |
|  |  | RV-F2 | 2026-12-29T21:32:42Z RV-F2 | pass |  |
|  |  | RV-F3 | 2026-12-29T21:27:32Z RV-F3 | pass |  |
|  |  | RV-WP62 | 2026-12-29T23:47:23Z RV-WP62 | pass |  |
|  |  | RV-UI1 | 2026-12-29T21:20:19Z RV-UI1 | pass |  |
| D19 | 半路停工判準 | RV-P2 | 2026-12-29T21:32:10Z RV-P2 | pass | 證據過期 |
| D20 | 散文交棒 Stop 守衛 | RV-P1 | 2026-12-29T21:24:45Z RV-P1 | pass | 證據過期 |
| REQ-WP-01 | TCS-WorkProgress REQ-WP-01 | RV-T4 | 2026-12-29T23:49:57Z RV-T4 | pass | 證據過期 |
|  |  | RV-WP43 | 2026-12-29T21:14:50Z RV-WP43 | pass |  |
| REQ-WP-02 | TCS-WorkProgress REQ-WP-02 | RV-WP50 | 2026-12-29T21:13:56Z RV-WP50 | pass | PASS |
| REQ-WP-03 | TCS-WorkProgress REQ-WP-03 | RV-WP03 | 2026-12-30T01:43:55Z RV-WP03 | pass | 證據過期 |
|  |  | RV-WP46 | 2026-12-29T23:51:22Z RV-WP46 | pass |  |
| REQ-WP-04 | TCS-WorkProgress REQ-WP-04 | RV-WP01 | 2026-12-29T21:13:30Z RV-WP01 | pass | 證據過期 |
| REQ-WP-05 | TCS-WorkProgress REQ-WP-05 | RV-WP04 | 2026-12-30T01:13:09Z RV-WP04 | pass | 證據過期 |
|  |  | RV-WP33 | 2026-12-29T19:40:07Z RV-WP33 | pass |  |
| REQ-WP-06 | TCS-WorkProgress REQ-WP-06 | RV-WP50 | 2026-12-29T21:13:56Z RV-WP50 | pass | PASS |
| REQ-WP-07 | TCS-WorkProgress REQ-WP-07 | RV-WP43 | 2026-12-29T21:14:50Z RV-WP43 | pass | PASS |
| REQ-WP-08 | TCS-WorkProgress REQ-WP-08 | RV-WP03 | 2026-12-30T01:43:55Z RV-WP03 | pass | 證據過期 |
|  |  | RV-WP46 | 2026-12-29T23:51:22Z RV-WP46 | pass |  |
| REQ-WP-09 | TCS-WorkProgress REQ-WP-09 | RV-WP49 | 2026-12-29T21:13:53Z RV-WP49 | pass | 證據過期 |
| REQ-WP-10 | TCS-WorkProgress REQ-WP-10 | RV-WP02 | 2026-12-30T01:18:50Z RV-WP02 | pass | 證據過期 |
| REQ-WP-11 | TCS-WorkProgress REQ-WP-11 | RV-WP03 | 2026-12-30T01:43:55Z RV-WP03 | pass | 證據過期 |
| REQ-WP-12 | TCS-WorkProgress REQ-WP-12 | RV-WP24 | 2026-12-29T21:30:29Z RV-WP24 | pass | 證據過期 |
| REQ-WP-13 | TCS-WorkProgress REQ-WP-13 | RV-WP25 | 2026-12-30T02:39:19Z RV-WP25 | pass | 證據過期 |
| REQ-WP-14 | TCS-WorkProgress REQ-WP-14 | RV-WP05 | 2026-12-30T00:10:41Z RV-WP05 | pass | 證據過期 |
| REQ-WP-15 | TCS-WorkProgress REQ-WP-15 | RV-WP04 | 2026-12-30T01:13:09Z RV-WP04 | pass | 證據過期 |
|  |  | RV-WP21 | 2026-12-29T21:22:45Z RV-WP21 | pass |  |
| REQ-WP-16 | TCS-WorkProgress REQ-WP-16 | RV-WP21 | 2026-12-29T21:22:45Z RV-WP21 | pass | 證據過期 |
|  |  | RV-WP44 | 2026-12-29T21:13:53Z RV-WP44 | pass |  |
| REQ-WP-17 | TCS-WorkProgress REQ-WP-17 | RV-WP23 | 2026-12-30T00:01:55Z RV-WP23 | pass | 證據過期 |
| REQ-WP-18 | TCS-WorkProgress REQ-WP-18 | RV-WP02 | 2026-12-30T01:18:50Z RV-WP02 | pass | 證據過期 |
| REQ-WP-19 | TCS-WorkProgress REQ-WP-19 | RV-WP47 | 2026-12-30T02:06:24Z RV-WP47 | pass | 證據過期 |
| REQ-WP-20 | TCS-WorkProgress REQ-WP-20 | RV-WP06 | 2026-12-29T21:32:08Z RV-WP06 | pass | 證據過期 |
|  |  | RV-WP41 | 2026-12-29T21:27:29Z RV-WP41 | pass |  |
| REQ-WP-21 | TCS-WorkProgress REQ-WP-21 | RV-WP06 | 2026-12-29T21:32:08Z RV-WP06 | pass | 證據過期 |
| REQ-WP-22 | TCS-WorkProgress REQ-WP-22 | RV-WP06 | 2026-12-29T21:32:08Z RV-WP06 | pass | 證據過期 |
| REQ-WP-23 | TCS-WorkProgress REQ-WP-23 | RV-WP06 | 2026-12-29T21:32:08Z RV-WP06 | pass | 證據過期 |
|  |  | RV-WP22 | 2026-12-29T21:13:48Z RV-WP22 | pass |  |
| REQ-WP-24 | TCS-WorkProgress REQ-WP-24 | RV-WP06 | 2026-12-29T21:32:08Z RV-WP06 | pass | 證據過期 |
|  |  | RV-WP55 | 2026-12-29T21:22:49Z RV-WP55 | pass |  |
| REQ-WP-25 | TCS-WorkProgress REQ-WP-25 | RV-WP06 | 2026-12-29T21:32:08Z RV-WP06 | pass | 證據過期 |
|  |  | RV-WP45 | 2026-12-29T21:19:29Z RV-WP45 | pass |  |
| REQ-WP-26 | TCS-WorkProgress REQ-WP-26 | RV-WP48 | 2026-12-29T22:14:47Z RV-WP48 | pass | 證據過期 |
| REQ-WP-27 | TCS-WorkProgress REQ-WP-27 | RV-WP55 | 2026-12-29T21:22:49Z RV-WP55 | pass | 證據過期 |
| REQ-WP-28 | TCS-WorkProgress REQ-WP-28 | RV-WP55 | 2026-12-29T21:22:49Z RV-WP55 | pass | 未PASS |
|  |  | RV-WP56 | 2026-12-16T10:06:30Z RV-WP56 | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-30 | TCS-WorkProgress REQ-WP-30 | RV-WP19 | 2026-12-29T21:39:30Z RV-WP19 | pass | 證據過期 |
| REQ-WP-31 | TCS-WorkProgress REQ-WP-31 | RV-WP19 | 2026-12-29T21:39:30Z RV-WP19 | pass | 證據過期 |
| REQ-WP-32 | TCS-WorkProgress REQ-WP-32 | RV-WP20 | 2026-12-29T21:36:41Z RV-WP20 | pass | 證據過期 |
| REQ-WP-33 | TCS-WorkProgress REQ-WP-33 | RV-WP26 | 2026-12-29T22:28:30Z RV-WP26 | pass | 證據過期 |
| REQ-WP-34 | TCS-WorkProgress REQ-WP-34 | RV-WP20 | 2026-12-29T21:36:41Z RV-WP20 | pass | 證據過期 |
| REQ-WP-35 | TCS-WorkProgress REQ-WP-35 | RV-R2 | 2026-12-29T21:14:53Z RV-R2 | pass | 證據過期 |
| REQ-WP-36 | TCS-WorkProgress REQ-WP-36 | RV-WP20 | 2026-12-29T21:36:41Z RV-WP20 | pass | 證據過期 |
| REQ-WP-40 | TCS-WorkProgress REQ-WP-40 | RV-T4 | 2026-12-29T23:49:57Z RV-T4 | pass | 證據過期 |
| REQ-WP-41 | TCS-WorkProgress REQ-WP-41 | RV-T5 | 2026-12-29T21:23:50Z RV-T5 | pass | 證據過期 |
| REQ-WP-42 | TCS-WorkProgress REQ-WP-42 | RV-T5 | 2026-12-29T21:23:50Z RV-T5 | pass | 證據過期 |
|  |  | RV-WP27 | 2026-12-29T22:28:49Z RV-WP27 | pass |  |
| REQ-WP-43 | TCS-WorkProgress REQ-WP-43 | RV-WP27 | 2026-12-29T22:28:49Z RV-WP27 | pass | 證據過期 |
| REQ-WP-44 | TCS-WorkProgress REQ-WP-44 | RV-WP09 | 2026-12-29T21:19:15Z RV-WP09 | pass | 證據過期 |
| REQ-WP-45 | TCS-WorkProgress REQ-WP-45 | RV-KW8 | 2026-12-09T17:09:04Z RV-KW8 | pass | 證據過期 |
| REQ-WP-46 | TCS-WorkProgress REQ-WP-46 | RV-KW9 | — | 無有效帳列 | 未PASS |
| REQ-WP-47 | TCS-WorkProgress REQ-WP-47 | RV-IL1 | 2026-12-29T21:14:18Z RV-IL1 | pass | PASS |
| REQ-WP-48 | TCS-WorkProgress REQ-WP-48 | RV-WP13 | 2026-12-29T23:44:45Z RV-WP13 | pass | 證據過期 |
| REQ-WP-49 | TCS-WorkProgress REQ-WP-49 | RV-PB1 | 2026-12-29T21:28:15Z RV-PB1 | pass | 證據過期 |
| REQ-WP-50 | TCS-WorkProgress REQ-WP-50 | RV-WB1 | 2026-12-29T23:49:11Z RV-WB1 | pass | 證據過期 |
| REQ-WP-51 | TCS-WorkProgress REQ-WP-51 | RV-PR3 | 2026-12-29T19:02:30Z RV-PR3 | pass | 證據過期 |
| REQ-WP-52 | TCS-WorkProgress REQ-WP-52 | RV-L3 | 2026-12-30T00:02:14Z RV-L3 | pass | 證據過期 |
|  |  | RV-UI1 | 2026-12-29T21:20:19Z RV-UI1 | pass |  |
| REQ-WP-53 | TCS-WorkProgress REQ-WP-53 | RV-WP03 | 2026-12-30T01:43:55Z RV-WP03 | pass | 未PASS |
|  |  | RV-WP42 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-54 | TCS-WorkProgress REQ-WP-54 | RV-WP52 | 2026-12-29T21:27:26Z RV-WP52 | pass | 證據過期 |
| REQ-WP-55 | TCS-WorkProgress REQ-WP-55 | RV-WP52 | 2026-12-29T21:27:26Z RV-WP52 | pass | 證據過期 |
|  |  | RV-WP53 | 2026-12-29T22:16:54Z RV-WP53 | pass |  |
| REQ-WP-56 | TCS-WorkProgress REQ-WP-56 | RV-WP52 | 2026-12-29T21:27:26Z RV-WP52 | pass | 證據過期 |
|  |  | RV-WP54 | 2026-12-29T21:16:21Z RV-WP54 | pass |  |
| REQ-WP-57 | TCS-WorkProgress REQ-WP-57 | RV-WP53 | 2026-12-29T22:16:54Z RV-WP53 | pass | 證據過期 |
| REQ-WP-58 | TCS-WorkProgress REQ-WP-58 | RV-WP52 | 2026-12-29T21:27:26Z RV-WP52 | pass | 證據過期 |
| REQ-WP-59 | TCS-WorkProgress REQ-WP-59 | RV-WP54 | 2026-12-29T21:16:21Z RV-WP54 | pass | 證據過期 |
| REQ-WP-60 | TCS-WorkProgress REQ-WP-60 | RV-WP30 | 2026-12-25T23:52:48Z RV-WP30 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-61 | TCS-WorkProgress REQ-WP-61 | RV-WP30 | 2026-12-25T23:52:48Z RV-WP30 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-62 | TCS-WorkProgress REQ-WP-62 | RV-WP35 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-WP35（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-WP-63 | TCS-WorkProgress REQ-WP-63 | RV-WP31 | 2026-12-29T23:44:08Z RV-WP31 | pass | 證據過期 |
| REQ-WP-64 | TCS-WorkProgress REQ-WP-64 | RV-WP33 | 2026-12-29T19:40:07Z RV-WP33 | pass | 證據過期 |
|  |  | RV-WP32 | 2026-12-29T19:27:28Z RV-WP32 | pass |  |
| REQ-WP-65 | TCS-WorkProgress REQ-WP-65 | RV-WP34 | 2026-12-29T19:17:06Z RV-WP34 | pass | 證據過期 |
| REQ-WP-66 | TCS-WorkProgress REQ-WP-66 | RV-WP36 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-70 | TCS-WorkProgress REQ-WP-70 | RV-WP40 | 2026-12-29T21:16:33Z RV-WP40 | pass | 證據過期 |
| REQ-WP-71 | TCS-WorkProgress REQ-WP-71 | RV-WP40 | 2026-12-29T21:16:33Z RV-WP40 | pass | 證據過期 |
| REQ-WP-72 | TCS-WorkProgress REQ-WP-72 | RV-WP40 | 2026-12-29T21:16:33Z RV-WP40 | pass | 證據過期 |
| REQ-WP-73 | TCS-WorkProgress REQ-WP-73 | RV-WP40 | 2026-12-29T21:16:33Z RV-WP40 | pass | 證據過期 |
| REQ-WP-74 | TCS-WorkProgress REQ-WP-74 | RV-WP41 | 2026-12-29T21:27:29Z RV-WP41 | pass | 證據過期 |
| REQ-WP-75 | TCS-WorkProgress REQ-WP-75 | RV-WP41 | 2026-12-29T21:27:29Z RV-WP41 | pass | 證據過期 |
| REQ-WP-76 | TCS-WorkProgress REQ-WP-76 | RV-WP40 | 2026-12-29T21:16:33Z RV-WP40 | pass | 未PASS |
|  |  | RV-WP42 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-77 | TCS-WorkProgress REQ-WP-77 | RV-WP40 | 2026-12-29T21:16:33Z RV-WP40 | pass | 未PASS |
|  |  | RV-WP42 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-78 | TCS-WorkProgress REQ-WP-78 | RV-WP21 | 2026-12-29T21:22:45Z RV-WP21 | pass | 證據過期 |
| REQ-WP-79 | TCS-WorkProgress REQ-WP-79 | RV-WP42 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-80 | TCS-WorkProgress REQ-WP-80 | RV-WP51 | 2026-11-29T03:08:35Z RV-WP51 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-81 | TCS-WorkProgress REQ-WP-81 | RV-WP51 | 2026-11-29T03:08:35Z RV-WP51 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-82 | TCS-WorkProgress REQ-WP-82 | RV-WP51 | 2026-11-29T03:08:35Z RV-WP51 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-WP68 | 2026-12-30T07:50:50Z RV-WP68 | pass |  |
| REQ-WP-83 | TCS-WorkProgress REQ-WP-83 | RV-WP51 | 2026-11-29T03:08:35Z RV-WP51 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-84 | TCS-WorkProgress REQ-WP-84 | RV-WP51 | 2026-11-29T03:08:35Z RV-WP51 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-85 | TCS-WorkProgress REQ-WP-85 | RV-WP67 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-86 | TCS-WorkProgress REQ-WP-86 | RV-WP51 | 2026-11-29T03:08:35Z RV-WP51 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-87 | TCS-WorkProgress REQ-WP-87 | RV-SK1 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-88 | TCS-WorkProgress REQ-WP-88 | RV-SK2 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-89 | TCS-WorkProgress REQ-WP-89 | RV-K2B | 2026-12-08T14:21:36Z RV-K2B | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-90 | TCS-WorkProgress REQ-WP-90 | RV-OB4 | 2026-12-25T15:58:26Z RV-OB4 | pass | 未PASS |
|  |  | RV-OB5 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）） |  |
|  |  | RV-WP42 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-91 | TCS-WorkProgress REQ-WP-91 | RV-UI1 | 2026-12-29T21:20:19Z RV-UI1 | pass | 證據過期 |
| REQ-WP-92 | TCS-WorkProgress REQ-WP-92 | RV-WP62 | 2026-12-29T23:47:23Z RV-WP62 | pass | 證據過期 |
| REQ-WP-93 | TCS-WorkProgress REQ-WP-93 | RV-PP1 | 2026-12-30T07:55:46Z RV-PP1 | pass | PASS |
| REQ-WP-94 | TCS-WorkProgress REQ-WP-94 | RV-BC1 | 2026-12-29T21:23:07Z RV-BC1 | pass | PASS |
| REQ-WP-95 | TCS-WorkProgress REQ-WP-95 | RV-SC3 | 2026-12-29T21:26:48Z RV-SC3 | pass | PASS |
| REQ-WP-96 | TCS-WorkProgress REQ-WP-96 | RV-PX01 | 2026-12-29T21:14:32Z RV-PX01 | pass | 未PASS |
|  |  | RV-PX02 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX02（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX03 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX03（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX04 | 2026-12-29T21:14:20Z RV-PX04 | pass |  |
|  |  | RV-PX05 | 2026-12-29T21:13:27Z RV-PX05 | pass |  |
|  |  | RV-PX06 | — | fail（帳列失敗案例欄含此案例） |  |
|  |  | RV-PX07 | 2026-12-29T21:13:28Z RV-PX07 | pass |  |
|  |  | RV-PX08 | 2026-12-29T21:28:44Z RV-PX08 | pass |  |
|  |  | RV-PX09 | 2026-12-29T19:05:45Z RV-PX09 | pass |  |
|  |  | RV-PX10 | 2026-12-29T19:06:17Z RV-PX10 | pass |  |
|  |  | RV-PX11 | 2026-12-29T19:09:02Z RV-PX11 | pass |  |
|  |  | RV-PX12 | 2026-12-30T00:03:23Z RV-PX12 | pass |  |
|  |  | RV-PX13 | 2026-12-29T21:22:33Z RV-PX13 | pass |  |
|  |  | RV-PX14 | 2026-12-29T21:13:37Z RV-PX14 | pass |  |
|  |  | RV-PX15 | 2026-12-29T21:26:24Z RV-PX15 | pass |  |
|  |  | RV-PX16 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX16（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX18 | 2026-12-29T18:49:16Z RV-PX18 | pass |  |
|  |  | RV-PX20 | 2026-12-29T21:14:04Z RV-PX20 | pass |  |
|  |  | RV-PX21 | 2026-12-29T21:21:46Z RV-PX21 | pass |  |
|  |  | RV-PX22 | 2026-12-29T21:15:54Z RV-PX22 | pass |  |
|  |  | RV-PX23 | 2026-12-29T21:27:44Z RV-PX23 | pass |  |
|  |  | RV-PX24 | 2026-12-29T21:14:16Z RV-PX24 | pass |  |
|  |  | RV-PX25 | 2026-12-29T21:13:40Z RV-PX25 | pass |  |
|  |  | RV-PX26 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX26（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX27 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX27（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX28 | 2026-12-29T21:14:18Z RV-PX28 | pass |  |
|  |  | RV-PX29 | 2026-12-29T21:19:02Z RV-PX29 | pass |  |
|  |  | RV-PX30 | 2026-12-29T21:14:34Z RV-PX30 | pass |  |
|  |  | RV-PX31 | 2026-12-29T21:23:48Z RV-PX31 | pass |  |
|  |  | RV-PX32 | 2026-12-29T18:47:17Z RV-PX32 | pass |  |
|  |  | RV-PX33 | 2026-12-29T21:38:37Z RV-PX33 | pass |  |
|  |  | RV-PX34 | 2026-12-29T21:23:39Z RV-PX34 | pass |  |
|  |  | RV-PX35 | 2026-12-29T21:15:52Z RV-PX35 | pass |  |
|  |  | RV-PX36 | 2026-12-29T21:15:25Z RV-PX36 | pass |  |
|  |  | RV-PX38 | 2026-12-29T21:22:55Z RV-PX38 | pass |  |
|  |  | RV-PX39 | 2026-12-29T21:20:05Z RV-PX39 | pass |  |
|  |  | RV-PX40 | 2026-12-29T21:14:07Z RV-PX40 | pass |  |
|  |  | RV-PX41 | 2026-12-29T21:13:40Z RV-PX41 | pass |  |
|  |  | RV-PX42 | 2026-12-29T21:16:29Z RV-PX42 | pass |  |
|  |  | RV-PX43 | 2026-12-29T21:14:08Z RV-PX43 | pass |  |
|  |  | RV-PX44 | 2026-12-29T21:40:52Z RV-PX44 | pass |  |
|  |  | RV-PX45 | 2026-12-29T21:13:45Z RV-PX45 | pass |  |
|  |  | RV-PX46 | 2026-12-29T21:26:25Z RV-PX46 | pass |  |
|  |  | RV-PX47 | 2026-12-29T21:20:50Z RV-PX47 | pass |  |
|  |  | RV-PX48 | 2026-12-29T21:13:43Z RV-PX48 | pass |  |
|  |  | RV-PX49 | 2026-12-29T21:29:14Z RV-PX49 | pass |  |
| REQ-WP-97 | TCS-WorkProgress REQ-WP-97 | RV-SK1 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SK2 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-98 | TCS-WorkProgress REQ-WP-98 | RV-WP53 | 2026-12-29T22:16:54Z RV-WP53 | pass | 證據過期 |
| REQ-WP-99 | TCS-WorkProgress REQ-WP-99 | RV-WP68 | 2026-12-30T07:50:50Z RV-WP68 | pass | PASS |
| REQ-WP-100 | TCS-WorkProgress REQ-WP-100 | RV-PX01 | 2026-12-29T21:14:32Z RV-PX01 | pass | 未PASS |
|  |  | RV-PX02 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX02（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX03 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX03（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX04 | 2026-12-29T21:14:20Z RV-PX04 | pass |  |
|  |  | RV-PX05 | 2026-12-29T21:13:27Z RV-PX05 | pass |  |
|  |  | RV-PX06 | — | fail（帳列失敗案例欄含此案例） |  |
|  |  | RV-PX07 | 2026-12-29T21:13:28Z RV-PX07 | pass |  |
|  |  | RV-PX08 | 2026-12-29T21:28:44Z RV-PX08 | pass |  |
|  |  | RV-PX09 | 2026-12-29T19:05:45Z RV-PX09 | pass |  |
|  |  | RV-PX10 | 2026-12-29T19:06:17Z RV-PX10 | pass |  |
|  |  | RV-PX11 | 2026-12-29T19:09:02Z RV-PX11 | pass |  |
|  |  | RV-PX12 | 2026-12-30T00:03:23Z RV-PX12 | pass |  |
|  |  | RV-PX13 | 2026-12-29T21:22:33Z RV-PX13 | pass |  |
|  |  | RV-PX14 | 2026-12-29T21:13:37Z RV-PX14 | pass |  |
|  |  | RV-PX15 | 2026-12-29T21:26:24Z RV-PX15 | pass |  |
|  |  | RV-PX16 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX16（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX18 | 2026-12-29T18:49:16Z RV-PX18 | pass |  |
|  |  | RV-PX20 | 2026-12-29T21:14:04Z RV-PX20 | pass |  |
|  |  | RV-PX21 | 2026-12-29T21:21:46Z RV-PX21 | pass |  |
|  |  | RV-PX22 | 2026-12-29T21:15:54Z RV-PX22 | pass |  |
|  |  | RV-PX23 | 2026-12-29T21:27:44Z RV-PX23 | pass |  |
|  |  | RV-PX24 | 2026-12-29T21:14:16Z RV-PX24 | pass |  |
|  |  | RV-PX25 | 2026-12-29T21:13:40Z RV-PX25 | pass |  |
|  |  | RV-PX26 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX26（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX27 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX27（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX28 | 2026-12-29T21:14:18Z RV-PX28 | pass |  |
|  |  | RV-PX29 | 2026-12-29T21:19:02Z RV-PX29 | pass |  |
|  |  | RV-PX30 | 2026-12-29T21:14:34Z RV-PX30 | pass |  |
|  |  | RV-PX31 | 2026-12-29T21:23:48Z RV-PX31 | pass |  |
|  |  | RV-PX32 | 2026-12-29T18:47:17Z RV-PX32 | pass |  |
|  |  | RV-PX33 | 2026-12-29T21:38:37Z RV-PX33 | pass |  |
|  |  | RV-PX34 | 2026-12-29T21:23:39Z RV-PX34 | pass |  |
|  |  | RV-PX35 | 2026-12-29T21:15:52Z RV-PX35 | pass |  |
|  |  | RV-PX36 | 2026-12-29T21:15:25Z RV-PX36 | pass |  |
|  |  | RV-PX38 | 2026-12-29T21:22:55Z RV-PX38 | pass |  |
|  |  | RV-PX39 | 2026-12-29T21:20:05Z RV-PX39 | pass |  |
|  |  | RV-PX40 | 2026-12-29T21:14:07Z RV-PX40 | pass |  |
|  |  | RV-PX41 | 2026-12-29T21:13:40Z RV-PX41 | pass |  |
|  |  | RV-PX42 | 2026-12-29T21:16:29Z RV-PX42 | pass |  |
|  |  | RV-PX43 | 2026-12-29T21:14:08Z RV-PX43 | pass |  |
|  |  | RV-PX44 | 2026-12-29T21:40:52Z RV-PX44 | pass |  |
|  |  | RV-PX45 | 2026-12-29T21:13:45Z RV-PX45 | pass |  |
|  |  | RV-PX46 | 2026-12-29T21:26:25Z RV-PX46 | pass |  |
|  |  | RV-PX47 | 2026-12-29T21:20:50Z RV-PX47 | pass |  |
|  |  | RV-PX48 | 2026-12-29T21:13:43Z RV-PX48 | pass |  |
|  |  | RV-PX49 | 2026-12-29T21:29:14Z RV-PX49 | pass |  |
|  |  | RV-WP69 | 2026-12-29T21:29:30Z RV-WP69 | pass |  |
| REQ-WP-101 | TCS-WorkProgress REQ-WP-101 | RV-WP53 | 2026-12-29T22:16:54Z RV-WP53 | pass | 證據過期 |
| REQ-WP-103 | TCS-WorkProgress REQ-WP-103 | RV-WP04 | 2026-12-30T01:13:09Z RV-WP04 | pass | 證據過期 |
|  |  | RV-WP46 | 2026-12-29T23:51:22Z RV-WP46 | pass |  |
| REQ-WP-104 | TCS-WorkProgress REQ-WP-104 | RV-WP04 | 2026-12-30T01:13:09Z RV-WP04 | pass | 證據過期 |
|  |  | RV-WP46 | 2026-12-29T23:51:22Z RV-WP46 | pass |  |
|  |  | RV-WP33 | 2026-12-29T19:40:07Z RV-WP33 | pass |  |
| REQ-WP-105 | TCS-WorkProgress REQ-WP-105 | RV-WP70 | 2026-12-26T00:07:50Z RV-WP70 | pass | 證據過期 |
| REQ-WP-106 | TCS-WorkProgress REQ-WP-106 | RV-WP70 | 2026-12-26T00:07:50Z RV-WP70 | pass | 證據過期 |
| REQ-WP-107 | TCS-WorkProgress REQ-WP-107 | RV-WP70 | 2026-12-26T00:07:50Z RV-WP70 | pass | 證據過期 |
| REQ-WP-108 | TCS-WorkProgress REQ-WP-108 | RV-WP71 | 2026-12-16T13:19:08Z RV-WP71 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-109 | TCS-WorkProgress REQ-WP-109 | RV-WP72 | 2026-12-30T08:13:49Z RV-WP72 | pass | PASS |
| REQ-WP-110 | TCS-WorkProgress REQ-WP-110 | RV-WP73 | 2026-12-30T00:50:31Z RV-WP73 | pass | 證據過期 |
| REQ-WP-111 | TCS-WorkProgress REQ-WP-111 | RV-PX26 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX26（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-PX27 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-PX27（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-PX49 | 2026-12-29T21:29:14Z RV-PX49 | pass |  |
|  |  | RV-WP42 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-112 | TCS-WorkProgress REQ-WP-112 | RV-WP33 | 2026-12-29T19:40:07Z RV-WP33 | pass | 證據過期 |
|  |  | RV-WP32 | 2026-12-29T19:27:28Z RV-WP32 | pass |  |
| REQ-WP-102 | TCS-WorkProgress REQ-WP-102 | RV-WP68 | 2026-12-30T07:50:50Z RV-WP68 | pass | PASS |
| REQ-QW-01 | TCS-QuotaWall REQ-QW-01（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-29T21:29:45Z RV-QW01 | pass | 證據過期 |
| REQ-QW-02 | TCS-QuotaWall REQ-QW-02（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-29T21:29:45Z RV-QW01 | pass | 證據過期 |
| REQ-QW-03 | TCS-QuotaWall REQ-QW-03（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-29T21:29:45Z RV-QW01 | pass | 證據過期 |
| REQ-QW-04 | TCS-QuotaWall REQ-QW-04（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-29T21:29:45Z RV-QW01 | pass | 證據過期 |
| REQ-QW-05 | TCS-QuotaWall REQ-QW-05（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW02 | 2026-12-30T00:48:06Z RV-QW02 | pass | 證據過期 |
| REQ-QW-06 | TCS-QuotaWall REQ-QW-06（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-29T21:29:45Z RV-QW01 | pass | 證據過期 |
| REQ-QW-07 | TCS-QuotaWall REQ-QW-07（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-29T21:29:45Z RV-QW01 | pass | 證據過期 |
| REQ-QW-08 | TCS-QuotaWall REQ-QW-08（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW03 | 2026-12-29T21:42:47Z RV-QW03 | pass | 證據過期 |
|  |  | RV-QW25 | 2026-12-29T16:07:48Z RV-QW25 | pass |  |
| REQ-QW-09 | TCS-QuotaWall REQ-QW-09（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-29T21:29:45Z RV-QW01 | pass | 證據過期 |
| REQ-QW-64 | TCS-QuotaWall REQ-QW-64（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW29 | 2026-12-29T21:36:12Z RV-QW29 | pass | 證據過期 |
| REQ-QW-10 | TCS-QuotaWall REQ-QW-10（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW03 | 2026-12-29T21:42:47Z RV-QW03 | pass | 證據過期 |
| REQ-QW-11 | TCS-QuotaWall REQ-QW-11（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW03 | 2026-12-29T21:42:47Z RV-QW03 | pass | 證據過期 |
| REQ-QW-12 | TCS-QuotaWall REQ-QW-12（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-29T21:42:46Z RV-QW04 | pass | 證據過期 |
| REQ-QW-13 | TCS-QuotaWall REQ-QW-13（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-29T21:42:46Z RV-QW04 | pass | 證據過期 |
| REQ-QW-14 | TCS-QuotaWall REQ-QW-14（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW05 | 2026-12-29T21:47:04Z RV-QW05 | pass | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-15 | TCS-QuotaWall REQ-QW-15（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-29T21:42:46Z RV-QW04 | pass | 證據過期 |
| REQ-QW-16 | TCS-QuotaWall REQ-QW-16（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-29T21:42:46Z RV-QW04 | pass | 證據過期 |
| REQ-QW-17 | TCS-QuotaWall REQ-QW-17（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW11 | 2026-12-29T21:33:43Z RV-QW11 | pass | 未PASS |
|  |  | RV-QW38 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW38（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-18 | TCS-QuotaWall REQ-QW-18（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW11 | 2026-12-29T21:33:43Z RV-QW11 | pass | 未PASS |
|  |  | RV-QW38 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW38（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-20 | TCS-QuotaWall REQ-QW-20（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-21 | TCS-QuotaWall REQ-QW-21（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-22 | TCS-QuotaWall REQ-QW-22（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW06 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW06（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-23 | TCS-QuotaWall REQ-QW-23（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW06 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW06（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW30 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW30（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-24 | TCS-QuotaWall REQ-QW-24（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW02 | 2026-12-30T00:48:06Z RV-QW02 | pass | 證據過期 |
| REQ-QW-25 | TCS-QuotaWall REQ-QW-25（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW08 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW08（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW24 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-QW-26 | TCS-QuotaWall REQ-QW-26（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW09 | 2026-12-30T02:03:02Z RV-QW09 | pass | 未PASS |
|  |  | RV-QW37 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW37（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-27 | TCS-QuotaWall REQ-QW-27（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW06 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW06（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-28 | TCS-QuotaWall REQ-QW-28（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW05 | 2026-12-29T21:47:04Z RV-QW05 | pass | 證據過期 |
| REQ-QW-29 | TCS-QuotaWall REQ-QW-29（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW11 | 2026-12-29T21:33:43Z RV-QW11 | pass | 未PASS |
|  |  | RV-QW38 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW38（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-65 | TCS-QuotaWall REQ-QW-65（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW30 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW30（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-66 | TCS-QuotaWall REQ-QW-66（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW30 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW30（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-30 | TCS-QuotaWall REQ-QW-30（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW05 | 2026-12-29T21:47:04Z RV-QW05 | pass | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-31 | TCS-QuotaWall REQ-QW-31（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW16 | 2026-12-29T21:51:10Z RV-QW16 | pass | 證據過期 |
| REQ-QW-32 | TCS-QuotaWall REQ-QW-32（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW12 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW12（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-33 | TCS-QuotaWall REQ-QW-33（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW14 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW14（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-34 | TCS-QuotaWall REQ-QW-34（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-35 | TCS-QuotaWall REQ-QW-35（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-36 | TCS-QuotaWall REQ-QW-36（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-37 | TCS-QuotaWall REQ-QW-37（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW05 | 2026-12-29T21:47:04Z RV-QW05 | pass | 證據過期 |
| REQ-QW-38 | TCS-QuotaWall REQ-QW-38（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW28 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-QW-39 | TCS-QuotaWall REQ-QW-39（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-44 | TCS-QuotaWall REQ-QW-44（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-48 | TCS-QuotaWall REQ-QW-48（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW14 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW14（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-49 | TCS-QuotaWall REQ-QW-49（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-40 | TCS-QuotaWall REQ-QW-40（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW10 | 2026-12-29T21:50:32Z RV-QW10 | pass | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-41 | TCS-QuotaWall REQ-QW-41（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW10 | 2026-12-29T21:50:32Z RV-QW10 | pass | 證據過期 |
| REQ-QW-42 | TCS-QuotaWall REQ-QW-42（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW12 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW12（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-43 | TCS-QuotaWall REQ-QW-43（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-29T21:42:46Z RV-QW04 | pass | 證據過期 |
| REQ-QW-45 | TCS-QuotaWall REQ-QW-45（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW17 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW17（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-46 | TCS-QuotaWall REQ-QW-46（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW17 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW17（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-47 | TCS-QuotaWall REQ-QW-47（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW18 | 2026-12-30T07:54:33Z RV-QW18 | pass | PASS |
| REQ-QW-50 | TCS-QuotaWall REQ-QW-50（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW02 | 2026-12-30T00:48:06Z RV-QW02 | pass | 證據過期 |
| REQ-QW-51 | TCS-QuotaWall REQ-QW-51（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW19 | 2026-12-30T02:55:57Z RV-QW19 | pass | 證據過期 |
| REQ-QW-52 | TCS-QuotaWall REQ-QW-52（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW20 | 2026-12-30T07:54:53Z RV-QW20 | pass | PASS |
| REQ-QW-54 | TCS-QuotaWall REQ-QW-54（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-55 | TCS-QuotaWall REQ-QW-55（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW20 | 2026-12-30T07:54:53Z RV-QW20 | pass | PASS |
| REQ-QW-53 | TCS-QuotaWall REQ-QW-53（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW19 | 2026-12-30T02:55:57Z RV-QW19 | pass | 證據過期 |
| REQ-QW-60 | TCS-QuotaWall REQ-QW-60（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW21 | 2026-12-30T07:54:05Z RV-QW21 | pass | PASS |
| REQ-QW-61 | TCS-QuotaWall REQ-QW-61（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW23 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW23（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW25 | 2026-12-29T16:07:48Z RV-QW25 | pass |  |
|  |  | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW12 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW12（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW28 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-QW-63 | TCS-QuotaWall REQ-QW-63（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW21 | 2026-12-30T07:54:05Z RV-QW21 | pass | PASS |
| REQ-QW-62 | TCS-QuotaWall REQ-QW-62（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW21 | 2026-12-30T07:54:05Z RV-QW21 | pass | PASS |
| REQ-QW-70 | TCS-QuotaWall REQ-QW-70（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW03 | 2026-12-29T21:42:47Z RV-QW03 | pass | 證據過期 |
| REQ-QW-71 | TCS-QuotaWall REQ-QW-71（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW31 | 2026-12-29T21:24:00Z RV-QW31 | pass | 證據過期 |
| REQ-QW-72 | TCS-QuotaWall REQ-QW-72（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW32 | 2026-12-29T22:17:14Z RV-QW32 | pass | 證據過期 |
| REQ-QW-73 | TCS-QuotaWall REQ-QW-73（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW33 | 2026-12-29T22:27:56Z RV-QW33 | pass | 證據過期 |
| REQ-QW-74 | TCS-QuotaWall REQ-QW-74（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW31 | 2026-12-29T21:24:00Z RV-QW31 | pass | 證據過期 |
|  |  | RV-QW33 | 2026-12-29T22:27:56Z RV-QW33 | pass |  |
| REQ-QW-75 | TCS-QuotaWall REQ-QW-75（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW34 | 2026-12-29T21:38:09Z RV-QW34 | pass | 證據過期 |
| REQ-QW-76 | TCS-QuotaWall REQ-QW-76（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW34 | 2026-12-29T21:38:09Z RV-QW34 | pass | 證據過期 |
| REQ-QW-77 | TCS-QuotaWall REQ-QW-77（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW34 | 2026-12-29T21:38:09Z RV-QW34 | pass | 證據過期 |
| REQ-QW-78 | TCS-QuotaWall REQ-QW-78（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW32 | 2026-12-29T22:17:14Z RV-QW32 | pass | 證據過期 |
|  |  | RV-QW36 | 2026-12-29T21:20:20Z RV-QW36 | pass |  |
| REQ-QW-79 | TCS-QuotaWall REQ-QW-79（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW36 | 2026-12-29T21:20:20Z RV-QW36 | pass | 證據過期 |
| REQ-QW-80 | TCS-QuotaWall REQ-QW-80（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW35 | 2026-12-29T21:36:52Z RV-QW35 | pass | 證據過期 |
| REQ-QW-81 | TCS-QuotaWall REQ-QW-81（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW35 | 2026-12-29T21:36:52Z RV-QW35 | pass | 證據過期 |
| REQ-QW-90 | TCS-QuotaWall REQ-QW-90（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-29T21:17:20Z RV-QW90 | pass | 證據過期 |
| REQ-QW-91 | TCS-QuotaWall REQ-QW-91（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-29T21:17:20Z RV-QW90 | pass | 證據過期 |
| REQ-QW-92 | TCS-QuotaWall REQ-QW-92（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-29T21:17:20Z RV-QW90 | pass | 證據過期 |
| REQ-QW-93 | TCS-QuotaWall REQ-QW-93（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-29T21:17:20Z RV-QW90 | pass | 證據過期 |
| REQ-QW-94 | TCS-QuotaWall REQ-QW-94（PRD §16.6 2026-12-22 列） | RV-QW91 | 2026-12-29T22:37:36Z RV-QW91 | pass | 證據過期 |
| REQ-QW-95 | TCS-QuotaWall REQ-QW-95（PRD §16.6 2026-12-22 列） | RV-QW91 | 2026-12-29T22:37:36Z RV-QW91 | pass | 證據過期 |
| REQ-QW-96 | TCS-QuotaWall REQ-QW-96（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-29T21:17:20Z RV-QW90 | pass | 證據過期 |
| REQ-QW-97 | TCS-QuotaWall REQ-QW-97（PRD §16.6 2026-11-20 列） | RV-QW32 | 2026-12-29T22:17:14Z RV-QW32 | pass | 證據過期 |
| REQ-QW-98 | TCS-QuotaWall REQ-QW-98（PRD §16.6 2026-11-20 列） | RV-QW20 | 2026-12-30T07:54:53Z RV-QW20 | pass | PASS |
| REQ-QW-99 | TCS-QuotaWall REQ-QW-99（PRD §16.6 2026-11-20 列） | RV-CT07 | 2026-12-30T02:31:09Z RV-CT07 | pass | 證據過期 |
| REQ-SE-01 | TCS-SideEffectIsolation REQ-SE-01（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE16 | 2026-12-29T21:18:01Z RV-SE16 | pass |  |
| REQ-SE-02 | TCS-SideEffectIsolation REQ-SE-02（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-SE-03 | TCS-SideEffectIsolation REQ-SE-03（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE04 | 2026-12-30T02:55:57Z RV-SE04 | pass |  |
| REQ-SE-04 | TCS-SideEffectIsolation REQ-SE-04（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-SE-05 | TCS-SideEffectIsolation REQ-SE-05（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-SE-06 | TCS-SideEffectIsolation REQ-SE-06（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE04 | 2026-12-30T02:55:57Z RV-SE04 | pass |  |
| REQ-SE-07 | TCS-SideEffectIsolation REQ-SE-07（PRD §16.6 2026-11-20 第二列） | RV-SE06 | 2026-12-29T21:39:39Z RV-SE06 | pass | 證據過期 |
| REQ-SE-08 | TCS-SideEffectIsolation REQ-SE-08（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE06 | 2026-12-29T21:39:39Z RV-SE06 | pass |  |
| REQ-SE-10 | TCS-SideEffectIsolation REQ-SE-10（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-SE-11 | TCS-SideEffectIsolation REQ-SE-11（PRD §16.6 2026-11-20 第二列） | RV-SE05 | 2026-12-30T05:24:51Z RV-SE05 | pass | 未PASS |
|  |  | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） |  |
| REQ-SE-12 | TCS-SideEffectIsolation REQ-SE-12（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE04 | 2026-12-30T02:55:57Z RV-SE04 | pass |  |
|  |  | RV-SE06 | 2026-12-29T21:39:39Z RV-SE06 | pass |  |
| REQ-SE-13 | TCS-SideEffectIsolation REQ-SE-13（PRD §16.6 2026-11-20 第二列） | RV-SE07 | 2026-12-29T21:20:35Z RV-SE07 | pass | 證據過期 |
| REQ-SE-14 | TCS-SideEffectIsolation REQ-SE-14（PRD §16.6 2026-11-20 第二列） | RV-SE08 | 2026-12-29T21:17:33Z RV-SE08 | pass | 證據過期 |
| REQ-SE-15 | TCS-SideEffectIsolation REQ-SE-15（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE09 | 2026-12-30T04:11:38Z RV-SE09 | pass |  |
| REQ-SE-16 | TCS-SideEffectIsolation REQ-SE-16（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE17 | 2026-12-30T02:37:53Z RV-SE17 | pass |  |
| REQ-SE-17 | TCS-SideEffectIsolation REQ-SE-17（PRD §16.6 2026-11-20 第二列） | RV-SE17 | 2026-12-30T02:37:53Z RV-SE17 | pass | 證據過期 |
| REQ-SE-18 | TCS-SideEffectIsolation REQ-SE-18（PRD §16.6 2026-11-20 第二列） | RV-SE04 | 2026-12-30T02:55:57Z RV-SE04 | pass | 證據過期 |
| REQ-SE-20 | TCS-SideEffectIsolation REQ-SE-20（PRD §16.6 2026-11-20 第二列） | RV-SE10 | 2026-12-30T02:22:28Z RV-SE10 | pass | 證據過期 |
| REQ-SE-21 | TCS-SideEffectIsolation REQ-SE-21（PRD §16.6 2026-11-20 第二列） | RV-SE09 | 2026-12-30T04:11:38Z RV-SE09 | pass | 證據過期 |
|  |  | RV-SE10 | 2026-12-30T02:22:28Z RV-SE10 | pass |  |
| REQ-SE-22 | TCS-SideEffectIsolation REQ-SE-22（PRD §16.6 2026-11-20 第二列） | RV-SE10 | 2026-12-30T02:22:28Z RV-SE10 | pass | 證據過期 |
| REQ-SE-23 | TCS-SideEffectIsolation REQ-SE-23（PRD §16.6 2026-11-20 第二列） | RV-SE03 | — | 無有效帳列 | 未PASS |
|  |  | RV-SE11 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-SE-24 | TCS-SideEffectIsolation REQ-SE-24（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE10 | 2026-12-30T02:22:28Z RV-SE10 | pass |  |
| REQ-SE-25 | TCS-SideEffectIsolation REQ-SE-25（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE09 | 2026-12-30T04:11:38Z RV-SE09 | pass |  |
|  |  | RV-SE17 | 2026-12-30T02:37:53Z RV-SE17 | pass |  |
| REQ-SE-26 | TCS-SideEffectIsolation REQ-SE-26（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-SE-27 | TCS-SideEffectIsolation REQ-SE-27（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE09 | 2026-12-30T04:11:38Z RV-SE09 | pass |  |
| REQ-SE-30 | TCS-SideEffectIsolation REQ-SE-30（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 證據過期 |
| REQ-SE-31 | TCS-SideEffectIsolation REQ-SE-31（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 證據過期 |
|  |  | RV-SE18 | 2026-12-30T00:40:44Z RV-SE18 | pass |  |
| REQ-SE-32 | TCS-SideEffectIsolation REQ-SE-32（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 證據過期 |
|  |  | RV-SE13 | 2026-12-29T23:58:34Z RV-SE13 | pass |  |
| REQ-SE-33 | TCS-SideEffectIsolation REQ-SE-33（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 未PASS |
|  |  | RV-SE03 | — | 無有效帳列 |  |
|  |  | RV-SE18 | 2026-12-30T00:40:44Z RV-SE18 | pass |  |
| REQ-SE-34 | TCS-SideEffectIsolation REQ-SE-34（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 證據過期 |
| REQ-SE-35 | TCS-SideEffectIsolation REQ-SE-35（PRD §16.6 2026-11-20 第二列） | RV-SE12 | 2026-12-29T21:18:50Z RV-SE12 | pass | 證據過期 |
| REQ-SE-36 | TCS-SideEffectIsolation REQ-SE-36（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 證據過期 |
| REQ-SE-37 | TCS-SideEffectIsolation REQ-SE-37（PRD §16.6 2026-11-20 第二列） | RV-SE18 | 2026-12-30T00:40:44Z RV-SE18 | pass | 證據過期 |
| REQ-SE-38 | TCS-SideEffectIsolation REQ-SE-38（PRD §16.6 2026-11-20 第二列） | RV-SE03 | — | 無有效帳列 | 未PASS |
| REQ-SE-40 | TCS-SideEffectIsolation REQ-SE-40（PRD §16.6 2026-11-20 第二列） | RV-SE03 | — | 無有效帳列 | 未PASS |
| REQ-SE-41 | TCS-SideEffectIsolation REQ-SE-41（PRD §16.6 2026-11-20 第二列） | RV-SE03 | — | 無有效帳列 | 未PASS |
|  |  | RV-SE13 | 2026-12-29T23:58:34Z RV-SE13 | pass |  |
| REQ-SE-42 | TCS-SideEffectIsolation REQ-SE-42（PRD §16.6 2026-11-20 第二列） | RV-SE13 | 2026-12-29T23:58:34Z RV-SE13 | pass | 證據過期 |
| REQ-SE-50 | TCS-SideEffectIsolation REQ-SE-50（PRD §16.6 2026-11-20 第二列） | RV-SE15 | 2026-12-29T21:14:46Z RV-SE15 | pass | 證據過期 |
| REQ-SE-51 | TCS-SideEffectIsolation REQ-SE-51（PRD §16.6 2026-11-20 第二列） | RV-SE03 | — | 無有效帳列 | 未PASS |
| REQ-SE-52 | TCS-SideEffectIsolation REQ-SE-52（PRD §16.6 2026-11-20 第二列） | RV-SE16 | 2026-12-29T21:18:01Z RV-SE16 | pass | 證據過期 |
| REQ-SE-60 | TCS-SideEffectIsolation REQ-SE-60（PRD §16.6 2026-11-20 第二列） | RV-SE14 | 2026-12-29T22:27:21Z RV-SE14 | pass | 證據過期 |
| REQ-SE-61 | TCS-SideEffectIsolation REQ-SE-61（PRD §16.6 2026-11-20 第二列） | RV-SE14 | 2026-12-29T22:27:21Z RV-SE14 | pass | 證據過期 |

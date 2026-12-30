# PRD 全功能 E2E 對照表

> **程式產生、勿手改**：`python tools/realverify.py coverage --write`（TCS-WorkProgress REQ-WP-81）。
> 來源＝`docs/06_quality/RealVerify_Protocol/prd_population.json`（母體）＋`cases.json`（案例登記）＋
> `docs/06_quality/RealVerify_Result_Ledger.md`（結果帳，判讀規則 REQ-WP-82）＋
> `docs/06_quality/OpenItems_Event_Ledger.jsonl`（long／soak／observe 的 OIR 對帳）。
> 手改會被 `coverage --check` 與 CI 鎖 `tools/tests/test_realverify_prd_coverage.py` 擋下。


條目 555（normal 551、例外 4）｜**未覆蓋 50**｜**未 PASS 405**｜PASS 96

> 證據時效：過期 270 條（計未 PASS）。狀態「證據過期」＝PASS 帳列早於受測程式／案例的最後實質提交，重跑該案例即解。
> 證據時效：RV-ACL1（PASS 2026-12-30T12:35:06Z）⇐ tools/lib/realverify/cases/sched_acl_owner.py 於 2026-12-30T23:00:26+08:00 改動
> 證據時效：RV-AP-CI02（PASS 2026-12-30T11:03:20Z）⇐ tools/lib/autopilot/cifail.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-AP-CI02B（PASS 2026-12-30T08:35:42Z）⇐ tools/lib/autopilot/cifail.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-AP-CI04（PASS 2026-12-30T08:40:12Z）⇐ tools/lib/suite_shard.py 於 2026-12-31T05:19:22+08:00 改動
> 證據時效：RV-AP-CI05（PASS 2026-12-29T20:22:29Z）⇐ tools/lib/autopilot/cifail.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-AP-CI06（PASS 2026-12-30T11:02:57Z）⇐ tools/lib/suite_shard.py 於 2026-12-31T05:19:22+08:00 改動
> 證據時效：RV-AP-CI07（PASS 2026-12-30T10:36:50Z）⇐ tools/lib/autopilot/cifail.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-AP-CI23（PASS 2026-12-30T08:36:18Z）⇐ tools/lib/autopilot/cipreflight.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-AP-CI35（PASS 2026-12-29T21:37:42Z）⇐ tools/ci_wait.py 於 2026-12-30T14:41:44+08:00 改動
> 證據時效：RV-AP-MG01（PASS 2026-12-30T12:15:09Z）⇐ tools/lib/autopilot/repin.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS03（PASS 2026-12-30T08:58:05Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS04（PASS 2026-12-30T08:58:18Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS05（PASS 2026-12-30T09:01:24Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS06（PASS 2026-12-30T10:34:39Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS07（PASS 2026-12-30T09:02:29Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS08（PASS 2026-12-30T09:03:39Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS11（PASS 2026-12-30T09:04:16Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS12（PASS 2026-12-30T09:00:23Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS13（PASS 2026-12-30T08:48:36Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS14（PASS 2026-12-30T08:47:12Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS16（PASS 2026-12-30T09:00:02Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS18（PASS 2026-12-30T10:31:30Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS22（PASS 2026-12-30T08:44:06Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS23（PASS 2026-12-30T08:43:24Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS24（PASS 2026-12-30T08:42:09Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS25（PASS 2026-12-30T08:43:31Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS26（PASS 2026-12-30T08:46:30Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS27（PASS 2026-12-30T08:42:24Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS28（PASS 2026-12-30T08:42:28Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS29（PASS 2026-12-30T08:48:02Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS30（PASS 2026-12-30T08:56:01Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-AS31（PASS 2026-12-30T08:46:32Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-C1（PASS 2026-12-30T10:04:39Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-C2（PASS 2026-12-30T10:24:21Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-C3（PASS 2026-12-30T09:05:19Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-C4（PASS 2026-12-30T10:45:14Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CM1（PASS 2026-12-30T08:48:36Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CM2（PASS 2026-12-30T08:53:50Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CM3（PASS 2026-12-30T08:45:07Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CM4（PASS 2026-12-30T08:55:16Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CT01（PASS 2026-12-30T08:57:04Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CT02（PASS 2026-12-30T08:45:01Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CT03（PASS 2026-12-30T08:45:08Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CT04（PASS 2026-12-30T08:36:28Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CT06（PASS 2026-12-30T08:53:50Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CT08（PASS 2026-12-30T08:41:12Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CT10（PASS 2026-12-30T08:38:23Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CT11（PASS 2026-12-30T08:36:28Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CT12（PASS 2026-12-30T08:43:30Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CTL25（PASS 2026-12-30T09:04:35Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CTL26（PASS 2026-12-30T11:11:07Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CTL27（PASS 2026-12-30T10:35:41Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CTL29（PASS 2026-12-30T13:08:53Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CTL30（PASS 2026-12-30T08:44:07Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CTL31（PASS 2026-12-30T08:38:52Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CTL32（PASS 2026-12-30T08:36:04Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CTL33（PASS 2026-12-30T08:36:04Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-CTL35（PASS 2026-12-30T07:47:48Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-F1（PASS 2026-12-30T09:05:22Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-F2（PASS 2026-12-30T09:06:13Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-F3（PASS 2026-12-30T09:07:20Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-H1（PASS 2026-12-30T08:46:33Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-H2（PASS 2026-12-30T08:48:09Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-H3（PASS 2026-12-30T09:07:54Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-H4（PASS 2026-12-30T09:01:37Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-H5（PASS 2026-12-30T08:58:28Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-HC1（PASS 2026-12-30T10:49:27Z）⇐ tools/run_root_unittests.py 於 2026-12-31T03:11:18+08:00 改動
> 證據時效：RV-HC2（PASS 2026-12-30T09:00:34Z）⇐ tools/run_root_unittests.py 於 2026-12-31T03:11:18+08:00 改動
> 證據時效：RV-HC3（PASS 2026-12-30T10:47:46Z）⇐ tools/run_root_unittests.py 於 2026-12-31T03:11:18+08:00 改動
> 證據時效：RV-HC4（PASS 2026-12-30T10:29:41Z）⇐ tools/run_root_unittests.py 於 2026-12-31T03:11:18+08:00 改動
> 證據時效：RV-HC5（PASS 2026-12-30T10:30:04Z）⇐ tools/run_root_unittests.py 於 2026-12-31T03:11:18+08:00 改動
> 證據時效：RV-HC6（PASS 2026-12-30T08:40:21Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-IW1（PASS 2026-12-30T08:39:20Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-IW2（PASS 2026-12-30T08:40:15Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-IW3（PASS 2026-12-30T08:39:29Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-IW4（PASS 2026-12-30T08:54:32Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-IW5（PASS 2026-12-30T08:40:31Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-K1（PASS 2026-12-30T08:59:11Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-K2（PASS 2026-12-30T05:42:28Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-K3（PASS 2026-12-30T08:46:35Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-K4（PASS 2026-12-30T10:32:21Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-K5（PASS 2026-12-30T10:29:15Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-K6（PASS 2026-12-30T10:28:51Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-K7（PASS 2026-12-30T08:48:07Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-KW1（PASS 2026-12-30T10:30:59Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-KW2（PASS 2026-12-30T10:58:43Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-KW3（PASS 2026-12-30T08:40:39Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-KW4（PASS 2026-12-30T08:41:25Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-KW5（PASS 2026-12-30T08:47:34Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-KW6（PASS 2026-12-30T10:34:15Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-KW7（PASS 2026-12-30T10:04:26Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-KW8（PASS 2026-12-09T17:09:04Z）⇐ tools/lib/sessionctl/keepwarm_run.py 於 2026-12-26T12:48:42+08:00 改動
> 證據時效：RV-L3（PASS 2026-12-30T10:26:35Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LASTSTOP1（PASS 2026-12-30T09:06:18Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LASTSTOP2（PASS 2026-12-30T08:39:43Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LASTSTOP3（PASS 2026-12-30T08:39:01Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LOST1（PASS 2026-12-30T10:21:27Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LOST2（PASS 2026-12-30T10:05:03Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LOST3（PASS 2026-12-30T09:07:53Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LW1（PASS 2026-12-30T08:43:34Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LW2（PASS 2026-12-30T08:38:26Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LW3（PASS 2026-12-30T11:21:41Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-LW4（PASS 2026-12-30T08:48:10Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-N1（PASS 2026-12-30T09:09:51Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-N2（PASS 2026-12-30T09:08:14Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-N3（PASS 2026-12-30T09:09:35Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-N4（PASS 2026-12-30T09:05:10Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-N5（PASS 2026-12-30T10:28:04Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA-S1（PASS 2026-12-30T10:21:56Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-NMA-S2（PASS 2026-12-30T10:11:16Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-NMA-S3（PASS 2026-12-30T10:15:52Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-NMA-S4（PASS 2026-12-30T08:40:41Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-NMA1（PASS 2026-12-30T10:16:38Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA10（PASS 2026-12-30T10:07:41Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA11（PASS 2026-12-30T10:09:17Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA12（PASS 2026-12-30T10:15:52Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA13（PASS 2026-12-30T10:12:12Z）⇐ tools/lib/sessionctl/ruling_io.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA14（PASS 2026-12-30T08:54:49Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA2（PASS 2026-12-30T10:11:49Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA3（PASS 2026-12-30T10:16:20Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA4（PASS 2026-12-30T09:10:08Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA5（PASS 2026-12-30T08:37:42Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA6（PASS 2026-12-30T10:20:18Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA7（PASS 2026-12-30T10:06:38Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA8（PASS 2026-12-30T08:56:35Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-NMA9（PASS 2026-12-30T10:10:57Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-OB4（PASS 2026-12-25T15:58:26Z）⇐ tools/lib/realverify/cases/wp_ob4.py 於 2026-12-26T03:59:46+08:00 改動
> 證據時效：RV-OW1（PASS 2026-12-30T09:02:12Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PB1（PASS 2026-12-30T09:05:01Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PR1（PASS 2026-12-30T09:08:54Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PR2（PASS 2026-12-30T10:25:16Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PR3（PASS 2026-12-29T19:02:30Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX08（PASS 2026-12-30T10:29:59Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX09（PASS 2026-12-30T10:27:12Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX10（PASS 2026-12-30T08:55:42Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX11（PASS 2026-12-30T10:52:56Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX18（PASS 2026-12-30T10:42:16Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX21（PASS 2026-12-30T10:31:54Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX23（PASS 2026-12-30T08:59:46Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX26（PASS 2026-12-30T11:32:01Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX27（PASS 2026-12-30T11:25:20Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX32（PASS 2026-12-30T10:31:29Z）⇐ tools/lib/sandbox_scope.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX33（PASS 2026-12-30T12:58:05Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX44（PASS 2026-12-30T10:51:32Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-PX49（PASS 2026-12-30T10:39:13Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW01（PASS 2026-12-30T09:15:40Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW02（PASS 2026-12-30T11:16:06Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW03（PASS 2026-12-30T10:27:05Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW04（PASS 2026-12-30T09:09:43Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW05（PASS 2026-12-30T11:07:17Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW08（PASS 2026-12-30T11:18:22Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW09（PASS 2026-12-30T02:03:02Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW10（PASS 2026-12-30T11:00:25Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW11（PASS 2026-12-30T09:06:35Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW16（PASS 2026-12-30T09:01:32Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW17（PASS 2026-12-30T10:56:43Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW19（PASS 2026-12-30T02:55:57Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW25（PASS 2026-12-30T09:07:25Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW26（PASS 2026-12-30T08:53:50Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW27（PASS 2026-12-30T10:34:13Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW29（PASS 2026-12-30T10:33:38Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW31（PASS 2026-12-30T08:54:32Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW32（PASS 2026-12-30T10:50:15Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW33（PASS 2026-12-30T08:40:58Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW34（PASS 2026-12-30T10:32:48Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW35（PASS 2026-12-30T10:39:05Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-QW36（PASS 2026-12-30T08:38:49Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW90（PASS 2026-12-30T08:43:00Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-QW91（PASS 2026-12-29T22:37:36Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-R1（PASS 2026-12-30T10:04:00Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-R2（PASS 2026-12-30T08:41:38Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-S1（PASS 2026-12-30T09:06:40Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-S2（PASS 2026-12-30T10:53:04Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-SA1（PASS 2026-12-30T08:47:09Z）⇐ .claude/agents/autosdd-specialist.md 於 2026-12-30T23:00:26+08:00 改動
> 證據時效：RV-SE-NOOP（PASS 2026-12-30T11:33:25Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-SE02（PASS 2026-12-30T01:40:13Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE04（PASS 2026-12-30T02:55:57Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE05（PASS 2026-12-30T10:32:48Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE06（PASS 2026-12-30T10:37:51Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE07（PASS 2026-12-30T09:03:55Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE08（PASS 2026-12-30T08:55:15Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE09（PASS 2026-12-30T04:11:38Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE10（PASS 2026-12-30T02:22:28Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE12（PASS 2026-12-30T10:40:23Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE13（PASS 2026-12-30T13:07:30Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE14（PASS 2026-12-30T08:35:44Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE15（PASS 2026-12-30T08:38:17Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE16（PASS 2026-12-30T10:04:01Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE17（PASS 2026-12-30T02:37:53Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SE18（PASS 2026-12-30T11:33:35Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-SUP07（PASS 2026-12-30T08:48:35Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-SUP08（PASS 2026-12-30T09:09:39Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-T1（PASS 2026-12-30T10:43:29Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-T2（PASS 2026-12-30T10:23:13Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-T3（PASS 2026-12-30T08:40:56Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-W1（PASS 2026-12-30T10:28:27Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-W2（PASS 2026-12-30T08:55:15Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-W3（PASS 2026-12-30T08:43:02Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-W4（PASS 2026-12-30T08:43:59Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-W5（PASS 2026-12-30T08:43:06Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-W7（PASS 2026-12-30T10:04:36Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WB1（PASS 2026-12-30T10:23:10Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP01（PASS 2026-12-30T08:39:48Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP02（PASS 2026-12-30T01:18:50Z）⇐ tools/lib/realverify/cases/wp_e2e_drive.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-WP03（PASS 2026-12-30T01:43:55Z）⇐ tools/lib/realverify/cases/wp_e2e_drive.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-WP04（PASS 2026-12-30T11:18:25Z）⇐ tools/lib/realverify/cases/wp_e2e_drive.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-WP06（PASS 2026-12-30T09:07:08Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP13（PASS 2026-12-30T09:01:04Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP19（PASS 2026-12-30T10:39:39Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP20（PASS 2026-12-30T10:33:10Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP21（PASS 2026-12-30T10:03:59Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP23（PASS 2026-12-30T13:00:44Z）⇐ tools/lib/realverify/cases/wp_e2e_scan.py 於 2026-12-31T04:45:42+08:00 改動
> 證據時效：RV-WP24（PASS 2026-12-30T10:23:12Z）⇐ tools/lib/realverify/cases/wp_e2e_drive.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-WP25（PASS 2026-12-30T10:48:11Z）⇐ tools/lib/realverify/cases/wp_e2e_drive.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-WP26（PASS 2026-12-30T08:35:43Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP27（PASS 2026-12-30T08:42:04Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP32（PASS 2026-12-29T19:27:28Z）⇐ tools/lib/realverify/cases/wp_e2e_cov.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP33（PASS 2026-12-29T19:40:07Z）⇐ tools/lib/realverify/cases/wp_e2e_cov.py 於 2026-12-30T14:41:42+08:00 改動
> 證據時效：RV-WP35（PASS 2026-12-30T10:40:32Z）⇐ tools/lib/realverify/cases/wp_e2e_drive.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-WP40（PASS 2026-12-30T08:37:17Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP41（PASS 2026-12-30T09:05:57Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP44（PASS 2026-12-30T08:37:10Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP45（PASS 2026-12-30T08:41:02Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP46（PASS 2026-12-30T11:02:24Z）⇐ tools/lib/realverify/cases/wp_e2e_drive.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-WP47（PASS 2026-12-30T02:06:24Z）⇐ tools/lib/realverify/cases/wp_e2e_sched.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-WP48（PASS 2026-12-29T22:14:47Z）⇐ tools/lib/realverify/cases/wp_e2e_sched.py 於 2026-12-30T14:41:43+08:00 改動
> 證據時效：RV-WP49（PASS 2026-12-30T08:37:14Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP52（PASS 2026-12-30T09:15:39Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP53（PASS 2026-12-29T22:16:54Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP54（PASS 2026-12-30T08:41:57Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP55（PASS 2026-12-30T08:47:42Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP62（PASS 2026-12-30T09:04:22Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP68（PASS 2026-12-30T07:50:50Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-WP69（PASS 2026-12-30T08:58:06Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-WP70（PASS 2026-12-26T00:07:50Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動
> 證據時效：RV-WP71（PASS 2026-12-30T12:32:48Z）⇐ tools/lib/realverify/cases/wp_s4u.py 於 2026-12-30T23:00:27+08:00 改動
> 證據時效：RV-WP72（PASS 2026-12-30T08:13:49Z）⇐ tools/sessionctl.py 於 2026-12-31T03:10:42+08:00 改動
> 證據時效：RV-WP74（PASS 2026-12-30T21:28:31Z）⇐ tools/realverify.py 於 2026-12-31T05:29:07+08:00 改動

狀態：PASS＝該條目每個 E2E 最近一次有效結果皆 PASS；未PASS＝有案例但缺有效 PASS（含 planned）；未覆蓋＝`e2e` 為空或含 `cases.json` 沒有的 id；例外＝`coverage_params.json` 白名單。

| 條目 | PRD 座標 | E2E id | 最近一次 PASS 帳列 | 最近一次結果 | 狀態 |
|---|---|---|---|---|---|
| A01 | §4.1.1-T5 | RV-PX01 | 2026-12-30T08:37:40Z RV-PX01 | pass | PASS |
| A02 | §4.1.3 | RV-PX02 | 2026-12-30T10:55:00Z RV-PX02 | pass | PASS |
| A03 | §4.1.4 | RV-PX03 | 2026-12-30T10:56:25Z RV-PX03 | pass | PASS |
| A04 | §4.1.5 | RV-PX04 | 2026-12-30T08:36:34Z RV-PX04 | pass | PASS |
| A05 | §4.2.3a | RV-PX05 | 2026-12-30T08:36:47Z RV-PX05 | pass | PASS |
| A06 | §4.2.4 | RV-PX06 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| A07 | §4.2.8 | RV-PX07 | 2026-12-30T08:37:50Z RV-PX07 | pass | PASS |
| A08 | §4.5.5 | RV-PX08 | 2026-12-30T10:29:59Z RV-PX08 | pass | 證據過期 |
| A09 | §4.5.6 | RV-PX09 | 2026-12-30T10:27:12Z RV-PX09 | pass | 證據過期 |
| A10 | §4.5.7 | RV-PX10 | 2026-12-30T08:55:42Z RV-PX10 | pass | 證據過期 |
| A11 | §4.5.8 | RV-PX11 | 2026-12-30T10:52:56Z RV-PX11 | pass | 證據過期 |
| A12 | §4.5.9 | RV-PX12 | 2026-12-30T08:44:26Z RV-PX12 | pass | PASS |
| A13 | §6.2-3 | RV-PX13 | 2026-12-30T08:42:32Z RV-PX13 | pass | PASS |
| A14 | §8-1b | RV-PX14 | 2026-12-30T08:36:48Z RV-PX14 | pass | PASS |
| A15 | §8-4 | RV-PX15 | 2026-12-30T09:03:28Z RV-PX15 | pass | PASS |
| A16 | §8-6 | RV-PX16 | 2026-12-30T11:09:47Z RV-PX16 | pass | PASS |
| A17 | §8-8 | RV-PX12 | 2026-12-30T08:44:26Z RV-PX12 | pass | PASS |
| A18 | §8-10 | RV-PX18 | 2026-12-30T10:42:16Z RV-PX18 | pass | 證據過期 |
| A19 | §8-14 | RV-PX13 | 2026-12-30T08:42:32Z RV-PX13 | pass | PASS |
| A20 | §12-憑證 | RV-PX20 | 2026-12-30T08:39:08Z RV-PX20 | pass | PASS |
| A21 | §12-命令執行 | RV-PX21 | 2026-12-30T10:31:54Z RV-PX21 | pass | 證據過期 |
| A22 | §13-禁令 | RV-PX22 | 2026-12-30T08:54:35Z RV-PX22 | pass | PASS |
| A23 | §11.4 | RV-PX23 | 2026-12-30T08:59:46Z RV-PX23 | pass | 證據過期 |
| A24 | A1 | RV-PX24 | 2026-12-30T08:41:30Z RV-PX24 | pass | PASS |
| A25 | A2 | RV-PX25 | 2026-12-30T08:37:56Z RV-PX25 | pass | PASS |
| A26 | A5a | RV-PX26 | 2026-12-30T11:32:01Z RV-PX26 | pass | 證據過期 |
| A27 | A6 | RV-PX27 | 2026-12-30T11:25:20Z RV-PX27 | pass | 證據過期 |
| A28 | A8 | RV-PX28 | 2026-12-30T08:38:01Z RV-PX28 | pass | PASS |
| A29 | A9 | RV-PX29 | 2026-12-30T08:57:29Z RV-PX29 | pass | PASS |
| A30 | §4.1.1 T3（statusLine 回寫） | RV-PX30 | 2026-12-30T08:38:05Z RV-PX30 | pass | PASS |
| A31 | §4.3 上下文壓縮策略（三 AND） | RV-PX31 | 2026-12-30T09:03:04Z RV-PX31 | pass | PASS |
| A32 | §4.5.4 喚醒策略 AUTO／RESUME／FRESH | RV-PX32 | 2026-12-30T10:31:29Z RV-PX32 | pass | 證據過期 |
| A33 | §4.5.10 醒來確認額度 E1～E5 | RV-PX33 | 2026-12-30T12:58:05Z RV-PX33 | pass | 證據過期 |
| A34 | §6.2 R-6.2-2 CLI 版本相容＋DRY_RUN | RV-PX34 | 2026-12-30T08:43:56Z RV-PX34 | pass | PASS |
| A35 | §8 列 1 非預期 429（推論端） | RV-PX35 | 2026-12-30T08:53:53Z RV-PX35 | pass | PASS |
| A36 | §8 列 12 Prompt injection | RV-PX36 | 2026-12-30T08:42:36Z RV-PX36 | pass | PASS |
| A37 | §8 列 13 CLI 版本升級 | RV-PX34 | 2026-12-30T08:43:56Z RV-PX34 | pass | PASS |
| A38 | §12 權限旗標（不預設 skip-permissions／bypass 需容器偵測） | RV-PX38 | 2026-12-30T08:44:37Z RV-PX38 | pass | PASS |
| A39 | §12 寫入範圍／治理檔禁寫 | RV-PX39 | 2026-12-30T08:57:41Z RV-PX39 | pass | PASS |
| A40 | §12 日誌遮蔽 | RV-PX40 | 2026-12-30T08:38:13Z RV-PX40 | pass | PASS |
| A41 | §11.2 離線模擬器＋性質測試 | RV-PX41 | 2026-12-30T08:36:49Z RV-PX41 | pass | PASS |
| A42 | §11.3 凍結與喚醒（5s／kill -9／喚醒成本／FRESH） | RV-PX42 | 2026-12-30T08:42:53Z RV-PX42 | pass | PASS |
| A43 | §11.7 多實例配額 | RV-PX43 | 2026-12-30T08:38:34Z RV-PX43 | pass | PASS |
| A44 | §15.5 紅線 1～12 | RV-PX44 | 2026-12-30T10:51:32Z RV-PX44 | pass | 證據過期 |
| A45 | 施工圖 A4：R108 BurnDown 增補（擬 §4.2.9 清倉模式） | RV-PX45 | 2026-12-30T08:39:40Z RV-PX45 | pass | PASS |
| A46 | §4.4.3 Agent 硬性預算（turns／wall／quota_pp／×0.5） | RV-PX46 | 2026-12-30T09:02:15Z RV-PX46 | pass | PASS |
| A47 | §3.2 10 態 FSM＋單向鎖存＋轉移圖 | RV-A1 | 2026-12-30T10:24:58Z RV-A1 | pass | PASS |
| A48 | §4.5.2 分片休眠＋時鐘跳躍偵測 | RV-A1 | 2026-12-30T10:24:58Z RV-A1 | pass | PASS |
| A49 | §6.1 啟動自檢不變式 1～13 | RV-BC1 | 2026-12-30T08:36:15Z RV-BC1 | pass | PASS |
| A50 | §8 列 3 git index.lock 陳舊檢查 | RV-IL1 | 2026-12-30T11:57:37Z RV-IL1 | pass | PASS |
| A51 | §11.1 零 Token 遙測 6h 驗證 | RV-SK1 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| A52 | §11.8 24h 端到端 | RV-SK2 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| A53 | §13 使用條款人工檢核 | — | — | — | 例外(human) |
| A54 | 施工圖 A7：R121 無人續跑受控 commit／push（擬 §4.5.11） | — | — | — | 例外(decision_retired) |
| B01 | §16.6 2026-10-10 | RV-PX47 | 2026-12-30T08:38:43Z RV-PX47 | pass | PASS |
| B02 | §16.6 2026-10-11 | RV-PX48 | 2026-12-30T08:36:54Z RV-PX48 | pass | PASS |
| B03 | §16.6 2026-10-14 | RV-PX49 | 2026-12-30T10:39:13Z RV-PX49 | pass | 證據過期 |
| C01 | REQ-SS-01 | RV-CM1 | 2026-12-30T08:48:36Z RV-CM1 | pass | 證據過期 |
| C02 | REQ-SS-02 | — | — | — | 例外(decision_retired) |
| C03 | REQ-SS-03 | RV-KW1 | 2026-12-30T10:30:59Z RV-KW1 | pass | 證據過期 |
|  |  | RV-KW6 | 2026-12-30T10:34:15Z RV-KW6 | pass |  |
| C03b | REQ-SS-03 | RV-KW8 | 2026-12-09T17:09:04Z RV-KW8 | pass | 證據過期 |
| C04 | REQ-SS-04 | RV-KW1 | 2026-12-30T10:30:59Z RV-KW1 | pass | 證據過期 |
| C05 | REQ-SS-05 | RV-C4 | 2026-12-30T10:45:14Z RV-C4 | pass | 證據過期 |
| C06 | REQ-SS-06 | RV-KW5 | 2026-12-30T08:47:34Z RV-KW5 | pass | 證據過期 |
| C07 | REQ-SS-07 | RV-C2 | 2026-12-30T10:24:21Z RV-C2 | pass | 證據過期 |
|  |  | RV-C4 | 2026-12-30T10:45:14Z RV-C4 | pass |  |
| C08 | REQ-SS-08 | RV-W6 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-W6（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| C08b | REQ-SS-08 | RV-LW3 | 2026-12-30T11:21:41Z RV-LW3 | pass | 證據過期 |
| C09 | REQ-SS-09 | RV-KW3 | 2026-12-30T08:40:39Z RV-KW3 | pass | 證據過期 |
|  |  | RV-KW4 | 2026-12-30T08:41:25Z RV-KW4 | pass |  |
| C10 | REQ-SS-10 | RV-LW1 | 2026-12-30T08:43:34Z RV-LW1 | pass | 證據過期 |
| C11 | REQ-SS-11 | RV-LW1 | 2026-12-30T08:43:34Z RV-LW1 | pass | 證據過期 |
| C12 | REQ-SS-12 | RV-LW2 | 2026-12-30T08:38:26Z RV-LW2 | pass | 證據過期 |
|  |  | RV-LW4 | 2026-12-30T08:48:10Z RV-LW4 | pass |  |
|  |  | RV-CT11 | 2026-12-30T08:36:28Z RV-CT11 | pass |  |
| C13 | REQ-SS-13 | RV-CM1 | 2026-12-30T08:48:36Z RV-CM1 | pass | 證據過期 |
|  |  | RV-C1 | 2026-12-30T10:04:39Z RV-C1 | pass |  |
| C14 | REQ-SS-14 | — | — | — | 例外(decision_retired) |
| C15 | REQ-SS-15 | RV-CM2 | 2026-12-30T08:53:50Z RV-CM2 | pass | 證據過期 |
| C16 | REQ-SS-16 | RV-CM1 | 2026-12-30T08:48:36Z RV-CM1 | pass | 證據過期 |
| C17 | REQ-SS-17 | RV-CM3 | 2026-12-30T08:45:07Z RV-CM3 | pass | 證據過期 |
| C18 | REQ-SS-18 | RV-CM4 | 2026-12-30T08:55:16Z RV-CM4 | pass | 證據過期 |
|  |  | RV-F1 | 2026-12-30T09:05:22Z RV-F1 | pass |  |
| C19 | REQ-SS-19 | RV-PR1 | 2026-12-30T09:08:54Z RV-PR1 | pass | 證據過期 |
|  |  | RV-PR2 | 2026-12-30T10:25:16Z RV-PR2 | pass |  |
|  |  | RV-PR3 | 2026-12-29T19:02:30Z RV-PR3 | pass |  |
| C20 | REQ-SS-20 | RV-SC1 | 2026-12-30T07:54:52Z RV-SC1 | pass | 證據過期 |
|  |  | RV-SC2 | 2026-12-30T07:54:35Z RV-SC2 | pass |  |
|  |  | RV-OB4 | 2026-12-25T15:58:26Z RV-OB4 | pass |  |
| C21 | REQ-SS-21 | RV-SC3 | 2026-12-30T08:47:08Z RV-SC3 | pass | PASS |
| D01 | ADR-XPLAT-004 §2.10 | RV-N1 | 2026-12-30T09:09:51Z RV-N1 | pass | 證據過期 |
|  |  | RV-N2 | 2026-12-30T09:08:14Z RV-N2 | pass |  |
|  |  | RV-N3 | 2026-12-30T09:09:35Z RV-N3 | pass |  |
| D02 | ADR-XPLAT-004 §2.11 | RV-N3 | 2026-12-30T09:09:35Z RV-N3 | pass | 證據過期 |
|  |  | RV-N5 | 2026-12-30T10:28:04Z RV-N5 | pass |  |
| D03 | ADR-XPLAT-004 §2.12 | RV-PB1 | 2026-12-30T09:05:01Z RV-PB1 | pass | 證據過期 |
| D04 | ADR-XPLAT-004 §2.13.2 | RV-CM3 | 2026-12-30T08:45:07Z RV-CM3 | pass | 證據過期 |
| D05 | ADR-XPLAT-004 §2.13.3 | RV-N4 | 2026-12-30T09:05:10Z RV-N4 | pass | 證據過期 |
| D06 | ADR-XPLAT-004 §2.13.4-5 | RV-H1 | 2026-12-30T08:46:33Z RV-H1 | pass | 證據過期 |
|  |  | RV-H2 | 2026-12-30T08:48:09Z RV-H2 | pass |  |
|  |  | RV-H3 | 2026-12-30T09:07:54Z RV-H3 | pass |  |
|  |  | RV-H4 | 2026-12-30T09:01:37Z RV-H4 | pass |  |
|  |  | RV-H5 | 2026-12-30T08:58:28Z RV-H5 | pass |  |
|  |  | RV-WP13 | 2026-12-30T09:01:04Z RV-WP13 | pass |  |
| D07 | ADR-XPLAT-004 §2.13.6 D6 | RV-M1 | 2026-12-30T09:08:42Z RV-M1 | pass | PASS |
| D08 | ADR-XPLAT-004 §2.13.6 D7 | RV-T1 | 2026-12-30T10:43:29Z RV-T1 | pass | 證據過期 |
|  |  | RV-T4 | 2026-12-30T08:35:54Z RV-T4 | pass |  |
|  |  | RV-T5 | 2026-12-30T10:24:36Z RV-T5 | pass |  |
|  |  | RV-WP27 | 2026-12-30T08:42:04Z RV-WP27 | pass |  |
| D09 | ADR-XPLAT-004 §2.13.7 | RV-T3 | 2026-12-30T08:40:56Z RV-T3 | pass | 證據過期 |
| D10 | ADR-XPLAT-004 §2.14 | RV-M2 | 2026-12-30T09:02:53Z RV-M2 | pass | 證據過期 |
|  |  | RV-C3 | 2026-12-30T09:05:19Z RV-C3 | pass |  |
| D11 | ADR-XPLAT-004 §2.14 G3 | RV-LW3 | 2026-12-30T11:21:41Z RV-LW3 | pass | 證據過期 |
|  |  | RV-LW2 | 2026-12-30T08:38:26Z RV-LW2 | pass |  |
| D12 | ADR-XPLAT-004 §2.14 推送快層 | RV-PP1 | 2026-12-30T07:55:46Z RV-PP1 | pass | PASS |
| D13 | ADR-XPLAT-004 §2.15 | RV-R1 | 2026-12-30T10:04:00Z RV-R1 | pass | 證據過期 |
|  |  | RV-R2 | 2026-12-30T08:41:38Z RV-R2 | pass |  |
|  |  | RV-R2 | 2026-12-30T08:41:38Z RV-R2 | pass |  |
| D14 | ADR-XPLAT-004 §2.16 | RV-WB1 | 2026-12-30T10:23:10Z RV-WB1 | pass | 證據過期 |
| D15 | ADR-XPLAT-004 §2.17 | RV-K1 | 2026-12-30T08:59:11Z RV-K1 | pass | 未PASS |
|  |  | RV-K2 | 2026-12-30T05:42:28Z family=sessionctl_park | pass |  |
|  |  | RV-K3 | 2026-12-30T08:46:35Z RV-K3 | pass |  |
|  |  | RV-K4 | 2026-12-30T10:32:21Z RV-K4 | pass |  |
|  |  | RV-K5 | 2026-12-30T10:29:15Z RV-K5 | pass |  |
|  |  | RV-K6 | 2026-12-30T10:28:51Z RV-K6 | pass |  |
|  |  | RV-K7 | 2026-12-30T08:48:07Z RV-K7 | pass |  |
|  |  | RV-N5 | 2026-12-30T10:28:04Z RV-N5 | pass |  |
|  |  | RV-OB5 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）） |  |
| D16 | ADR-XPLAT-004 §2.18 D1 | RV-S1 | 2026-12-30T09:06:40Z RV-S1 | pass | 未PASS |
|  |  | RV-S2 | 2026-12-30T10:53:04Z RV-S2 | pass |  |
|  |  | RV-W1 | 2026-12-30T10:28:27Z RV-W1 | pass |  |
|  |  | RV-W2 | 2026-12-30T08:55:15Z RV-W2 | pass |  |
|  |  | RV-W3 | 2026-12-30T08:43:02Z RV-W3 | pass |  |
|  |  | RV-W4 | 2026-12-30T08:43:59Z RV-W4 | pass |  |
|  |  | RV-W5 | 2026-12-30T08:43:06Z RV-W5 | pass |  |
|  |  | RV-W6 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-W6（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-W7 | 2026-12-30T10:04:36Z RV-W7 | pass |  |
| D17 | ADR-XPLAT-004 §2.18 D2 | RV-C1 | 2026-12-30T10:04:39Z RV-C1 | pass | 證據過期 |
| D18 | ADR-XPLAT-004 §2.18 D3-4 | RV-F1 | 2026-12-30T09:05:22Z RV-F1 | pass | 證據過期 |
|  |  | RV-F2 | 2026-12-30T09:06:13Z RV-F2 | pass |  |
|  |  | RV-F3 | 2026-12-30T09:07:20Z RV-F3 | pass |  |
|  |  | RV-WP62 | 2026-12-30T09:04:22Z RV-WP62 | pass |  |
|  |  | RV-UI1 | 2026-12-30T08:47:40Z RV-UI1 | pass |  |
| D19 | 半路停工判準 | RV-P2 | 2026-12-30T08:56:25Z RV-P2 | pass | PASS |
| D20 | 散文交棒 Stop 守衛 | RV-P1 | 2026-12-30T08:47:38Z RV-P1 | pass | PASS |
| REQ-WP-01 | TCS-WorkProgress REQ-WP-01 | RV-T4 | 2026-12-30T08:35:54Z RV-T4 | pass | PASS |
|  |  | RV-WP43 | 2026-12-30T08:40:05Z RV-WP43 | pass |  |
| REQ-WP-02 | TCS-WorkProgress REQ-WP-02 | RV-WP50 | 2026-12-30T08:37:27Z RV-WP50 | pass | PASS |
| REQ-WP-03 | TCS-WorkProgress REQ-WP-03 | RV-WP03 | 2026-12-30T01:43:55Z RV-WP03 | pass | 證據過期 |
|  |  | RV-WP46 | 2026-12-30T11:02:24Z RV-WP46 | pass |  |
| REQ-WP-04 | TCS-WorkProgress REQ-WP-04 | RV-WP01 | 2026-12-30T08:39:48Z RV-WP01 | pass | 證據過期 |
| REQ-WP-05 | TCS-WorkProgress REQ-WP-05 | RV-WP04 | 2026-12-30T11:18:25Z RV-WP04 | pass | 證據過期 |
|  |  | RV-WP33 | 2026-12-29T19:40:07Z RV-WP33 | pass |  |
| REQ-WP-06 | TCS-WorkProgress REQ-WP-06 | RV-WP50 | 2026-12-30T08:37:27Z RV-WP50 | pass | PASS |
| REQ-WP-07 | TCS-WorkProgress REQ-WP-07 | RV-WP43 | 2026-12-30T08:40:05Z RV-WP43 | pass | PASS |
| REQ-WP-08 | TCS-WorkProgress REQ-WP-08 | RV-WP03 | 2026-12-30T01:43:55Z RV-WP03 | pass | 證據過期 |
|  |  | RV-WP46 | 2026-12-30T11:02:24Z RV-WP46 | pass |  |
| REQ-WP-09 | TCS-WorkProgress REQ-WP-09 | RV-WP49 | 2026-12-30T08:37:14Z RV-WP49 | pass | 證據過期 |
| REQ-WP-10 | TCS-WorkProgress REQ-WP-10 | RV-WP02 | 2026-12-30T01:18:50Z RV-WP02 | pass | 證據過期 |
| REQ-WP-11 | TCS-WorkProgress REQ-WP-11 | RV-WP03 | 2026-12-30T01:43:55Z RV-WP03 | pass | 證據過期 |
| REQ-WP-12 | TCS-WorkProgress REQ-WP-12 | RV-WP24 | 2026-12-30T10:23:12Z RV-WP24 | pass | 證據過期 |
| REQ-WP-13 | TCS-WorkProgress REQ-WP-13 | RV-WP25 | 2026-12-30T10:48:11Z RV-WP25 | pass | 證據過期 |
| REQ-WP-14 | TCS-WorkProgress REQ-WP-14 | RV-WP05 | 2026-12-30T00:10:41Z RV-WP05 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-15 | TCS-WorkProgress REQ-WP-15 | RV-WP04 | 2026-12-30T11:18:25Z RV-WP04 | pass | 證據過期 |
|  |  | RV-WP21 | 2026-12-30T10:03:59Z RV-WP21 | pass |  |
| REQ-WP-16 | TCS-WorkProgress REQ-WP-16 | RV-WP21 | 2026-12-30T10:03:59Z RV-WP21 | pass | 證據過期 |
|  |  | RV-WP44 | 2026-12-30T08:37:10Z RV-WP44 | pass |  |
| REQ-WP-17 | TCS-WorkProgress REQ-WP-17 | RV-WP23 | 2026-12-30T13:00:44Z RV-WP23 | pass | 證據過期 |
| REQ-WP-18 | TCS-WorkProgress REQ-WP-18 | RV-WP02 | 2026-12-30T01:18:50Z RV-WP02 | pass | 證據過期 |
| REQ-WP-19 | TCS-WorkProgress REQ-WP-19 | RV-WP47 | 2026-12-30T02:06:24Z RV-WP47 | pass | 證據過期 |
| REQ-WP-20 | TCS-WorkProgress REQ-WP-20 | RV-WP06 | 2026-12-30T09:07:08Z RV-WP06 | pass | 證據過期 |
|  |  | RV-WP41 | 2026-12-30T09:05:57Z RV-WP41 | pass |  |
| REQ-WP-21 | TCS-WorkProgress REQ-WP-21 | RV-WP06 | 2026-12-30T09:07:08Z RV-WP06 | pass | 證據過期 |
| REQ-WP-22 | TCS-WorkProgress REQ-WP-22 | RV-WP06 | 2026-12-30T09:07:08Z RV-WP06 | pass | 證據過期 |
| REQ-WP-23 | TCS-WorkProgress REQ-WP-23 | RV-WP06 | 2026-12-30T09:07:08Z RV-WP06 | pass | 證據過期 |
|  |  | RV-WP22 | 2026-12-30T08:36:07Z RV-WP22 | pass |  |
| REQ-WP-24 | TCS-WorkProgress REQ-WP-24 | RV-WP06 | 2026-12-30T09:07:08Z RV-WP06 | pass | 證據過期 |
|  |  | RV-WP55 | 2026-12-30T08:47:42Z RV-WP55 | pass |  |
| REQ-WP-25 | TCS-WorkProgress REQ-WP-25 | RV-WP06 | 2026-12-30T09:07:08Z RV-WP06 | pass | 證據過期 |
|  |  | RV-WP45 | 2026-12-30T08:41:02Z RV-WP45 | pass |  |
| REQ-WP-26 | TCS-WorkProgress REQ-WP-26 | RV-WP48 | 2026-12-29T22:14:47Z RV-WP48 | pass | 證據過期 |
| REQ-WP-27 | TCS-WorkProgress REQ-WP-27 | RV-WP55 | 2026-12-30T08:47:42Z RV-WP55 | pass | 證據過期 |
| REQ-WP-28 | TCS-WorkProgress REQ-WP-28 | RV-WP55 | 2026-12-30T08:47:42Z RV-WP55 | pass | 未PASS |
|  |  | RV-WP56 | 2026-12-16T10:06:30Z RV-WP56 | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-30 | TCS-WorkProgress REQ-WP-30 | RV-WP19 | 2026-12-30T10:39:39Z RV-WP19 | pass | 證據過期 |
| REQ-WP-31 | TCS-WorkProgress REQ-WP-31 | RV-WP19 | 2026-12-30T10:39:39Z RV-WP19 | pass | 證據過期 |
| REQ-WP-32 | TCS-WorkProgress REQ-WP-32 | RV-WP20 | 2026-12-30T10:33:10Z RV-WP20 | pass | 證據過期 |
| REQ-WP-33 | TCS-WorkProgress REQ-WP-33 | RV-WP26 | 2026-12-30T08:35:43Z RV-WP26 | pass | 證據過期 |
| REQ-WP-34 | TCS-WorkProgress REQ-WP-34 | RV-WP20 | 2026-12-30T10:33:10Z RV-WP20 | pass | 證據過期 |
| REQ-WP-35 | TCS-WorkProgress REQ-WP-35 | RV-R2 | 2026-12-30T08:41:38Z RV-R2 | pass | 證據過期 |
| REQ-WP-36 | TCS-WorkProgress REQ-WP-36 | RV-WP20 | 2026-12-30T10:33:10Z RV-WP20 | pass | 證據過期 |
| REQ-WP-40 | TCS-WorkProgress REQ-WP-40 | RV-T4 | 2026-12-30T08:35:54Z RV-T4 | pass | PASS |
| REQ-WP-41 | TCS-WorkProgress REQ-WP-41 | RV-T5 | 2026-12-30T10:24:36Z RV-T5 | pass | PASS |
| REQ-WP-42 | TCS-WorkProgress REQ-WP-42 | RV-T5 | 2026-12-30T10:24:36Z RV-T5 | pass | 證據過期 |
|  |  | RV-WP27 | 2026-12-30T08:42:04Z RV-WP27 | pass |  |
| REQ-WP-43 | TCS-WorkProgress REQ-WP-43 | RV-WP27 | 2026-12-30T08:42:04Z RV-WP27 | pass | 證據過期 |
| REQ-WP-44 | TCS-WorkProgress REQ-WP-44 | RV-WP09 | 2026-12-30T08:37:06Z RV-WP09 | pass | PASS |
| REQ-WP-45 | TCS-WorkProgress REQ-WP-45 | RV-KW8 | 2026-12-09T17:09:04Z RV-KW8 | pass | 證據過期 |
| REQ-WP-46 | TCS-WorkProgress REQ-WP-46 | RV-KW9 | — | 無有效帳列 | 未PASS |
| REQ-WP-47 | TCS-WorkProgress REQ-WP-47 | RV-IL1 | 2026-12-30T11:57:37Z RV-IL1 | pass | PASS |
| REQ-WP-48 | TCS-WorkProgress REQ-WP-48 | RV-WP13 | 2026-12-30T09:01:04Z RV-WP13 | pass | 證據過期 |
| REQ-WP-49 | TCS-WorkProgress REQ-WP-49 | RV-PB1 | 2026-12-30T09:05:01Z RV-PB1 | pass | 證據過期 |
| REQ-WP-50 | TCS-WorkProgress REQ-WP-50 | RV-WB1 | 2026-12-30T10:23:10Z RV-WB1 | pass | 證據過期 |
| REQ-WP-51 | TCS-WorkProgress REQ-WP-51 | RV-PR3 | 2026-12-29T19:02:30Z RV-PR3 | pass | 證據過期 |
| REQ-WP-52 | TCS-WorkProgress REQ-WP-52 | RV-L3 | 2026-12-30T10:26:35Z RV-L3 | pass | 證據過期 |
|  |  | RV-UI1 | 2026-12-30T08:47:40Z RV-UI1 | pass |  |
| REQ-WP-53 | TCS-WorkProgress REQ-WP-53 | RV-WP03 | 2026-12-30T01:43:55Z RV-WP03 | pass | 未PASS |
|  |  | RV-WP42 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-54 | TCS-WorkProgress REQ-WP-54 | RV-WP52 | 2026-12-30T09:15:39Z RV-WP52 | pass | 證據過期 |
| REQ-WP-55 | TCS-WorkProgress REQ-WP-55 | RV-WP52 | 2026-12-30T09:15:39Z RV-WP52 | pass | 證據過期 |
|  |  | RV-WP53 | 2026-12-29T22:16:54Z RV-WP53 | pass |  |
| REQ-WP-56 | TCS-WorkProgress REQ-WP-56 | RV-WP52 | 2026-12-30T09:15:39Z RV-WP52 | pass | 證據過期 |
|  |  | RV-WP54 | 2026-12-30T08:41:57Z RV-WP54 | pass |  |
| REQ-WP-57 | TCS-WorkProgress REQ-WP-57 | RV-WP53 | 2026-12-29T22:16:54Z RV-WP53 | pass | 證據過期 |
| REQ-WP-58 | TCS-WorkProgress REQ-WP-58 | RV-WP52 | 2026-12-30T09:15:39Z RV-WP52 | pass | 證據過期 |
| REQ-WP-59 | TCS-WorkProgress REQ-WP-59 | RV-WP54 | 2026-12-30T08:41:57Z RV-WP54 | pass | 證據過期 |
| REQ-WP-60 | TCS-WorkProgress REQ-WP-60 | RV-WP30 | 2026-12-25T23:52:48Z RV-WP30 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-61 | TCS-WorkProgress REQ-WP-61 | RV-WP30 | 2026-12-25T23:52:48Z RV-WP30 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-62 | TCS-WorkProgress REQ-WP-62 | RV-WP35 | 2026-12-30T10:40:32Z RV-WP35 | pass | 證據過期 |
| REQ-WP-63 | TCS-WorkProgress REQ-WP-63 | RV-WP31 | 2026-12-30T08:57:19Z RV-WP31 | pass | PASS |
| REQ-WP-64 | TCS-WorkProgress REQ-WP-64 | RV-WP33 | 2026-12-29T19:40:07Z RV-WP33 | pass | 證據過期 |
|  |  | RV-WP32 | 2026-12-29T19:27:28Z RV-WP32 | pass |  |
| REQ-WP-65 | TCS-WorkProgress REQ-WP-65 | RV-WP34 | 2026-12-30T11:32:48Z RV-WP34 | pass | PASS |
| REQ-WP-66 | TCS-WorkProgress REQ-WP-66 | RV-WP36 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-WP-70 | TCS-WorkProgress REQ-WP-70 | RV-WP40 | 2026-12-30T08:37:17Z RV-WP40 | pass | 證據過期 |
| REQ-WP-71 | TCS-WorkProgress REQ-WP-71 | RV-WP40 | 2026-12-30T08:37:17Z RV-WP40 | pass | 證據過期 |
| REQ-WP-72 | TCS-WorkProgress REQ-WP-72 | RV-WP40 | 2026-12-30T08:37:17Z RV-WP40 | pass | 證據過期 |
| REQ-WP-73 | TCS-WorkProgress REQ-WP-73 | RV-WP40 | 2026-12-30T08:37:17Z RV-WP40 | pass | 證據過期 |
| REQ-WP-74 | TCS-WorkProgress REQ-WP-74 | RV-WP41 | 2026-12-30T09:05:57Z RV-WP41 | pass | 證據過期 |
| REQ-WP-75 | TCS-WorkProgress REQ-WP-75 | RV-WP41 | 2026-12-30T09:05:57Z RV-WP41 | pass | 證據過期 |
| REQ-WP-76 | TCS-WorkProgress REQ-WP-76 | RV-WP40 | 2026-12-30T08:37:17Z RV-WP40 | pass | 未PASS |
|  |  | RV-WP42 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-77 | TCS-WorkProgress REQ-WP-77 | RV-WP40 | 2026-12-30T08:37:17Z RV-WP40 | pass | 未PASS |
|  |  | RV-WP42 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-78 | TCS-WorkProgress REQ-WP-78 | RV-WP21 | 2026-12-30T10:03:59Z RV-WP21 | pass | 證據過期 |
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
| REQ-WP-91 | TCS-WorkProgress REQ-WP-91 | RV-UI1 | 2026-12-30T08:47:40Z RV-UI1 | pass | PASS |
| REQ-WP-92 | TCS-WorkProgress REQ-WP-92 | RV-WP62 | 2026-12-30T09:04:22Z RV-WP62 | pass | 證據過期 |
| REQ-WP-93 | TCS-WorkProgress REQ-WP-93 | RV-PP1 | 2026-12-30T07:55:46Z RV-PP1 | pass | PASS |
| REQ-WP-94 | TCS-WorkProgress REQ-WP-94 | RV-BC1 | 2026-12-30T08:36:15Z RV-BC1 | pass | PASS |
| REQ-WP-95 | TCS-WorkProgress REQ-WP-95 | RV-SC3 | 2026-12-30T08:47:08Z RV-SC3 | pass | PASS |
| REQ-WP-96 | TCS-WorkProgress REQ-WP-96 | RV-PX01 | 2026-12-30T08:37:40Z RV-PX01 | pass | 未PASS |
|  |  | RV-PX02 | 2026-12-30T10:55:00Z RV-PX02 | pass |  |
|  |  | RV-PX03 | 2026-12-30T10:56:25Z RV-PX03 | pass |  |
|  |  | RV-PX04 | 2026-12-30T08:36:34Z RV-PX04 | pass |  |
|  |  | RV-PX05 | 2026-12-30T08:36:47Z RV-PX05 | pass |  |
|  |  | RV-PX06 | — | fail（帳列失敗案例欄含此案例） |  |
|  |  | RV-PX07 | 2026-12-30T08:37:50Z RV-PX07 | pass |  |
|  |  | RV-PX08 | 2026-12-30T10:29:59Z RV-PX08 | pass |  |
|  |  | RV-PX09 | 2026-12-30T10:27:12Z RV-PX09 | pass |  |
|  |  | RV-PX10 | 2026-12-30T08:55:42Z RV-PX10 | pass |  |
|  |  | RV-PX11 | 2026-12-30T10:52:56Z RV-PX11 | pass |  |
|  |  | RV-PX12 | 2026-12-30T08:44:26Z RV-PX12 | pass |  |
|  |  | RV-PX13 | 2026-12-30T08:42:32Z RV-PX13 | pass |  |
|  |  | RV-PX14 | 2026-12-30T08:36:48Z RV-PX14 | pass |  |
|  |  | RV-PX15 | 2026-12-30T09:03:28Z RV-PX15 | pass |  |
|  |  | RV-PX16 | 2026-12-30T11:09:47Z RV-PX16 | pass |  |
|  |  | RV-PX18 | 2026-12-30T10:42:16Z RV-PX18 | pass |  |
|  |  | RV-PX20 | 2026-12-30T08:39:08Z RV-PX20 | pass |  |
|  |  | RV-PX21 | 2026-12-30T10:31:54Z RV-PX21 | pass |  |
|  |  | RV-PX22 | 2026-12-30T08:54:35Z RV-PX22 | pass |  |
|  |  | RV-PX23 | 2026-12-30T08:59:46Z RV-PX23 | pass |  |
|  |  | RV-PX24 | 2026-12-30T08:41:30Z RV-PX24 | pass |  |
|  |  | RV-PX25 | 2026-12-30T08:37:56Z RV-PX25 | pass |  |
|  |  | RV-PX26 | 2026-12-30T11:32:01Z RV-PX26 | pass |  |
|  |  | RV-PX27 | 2026-12-30T11:25:20Z RV-PX27 | pass |  |
|  |  | RV-PX28 | 2026-12-30T08:38:01Z RV-PX28 | pass |  |
|  |  | RV-PX29 | 2026-12-30T08:57:29Z RV-PX29 | pass |  |
|  |  | RV-PX30 | 2026-12-30T08:38:05Z RV-PX30 | pass |  |
|  |  | RV-PX31 | 2026-12-30T09:03:04Z RV-PX31 | pass |  |
|  |  | RV-PX32 | 2026-12-30T10:31:29Z RV-PX32 | pass |  |
|  |  | RV-PX33 | 2026-12-30T12:58:05Z RV-PX33 | pass |  |
|  |  | RV-PX34 | 2026-12-30T08:43:56Z RV-PX34 | pass |  |
|  |  | RV-PX35 | 2026-12-30T08:53:53Z RV-PX35 | pass |  |
|  |  | RV-PX36 | 2026-12-30T08:42:36Z RV-PX36 | pass |  |
|  |  | RV-PX38 | 2026-12-30T08:44:37Z RV-PX38 | pass |  |
|  |  | RV-PX39 | 2026-12-30T08:57:41Z RV-PX39 | pass |  |
|  |  | RV-PX40 | 2026-12-30T08:38:13Z RV-PX40 | pass |  |
|  |  | RV-PX41 | 2026-12-30T08:36:49Z RV-PX41 | pass |  |
|  |  | RV-PX42 | 2026-12-30T08:42:53Z RV-PX42 | pass |  |
|  |  | RV-PX43 | 2026-12-30T08:38:34Z RV-PX43 | pass |  |
|  |  | RV-PX44 | 2026-12-30T10:51:32Z RV-PX44 | pass |  |
|  |  | RV-PX45 | 2026-12-30T08:39:40Z RV-PX45 | pass |  |
|  |  | RV-PX46 | 2026-12-30T09:02:15Z RV-PX46 | pass |  |
|  |  | RV-PX47 | 2026-12-30T08:38:43Z RV-PX47 | pass |  |
|  |  | RV-PX48 | 2026-12-30T08:36:54Z RV-PX48 | pass |  |
|  |  | RV-PX49 | 2026-12-30T10:39:13Z RV-PX49 | pass |  |
| REQ-WP-97 | TCS-WorkProgress REQ-WP-97 | RV-SK1 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SK2 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-98 | TCS-WorkProgress REQ-WP-98 | RV-WP53 | 2026-12-29T22:16:54Z RV-WP53 | pass | 證據過期 |
| REQ-WP-99 | TCS-WorkProgress REQ-WP-99 | RV-WP68 | 2026-12-30T07:50:50Z RV-WP68 | pass | 證據過期 |
| REQ-WP-100 | TCS-WorkProgress REQ-WP-100 | RV-PX01 | 2026-12-30T08:37:40Z RV-PX01 | pass | 未PASS |
|  |  | RV-PX02 | 2026-12-30T10:55:00Z RV-PX02 | pass |  |
|  |  | RV-PX03 | 2026-12-30T10:56:25Z RV-PX03 | pass |  |
|  |  | RV-PX04 | 2026-12-30T08:36:34Z RV-PX04 | pass |  |
|  |  | RV-PX05 | 2026-12-30T08:36:47Z RV-PX05 | pass |  |
|  |  | RV-PX06 | — | fail（帳列失敗案例欄含此案例） |  |
|  |  | RV-PX07 | 2026-12-30T08:37:50Z RV-PX07 | pass |  |
|  |  | RV-PX08 | 2026-12-30T10:29:59Z RV-PX08 | pass |  |
|  |  | RV-PX09 | 2026-12-30T10:27:12Z RV-PX09 | pass |  |
|  |  | RV-PX10 | 2026-12-30T08:55:42Z RV-PX10 | pass |  |
|  |  | RV-PX11 | 2026-12-30T10:52:56Z RV-PX11 | pass |  |
|  |  | RV-PX12 | 2026-12-30T08:44:26Z RV-PX12 | pass |  |
|  |  | RV-PX13 | 2026-12-30T08:42:32Z RV-PX13 | pass |  |
|  |  | RV-PX14 | 2026-12-30T08:36:48Z RV-PX14 | pass |  |
|  |  | RV-PX15 | 2026-12-30T09:03:28Z RV-PX15 | pass |  |
|  |  | RV-PX16 | 2026-12-30T11:09:47Z RV-PX16 | pass |  |
|  |  | RV-PX18 | 2026-12-30T10:42:16Z RV-PX18 | pass |  |
|  |  | RV-PX20 | 2026-12-30T08:39:08Z RV-PX20 | pass |  |
|  |  | RV-PX21 | 2026-12-30T10:31:54Z RV-PX21 | pass |  |
|  |  | RV-PX22 | 2026-12-30T08:54:35Z RV-PX22 | pass |  |
|  |  | RV-PX23 | 2026-12-30T08:59:46Z RV-PX23 | pass |  |
|  |  | RV-PX24 | 2026-12-30T08:41:30Z RV-PX24 | pass |  |
|  |  | RV-PX25 | 2026-12-30T08:37:56Z RV-PX25 | pass |  |
|  |  | RV-PX26 | 2026-12-30T11:32:01Z RV-PX26 | pass |  |
|  |  | RV-PX27 | 2026-12-30T11:25:20Z RV-PX27 | pass |  |
|  |  | RV-PX28 | 2026-12-30T08:38:01Z RV-PX28 | pass |  |
|  |  | RV-PX29 | 2026-12-30T08:57:29Z RV-PX29 | pass |  |
|  |  | RV-PX30 | 2026-12-30T08:38:05Z RV-PX30 | pass |  |
|  |  | RV-PX31 | 2026-12-30T09:03:04Z RV-PX31 | pass |  |
|  |  | RV-PX32 | 2026-12-30T10:31:29Z RV-PX32 | pass |  |
|  |  | RV-PX33 | 2026-12-30T12:58:05Z RV-PX33 | pass |  |
|  |  | RV-PX34 | 2026-12-30T08:43:56Z RV-PX34 | pass |  |
|  |  | RV-PX35 | 2026-12-30T08:53:53Z RV-PX35 | pass |  |
|  |  | RV-PX36 | 2026-12-30T08:42:36Z RV-PX36 | pass |  |
|  |  | RV-PX38 | 2026-12-30T08:44:37Z RV-PX38 | pass |  |
|  |  | RV-PX39 | 2026-12-30T08:57:41Z RV-PX39 | pass |  |
|  |  | RV-PX40 | 2026-12-30T08:38:13Z RV-PX40 | pass |  |
|  |  | RV-PX41 | 2026-12-30T08:36:49Z RV-PX41 | pass |  |
|  |  | RV-PX42 | 2026-12-30T08:42:53Z RV-PX42 | pass |  |
|  |  | RV-PX43 | 2026-12-30T08:38:34Z RV-PX43 | pass |  |
|  |  | RV-PX44 | 2026-12-30T10:51:32Z RV-PX44 | pass |  |
|  |  | RV-PX45 | 2026-12-30T08:39:40Z RV-PX45 | pass |  |
|  |  | RV-PX46 | 2026-12-30T09:02:15Z RV-PX46 | pass |  |
|  |  | RV-PX47 | 2026-12-30T08:38:43Z RV-PX47 | pass |  |
|  |  | RV-PX48 | 2026-12-30T08:36:54Z RV-PX48 | pass |  |
|  |  | RV-PX49 | 2026-12-30T10:39:13Z RV-PX49 | pass |  |
|  |  | RV-WP69 | 2026-12-30T08:58:06Z RV-WP69 | pass |  |
| REQ-WP-101 | TCS-WorkProgress REQ-WP-101 | RV-WP53 | 2026-12-29T22:16:54Z RV-WP53 | pass | 證據過期 |
| REQ-WP-103 | TCS-WorkProgress REQ-WP-103 | RV-WP04 | 2026-12-30T11:18:25Z RV-WP04 | pass | 證據過期 |
|  |  | RV-WP46 | 2026-12-30T11:02:24Z RV-WP46 | pass |  |
| REQ-WP-104 | TCS-WorkProgress REQ-WP-104 | RV-WP04 | 2026-12-30T11:18:25Z RV-WP04 | pass | 證據過期 |
|  |  | RV-WP46 | 2026-12-30T11:02:24Z RV-WP46 | pass |  |
|  |  | RV-WP33 | 2026-12-29T19:40:07Z RV-WP33 | pass |  |
| REQ-WP-105 | TCS-WorkProgress REQ-WP-105 | RV-WP70 | 2026-12-26T00:07:50Z RV-WP70 | pass | 證據過期 |
| REQ-WP-106 | TCS-WorkProgress REQ-WP-106 | RV-WP70 | 2026-12-26T00:07:50Z RV-WP70 | pass | 證據過期 |
| REQ-WP-107 | TCS-WorkProgress REQ-WP-107 | RV-WP70 | 2026-12-26T00:07:50Z RV-WP70 | pass | 證據過期 |
| REQ-WP-108 | TCS-WorkProgress REQ-WP-108 | RV-WP71 | 2026-12-30T12:32:48Z RV-WP71 | pass | 證據過期 |
| REQ-WP-109 | TCS-WorkProgress REQ-WP-109 | RV-WP72 | 2026-12-30T08:13:49Z RV-WP72 | pass | 證據過期 |
| REQ-WP-126 | TCS-WorkProgress REQ-WP-126 | RV-WP74 | 2026-12-30T21:28:31Z RV-WP74 | pass | 證據過期 |
| REQ-WP-127 | TCS-WorkProgress REQ-WP-127 | RV-WP74 | 2026-12-30T21:28:31Z RV-WP74 | pass | 證據過期 |
| REQ-WP-110 | TCS-WorkProgress REQ-WP-110 | RV-WP73 | 2026-12-30T11:01:17Z RV-WP73 | pass | PASS |
| REQ-WP-111 | TCS-WorkProgress REQ-WP-111 | RV-PX26 | 2026-12-30T11:32:01Z RV-PX26 | pass | 未PASS |
|  |  | RV-PX27 | 2026-12-30T11:25:20Z RV-PX27 | pass |  |
|  |  | RV-PX49 | 2026-12-30T10:39:13Z RV-PX49 | pass |  |
|  |  | RV-WP42 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-WP-112 | TCS-WorkProgress REQ-WP-112 | RV-WP33 | 2026-12-29T19:40:07Z RV-WP33 | pass | 證據過期 |
|  |  | RV-WP32 | 2026-12-29T19:27:28Z RV-WP32 | pass |  |
| REQ-WP-102 | TCS-WorkProgress REQ-WP-102 | RV-WP68 | 2026-12-30T07:50:50Z RV-WP68 | pass | 證據過期 |
| REQ-QW-01 | TCS-QuotaWall REQ-QW-01（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-30T09:15:40Z RV-QW01 | pass | 證據過期 |
| REQ-QW-02 | TCS-QuotaWall REQ-QW-02（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-30T09:15:40Z RV-QW01 | pass | 證據過期 |
| REQ-QW-03 | TCS-QuotaWall REQ-QW-03（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-30T09:15:40Z RV-QW01 | pass | 證據過期 |
| REQ-QW-04 | TCS-QuotaWall REQ-QW-04（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-30T09:15:40Z RV-QW01 | pass | 證據過期 |
| REQ-QW-05 | TCS-QuotaWall REQ-QW-05（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW02 | 2026-12-30T11:16:06Z RV-QW02 | pass | 證據過期 |
| REQ-QW-06 | TCS-QuotaWall REQ-QW-06（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-30T09:15:40Z RV-QW01 | pass | 證據過期 |
| REQ-QW-07 | TCS-QuotaWall REQ-QW-07（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-30T09:15:40Z RV-QW01 | pass | 證據過期 |
| REQ-QW-08 | TCS-QuotaWall REQ-QW-08（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW03 | 2026-12-30T10:27:05Z RV-QW03 | pass | 證據過期 |
|  |  | RV-QW25 | 2026-12-30T09:07:25Z RV-QW25 | pass |  |
| REQ-QW-09 | TCS-QuotaWall REQ-QW-09（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW01 | 2026-12-30T09:15:40Z RV-QW01 | pass | 證據過期 |
| REQ-QW-64 | TCS-QuotaWall REQ-QW-64（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW29 | 2026-12-30T10:33:38Z RV-QW29 | pass | 證據過期 |
| REQ-QW-10 | TCS-QuotaWall REQ-QW-10（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW03 | 2026-12-30T10:27:05Z RV-QW03 | pass | 證據過期 |
| REQ-QW-11 | TCS-QuotaWall REQ-QW-11（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW03 | 2026-12-30T10:27:05Z RV-QW03 | pass | 證據過期 |
| REQ-QW-12 | TCS-QuotaWall REQ-QW-12（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-30T09:09:43Z RV-QW04 | pass | 證據過期 |
| REQ-QW-13 | TCS-QuotaWall REQ-QW-13（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-30T09:09:43Z RV-QW04 | pass | 證據過期 |
| REQ-QW-14 | TCS-QuotaWall REQ-QW-14（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW05 | 2026-12-30T11:07:17Z RV-QW05 | pass | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-15 | TCS-QuotaWall REQ-QW-15（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-30T09:09:43Z RV-QW04 | pass | 證據過期 |
| REQ-QW-16 | TCS-QuotaWall REQ-QW-16（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-30T09:09:43Z RV-QW04 | pass | 證據過期 |
| REQ-QW-17 | TCS-QuotaWall REQ-QW-17（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW11 | 2026-12-30T09:06:35Z RV-QW11 | pass | 未PASS |
|  |  | RV-QW38 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW38（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-18 | TCS-QuotaWall REQ-QW-18（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW11 | 2026-12-30T09:06:35Z RV-QW11 | pass | 未PASS |
|  |  | RV-QW38 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW38（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-20 | TCS-QuotaWall REQ-QW-20（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-21 | TCS-QuotaWall REQ-QW-21（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-22 | TCS-QuotaWall REQ-QW-22（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW06 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW06（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-23 | TCS-QuotaWall REQ-QW-23（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW06 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW06（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW30 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW30（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-24 | TCS-QuotaWall REQ-QW-24（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW02 | 2026-12-30T11:16:06Z RV-QW02 | pass | 證據過期 |
| REQ-QW-25 | TCS-QuotaWall REQ-QW-25（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW08 | 2026-12-30T11:18:22Z RV-QW08 | pass | 未PASS |
|  |  | RV-QW24 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-QW-26 | TCS-QuotaWall REQ-QW-26（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW09 | 2026-12-30T02:03:02Z RV-QW09 | pass | 未PASS |
|  |  | RV-QW37 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW37（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-27 | TCS-QuotaWall REQ-QW-27（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW06 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW06（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-28 | TCS-QuotaWall REQ-QW-28（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW05 | 2026-12-30T11:07:17Z RV-QW05 | pass | 證據過期 |
| REQ-QW-29 | TCS-QuotaWall REQ-QW-29（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW11 | 2026-12-30T09:06:35Z RV-QW11 | pass | 未PASS |
|  |  | RV-QW38 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW38（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-65 | TCS-QuotaWall REQ-QW-65（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW30 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW30（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-66 | TCS-QuotaWall REQ-QW-66（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW30 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW30（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-30 | TCS-QuotaWall REQ-QW-30（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW05 | 2026-12-30T11:07:17Z RV-QW05 | pass | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-31 | TCS-QuotaWall REQ-QW-31（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW16 | 2026-12-30T09:01:32Z RV-QW16 | pass | 證據過期 |
| REQ-QW-32 | TCS-QuotaWall REQ-QW-32（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW12 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW12（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-33 | TCS-QuotaWall REQ-QW-33（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW14 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW14（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-34 | TCS-QuotaWall REQ-QW-34（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-35 | TCS-QuotaWall REQ-QW-35（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-36 | TCS-QuotaWall REQ-QW-36（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-37 | TCS-QuotaWall REQ-QW-37（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW05 | 2026-12-30T11:07:17Z RV-QW05 | pass | 證據過期 |
| REQ-QW-38 | TCS-QuotaWall REQ-QW-38（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW28 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-QW-39 | TCS-QuotaWall REQ-QW-39（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-44 | TCS-QuotaWall REQ-QW-44（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-48 | TCS-QuotaWall REQ-QW-48（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW14 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW14（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-49 | TCS-QuotaWall REQ-QW-49（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-40 | TCS-QuotaWall REQ-QW-40（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW10 | 2026-12-30T11:00:25Z RV-QW10 | pass | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-41 | TCS-QuotaWall REQ-QW-41（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW10 | 2026-12-30T11:00:25Z RV-QW10 | pass | 證據過期 |
| REQ-QW-42 | TCS-QuotaWall REQ-QW-42（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW12 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW12（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| REQ-QW-43 | TCS-QuotaWall REQ-QW-43（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW04 | 2026-12-30T09:09:43Z RV-QW04 | pass | 證據過期 |
| REQ-QW-45 | TCS-QuotaWall REQ-QW-45（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW17 | 2026-12-30T10:56:43Z RV-QW17 | pass | 證據過期 |
| REQ-QW-46 | TCS-QuotaWall REQ-QW-46（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW17 | 2026-12-30T10:56:43Z RV-QW17 | pass | 證據過期 |
| REQ-QW-47 | TCS-QuotaWall REQ-QW-47（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW18 | 2026-12-30T07:54:33Z RV-QW18 | pass | PASS |
| REQ-QW-50 | TCS-QuotaWall REQ-QW-50（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW02 | 2026-12-30T11:16:06Z RV-QW02 | pass | 證據過期 |
| REQ-QW-51 | TCS-QuotaWall REQ-QW-51（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW19 | 2026-12-30T02:55:57Z RV-QW19 | pass | 證據過期 |
| REQ-QW-52 | TCS-QuotaWall REQ-QW-52（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW20 | 2026-12-30T07:54:53Z RV-QW20 | pass | PASS |
| REQ-QW-54 | TCS-QuotaWall REQ-QW-54（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| REQ-QW-55 | TCS-QuotaWall REQ-QW-55（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW20 | 2026-12-30T07:54:53Z RV-QW20 | pass | PASS |
| REQ-QW-53 | TCS-QuotaWall REQ-QW-53（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW19 | 2026-12-30T02:55:57Z RV-QW19 | pass | 證據過期 |
| REQ-QW-60 | TCS-QuotaWall REQ-QW-60（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW21 | 2026-12-30T07:54:05Z RV-QW21 | pass | PASS |
| REQ-QW-61 | TCS-QuotaWall REQ-QW-61（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW23 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW23（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW25 | 2026-12-30T09:07:25Z RV-QW25 | pass |  |
|  |  | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW12 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW12（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW28 | — | fail（帳列失敗案例欄含此案例） |  |
| REQ-QW-63 | TCS-QuotaWall REQ-QW-63（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW21 | 2026-12-30T07:54:05Z RV-QW21 | pass | PASS |
| REQ-QW-62 | TCS-QuotaWall REQ-QW-62（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW21 | 2026-12-30T07:54:05Z RV-QW21 | pass | PASS |
| REQ-QW-70 | TCS-QuotaWall REQ-QW-70（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW03 | 2026-12-30T10:27:05Z RV-QW03 | pass | 證據過期 |
| REQ-QW-71 | TCS-QuotaWall REQ-QW-71（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW31 | 2026-12-30T08:54:32Z RV-QW31 | pass | 證據過期 |
| REQ-QW-72 | TCS-QuotaWall REQ-QW-72（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW32 | 2026-12-30T10:50:15Z RV-QW32 | pass | 證據過期 |
| REQ-QW-73 | TCS-QuotaWall REQ-QW-73（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW33 | 2026-12-30T08:40:58Z RV-QW33 | pass | 證據過期 |
| REQ-QW-74 | TCS-QuotaWall REQ-QW-74（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW31 | 2026-12-30T08:54:32Z RV-QW31 | pass | 證據過期 |
|  |  | RV-QW33 | 2026-12-30T08:40:58Z RV-QW33 | pass |  |
| REQ-QW-75 | TCS-QuotaWall REQ-QW-75（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW34 | 2026-12-30T10:32:48Z RV-QW34 | pass | 證據過期 |
| REQ-QW-76 | TCS-QuotaWall REQ-QW-76（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW34 | 2026-12-30T10:32:48Z RV-QW34 | pass | 證據過期 |
| REQ-QW-77 | TCS-QuotaWall REQ-QW-77（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW34 | 2026-12-30T10:32:48Z RV-QW34 | pass | 證據過期 |
| REQ-QW-78 | TCS-QuotaWall REQ-QW-78（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW32 | 2026-12-30T10:50:15Z RV-QW32 | pass | 證據過期 |
|  |  | RV-QW36 | 2026-12-30T08:38:49Z RV-QW36 | pass |  |
| REQ-QW-79 | TCS-QuotaWall REQ-QW-79（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW36 | 2026-12-30T08:38:49Z RV-QW36 | pass | 證據過期 |
| REQ-QW-80 | TCS-QuotaWall REQ-QW-80（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW35 | 2026-12-30T10:39:05Z RV-QW35 | pass | 證據過期 |
| REQ-QW-81 | TCS-QuotaWall REQ-QW-81（PRD §16.6 2026-11-20／2026-11-23 列） | RV-QW35 | 2026-12-30T10:39:05Z RV-QW35 | pass | 證據過期 |
| REQ-QW-90 | TCS-QuotaWall REQ-QW-90（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-30T08:43:00Z RV-QW90 | pass | 證據過期 |
| REQ-QW-91 | TCS-QuotaWall REQ-QW-91（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-30T08:43:00Z RV-QW90 | pass | 證據過期 |
| REQ-QW-92 | TCS-QuotaWall REQ-QW-92（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-30T08:43:00Z RV-QW90 | pass | 證據過期 |
| REQ-QW-93 | TCS-QuotaWall REQ-QW-93（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-30T08:43:00Z RV-QW90 | pass | 證據過期 |
| REQ-QW-94 | TCS-QuotaWall REQ-QW-94（PRD §16.6 2026-12-22 列） | RV-QW91 | 2026-12-29T22:37:36Z RV-QW91 | pass | 證據過期 |
| REQ-QW-95 | TCS-QuotaWall REQ-QW-95（PRD §16.6 2026-12-22 列） | RV-QW91 | 2026-12-29T22:37:36Z RV-QW91 | pass | 證據過期 |
| REQ-QW-96 | TCS-QuotaWall REQ-QW-96（PRD §16.6 2026-12-22 列） | RV-QW90 | 2026-12-30T08:43:00Z RV-QW90 | pass | 證據過期 |
| REQ-QW-97 | TCS-QuotaWall REQ-QW-97（PRD §16.6 2026-11-20 列） | RV-QW32 | 2026-12-30T10:50:15Z RV-QW32 | pass | 證據過期 |
| REQ-QW-98 | TCS-QuotaWall REQ-QW-98（PRD §16.6 2026-11-20 列） | RV-QW20 | 2026-12-30T07:54:53Z RV-QW20 | pass | PASS |
| REQ-QW-99 | TCS-QuotaWall REQ-QW-99（PRD §16.6 2026-11-20 列） | RV-CT07 | 2026-12-30T08:47:14Z RV-CT07 | pass | PASS |
| REQ-SE-01 | TCS-SideEffectIsolation REQ-SE-01（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE16 | 2026-12-30T10:04:01Z RV-SE16 | pass |  |
| REQ-SE-02 | TCS-SideEffectIsolation REQ-SE-02（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-SE-03 | TCS-SideEffectIsolation REQ-SE-03（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE04 | 2026-12-30T02:55:57Z RV-SE04 | pass |  |
| REQ-SE-04 | TCS-SideEffectIsolation REQ-SE-04（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-SE-05 | TCS-SideEffectIsolation REQ-SE-05（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-SE-06 | TCS-SideEffectIsolation REQ-SE-06（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE04 | 2026-12-30T02:55:57Z RV-SE04 | pass |  |
| REQ-SE-07 | TCS-SideEffectIsolation REQ-SE-07（PRD §16.6 2026-11-20 第二列） | RV-SE06 | 2026-12-30T10:37:51Z RV-SE06 | pass | 證據過期 |
| REQ-SE-08 | TCS-SideEffectIsolation REQ-SE-08（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE06 | 2026-12-30T10:37:51Z RV-SE06 | pass |  |
| REQ-SE-10 | TCS-SideEffectIsolation REQ-SE-10（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
| REQ-SE-11 | TCS-SideEffectIsolation REQ-SE-11（PRD §16.6 2026-11-20 第二列） | RV-SE05 | 2026-12-30T10:32:48Z RV-SE05 | pass | 未PASS |
|  |  | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） |  |
| REQ-SE-12 | TCS-SideEffectIsolation REQ-SE-12（PRD §16.6 2026-11-20 第二列） | RV-SE01 | 2026-12-23T23:15:05Z RV-SE01 | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE04 | 2026-12-30T02:55:57Z RV-SE04 | pass |  |
|  |  | RV-SE06 | 2026-12-30T10:37:51Z RV-SE06 | pass |  |
| REQ-SE-13 | TCS-SideEffectIsolation REQ-SE-13（PRD §16.6 2026-11-20 第二列） | RV-SE07 | 2026-12-30T09:03:55Z RV-SE07 | pass | 證據過期 |
| REQ-SE-14 | TCS-SideEffectIsolation REQ-SE-14（PRD §16.6 2026-11-20 第二列） | RV-SE08 | 2026-12-30T08:55:15Z RV-SE08 | pass | 證據過期 |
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
|  |  | RV-SE18 | 2026-12-30T11:33:35Z RV-SE18 | pass |  |
| REQ-SE-32 | TCS-SideEffectIsolation REQ-SE-32（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 證據過期 |
|  |  | RV-SE13 | 2026-12-30T13:07:30Z RV-SE13 | pass |  |
| REQ-SE-33 | TCS-SideEffectIsolation REQ-SE-33（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 未PASS |
|  |  | RV-SE03 | — | 無有效帳列 |  |
|  |  | RV-SE18 | 2026-12-30T11:33:35Z RV-SE18 | pass |  |
| REQ-SE-34 | TCS-SideEffectIsolation REQ-SE-34（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 證據過期 |
| REQ-SE-35 | TCS-SideEffectIsolation REQ-SE-35（PRD §16.6 2026-11-20 第二列） | RV-SE12 | 2026-12-30T10:40:23Z RV-SE12 | pass | 證據過期 |
| REQ-SE-36 | TCS-SideEffectIsolation REQ-SE-36（PRD §16.6 2026-11-20 第二列） | RV-SE02 | 2026-12-30T01:40:13Z RV-SE02 | pass | 證據過期 |
| REQ-SE-37 | TCS-SideEffectIsolation REQ-SE-37（PRD §16.6 2026-11-20 第二列） | RV-SE18 | 2026-12-30T11:33:35Z RV-SE18 | pass | 證據過期 |
| REQ-SE-38 | TCS-SideEffectIsolation REQ-SE-38（PRD §16.6 2026-11-20 第二列） | RV-SE03 | — | 無有效帳列 | 未PASS |
| REQ-SE-40 | TCS-SideEffectIsolation REQ-SE-40（PRD §16.6 2026-11-20 第二列） | RV-SE03 | — | 無有效帳列 | 未PASS |
| REQ-SE-41 | TCS-SideEffectIsolation REQ-SE-41（PRD §16.6 2026-11-20 第二列） | RV-SE03 | — | 無有效帳列 | 未PASS |
|  |  | RV-SE13 | 2026-12-30T13:07:30Z RV-SE13 | pass |  |
| REQ-SE-42 | TCS-SideEffectIsolation REQ-SE-42（PRD §16.6 2026-11-20 第二列） | RV-SE13 | 2026-12-30T13:07:30Z RV-SE13 | pass | 證據過期 |
| REQ-SE-50 | TCS-SideEffectIsolation REQ-SE-50（PRD §16.6 2026-11-20 第二列） | RV-SE15 | 2026-12-30T08:38:17Z RV-SE15 | pass | 證據過期 |
| REQ-SE-51 | TCS-SideEffectIsolation REQ-SE-51（PRD §16.6 2026-11-20 第二列） | RV-SE03 | — | 無有效帳列 | 未PASS |
| REQ-SE-52 | TCS-SideEffectIsolation REQ-SE-52（PRD §16.6 2026-11-20 第二列） | RV-SE16 | 2026-12-30T10:04:01Z RV-SE16 | pass | 證據過期 |
| REQ-SE-60 | TCS-SideEffectIsolation REQ-SE-60（PRD §16.6 2026-11-20 第二列） | RV-SE14 | 2026-12-30T08:35:44Z RV-SE14 | pass | 證據過期 |
| REQ-SE-61 | TCS-SideEffectIsolation REQ-SE-61（PRD §16.6 2026-11-20 第二列） | RV-SE14 | 2026-12-30T08:35:44Z RV-SE14 | pass | 證據過期 |
| R-4.1.5-1 | PRD §4.1.5 R-4.1.5-1 | RV-PX04 | 2026-12-30T08:36:34Z RV-PX04 | pass | PASS |
|  |  | RV-PX16 | 2026-12-30T11:09:47Z RV-PX16 | pass |  |
| R-4.1.5-2 | PRD §4.1.5 R-4.1.5-2 | — | — | — | 未覆蓋 |
| R-4.1.6-1 | PRD §4.1.6 R-4.1.6-1 | RV-PX23 | 2026-12-30T08:59:46Z RV-PX23 | pass | 證據過期 |
|  |  | RV-QW31 | 2026-12-30T08:54:32Z RV-QW31 | pass |  |
| R-4.1.6-2 | PRD §4.1.6 R-4.1.6-2 | RV-QW36 | 2026-12-30T08:38:49Z RV-QW36 | pass | 證據過期 |
|  |  | RV-QW11 | 2026-12-30T09:06:35Z RV-QW11 | pass |  |
|  |  | RV-QW03 | 2026-12-30T10:27:05Z RV-QW03 | pass |  |
| R-4.1.6-3 | PRD §4.1.6 R-4.1.6-3 | — | — | — | 未覆蓋 |
| R-4.1.6-4 | PRD §4.1.6 R-4.1.6-4 | RV-QW11 | 2026-12-30T09:06:35Z RV-QW11 | pass | 證據過期 |
| R-4.1.6-5 | PRD §4.1.6 R-4.1.6-5 | RV-K5 | 2026-12-30T10:29:15Z RV-K5 | pass | 證據過期 |
|  |  | RV-K6 | 2026-12-30T10:28:51Z RV-K6 | pass |  |
| R-4.1.6-6 | PRD §4.1.6 R-4.1.6-6 | — | — | — | 未覆蓋 |
| R-4.1.6-7 | PRD §4.1.6 R-4.1.6-7 | — | — | — | 未覆蓋 |
| R-4.1.6-8 | PRD §4.1.6 R-4.1.6-8 | — | — | — | 未覆蓋 |
| R-4.1.7-1 | PRD §4.1.7 R-4.1.7-1 | — | — | — | 未覆蓋 |
| R-4.1.7-2 | PRD §4.1.7 R-4.1.7-2 | — | — | — | 未覆蓋 |
| R-4.1.7-3 | PRD §4.1.7 R-4.1.7-3 | RV-PX03 | 2026-12-30T10:56:25Z RV-PX03 | pass | PASS |
| R-4.1.7-4 | PRD §4.1.7 R-4.1.7-4 | RV-CTL25 | 2026-12-30T09:04:35Z RV-CTL25 | pass | 證據過期 |
|  |  | RV-CTL27 | 2026-12-30T10:35:41Z RV-CTL27 | pass |  |
| R-4.1.7-5 | PRD §4.1.7 R-4.1.7-5 | — | — | — | 未覆蓋 |
| R-4.1.7-6 | PRD §4.1.7 R-4.1.7-6 | — | — | — | 未覆蓋 |
| R-4.1.7-7 | PRD §4.1.7 R-4.1.7-7 | — | — | — | 未覆蓋 |
| R-4.5.6-1 | PRD §4.5.6 R-4.5.6-1 | — | — | — | 未覆蓋 |
| R-4.5.6-2 | PRD §4.5.6 R-4.5.6-2 | RV-PX09 | 2026-12-30T10:27:12Z RV-PX09 | pass | 證據過期 |
|  |  | RV-CTL26 | 2026-12-30T11:11:07Z RV-CTL26 | pass |  |
| R-4.5.6-3 | PRD §4.5.6 R-4.5.6-3 | — | — | — | 未覆蓋 |
| R-4.5.6-4 | PRD §4.5.6 R-4.5.6-4 | RV-PX09 | 2026-12-30T10:27:12Z RV-PX09 | pass | 證據過期 |
| R-4.5.6-5 | PRD §4.5.6 R-4.5.6-5 | — | — | — | 未覆蓋 |
| R-4.5.6-6 | PRD §4.5.6 R-4.5.6-6 | RV-K1 | 2026-12-30T08:59:11Z RV-K1 | pass | 證據過期 |
|  |  | RV-PX09 | 2026-12-30T10:27:12Z RV-PX09 | pass |  |
| R-4.5.7-1 | PRD §4.5.7 R-4.5.7-1 | RV-PX10 | 2026-12-30T08:55:42Z RV-PX10 | pass | 證據過期 |
| R-4.5.7-2 | PRD §4.5.7 R-4.5.7-2 | RV-PX10 | 2026-12-30T08:55:42Z RV-PX10 | pass | 證據過期 |
| R-4.5.7-3 | PRD §4.5.7 R-4.5.7-3 | RV-PX10 | 2026-12-30T08:55:42Z RV-PX10 | pass | 未PASS |
|  |  | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） |  |
| R-4.5.7-4 | PRD §4.5.7 R-4.5.7-4 | RV-QW23 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW23（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW38 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW38（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW04 | 2026-12-30T09:09:43Z RV-QW04 | pass |  |
| R-4.5.8-1 | PRD §4.5.8 R-4.5.8-1 | — | — | — | 未覆蓋 |
| R-4.5.8-2 | PRD §4.5.8 R-4.5.8-2 | RV-PX11 | 2026-12-30T10:52:56Z RV-PX11 | pass | 證據過期 |
| R-4.5.8-3 | PRD §4.5.8 R-4.5.8-3 | — | — | — | 未覆蓋 |
| R-4.5.9-1 | PRD §4.5.9 R-4.5.9-1 | RV-PX12 | 2026-12-30T08:44:26Z RV-PX12 | pass | PASS |
| R-4.5.9-2 | PRD §4.5.9 R-4.5.9-2 | — | — | — | 未覆蓋 |
| R-4.5.9-3 | PRD §4.5.9 R-4.5.9-3 | — | — | — | 未覆蓋 |
| R-4.5.9-4 | PRD §4.5.9 R-4.5.9-4 | RV-PX29 | 2026-12-30T08:57:29Z RV-PX29 | pass | PASS |
| R-4.5.10-1 | PRD §4.5.10 R-4.5.10-1 | RV-PX33 | 2026-12-30T12:58:05Z RV-PX33 | pass | 證據過期 |
| R-4.5.10-2 | PRD §4.5.10 R-4.5.10-2 | — | — | — | 未覆蓋 |
| R-4.5.10-3 | PRD §4.5.10 R-4.5.10-3 | — | — | — | 未覆蓋 |
| R-4.5.10-4 | PRD §4.5.10 R-4.5.10-4 | RV-PX09 | 2026-12-30T10:27:12Z RV-PX09 | pass | 證據過期 |
| R-4.5.11-1 | PRD §4.5.11 R-4.5.11-1 | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW12 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW12（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW13 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW13（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW23 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW23（跑的當下沒有活著的互動主視窗代跑）） |  |
|  |  | RV-QW25 | 2026-12-30T09:07:25Z RV-QW25 | pass |  |
|  |  | RV-QW28 | — | fail（帳列失敗案例欄含此案例） |  |
| R-4.5.11-2 | PRD §4.5.11 R-4.5.11-2 | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW08 | 2026-12-30T11:18:22Z RV-QW08 | pass |  |
|  |  | RV-QW09 | 2026-12-30T02:03:02Z RV-QW09 | pass |  |
|  |  | RV-QW37 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW37（跑的當下沒有活著的互動主視窗代跑）） |  |
| R-4.5.11-3 | PRD §4.5.11 R-4.5.11-3 | RV-QW14 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW14（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW22 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW22（跑的當下沒有活著的互動主視窗代跑）） |  |
| R-4.5.11-4 | PRD §4.5.11 R-4.5.11-4 | RV-QW15 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW15（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
|  |  | RV-QW28 | — | fail（帳列失敗案例欄含此案例） |  |
| R-4.5.11-5 | PRD §4.5.11 R-4.5.11-5 | RV-QW07 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-QW07（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| R-4.5.11-6 | PRD §4.5.11 R-4.5.11-6 | RV-QW05 | 2026-12-30T11:07:17Z RV-QW05 | pass | 證據過期 |
|  |  | RV-QW04 | 2026-12-30T09:09:43Z RV-QW04 | pass |  |
| R-4.5.12-1 | PRD §4.5.12 R-4.5.12-1 | — | — | — | 未覆蓋 |
| R-4.5.12-2 | PRD §4.5.12 R-4.5.12-2 | RV-HC2 | 2026-12-30T09:00:34Z RV-HC2 | pass | 證據過期 |
|  |  | RV-HC4 | 2026-12-30T10:29:41Z RV-HC4 | pass |  |
| R-4.5.12-3 | PRD §4.5.12 R-4.5.12-3 | — | — | — | 未覆蓋 |
| R-4.5.12-4 | PRD §4.5.12 R-4.5.12-4 | — | — | — | 未覆蓋 |
| R-4.5.12-5 | PRD §4.5.12 R-4.5.12-5 | — | — | — | 未覆蓋 |
| R-4.5.13-1 | PRD §4.5.13 R-4.5.13-1 | RV-IW4 | 2026-12-30T08:54:32Z RV-IW4 | pass | 證據過期 |
| R-4.5.13-2 | PRD §4.5.13 R-4.5.13-2 | — | — | — | 未覆蓋 |
| R-4.5.13-3 | PRD §4.5.13 R-4.5.13-3 | RV-IW1 | 2026-12-30T08:39:20Z RV-IW1 | pass | 證據過期 |
|  |  | RV-IW3 | 2026-12-30T08:39:29Z RV-IW3 | pass |  |
| R-4.5.13-4 | PRD §4.5.13 R-4.5.13-4 | RV-IW2 | 2026-12-30T08:40:15Z RV-IW2 | pass | 證據過期 |
|  |  | RV-IW5 | 2026-12-30T08:40:31Z RV-IW5 | pass |  |
| R-4.5.13-5 | PRD §4.5.13 R-4.5.13-5 | RV-IW3 | 2026-12-30T08:39:29Z RV-IW3 | pass | 證據過期 |
|  |  | RV-IW1 | 2026-12-30T08:39:20Z RV-IW1 | pass |  |
| R-4.5.13-6 | PRD §4.5.13 R-4.5.13-6 | RV-IW6 | 2026-12-30T09:05:47Z RV-IW6 | pass | PASS |
| R-4.5.13-7 | PRD §4.5.13 R-4.5.13-7 | — | — | — | 未覆蓋 |
| R-4.5.14-1 | PRD §4.5.14 R-4.5.14-1 | RV-AP-CI02 | 2026-12-30T11:03:20Z RV-AP-CI02 | pass | 證據過期 |
| R-4.5.14-2 | PRD §4.5.14 R-4.5.14-2 | RV-AP-CI02 | 2026-12-30T11:03:20Z RV-AP-CI02 | pass | 證據過期 |
| R-4.5.14-3 | PRD §4.5.14 R-4.5.14-3 | RV-AP-CI04 | 2026-12-30T08:40:12Z RV-AP-CI04 | pass | 證據過期 |
| R-4.5.14-4 | PRD §4.5.14 R-4.5.14-4 | RV-AP-CI05 | 2026-12-29T20:22:29Z RV-AP-CI05 | pass | 證據過期 |
| R-4.5.14-5 | PRD §4.5.14 R-4.5.14-5 | RV-AP-CI06 | 2026-12-30T11:02:57Z RV-AP-CI06 | pass | 證據過期 |
| R-4.5.14-6 | PRD §4.5.14 R-4.5.14-6 | RV-AP-CI07 | 2026-12-30T10:36:50Z RV-AP-CI07 | pass | 證據過期 |
| R-4.5.14-7 | PRD §4.5.14 R-4.5.14-7 | RV-AP-CI08 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| R-4.5.14-8 | PRD §4.5.14 R-4.5.14-8 | — | — | — | 未覆蓋 |
| R-4.5.14-9 | PRD §4.5.14 R-4.5.14-9 | RV-AP-PD01 | — | 無有效帳列 | 未PASS |
|  |  | RV-AP-PD02 | — | 無有效帳列 |  |
|  |  | RV-AP-PD05 | — | 無有效帳列 |  |
| R-4.5.14-10 | PRD §4.5.14 R-4.5.14-10 | RV-AP-PD03 | — | 無有效帳列 | 未PASS |
|  |  | RV-AP-PD04 | — | 無有效帳列 |  |
| R-4.5.14-11 | PRD §4.5.14 R-4.5.14-11 | RV-AP-PD05 | — | 無有效帳列 | 未PASS |
|  |  | RV-AP-PD06 | — | 無有效帳列 |  |
| R-4.5.14-12 | PRD §4.5.14 R-4.5.14-12 | — | — | — | 未覆蓋 |
| R-4.5.14-13 | PRD §4.5.14 R-4.5.14-13 | RV-AP-PD07 | — | 無有效帳列 | 未PASS |
| R-4.5.14-14 | PRD §4.5.14 R-4.5.14-14 | — | — | — | 未覆蓋 |
| R-4.5.14-15 | PRD §4.5.14 R-4.5.14-15 | — | — | — | 未覆蓋 |
| R-4.5.14-16 | PRD §4.5.14 R-4.5.14-16 | — | — | — | 未覆蓋 |
| R-4.5.14-17 | PRD §4.5.14 R-4.5.14-17 | — | — | — | 未覆蓋 |
| R-4.5.14-18 | PRD §4.5.14 R-4.5.14-18 | — | — | — | 未覆蓋 |
| R-4.5.14-19 | PRD §4.5.14 R-4.5.14-19 | — | — | — | 未覆蓋 |
| R-4.5.14-20 | PRD §4.5.14 R-4.5.14-20 | — | — | — | 未覆蓋 |
| R-4.5.14-21 | PRD §4.5.14 R-4.5.14-21 | — | — | — | 未覆蓋 |
| R-4.5.14-22 | PRD §4.5.14 R-4.5.14-22 | — | — | — | 未覆蓋 |
| R-4.5.14-23 | PRD §4.5.14 R-4.5.14-23 | — | — | — | 未覆蓋 |
| R-4.5.14-24 | PRD §4.5.14 R-4.5.14-24 | RV-AP-CI23 | 2026-12-30T08:36:18Z RV-AP-CI23 | pass | 證據過期 |
| R-4.5.14-25 | PRD §4.5.14 R-4.5.14-25 | — | — | — | 未覆蓋 |
| R-4.5.14-26 | PRD §4.5.14 R-4.5.14-26 | — | — | — | 未覆蓋 |
| R-4.5.14-27 | PRD §4.5.14 R-4.5.14-27 | — | — | — | 未覆蓋 |
| R-4.5.14-28 | PRD §4.5.14 R-4.5.14-28 | — | — | — | 未覆蓋 |
| R-4.5.14-29 | PRD §4.5.14 R-4.5.14-29 | — | — | — | 未覆蓋 |
| R-4.5.14-30 | PRD §4.5.14 R-4.5.14-30 | — | — | — | 未覆蓋 |
| R-4.5.14-31 | PRD §4.5.14 R-4.5.14-31 | RV-AP-CI34 | 2026-12-30T08:35:58Z RV-AP-CI34 | pass | PASS |
| R-4.5.14-32 | PRD §4.5.14 R-4.5.14-32 | — | — | — | 未覆蓋 |
| R-4.5.14-33 | PRD §4.5.14 R-4.5.14-33 | RV-AP-CI30 | 2026-12-30T08:35:52Z RV-AP-CI30 | pass | 證據過期 |
|  |  | RV-AP-CI35 | 2026-12-29T21:37:42Z RV-AP-CI35 | pass |  |
| R-4.5.14-34 | PRD §4.5.14 R-4.5.14-34 | RV-AP-CI31 | 2026-12-30T08:36:12Z RV-AP-CI31 | pass | PASS |
| R-4.5.14-35 | PRD §4.5.14 R-4.5.14-35 | RV-AP-CI32 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| R-4.5.14-36 | PRD §4.5.14 R-4.5.14-36 | — | — | — | 未覆蓋 |
| R-4.5.14-37 | PRD §4.5.14 R-4.5.14-37 | RV-AP-CI32 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-AP-CI36 | — | fail（帳列失敗案例欄含此案例） |  |
| R-4.5.14-38 | PRD §4.5.14 R-4.5.14-38 | — | — | — | 未覆蓋 |
| R-4.5.14-39 | PRD §4.5.14 R-4.5.14-39 | RV-AP-CI33 | 2026-12-30T08:35:50Z RV-AP-CI33 | pass | PASS |
| R-4.5.14-40 | PRD §4.5.14 R-4.5.14-40 | — | — | — | 未覆蓋 |
| R-4.5.14-41 | PRD §4.5.14 R-4.5.14-41 | RV-AP-CI02B | 2026-12-30T08:35:42Z RV-AP-CI02B | pass | 證據過期 |
| R-4.5.14-42 | PRD §4.5.14 R-4.5.14-42 | — | — | — | 未覆蓋 |
| R-4.5.14-43 | PRD §4.5.14 R-4.5.14-43 | RV-AP-CI36 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| R-4.5.15-1 | PRD §4.5.15 R-4.5.15-1 | RV-CT09 | 2026-12-30T08:36:03Z RV-CT09 | pass | 證據過期 |
|  |  | RV-CT12 | 2026-12-30T08:43:30Z RV-CT12 | pass |  |
| R-4.5.15-2 | PRD §4.5.15 R-4.5.15-2 | RV-CT07 | 2026-12-30T08:47:14Z RV-CT07 | pass | 證據過期 |
|  |  | RV-CT09 | 2026-12-30T08:36:03Z RV-CT09 | pass |  |
|  |  | RV-CT10 | 2026-12-30T08:38:23Z RV-CT10 | pass |  |
| R-4.5.15-3 | PRD §4.5.15 R-4.5.15-3 | RV-CT01 | 2026-12-30T08:57:04Z RV-CT01 | pass | 證據過期 |
|  |  | RV-CT02 | 2026-12-30T08:45:01Z RV-CT02 | pass |  |
|  |  | RV-CT03 | 2026-12-30T08:45:08Z RV-CT03 | pass |  |
|  |  | RV-CT06 | 2026-12-30T08:53:50Z RV-CT06 | pass |  |
|  |  | RV-CT08 | 2026-12-30T08:41:12Z RV-CT08 | pass |  |
| R-4.5.15-4 | PRD §4.5.15 R-4.5.15-4 | RV-CT04 | 2026-12-30T08:36:28Z RV-CT04 | pass | 證據過期 |
|  |  | RV-M1 | 2026-12-30T09:08:42Z RV-M1 | pass |  |
| R-4.5.15-5 | PRD §4.5.15 R-4.5.15-5 | RV-CT05 | 2026-12-30T08:36:26Z RV-CT05 | pass | PASS |
| R-4.5.15-6 | PRD §4.5.15 R-4.5.15-6 | RV-CT08 | 2026-12-30T08:41:12Z RV-CT08 | pass | 證據過期 |
|  |  | RV-CT07 | 2026-12-30T08:47:14Z RV-CT07 | pass |  |
| R-4.5.15-7 | PRD §4.5.15 R-4.5.15-7 | RV-CT07 | 2026-12-30T08:47:14Z RV-CT07 | pass | PASS |
| R-4.5.16-1 | PRD §4.5.16 R-4.5.16-1 | RV-LOST1 | 2026-12-30T10:21:27Z RV-LOST1 | pass | 證據過期 |
|  |  | RV-NMA12 | 2026-12-30T10:15:52Z RV-NMA12 | pass |  |
| R-4.5.16-2 | PRD §4.5.16 R-4.5.16-2 | RV-LOST2 | 2026-12-30T10:05:03Z RV-LOST2 | pass | 證據過期 |
| R-4.5.16-3 | PRD §4.5.16 R-4.5.16-3 | RV-LOST3 | 2026-12-30T09:07:53Z RV-LOST3 | pass | 證據過期 |
| R-4.5.16-4 | PRD §4.5.16 R-4.5.16-4 | RV-LOST1 | 2026-12-30T10:21:27Z RV-LOST1 | pass | 證據過期 |
| R-4.5.16-5 | PRD §4.5.16 R-4.5.16-5 | RV-LOST1 | 2026-12-30T10:21:27Z RV-LOST1 | pass | 證據過期 |
|  |  | RV-LOST2 | 2026-12-30T10:05:03Z RV-LOST2 | pass |  |
|  |  | RV-LOST3 | 2026-12-30T09:07:53Z RV-LOST3 | pass |  |
| R-4.5.17-1 | PRD §4.5.17 R-4.5.17-1 | RV-NMA-S1 | 2026-12-30T10:21:56Z RV-NMA-S1 | pass | 證據過期 |
|  |  | RV-NMA-S2 | 2026-12-30T10:11:16Z RV-NMA-S2 | pass |  |
|  |  | RV-NMA-S3 | 2026-12-30T10:15:52Z RV-NMA-S3 | pass |  |
|  |  | RV-NMA9 | 2026-12-30T10:10:57Z RV-NMA9 | pass |  |
| R-4.5.17-2 | PRD §4.5.17 R-4.5.17-2 | RV-NMA1 | 2026-12-30T10:16:38Z RV-NMA1 | pass | 證據過期 |
|  |  | RV-NMA2 | 2026-12-30T10:11:49Z RV-NMA2 | pass |  |
|  |  | RV-NMA8 | 2026-12-30T08:56:35Z RV-NMA8 | pass |  |
|  |  | RV-NMA10 | 2026-12-30T10:07:41Z RV-NMA10 | pass |  |
| R-4.5.17-3 | PRD §4.5.17 R-4.5.17-3 | RV-NMA5 | 2026-12-30T08:37:42Z RV-NMA5 | pass | 證據過期 |
|  |  | RV-NMA6 | 2026-12-30T10:20:18Z RV-NMA6 | pass |  |
|  |  | RV-NMA9 | 2026-12-30T10:10:57Z RV-NMA9 | pass |  |
|  |  | RV-NMA12 | 2026-12-30T10:15:52Z RV-NMA12 | pass |  |
| R-4.5.17-4 | PRD §4.5.17 R-4.5.17-4 | RV-NMA4 | 2026-12-30T09:10:08Z RV-NMA4 | pass | 證據過期 |
|  |  | RV-NMA9 | 2026-12-30T10:10:57Z RV-NMA9 | pass |  |
|  |  | RV-NMA14 | 2026-12-30T08:54:49Z RV-NMA14 | pass |  |
| R-4.5.17-5 | PRD §4.5.17 R-4.5.17-5 | RV-NMA3 | 2026-12-30T10:16:20Z RV-NMA3 | pass | 證據過期 |
|  |  | RV-NMA11 | 2026-12-30T10:09:17Z RV-NMA11 | pass |  |
| R-4.5.17-6 | PRD §4.5.17 R-4.5.17-6 | RV-NMA12 | 2026-12-30T10:15:52Z RV-NMA12 | pass | 證據過期 |
|  |  | RV-NMA13 | 2026-12-30T10:12:12Z RV-NMA13 | pass |  |
| R-4.5.17-7 | PRD §4.5.17 R-4.5.17-7 | RV-NMA-S1 | 2026-12-30T10:21:56Z RV-NMA-S1 | pass | 證據過期 |
|  |  | RV-NMA-S2 | 2026-12-30T10:11:16Z RV-NMA-S2 | pass |  |
|  |  | RV-NMA-S3 | 2026-12-30T10:15:52Z RV-NMA-S3 | pass |  |
|  |  | RV-NMA-S4 | 2026-12-30T08:40:41Z RV-NMA-S4 | pass |  |
|  |  | RV-NMA13 | 2026-12-30T10:12:12Z RV-NMA13 | pass |  |
| R-4.5.17-8 | PRD §4.5.17 R-4.5.17-8 | RV-NMA7 | 2026-12-30T10:06:38Z RV-NMA7 | pass | 證據過期 |
|  |  | RV-NMA13 | 2026-12-30T10:12:12Z RV-NMA13 | pass |  |
| R-4.5.17-9 | PRD §4.5.17 R-4.5.17-9 | RV-LASTSTOP1 | 2026-12-30T09:06:18Z RV-LASTSTOP1 | pass | 證據過期 |
|  |  | RV-LASTSTOP2 | 2026-12-30T08:39:43Z RV-LASTSTOP2 | pass |  |
|  |  | RV-LASTSTOP3 | 2026-12-30T08:39:01Z RV-LASTSTOP3 | pass |  |
|  |  | RV-NMA7 | 2026-12-30T10:06:38Z RV-NMA7 | pass |  |
| R-4.8-1 | PRD §4.8 R-4.8-1 | RV-EA04 | — | 無有效帳列 | 未PASS |
|  |  | RV-EA01 | — | 無有效帳列 |  |
| R-4.8-2 | PRD §4.8 R-4.8-2 | RV-EA02 | — | 無有效帳列 | 未PASS |
|  |  | RV-EA17 | — | 無有效帳列 |  |
|  |  | RV-EA22 | — | 無有效帳列 |  |
| R-4.8-3 | PRD §4.8 R-4.8-3 | RV-EA03 | — | 無有效帳列 | 未PASS |
| R-4.8-4 | PRD §4.8 R-4.8-4 | RV-EA04 | — | 無有效帳列 | 未PASS |
| R-4.8-5 | PRD §4.8 R-4.8-5 | RV-EA05 | — | 無有效帳列 | 未PASS |
| R-4.8-6 | PRD §4.8 R-4.8-6 | RV-EA05 | — | 無有效帳列 | 未PASS |
|  |  | RV-EA03 | — | 無有效帳列 |  |
| R-4.8-7 | PRD §4.8 R-4.8-7 | RV-EA06 | — | 無有效帳列 | 未PASS |
|  |  | RV-EA18 | — | 無有效帳列 |  |
| R-4.8-8 | PRD §4.8 R-4.8-8 | RV-EA07 | — | 無有效帳列 | 未PASS |
| R-4.8-9 | PRD §4.8 R-4.8-9 | RV-EA08 | — | 無有效帳列 | 未PASS |
| R-4.8-10 | PRD §4.8 R-4.8-10 | RV-EA09 | — | 無有效帳列 | 未PASS |
| R-4.8-11 | PRD §4.8 R-4.8-11 | RV-EA07 | — | 無有效帳列 | 未PASS |
| R-4.8-12 | PRD §4.8 R-4.8-12 | RV-EA10 | — | 無有效帳列 | 未PASS |
| R-4.8-13 | PRD §4.8 R-4.8-13 | RV-EA11 | — | 無有效帳列 | 未PASS |
| R-4.8-14 | PRD §4.8 R-4.8-14 | RV-EA12 | — | 無有效帳列 | 未PASS |
| R-4.8-15 | PRD §4.8 R-4.8-15 | RV-EA12 | — | 無有效帳列 | 未PASS |
| R-4.8-16 | PRD §4.8 R-4.8-16 | RV-EA13 | — | 無有效帳列 | 未PASS |
| R-4.8-17 | PRD §4.8 R-4.8-17 | RV-EA12 | — | 無有效帳列 | 未PASS |
| R-4.8-18 | PRD §4.8 R-4.8-18 | RV-EA14 | — | 無有效帳列 | 未PASS |
| R-4.8-19 | PRD §4.8 R-4.8-19 | RV-EA14 | — | 無有效帳列 | 未PASS |
| R-4.8-20 | PRD §4.8 R-4.8-20 | — | — | — | 未覆蓋 |
| R-4.8-21 | PRD §4.8 R-4.8-21 | RV-EA14 | — | 無有效帳列 | 未PASS |
| R-4.8-22 | PRD §4.8 R-4.8-22 | RV-EA15 | — | 無有效帳列 | 未PASS |
| R-4.8-23 | PRD §4.8 R-4.8-23 | RV-EA15 | — | 無有效帳列 | 未PASS |
| R-4.8-24 | PRD §4.8 R-4.8-24 | RV-EA16 | — | 無有效帳列 | 未PASS |
| R-4.8-25 | PRD §4.8 R-4.8-25 | RV-EA18 | — | 無有效帳列 | 未PASS |
| R-4.8-26 | PRD §4.8 R-4.8-26 | RV-EA19 | — | 無有效帳列 | 未PASS |
| R-4.8-27 | PRD §4.8 R-4.8-27 | RV-EA20 | — | 無有效帳列 | 未PASS |
| R-4.8-28 | PRD §4.8 R-4.8-28 | — | — | — | 未覆蓋 |
| R-4.8-29 | PRD §4.8 R-4.8-29 | RV-EA17 | — | 無有效帳列 | 未PASS |
| R-4.8-30 | PRD §4.8 R-4.8-30 | RV-EA21 | — | 無有效帳列 | 未PASS |
| R-6.2-1 | PRD §6.2 R-6.2-1 | RV-PX29 | 2026-12-30T08:57:29Z RV-PX29 | pass | PASS |
| R-6.2-2 | PRD §6.2 R-6.2-2 | RV-PX34 | 2026-12-30T08:43:56Z RV-PX34 | pass | PASS |
| R-6.2-3 | PRD §6.2 R-6.2-3 | RV-PX13 | 2026-12-30T08:42:32Z RV-PX13 | pass | PASS |
| V8 | TCS-WorkProgress 引用的 hook 實掛驗證 V8 | RV-L1 | 2026-12-30T08:37:34Z RV-L1 | pass | PASS |
| V5-hooks | 驗證項 V5／V-W2／V-PK4 | RV-L2 | 2026-12-30T08:41:26Z RV-L2 | pass | PASS |
| OI-20261210-001 | ADR-XPLAT-004 §2.23 | RV-SA1 | 2026-12-30T08:47:09Z RV-SA1 | pass | 證據過期 |
| V6 | TCS-SessionCtl V6 | RV-T2 | 2026-12-30T10:23:13Z RV-T2 | pass | 證據過期 |
| V-SS1 | TCS-SessionSwitch V-SS1 | RV-KW2 | 2026-12-30T10:58:43Z RV-KW2 | pass | 證據過期 |
| E2E-SS-15 | TCS-SessionSwitch-CostModel E2E-SS-15（對應 DEF-200-622、623） | RV-KW7 | 2026-12-30T10:04:26Z RV-KW7 | pass | 證據過期 |
| R218-F7 | QuotaWall D-I／DEF-OW-TASKSTOP | RV-OW1 | 2026-12-30T09:02:12Z RV-OW1 | pass | 證據過期 |
| REQ-CTL-61 | TCS-Control REQ-CTL-61、66 | RV-HC1 | 2026-12-30T10:49:27Z RV-HC1 | pass | 證據過期 |
| REQ-CTL-64 | TCS-Control REQ-CTL-64 | RV-HC3 | 2026-12-30T10:47:46Z RV-HC3 | pass | 證據過期 |
| REQ-CTL-67 | TCS-Control REQ-CTL-67～69 | RV-HC5 | 2026-12-30T10:30:04Z RV-HC5 | pass | 證據過期 |
| E2E-CTL-36 | TCS-Control E2E-CTL-36 | RV-HC6 | 2026-12-30T08:40:21Z RV-HC6 | pass | 證據過期 |
| E2E-CTL-28 | TCS-Control E2E-CTL-28（對應 REQ-CTL-52） | RV-CTL28 | 2026-11-28T11:31:05Z RV-CTL28 | fail（帳列失敗案例欄含此案例） | 未PASS |
| E2E-CTL-29 | TCS-Control E2E-CTL-29（對應 REQ-CTL-53） | RV-CTL29 | 2026-12-30T13:08:53Z RV-CTL29 | pass | 證據過期 |
| E2E-CTL-30 | TCS-Control E2E-CTL-30（對應 REQ-CTL-54） | RV-CTL30 | 2026-12-30T08:44:07Z RV-CTL30 | pass | 證據過期 |
| E2E-CTL-31 | TCS-Control E2E-CTL-31（對應 REQ-CTL-55） | RV-CTL31 | 2026-12-30T08:38:52Z RV-CTL31 | pass | 證據過期 |
| E2E-CTL-32 | TCS-Control E2E-CTL-32（對應 REQ-CTL-56） | RV-CTL32 | 2026-12-30T08:36:04Z RV-CTL32 | pass | 證據過期 |
| E2E-CTL-33 | TCS-Control E2E-CTL-33（對應 REQ-CTL-57） | RV-CTL33 | 2026-12-30T08:36:04Z RV-CTL33 | pass | 證據過期 |
| E2E-CTL-34 | TCS-Control E2E-CTL-34（對應 REQ-CTL-58） | RV-CTL34 | — | fail（pass 列不算：OIR 無對應的 attempt(pass)（互動 session 手跑的 long／soak／observe 列不算）；證據欄也沒有 main_sid:RV-CTL34（跑的當下沒有活著的互動主視窗代跑）） | 未PASS |
| E2E-CTL-35 | TCS-Control E2E-CTL-35（對應 REQ-CTL-59） | RV-CTL35 | 2026-12-30T07:47:48Z RV-CTL35 | pass | 證據過期 |
| E2E-SE-01 | TCS-SideEffectIsolation E2E-SE-01 | RV-SE-OWNER | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| E2E-SE-02 | TCS-SideEffectIsolation E2E-SE-02 | RV-SE-SEED | — | fail（帳列失敗案例欄含此案例） | 未PASS |
|  |  | RV-SE-NOOP | 2026-12-30T11:33:25Z RV-SE-NOOP | pass |  |
| E2E-SE-13 | TCS-SideEffectIsolation E2E-SE-13 | RV-SE-LEAK | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| E2E-SE-18 | TCS-SideEffectIsolation E2E-SE-18 | RV-SE-LOCK | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| E2E-SE-17 | TCS-SideEffectIsolation E2E-SE-17 | RV-SE-FORK | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| DEF-200-681 | DEF-200-681 | RV-ACL1 | 2026-12-30T12:35:06Z RV-ACL1 | pass | 證據過期 |
| E2E-AS-03 | TCS-AutoSwitch E2E-AS-03（對應 REQ-AS-02、REQ-AS-05） | RV-AS03 | 2026-12-30T08:58:05Z RV-AS03 | pass | 證據過期 |
| E2E-AS-04 | TCS-AutoSwitch E2E-AS-04（對應 REQ-AS-06、REQ-AS-12） | RV-AS04 | 2026-12-30T08:58:18Z RV-AS04 | pass | 證據過期 |
| E2E-AS-05 | TCS-AutoSwitch E2E-AS-05（對應 REQ-AS-07） | RV-AS05 | 2026-12-30T09:01:24Z RV-AS05 | pass | 證據過期 |
| E2E-AS-06 | TCS-AutoSwitch E2E-AS-06（對應 REQ-AS-08） | RV-AS06 | 2026-12-30T10:34:39Z RV-AS06 | pass | 證據過期 |
| E2E-AS-07 | TCS-AutoSwitch E2E-AS-07（對應 REQ-AS-04） | RV-AS07 | 2026-12-30T09:02:29Z RV-AS07 | pass | 證據過期 |
| E2E-AS-08 | TCS-AutoSwitch E2E-AS-08（對應 REQ-AS-03、REQ-AS-04） | RV-AS08 | 2026-12-30T09:03:39Z RV-AS08 | pass | 證據過期 |
| E2E-AS-11 | TCS-AutoSwitch E2E-AS-11（對應 REQ-AS-13） | RV-AS11 | 2026-12-30T09:04:16Z RV-AS11 | pass | 證據過期 |
| E2E-AS-12 | TCS-AutoSwitch E2E-AS-12（對應 REQ-AS-09） | RV-AS12 | 2026-12-30T09:00:23Z RV-AS12 | pass | 證據過期 |
| E2E-AS-13 | TCS-AutoSwitch E2E-AS-13（對應 REQ-AS-03、REQ-AS-10） | RV-AS13 | 2026-12-30T08:48:36Z RV-AS13 | pass | 證據過期 |
| E2E-AS-14 | TCS-AutoSwitch E2E-AS-14（對應 REQ-AS-08） | RV-AS14 | 2026-12-30T08:47:12Z RV-AS14 | pass | 證據過期 |
| E2E-AS-15 | TCS-AutoSwitch E2E-AS-15（對應 REQ-AS-05、REQ-AS-07、REQ-AS-13） | RV-AS15 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| E2E-AS-16 | TCS-AutoSwitch E2E-AS-16（對應 REQ-AS-10） | RV-AS16 | 2026-12-30T09:00:02Z RV-AS16 | pass | 證據過期 |
| E2E-AS-17 | TCS-AutoSwitch E2E-AS-17（對應 REQ-AS-10） | RV-AS17 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| E2E-AS-18 | TCS-AutoSwitch E2E-AS-18（對應 REQ-AS-03、REQ-AS-05） | RV-AS18 | 2026-12-30T10:31:30Z RV-AS18 | pass | 證據過期 |
| E2E-SUP-02 | TCS-AutoSwitch E2E-SUP-02（對應 REQ-SUP-02、REQ-SUP-03） | RV-SUP02 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| E2E-SUP-03 | TCS-AutoSwitch E2E-SUP-03（對應 REQ-SUP-02） | RV-SUP03 | — | fail（帳列失敗案例欄含此案例） | 未PASS |
| E2E-SUP-07 | TCS-AutoSwitch E2E-SUP-07（對應 REQ-SUP-05） | RV-SUP07 | 2026-12-30T08:48:35Z RV-SUP07 | pass | 證據過期 |
| E2E-AS-01 | TCS-AutoSwitch E2E-AS-01（對應 REQ-AS-01） | RV-AS01 | 2026-12-30T07:54:04Z RV-AS01 | pass | PASS |
| E2E-AS-02 | TCS-AutoSwitch E2E-AS-02（對應 REQ-AS-01） | RV-AS02 | 2026-12-30T07:54:04Z RV-AS02 | pass | PASS |
| E2E-AS-09 | TCS-AutoSwitch E2E-AS-09（對應 REQ-AS-12） | RV-AS09 | 2026-12-30T07:55:27Z RV-AS09 | pass | PASS |
| E2E-AS-10 | TCS-AutoSwitch E2E-AS-10（對應 REQ-AS-11） | RV-AS10 | 2026-12-30T07:54:12Z RV-AS10 | pass | PASS |
| E2E-AS-19 | TCS-AutoSwitch E2E-AS-19（對應 REQ-AS-02） | RV-AS19 | 2026-12-30T07:54:22Z RV-AS19 | pass | PASS |
| E2E-AS-20 | TCS-AutoSwitch E2E-AS-20（對應 REQ-AS-14） | RV-AS20 | 2026-12-30T07:54:35Z RV-AS20 | pass | PASS |
| E2E-AS-21 | TCS-AutoSwitch E2E-AS-21（對應 REQ-AS-15） | RV-AS21 | 2026-12-30T07:54:13Z RV-AS21 | pass | PASS |
| E2E-AS-22 | TCS-AutoSwitch E2E-AS-22（對應 REQ-AS-16） | RV-AS22 | 2026-12-30T08:44:06Z RV-AS22 | pass | 證據過期 |
| E2E-AS-23 | TCS-AutoSwitch E2E-AS-23（對應 REQ-AS-16） | RV-AS23 | 2026-12-30T08:43:24Z RV-AS23 | pass | 證據過期 |
| E2E-AS-24 | TCS-AutoSwitch E2E-AS-24（對應 REQ-AS-16） | RV-AS24 | 2026-12-30T08:42:09Z RV-AS24 | pass | 證據過期 |
| E2E-AS-25 | TCS-AutoSwitch E2E-AS-25（對應 REQ-AS-16） | RV-AS25 | 2026-12-30T08:43:31Z RV-AS25 | pass | 證據過期 |
| E2E-AS-26 | TCS-AutoSwitch E2E-AS-26（對應 REQ-AS-16） | RV-AS26 | 2026-12-30T08:46:30Z RV-AS26 | pass | 證據過期 |
| E2E-AS-27 | TCS-AutoSwitch E2E-AS-27（對應 REQ-AS-16） | RV-AS27 | 2026-12-30T08:42:24Z RV-AS27 | pass | 證據過期 |
| E2E-AS-28 | TCS-AutoSwitch E2E-AS-28（對應 REQ-AS-16） | RV-AS28 | 2026-12-30T08:42:28Z RV-AS28 | pass | 證據過期 |
| E2E-AS-29 | TCS-AutoSwitch E2E-AS-29（對應 REQ-AS-16） | RV-AS29 | 2026-12-30T08:48:02Z RV-AS29 | pass | 證據過期 |
| E2E-AS-30 | TCS-AutoSwitch E2E-AS-30（對應 REQ-AS-16、REQ-AS-17） | RV-AS30 | 2026-12-30T08:56:01Z RV-AS30 | pass | 證據過期 |
| E2E-AS-31 | TCS-AutoSwitch E2E-AS-31（對應 REQ-AS-16、REQ-AS-10） | RV-AS31 | 2026-12-30T08:46:32Z RV-AS31 | pass | 證據過期 |
| E2E-SUP-01 | TCS-AutoSwitch E2E-SUP-01（對應 REQ-SUP-01） | RV-SUP01 | 2026-12-30T07:54:22Z RV-SUP01 | pass | PASS |
| E2E-SUP-04 | TCS-AutoSwitch E2E-SUP-04（對應 REQ-SUP-06） | RV-SUP04 | 2026-12-30T07:54:23Z RV-SUP04 | pass | PASS |
| E2E-SUP-05 | TCS-AutoSwitch E2E-SUP-05（對應 REQ-SUP-05） | RV-SUP05 | 2026-12-30T07:54:14Z RV-SUP05 | pass | PASS |
| E2E-SUP-06 | TCS-AutoSwitch E2E-SUP-06 | RV-SUP06 | 2026-12-30T07:54:53Z RV-SUP06 | pass | PASS |
| E2E-SUP-08 | TCS-AutoSwitch E2E-SUP-08 | RV-SUP08 | 2026-12-30T09:09:39Z RV-SUP08 | pass | 證據過期 |
| E2E-AP-MG-01 | TCS-Autopilot E2E-AP-MG-01（對應 AC-MG-01g、01j） | RV-AP-MG01 | 2026-12-30T12:15:09Z RV-AP-MG01 | pass | 證據過期 |
| E2E-SFG-1 | TCS-SystemFileGuard E2E-SFG-1（對應 REQ-SFG-01、REQ-SFG-08） | RV-SFG1 | 2026-12-30T08:39:16Z RV-SFG1 | pass | PASS |
| E2E-SFG-2 | TCS-SystemFileGuard E2E-SFG-2（對應 REQ-SFG-07） | RV-SFG2 | 2026-12-30T08:41:51Z RV-SFG2 | pass | PASS |
| E2E-SFG-3 | TCS-SystemFileGuard E2E-SFG-3（對應 REQ-SFG-07） | RV-SFG3 | 2026-12-30T08:39:45Z RV-SFG3 | pass | PASS |
| E2E-QW-26 | TCS-QuotaWall E2E-QW-26 | RV-QW26 | 2026-12-30T08:53:50Z RV-QW26 | pass | 證據過期 |
| E2E-QW-27 | TCS-QuotaWall E2E-QW-27 | RV-QW27 | 2026-12-30T10:34:13Z RV-QW27 | pass | 證據過期 |

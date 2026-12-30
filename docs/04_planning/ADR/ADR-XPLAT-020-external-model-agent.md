# ADR-XPLAT-020：外部模型代理（MiniMax 先接，供應商可換）

- **狀態**：Proposed（待獨立審查；OI-20261230-013）
- **上游**：PRD v2.1 §4.8（v2.1.66，R-4.8-1～30）、§4.5.17 增註
- **契約**：`docs/03_testing/contracts/TCS-ExternalAgent-20261230.md`

## 1. 脈絡

Claude 額度不夠用。掌舵者的 MiniMax 訂閱是 5 小時窗有限、週不限，用不完的窗作廢。Claude Code 2.1.358
沒有「單一子代理走別家端點」的設定。實測 4 位 M4 同開約 1 分鐘（39 次請求）燒光整窗、零產出，燒量主要在
輸入。掌舵者裁決預設用 M3.x。

設計初稿讓工作者在本機另起 `claude -p`，靠一支工具前守門圍住。查實三件事後否決（見 §3）：shell 守門
圍不住讀檔、執行器被硬殺時工作者變孤兒、守門崩潰即放行。

## 2. 決定

1. **工作者一律跑在 Docker 容器**。裡面只有該提交追蹤檔的淺副本：沒有 `.env`、憑證、記憶檔、逐字稿、主樹。
   沒有 Docker ＝ `refused reason=docker_absent`，路由改走 Claude。`read` 件與 `dev` 件只差在要不要交差異。
2. **容器限制**：非 root、`--cap-drop ALL`、`no-new-privileges`、限 CPU／記憶體／行程數。唯一主機掛載是本次的
   唯讀輸入目錄。`--setting-sources user`＋`CLAUDE_CODE_DISABLE_CLAUDE_MDS=1`，工具清單明列。
3. **出容器的只有三樣**：`changes.patch`、`report.md`、執行紀錄。執行器把差異套到**新建的** linked worktree
   `ea/<id>`，不提交；工作者沒有 git 歷史可動。
4. **沒看過的程式不在主機上跑**：容器內（`--network none`）重跑 `verify`、ruff、LOC；主機端只做靜態檢查
   （範圍、測試有沒有被改弱、機密）；Claude 複審讀差異；通過後才在主機跑測試與合入。
5. **不留孤兒**：執行器每 5 秒驗一次主控視窗（pid＋建立時間記號），通過才更新心跳檔；容器內看門迴圈 20 秒
   讀不到新心跳就自己結束。主控關窗、執行器被硬殺、當機，工作者都會停。不排程、不由 hook 啟動。
6. **用量煞車**：逐則累計 usage，到本件上限立刻停；另每分鐘看一次剩餘。併發預設 1。保留 5% 不碰預購點數。
   外部額度是獨立的軸，不進 `quota_*`。
7. **挑模型**：`providers.toml` 放有序清單，`auto`＝清單中伺服器有列且實打通的第一個（MiniMax：
   `MiniMax-M3.1-Flash`、`MiniMax-M3`）。M4 等清單外型號要明寫全名才用。加一家＝加一段設定＋金鑰。
8. **品質關卡跟著 git 走**：提交帶 `External-Agent: <供應商>/<模型> run=<id>` 就必須帶
   `External-Review: pass run=<id> by=<誰> p1=0 p2=0 diff=<patch-id>`；合入閘掛在 `redgate.merge_opening`，
   換機器也有效，審後改過即對不上。分級只做 L0（每件複審）與 L1（抽一半）；design 恆 L0。
9. **逐窗用滿**：`queue run` 是主控掛的背景指令。攢滿一批、佇列空或要人判斷時**結束**以叫醒主控；主控第一件
   事是重掛它，再複審。狀態全部落檔。要用滿每一窗，主控視窗必須開著。
10. **續做**：工作目錄與 `CLAUDE_CONFIG_DIR` 放在該次執行專屬的 volume，`resume` 起新容器接原 session。
11. **金鑰**：只以 `-e 變數名` 傳給中繼容器（值不進 argv），工作者只拿固定假 token。容器內用不了 bubblewrap，故
    `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=0`；事件、報告、差異檔、紀錄一律遮蔽，覆驗掃到金鑰即 `accept=fail`。

## 3. 否決的替代案

| 案 | 理由 |
|---|---|
| 本機行程＋工具前守門（本設計初稿） | Read／Write 守門可圍，shell 不可能靠字串圍住（`python -c`、工作者自寫的測試都能讀任何檔）；守門崩潰＝放行；執行器被硬殺時工作者變孤兒 |
| 本機代理按模型分流，讓內建 Agent 工具直接用別家 | `ANTHROPIC_BASE_URL` 是整個行程的，主控全部流量連同訂閱 OAuth 權杖都要經過自製代理 |
| 自己打 API 寫工具迴圈 | 要重做工具、權限、壓縮、續跑、逐字稿 |
| 用 AutoClaude 既有引擎 | 是帶 checkpoint 的目標執行引擎，不是單件派工器，自身還要吃一份腦模型額度 |
| 沿用專案 hook＋一串 `*_OFF` | 逃生口是給人的；漏一支就有副作用 |

## 4. 後果

- 得：外部工作不佔 Claude 額度；改一個路由鍵即切回全 Claude。
- 失：工作者沒有根 CLAUDE.md 與專案 hook 的保護，靠容器＋交卷覆驗＋複審補；每件多一次容器啟動。
- **工作者容器沒有網路**（H25）：對外只經同一個 volume 上的中繼容器，中繼持金鑰、只放行
  `/v1/messages`、`count_tokens`、`/v1/models` 三個端點、目的主機只取供應商設定（TCS §15）。原先「讓工作者
  對外連網」的接受理由（容器裡沒有個人資料）不成立：經主機閘道 IP 連得到主機回送位址的服務。代價＝
  每件多一個中繼容器。
- 其他已知限制：工作者經中繼仍可用掉這把金鑰的額度（直接打中繼的請求不在逐則煞車裡，只有保留線兜底）；
  本機 `docker inspect` 看得到中繼的金鑰；同 uid 工作者可暫停看門行程（下次 `status` 清掉）；直接提交
  main、或手抄工作者的改動另行提交，合入閘看不到；Linux 容器驗不到 Windows／macOS 專屬行為；macOS
  主機尚未真打。
- 再開條件：Claude Code 支援逐子代理端點；或出現一次機密外送／圍欄漏網 ⇒ 停用外部路由。

## 5. 落點

| 位置 | 內容 |
|---|---|
| `tools/external_agent.py` | 薄入口：`run`／`stop`／`status`／`route`／`usage`／`exam`／`scoreboard`／`review`／`queue`／`gate` |
| `tools/lib/externalagent/` | 容器、執行器、覆驗、額度、放行、分級與合入閘、佇列、入學考、`providers.toml` |
| `tools/act/Dockerfile.extagent` | 工作者映像（以 `Dockerfile.linuxleg` 映像為底） |
| `tools/tests/test_externalagent_*.py` | 單元測試（不需 docker 與網路） |
| `tools/lib/realverify/cases/external_agent_*.py` | RV-EA01～22 |
| `~/.autosdd/external_agent/` | 執行紀錄、佇列、窗帳、成績單（repo 外） |

接點：`redgate.merge_opening`（合入閘）、`sessionctl status` 與 `--pace` 各多一行、`sandbox_scope.SITES`
加一站、`quota_policy_env` 四鍵。`.claude/**` 不改。

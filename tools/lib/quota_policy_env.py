    # NMA（OI-20261229-003）R7：冷快取選路要把「續跑之後每次呼叫多讀的部分」算進去。
    EnvVar("AUTOSDD_SWITCH_FOLLOWUP_CALLS", None, 46, "int", 0.0, None,
           "成本選路 F4：冷喚醒後預期還會呼叫幾次 N（出廠 46＝本機主逐字稿冷喚醒後呼叫數中位，"
           "n=13）。判式 (2.0+N×讀價)×上下文 > F×(1+q)+N×讀價×c0 即改開新；0＝不計後續讀取",
           "policy"),
    EnvVar("AUTOSDD_SWITCH_FRESH_CTX_TOKENS", None, 107095, "int", 1.0, None,
           "成本選路 F4：新 session 一開始的上下文 c0（出廠 107,095＝首次呼叫上下文中位，n=61）",
           "policy"),

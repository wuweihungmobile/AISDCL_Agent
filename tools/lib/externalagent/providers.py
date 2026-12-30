"""供應商：設定載入、金鑰、額度、挑模型、容器環境變數（TCS §1.1、§4.3、§5.1；ADR-XPLAT-020）。

供應商事實全部在 `providers.toml`；加一家走既有額度讀法者只改設定。金鑰只在行程內，不印、不落檔。
"""
from __future__ import annotations

import json
import tomllib
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

import quota_env_layers
import quota_policy_env

from .entry import RELAY_PORT
from .records import Config, Deps, Model, Provider, Quota, Refused, Settings, Size, write_json

DEFAULT_PATH = Path(__file__).with_name("providers.toml")
QUOTA_KINDS = ("minimax_token_plan", "file", "none")
#: 這些回應碼代表金鑰本身不能用（MiniMax base_resp.status_code／HTTP 401）。
WORKER_TOKEN = "relay-placeholder"      # 工作者看到的假 token；中繼會丟掉它
BAD_KEY_CODES = (401, 1003, 1004, 1016)
PROBE_TTL = 6 * 3600
#: 設定鍵 → (Settings 欄位, 型別)；範圍與出廠值的唯一的家是 `quota_policy_env.ENV_SPEC`。
_SETTING_KEYS = {
    "AUTOSDD_EXTERNAL_ROUTE": "route",
    "AUTOSDD_EXTERNAL_MAX_PARALLEL": "max_parallel",
    "AUTOSDD_EXTERNAL_RESERVE_PCT": "reserve_pct",
    "AUTOSDD_EXTERNAL_REVIEW_BATCH": "review_batch",
}


def _check_url(name: str, url: str, host: str, fake: bool) -> None:
    parts = urlsplit(url)
    scheme_ok = parts.scheme == "https" or (fake and parts.scheme == "http" and host == "127.0.0.1")
    if not scheme_ok or parts.hostname != host or parts.username or parts.password:
        raise Refused("bad_config", f"{name}:url_not_https_or_foreign_host")


def _provider(name: str, raw: Mapping) -> Provider:
    fake = bool(raw.get("fake", False))
    models = {mid: Model(str(m["cli_suffix"]), int(m["window_units"]))
              for mid, m in raw["models"].items()}
    prov = Provider(
        name=name, host=str(raw["host"]), base_url=str(raw["base_url"]), quota=str(raw["quota"]),
        auto=tuple(raw["auto"]), effort=str(raw["effort"]),
        compact_window=int(raw["compact_window"]), models=models,
        models_url=str(raw.get("models_url", "")), quota_url=str(raw.get("quota_url", "")),
        key_env=str(raw.get("key_env", "")), key_prefix=str(raw.get("key_prefix", "")), fake=fake)
    if name == "claude" or (fake and prov.host != "127.0.0.1"):
        raise Refused("bad_config", f"{name}:reserved_or_fake_host")
    if prov.quota not in QUOTA_KINDS or (prov.quota == "file" and not fake):
        raise Refused("bad_config", f"{name}:quota_kind")
    if not fake and (not prov.key_env or (prov.quota == "minimax_token_plan"
                                          and not prov.quota_url)):
        raise Refused("bad_config", f"{name}:missing_key_env_or_quota_url")
    for url in (prov.base_url, prov.quota_url, prov.models_url):
        if url:
            _check_url(name, url, prov.host, fake)
    if not prov.auto or any(mid not in models for mid in prov.auto):
        raise Refused("bad_config", f"{name}:auto_lists_unknown_model")
    if any(m.window_units <= 0 for m in models.values()):
        raise Refused("bad_config", f"{name}:window_units")
    return prov


def load_config(path: Path | None = None) -> Config:
    """讀設定表；缺欄、壞 URL、`auto` 列了模型表沒有的型號一律 `Refused("bad_config")`。"""
    try:
        data = tomllib.loads(Path(path or DEFAULT_PATH).read_text(encoding="utf-8"))
        return Config(
            providers={n: _provider(n, raw) for n, raw in data["providers"].items()},
            weights={k: float(data["weights"][k])
                     for k in ("input", "cache_write", "cache_read", "output")},
            sizes={k: Size(int(data["sizes"][k]["est"]), int(data["sizes"][k]["cap"]),
                           int(data["sizes"][k]["max_sec"])) for k in ("S", "M", "L")},
            forbidden=tuple(data["policy"]["forbidden"]),
            checks=tuple(data["policy"]["checks"]))
    except Refused:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Refused("bad_config", type(exc).__name__) from None


def _setting(spec: quota_policy_env.EnvVar, raw: str) -> object:
    """壞值或超出範圍退出廠值（只退這一鍵）。"""
    if spec.kind == "str":
        return raw or spec.default
    try:
        value = float(raw)
    except ValueError:
        return spec.default
    if not (spec.lo <= value <= spec.hi):
        return spec.default
    if spec.kind == "int":
        return int(value) if value.is_integer() else spec.default
    return value


def settings(deps: Deps) -> Settings:
    """env.shared → 根 .env → 行程 env（高者勝）。"""
    merged = quota_env_layers.merged_file_env(deps.repo)
    merged.update({k: v for k, v in deps.env.items() if str(v).strip()})
    specs = {s.name: s for s in quota_policy_env.ENV_SPEC}
    values = {attr: _setting(specs[key], str(merged.get(key, "")).strip())
              for key, attr in _SETTING_KEYS.items()}
    values["route"] = tuple(p.strip() for p in str(values["route"]).split(",") if p.strip())
    return Settings(**values)


def read_key(deps: Deps, prov: Provider) -> str:
    """行程環境優先，沒有才讀主樹 `AutoClaude/.env` 同名行。"""
    if prov.fake:
        return "fake-key"
    key = str(deps.env.get(prov.key_env, "")).strip()
    if not key:
        try:
            text = (deps.repo / "AutoClaude" / ".env").read_text(encoding="utf-8",
                                                                 errors="replace")
        except OSError:
            text = ""
        key = quota_policy_env.parse_env_text(text).get(prov.key_env, "").strip().strip("\"'")
    if not key:
        raise Refused("key_missing", prov.key_env)
    if prov.key_prefix and not key.startswith(prov.key_prefix):
        raise Refused("key_prefix", f"{prov.key_env}_must_start_with_{prov.key_prefix}")
    return key


def _auth(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", "anthropic-version": "2023-06-01",
            "content-type": "application/json"}


def _axis(row: Mapping, prefix: str, end_key: str) -> tuple[float, float]:
    status = row[f"{prefix}status"]
    if status == 3:
        return 100.0, 0.0
    reset = float(row[end_key]) / 1000
    if status == 2:
        return 0.0, reset
    if status != 1:
        raise ValueError("unknown_status")
    total, used = (float(str(row[f"{prefix}{k}_percent"]).rstrip("%")) for k in ("total", "used"))
    return max(0.0, min(100.0, total - used)), reset


def read_plan_left(deps: Deps, prov: Provider, key: str) -> Quota | None:
    """讀得懂才回 `Quota`；任何不明一律 None（呼叫端不派工）。"""
    if prov.quota == "file":
        path = str(deps.env.get("AUTOSDD_EXTERNAL_FAKE_QUOTA", "")).strip()
        if not path:
            return Quota(100.0, 0.0, 100.0, 0.0)
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            return Quota(float(data["left"]), float(data.get("reset_at", 0)), 100.0, 0.0)
        except (OSError, ValueError, KeyError, TypeError):
            return None
    if prov.quota != "minimax_token_plan":
        return None
    status, body = deps.http(prov.quota_url, _auth(key), None)
    try:
        data = json.loads(body)
        code = data["base_resp"]["status_code"]
    except (ValueError, KeyError, TypeError):
        data, code = {}, None
    if status in BAD_KEY_CODES or code in BAD_KEY_CODES:
        raise Refused("key_invalid", prov.name)
    if status != 200 or code != 0:
        return None
    try:
        row = next(r for r in data["model_remains"] if r["model_name"] == "general")
        left5, reset5 = _axis(row, "current_interval_", "end_time")
        leftw, resetw = _axis(row, "current_weekly_", "weekly_end_time")
    except (StopIteration, KeyError, TypeError, ValueError):
        return None
    return Quota(left5, reset5, leftw, resetw)


def cached_model(deps: Deps, prov: Provider) -> str:
    """6 小時內實打通過的 `auto` 結果；沒有回空字串（只讀，不打端點）。"""
    try:
        entry = json.loads((deps.home / "probe.json").read_text(encoding="utf-8"))[prov.name]
        if deps.now() - float(entry["at"]) < PROBE_TTL and entry["model"] in prov.auto:
            return str(entry["model"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return ""


def _server_models(deps: Deps, prov: Provider, key: str) -> list[str] | None:
    if not prov.models_url:
        return None
    status, body = deps.http(prov.models_url, _auth(key), None)
    try:
        return [str(m["id"]) for m in json.loads(body)["data"]] if status == 200 else None
    except (ValueError, KeyError, TypeError):
        return None


def _probe(deps: Deps, prov: Provider, key: str, model: str) -> bool:
    body = json.dumps({"model": model, "max_tokens": 8,
                       "messages": [{"role": "user", "content": "ok"}]}).encode("utf-8")
    return deps.http(prov.base_url.rstrip("/") + "/v1/messages", _auth(key), body)[0] == 200


def pick_model(deps: Deps, prov: Provider, key: str, want: str) -> tuple[str, tuple[str, ...]]:
    """`auto`＝清單中伺服器有列且實打通的第一個；明寫型號只要在模型表。回 (型號, 提示行)。"""
    if want != "auto":
        if want not in prov.models:
            raise Refused("no_model", f"{want}_not_in_config")
        return want, ()
    if prov.fake:
        return prov.auto[0], ()
    if hit := cached_model(deps, prov):
        return hit, ()
    listed = _server_models(deps, prov, key)
    lines: list[str] = []
    if listed is not None:
        prefixes = {mid.split("-")[0] + "-" for mid in prov.auto}
        extra = [m for m in listed
                 if m not in prov.models and any(m.startswith(p) for p in prefixes)]
        if extra:
            lines.append(f"提示：伺服器另有設定表外的型號 {', '.join(extra)}（不自動使用）")
    for model in prov.auto:
        if (listed is None or model in listed) and _probe(deps, prov, key, model):
            write_json(deps.home / "probe.json", {prov.name: {"model": model, "at": deps.now()}})
            return model, tuple(lines)
    raise Refused("no_model", f"{prov.name}:none_of_auto_reachable")


def container_env(prov: Provider, model: str) -> dict[str, str]:
    """工作者容器的全部環境變數（TCS §4.3）；主機環境一個都不帶。

    真金鑰只給中繼、本函式不收（H25）：端點指向容器內的轉發埠，token 是固定假字串。
    """
    full = model + prov.models[model].cli_suffix
    env = {
        "HOME": "/work/home", "CLAUDE_CONFIG_DIR": "/work/cfg",
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{RELAY_PORT}",
        "ANTHROPIC_AUTH_TOKEN": WORKER_TOKEN,
        "CLAUDE_CODE_EFFORT_LEVEL": prov.effort,
        "CLAUDE_CODE_AUTO_COMPACT_WINDOW": str(prov.compact_window),
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
        "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB": "0",
        "CLAUDE_CODE_MAX_RETRIES": "4", "API_TIMEOUT_MS": "600000",
        "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
    }
    env.update({name: full for name in ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
                                        "ANTHROPIC_DEFAULT_SONNET_MODEL",
                                        "ANTHROPIC_DEFAULT_HAIKU_MODEL")})
    return env

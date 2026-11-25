"""Identify the registered model at its configured origin, without logging credentials."""
import json
import os
import yaml
from dotenv import dotenv_values
from run_common import ROOT
from n01_online import MODEL, ORIGIN, ServiceStop, check_model

def credential():
    env = dotenv_values(ROOT/".env",interpolate=False)
    def setting(k):
        return os.environ.get(k) or env.get(k)
    config_path=(ROOT/(setting("FINREADER_VLLM_CONFIG") or "vllm_config.yaml")).resolve()
    cfg=yaml.safe_load(config_path.read_bytes())
    if str(cfg.get("base_url","")).rstrip("/") != ORIGIN or cfg.get("model") != MODEL or cfg.get("api_key_env")!="SILICONFLOW_API_KEY":
        raise ServiceStop("configured_provider_or_model_differs",sent=False)
    key=setting("SILICONFLOW_API_KEY")
    if not key:
        raise ServiceStop("missing_configured_credential",sent=False)
    return key

if __name__=="__main__":
    try:
        print(json.dumps(check_model(credential()),ensure_ascii=False))
    except ServiceStop as e:
        print(json.dumps({"available":False,"code":e.code},ensure_ascii=False))
        raise SystemExit(1)

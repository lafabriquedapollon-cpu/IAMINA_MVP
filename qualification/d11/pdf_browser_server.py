"""CI-only loopback process. Model seam is simulated, all other boundaries real."""
import json
import os
from types import SimpleNamespace
from unittest.mock import patch
from django.core.management import call_command
from django.db import connection
assert os.environ.get("GITHUB_ACTIONS")=="true"
assert connection.settings_dict["HOST"]=="127.0.0.1"
assert connection.settings_dict["NAME"]=="iamina_d11_ci"
for key in ("GEMINI_API_KEY","GOOGLE_API_KEY","GROQ_API_KEY","OPENAI_API_KEY","ANTHROPIC_API_KEY","KIMI_API_KEY"):
    assert not os.environ.get(key)
payload={"document_type":"lab_report","confidence":0.99,
    "lab_values":{"hba1c_pct":7.24,"fasting_glucose_mgdl":126.5},
    "evidence":{"lab_values.hba1c_pct":{"r":"L0002","v":"7.24 %"},
                "lab_values.fasting_glucose_mgdl":{"r":"L0003","v":"126.5 mg/dL"}}}
def complete(_system,prompt):
    assert "Synthetic laboratory report for qualification, no patient data." in prompt
    assert "L0003|Fasting glucose: 126.5 mg/dL" in prompt
    assert ("L0002|HbA1c: 7.24 %" in prompt or "L0002|HbA1c: 8.1 %" in prompt)
    print("D11_PDF_SYNTHETIC_MODEL_CALL",flush=True)
    return SimpleNamespace(content=json.dumps(payload),provider="synthetic-fixture")
with patch("llm.factory.get_llm",return_value=SimpleNamespace(complete=complete)):
    call_command("runserver","127.0.0.1:8000",use_reloader=False)

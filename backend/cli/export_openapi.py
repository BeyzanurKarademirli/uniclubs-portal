"""backend/openapi.json dosyasını uygulamadan üretir (ön yüz TS istemcisinin kaynağı, ADR-010).

python -m cli.export_openapi           # dosyayı yazar
python -m cli.export_openapi --check   # dosya güncel değilse hata verir (CI)
"""

import json
import sys
from pathlib import Path

from app.main import create_app

PATH = Path(__file__).resolve().parents[1] / "openapi.json"


def render() -> str:
    return json.dumps(create_app().openapi(), ensure_ascii=False, indent=1) + "\n"


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        if not PATH.exists() or PATH.read_text(encoding="utf-8") != text:
            sys.exit("openapi.json güncel değil: `python -m cli.export_openapi` çalıştırın")
        print("openapi.json güncel")
    else:
        PATH.write_text(text, encoding="utf-8")
        print(f"{PATH.name} yazıldı")

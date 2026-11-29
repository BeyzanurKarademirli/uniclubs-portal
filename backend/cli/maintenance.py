"""Bakım işini bir kez çalıştırır (app/jobs.py). Uygulama içi döngü kapalıysa cron ile
dakikada bir çalıştırın; tekrar çalışması zararsızdır.

python -m cli.maintenance
"""

from app.core.database import SessionLocal
from app.jobs import run_maintenance

if __name__ == "__main__":
    with SessionLocal() as session:
        print(run_maintenance(session))

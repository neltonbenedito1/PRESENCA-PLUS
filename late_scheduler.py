"""Scheduler dedicado para atrasos e backups fora dos workers web.

Execução: python late_scheduler.py
"""
import os
os.environ["ENABLE_LATE_SCHEDULER"] = "0"

from apscheduler.schedulers.blocking import BlockingScheduler
from app import APP_TZ, check_late_employees, create_backup

scheduler = BlockingScheduler(timezone=str(APP_TZ))
scheduler.add_job(check_late_employees, "interval", minutes=1, id="late-check", replace_existing=True, max_instances=1)
if os.getenv("ENABLE_BACKUP_SCHEDULER", "0") == "1":
    try:
        hour, minute = [int(x) for x in os.getenv("BACKUP_TIME", "02:00").split(":", 1)]
        scheduler.add_job(create_backup, "cron", hour=hour, minute=minute, id="daily-backup", replace_existing=True, max_instances=1)
    except Exception as exc:
        raise RuntimeError("BACKUP_TIME deve estar no formato HH:MM") from exc

if __name__ == "__main__":
    print("Scheduler activo: verificação de atrasos a cada minuto.")
    if os.getenv("ENABLE_BACKUP_SCHEDULER", "0") == "1":
        print("Backups diários activos às " + os.getenv("BACKUP_TIME", "02:00"))
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown(wait=False)

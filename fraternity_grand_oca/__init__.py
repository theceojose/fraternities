from . import models, wizards

# Days that the audit log is kept.
RETENTION_DAYS = 365


def post_init_hook(env):
    """The job that deletes the old lines comes switched off."""
    cron = env.ref("auditlog.ir_cron_auditlog_autovacuum", raise_if_not_found=False)
    if cron:
        cron.write({"active": True, "code": f"model.autovacuum({RETENTION_DAYS})"})

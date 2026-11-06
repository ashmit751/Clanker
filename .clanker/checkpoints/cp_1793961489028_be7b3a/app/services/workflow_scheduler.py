"""
Workflow Scheduler Service for Clanker Automation.
Integrates with APScheduler to run active workflows with schedule triggers
(cron or interval) and manages lifecycle across application restarts.
"""
import uuid
import json
from datetime import datetime
from typing import Dict, Any, Optional
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.workflow import Workflow, WorkflowRun
from app.services.workflow_engine import workflow_engine

logger = get_logger(__name__)


class WorkflowScheduler:
    def __init__(self):
        self._scheduler = None

    def set_scheduler(self, apscheduler_instance):
        """Bind to the central AsyncIOScheduler."""
        self._scheduler = apscheduler_instance

    def sync_all_active_workflows(self):
        """
        Loads all active workflows from database and registers schedules with APScheduler.
        Called on application startup.
        """
        if not self._scheduler:
            logger.warning("WorkflowScheduler: Central scheduler not attached, skipping sync.")
            return

        db = SessionLocal()
        try:
            active_workflows = db.query(Workflow).filter(Workflow.is_active == True).all()
            logger.info(f"Syncing {len(active_workflows)} active workflow schedules...")
            for wf in active_workflows:
                self.register_workflow(wf.id, wf.nodes_json)
        except Exception as e:
            logger.error(f"Error syncing workflow schedules: {e}", exc_info=True)
        finally:
            db.close()

    def register_workflow(self, workflow_id: str, nodes_json_or_nodes: Any):
        """
        Inspects workflow nodes for a schedule_trigger.
        If found, registers a corresponding job with APScheduler.
        """
        if not self._scheduler:
            return

        job_id = f"wf_schedule_{workflow_id}"
        # Remove any existing scheduled job for this workflow
        self.unregister_workflow(workflow_id)

        try:
            nodes = json.loads(nodes_json_or_nodes) if isinstance(nodes_json_or_nodes, str) else (nodes_json_or_nodes or [])
            schedule_node = next((n for n in nodes if n.get("type") == "schedule_trigger"), None)
            if not schedule_node:
                return

            config = schedule_node.get("config", {})
            mode = config.get("mode", "interval")  # interval | cron

            if mode == "cron":
                cron_expr = config.get("cron_expression", "").strip()
                if not cron_expr:
                    # Default: every day at 9 AM
                    trigger = CronTrigger(hour=9, minute=0)
                else:
                    parts = cron_expr.split()
                    if len(parts) == 5:
                        trigger = CronTrigger(
                            minute=parts[0],
                            hour=parts[1],
                            day=parts[2],
                            month=parts[3],
                            day_of_week=parts[4],
                        )
                    else:
                        logger.warning(f"Invalid cron expression '{cron_expr}' for workflow {workflow_id}; using default")
                        trigger = CronTrigger(hour=9, minute=0)
            else:
                unit = config.get("unit", "hours")
                val = max(int(config.get("value", 1)), 1)
                kwargs = {unit: val} if unit in ("minutes", "hours", "days", "seconds") else {"hours": val}
                trigger = IntervalTrigger(**kwargs)

            # Schedule the execution wrapper
            self._scheduler.add_job(
                func=_execute_scheduled_workflow_job,
                trigger=trigger,
                args=[workflow_id],
                id=job_id,
                replace_existing=True,
                name=f"Workflow Schedule: {workflow_id}"
            )
            logger.info(f"Registered schedule job '{job_id}' for workflow {workflow_id} (mode: {mode})")
        except Exception as e:
            logger.error(f"Failed to register schedule for workflow {workflow_id}: {e}", exc_info=True)

    def unregister_workflow(self, workflow_id: str):
        """Removes scheduled job for a workflow if present."""
        if not self._scheduler:
            return
        job_id = f"wf_schedule_{workflow_id}"
        try:
            if self._scheduler.get_job(job_id):
                self._scheduler.remove_job(job_id)
                logger.info(f"Unregistered schedule job '{job_id}'")
        except Exception as e:
            logger.warning(f"Error removing schedule job {job_id}: {e}")


async def _execute_scheduled_workflow_job(workflow_id: str):
    """Execution callback invoked by APScheduler."""
    logger.info(f"Scheduled trigger firing for workflow: {workflow_id}")
    db = SessionLocal()
    try:
        wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
        if not wf:
            logger.warning(f"Scheduled workflow {workflow_id} not found in database; aborting.")
            return

        if not wf.is_active:
            logger.info(f"Workflow {workflow_id} is marked inactive; skipping scheduled execution.")
            return

        wf_dict = wf.to_dict()
        run_id = str(uuid.uuid4())

        run_record = WorkflowRun(
            id=run_id,
            workflow_id=wf.id,
            status="RUNNING",
            trigger_type="schedule",
            inputs_json=json.dumps({"scheduled_at": datetime.utcnow().isoformat()}),
            node_states_json="{}",
            started_at=datetime.utcnow()
        )
        db.add(run_record)
        db.commit()

        # Run the workflow through the execution engine
        result = await workflow_engine.run_workflow(
            workflow=wf_dict,
            run_id=run_id,
            trigger_type="schedule"
        )

        run_record.status = result.get("status", "SUCCEEDED")
        run_record.node_states_json = json.dumps(result.get("node_states", {}))
        run_record.error = result.get("error")
        run_record.finished_at = datetime.utcnow()
        db.commit()
        logger.info(f"Completed scheduled run {run_id} for workflow '{wf.name}' with status: {run_record.status}")
    except Exception as e:
        logger.error(f"Error during scheduled execution of workflow {workflow_id}: {e}", exc_info=True)
    finally:
        db.close()


workflow_scheduler = WorkflowScheduler()

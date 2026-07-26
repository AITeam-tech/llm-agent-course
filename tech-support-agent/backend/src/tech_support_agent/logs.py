from __future__ import annotations

from .config import ProjectLogConfig, Settings


def get_project_log_config(settings: Settings, project_key: str) -> ProjectLogConfig:
    return settings.project_log_configs.get(
        project_key,
        ProjectLogConfig(
            project_key=project_key,
            region_id=settings.default_log_region_id,
            project=settings.default_log_project,
            logstores=(project_key,),
            module_logstore_map={},
        ),
    )

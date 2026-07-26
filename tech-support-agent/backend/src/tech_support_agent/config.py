from __future__ import annotations

from dataclasses import dataclass, replace
import os
from pathlib import Path
import re
from typing import Any, Literal

import yaml
from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class ConfigError(RuntimeError):
    pass


_ENVIRONMENT_VARIABLE_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand_environment_variables(
    value: Any, environment: dict[str, str | None]
) -> Any:
    if isinstance(value, str):
        missing: list[str] = []

        def replace_variable(match: re.Match[str]) -> str:
            name = match.group(1)
            resolved = environment.get(name)
            if resolved is None:
                missing.append(name)
                return match.group(0)
            return resolved

        expanded = _ENVIRONMENT_VARIABLE_PATTERN.sub(replace_variable, value)
        if missing:
            raise ConfigError(
                "Missing environment variable(s): " + ", ".join(sorted(set(missing)))
            )
        return expanded
    if isinstance(value, list):
        return [_expand_environment_variables(item, environment) for item in value]
    if isinstance(value, dict):
        expanded: dict[Any, Any] = {}
        for key, item in value.items():
            expanded_key = (
                _expand_environment_variables(key, environment)
                if isinstance(key, str)
                else key
            )
            if expanded_key in expanded:
                raise ConfigError(
                    f"Duplicate configuration key after environment expansion: {expanded_key}"
                )
            expanded[expanded_key] = _expand_environment_variables(item, environment)
        return expanded
    return value


class _StrictConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _ApplicationConfig(_StrictConfig):
    name: str
    host: str
    port: int = Field(ge=1, le=65535)
    cors_allow_origins: list[str]


class _PathsConfig(_StrictConfig):
    backend_root: str
    data_dir: str
    sqlite_path: str
    checkpoint_path: str
    code_root: str


class _CodeExplorerFileConfig(_StrictConfig):
    allowed_extensions: list[str] = Field(min_length=1)
    excluded_directories: list[str] = Field(default_factory=list)
    excluded_file_patterns: list[str] = Field(default_factory=list)
    command_timeout_seconds: float = Field(gt=0)
    max_glob_results: int = Field(ge=1)
    max_grep_results: int = Field(ge=1)
    max_read_lines: int = Field(ge=1)
    max_read_bytes: int = Field(ge=1024)


class _LLMCapabilitiesFileConfig(_StrictConfig):
    tools: bool = True
    parallel_tools: bool = False
    structured_output: Literal["native_json_schema", "tool_call"] = "tool_call"
    continuation: Literal["previous_response_id", "stateless_replay"] = "stateless_replay"


class _LLMProfileFileConfig(_StrictConfig):
    model_vendor: Literal["openai", "deepseek", "anthropic"]
    api_provider: str
    transport: Literal[
        "openai_chat_completions", "openai_responses", "anthropic_messages"
    ]
    adapter: Literal["langchain_openai", "langchain_anthropic"]
    model_id: str
    base_url: str | None = None
    api_key: str | None = None
    context_window_tokens: int = Field(ge=1024)
    input_budget_tokens: int = Field(ge=512)
    reserve_output_tokens: int = Field(ge=128)
    max_recent_messages: int = Field(ge=1)
    max_recent_tool_results: int = Field(ge=1)
    max_retries: int = Field(ge=0, le=5)
    capabilities: _LLMCapabilitiesFileConfig

    @model_validator(mode="after")
    def validate_budget(self) -> "_LLMProfileFileConfig":
        if self.input_budget_tokens + self.reserve_output_tokens > self.context_window_tokens:
            raise ValueError("input_budget_tokens + reserve_output_tokens exceeds context window")
        if self.transport == "openai_responses" and self.adapter != "langchain_openai":
            raise ValueError("openai_responses requires langchain_openai")
        if self.transport == "anthropic_messages" and self.adapter != "langchain_anthropic":
            raise ValueError("anthropic_messages requires langchain_anthropic")
        if self.capabilities.continuation == "previous_response_id" and self.transport != "openai_responses":
            raise ValueError("previous_response_id requires openai_responses transport")
        return self


class _LLMFileConfig(_StrictConfig):
    engine: Literal["langchain"] = "langchain"
    default_profile: str
    profiles: dict[str, _LLMProfileFileConfig] = Field(min_length=1)
    api_key: str | None = None
    remote_enabled: bool
    request_timeout_seconds: float = Field(gt=0)

    @model_validator(mode="after")
    def validate_default_profile(self) -> "_LLMFileConfig":
        if self.default_profile not in self.profiles:
            raise ValueError("default_profile must reference a configured profile")
        return self


class _ElasticsearchConfig(_StrictConfig):
    url: str | None = None
    username: str | None = None
    password: str | None = None
    verify_certs: bool = False
    ca_certs: str | None = None
    read_alias: str
    write_alias: str
    index_prefix: str
    schema_version: int = Field(ge=1)


class _EmbeddingConfig(_StrictConfig):
    provider: str
    model_id: str
    cache_dir: str
    model_endpoint: str
    device: str
    dimensions: int = Field(ge=1)
    batch_size: int = Field(ge=1)
    download_max_retries: int = Field(ge=0)
    download_retry_delay_seconds: float = Field(ge=0)
    download_parallelism: int = Field(ge=1, le=32)
    download_segment_bytes: int = Field(ge=1024 * 1024)


class _RerankerConfig(_StrictConfig):
    enabled: bool
    provider: str
    model_id: str
    device: str
    candidate_limit: int = Field(ge=1)
    rrf_weight: float = Field(ge=0, le=1)


class _RetrievalConfig(_StrictConfig):
    candidate_limit: int = Field(ge=1)
    num_candidates: int = Field(ge=1)
    rank_window_size: int = Field(ge=2)
    rank_constant: int = Field(ge=1)
    lexical_weight: float = Field(gt=0)
    vector_weight: float = Field(gt=0)
    max_result_limit: int = Field(ge=1)
    default_result_limit: int = Field(ge=1)
    max_chunks_per_document: int = Field(ge=1)
    evidence_snippet_max_chars: int = Field(ge=80)


class _IngestionConfig(_StrictConfig):
    chunk_token_limit: int = Field(ge=64)
    chunk_overlap_tokens: int = Field(ge=0)
    retained_index_versions: int = Field(ge=1)


class _KnowledgeConfig(_StrictConfig):
    backend: str
    elasticsearch: _ElasticsearchConfig
    embedding: _EmbeddingConfig
    reranker: _RerankerConfig
    retrieval: _RetrievalConfig
    ingestion: _IngestionConfig


class _MCPLogConfig(_StrictConfig):
    enabled: bool = False
    server_name: str = "support-domain-mcp"
    transport: Literal["streamable_http"] = "streamable_http"
    url: str | None = None
    request_timeout_seconds: float = Field(gt=0)

    @model_validator(mode="after")
    def validate_url_when_enabled(self) -> "_MCPLogConfig":
        if self.enabled and not (self.url or "").strip():
            raise ValueError("mcp.logs.url is required when mcp.logs.enabled is true")
        return self


class _MCPConfig(_StrictConfig):
    logs: _MCPLogConfig


class _MemoryConfig(_StrictConfig):
    enabled: bool = False
    access_key_id: str | None = None
    access_key_secret: str | None = None
    ots_endpoint: str | None = None
    ots_instance_name: str | None = None
    memory_store_name: str = "tech_support_agent_memory"
    app_id: str = "tech-support-agent"
    tenant_id: str = "default"
    agent_id: str = "tech_support_agent"
    top_k: int = Field(default=5, ge=1, le=50)
    enable_rerank: bool = True
    request_timeout_seconds: float = Field(default=10, gt=0)
    max_context_chars: int = Field(default=2000, ge=256)

    @model_validator(mode="after")
    def validate_enabled_config(self) -> "_MemoryConfig":
        if not re.fullmatch(r"[A-Za-z0-9_]+", self.memory_store_name):
            raise ValueError(
                "memory.memory_store_name may contain only letters, digits, and underscores"
            )
        if not self.enabled:
            return self
        required = {
            "access_key_id": self.access_key_id,
            "access_key_secret": self.access_key_secret,
            "ots_endpoint": self.ots_endpoint,
            "ots_instance_name": self.ots_instance_name,
            "memory_store_name": self.memory_store_name,
            "app_id": self.app_id,
            "tenant_id": self.tenant_id,
            "agent_id": self.agent_id,
        }
        missing = [name for name, value in required.items() if not str(value or "").strip()]
        if missing:
            raise ValueError(
                "memory.enabled requires non-empty values for: " + ", ".join(missing)
            )
        if not str(self.ots_endpoint).startswith("https://"):
            raise ValueError("memory.ots_endpoint must use https")
        return self


class _RuntimeConfig(_StrictConfig):
    default_project_key: str
    deployment_env: str
    default_log_region_id: str
    default_log_project: str
    max_log_rows: int = Field(ge=1)
    default_log_window_hours: int = Field(ge=1)


class _ProjectLogsConfig(_StrictConfig):
    region_id: str
    project: str
    logstores: list[str] = Field(min_length=1)
    module_logstore_map: dict[str, str] = Field(default_factory=dict)


class _ProjectConfig(_StrictConfig):
    logs: _ProjectLogsConfig


class _AgentConfig(_StrictConfig):
    max_steps: int = Field(ge=1)
    max_calls_per_tool: int = Field(ge=1)
    max_turn_seconds: float = Field(gt=0)
    final_answer_attempts: int = Field(ge=1, le=5)
    max_final_evidence_handoffs: int = Field(default=1, ge=0, le=2)
    manager_protocol_retries: int = Field(ge=0, le=3)
    stream_chunk_size: int = Field(ge=1)


class _FrontendConfig(_StrictConfig):
    host: str
    port: int = Field(ge=1, le=65535)
    api_base_url: str


class _ContextCompactionConfig(_StrictConfig):
    enabled: bool
    trigger_ratio: float = Field(ge=0.5, le=1.0)
    max_summary_tokens: int = Field(ge=128)
    retain_recent_messages: int = Field(ge=0)
    retain_current_tool_pairs: int = Field(ge=0)


class _ContextConfig(_StrictConfig):
    compaction: _ContextCompactionConfig


class _ProjectConfigFile(_StrictConfig):
    application: _ApplicationConfig
    paths: _PathsConfig
    code_explorer: _CodeExplorerFileConfig
    llm: _LLMFileConfig
    knowledge: _KnowledgeConfig
    mcp: _MCPConfig
    memory: _MemoryConfig
    runtime: _RuntimeConfig
    projects: dict[str, _ProjectConfig]
    agent: _AgentConfig
    context: _ContextConfig
    frontend: _FrontendConfig


@dataclass(frozen=True)
class LLMConfig:
    profile_id: str
    model_vendor: Literal["openai", "deepseek", "anthropic"]
    api_provider: str
    transport: Literal["openai_chat_completions", "openai_responses", "anthropic_messages"]
    adapter: Literal["langchain_openai", "langchain_anthropic"]
    model_id: str
    base_url: str | None
    api_key: str | None
    context_window_tokens: int
    input_budget_tokens: int
    reserve_output_tokens: int
    max_recent_messages: int
    max_recent_tool_results: int
    max_retries: int
    supports_tools: bool
    supports_parallel_tools: bool
    structured_output_strategy: Literal["native_json_schema", "tool_call"]
    continuation_mode: Literal["previous_response_id", "stateless_replay"]


@dataclass(frozen=True)
class RagConfig:
    read_alias: str
    write_alias: str
    index_prefix: str
    schema_version: int
    embedding_provider: str
    embedding_model_id: str
    embedding_cache_dir: Path
    embedding_model_endpoint: str
    embedding_device: str
    embedding_dimensions: int
    embedding_batch_size: int
    embedding_download_max_retries: int
    embedding_download_retry_delay_seconds: float
    embedding_download_parallelism: int
    embedding_download_segment_bytes: int
    reranker_enabled: bool
    reranker_provider: str
    reranker_model_id: str
    reranker_device: str
    reranker_candidate_limit: int
    reranker_rrf_weight: float
    retrieval_candidate_limit: int
    retrieval_num_candidates: int
    rrf_rank_window_size: int
    rrf_rank_constant: int
    rrf_lexical_weight: float
    rrf_vector_weight: float
    retrieval_max_result_limit: int
    retrieval_default_result_limit: int
    retrieval_max_chunks_per_document: int
    evidence_snippet_max_chars: int
    ingestion_chunk_token_limit: int
    ingestion_chunk_overlap_tokens: int
    retained_index_versions: int


@dataclass(frozen=True)
class CodeExplorerConfig:
    allowed_extensions: frozenset[str]
    excluded_directories: frozenset[str]
    excluded_file_patterns: tuple[str, ...]
    command_timeout_seconds: float
    max_glob_results: int
    max_grep_results: int
    max_read_lines: int
    max_read_bytes: int


@dataclass(frozen=True)
class ProjectLogConfig:
    project_key: str
    region_id: str
    project: str
    logstores: tuple[str, ...]
    module_logstore_map: dict[str, str]


@dataclass(frozen=True)
class MemoryConfig:
    enabled: bool
    access_key_id: str | None
    access_key_secret: str | None
    ots_endpoint: str | None
    ots_instance_name: str | None
    memory_store_name: str
    app_id: str
    tenant_id: str
    agent_id: str
    top_k: int
    enable_rerank: bool
    request_timeout_seconds: float
    max_context_chars: int


@dataclass(frozen=True)
class Settings:
    config_path: Path
    app_name: str
    server_host: str
    server_port: int
    base_dir: Path
    data_dir: Path
    sqlite_path: Path
    checkpoint_path: Path
    code_root: Path
    code_explorer: CodeExplorerConfig
    llm: LLMConfig
    llm_profiles: dict[str, LLMConfig]
    llm_remote_enabled: bool
    llm_request_timeout_seconds: float
    knowledge_backend: str
    elasticsearch_url: str | None
    elasticsearch_username: str | None
    elasticsearch_password: str | None
    elasticsearch_verify_certs: bool
    elasticsearch_ca_certs: str | None
    rag: RagConfig
    log_mcp_enabled: bool
    log_mcp_server_name: str
    log_mcp_url: str | None
    log_mcp_request_timeout_seconds: float
    memory: MemoryConfig
    default_project_key: str
    default_deployment_env: str
    default_log_region_id: str
    default_log_project: str
    max_log_rows: int
    default_log_window_hours: int
    project_log_configs: dict[str, ProjectLogConfig]
    autonomous_agent_max_steps: int
    autonomous_agent_max_calls_per_tool: int
    autonomous_agent_max_turn_seconds: float
    final_answer_attempts: int
    max_final_evidence_handoffs: int
    manager_protocol_retries: int
    context_compaction_enabled: bool
    context_compaction_trigger_ratio: float
    context_compaction_max_summary_tokens: int
    context_compaction_retain_recent_messages: int
    context_compaction_retain_current_tool_pairs: int
    stream_chunk_size: int
    cors_allow_origins: tuple[str, ...]
    frontend_host: str
    frontend_port: int
    frontend_api_base_url: str

    @classmethod
    def from_yaml(
        cls,
        *,
        base_dir: Path | None = None,
        config_path: Path | None = None,
    ) -> "Settings":
        discovered_backend_root = (base_dir or Path(__file__).resolve().parents[2]).resolve()
        project_root = discovered_backend_root.parent
        resolved_config_path = (
            config_path or project_root / "config" / "application.yml"
        ).resolve()
        if not resolved_config_path.is_file():
            raise ConfigError(f"Configuration file not found: {resolved_config_path}")

        try:
            environment = {
                # New MCP settings must not break an existing local .env during
                # rollout. The feature remains opt-in until it is configured.
                "LOG_MCP_ENABLED": "false",
                "LOG_MCP_SERVER_NAME": "support-domain-mcp",
                "LOG_MCP_URL": "",
                "LOG_MCP_REQUEST_TIMEOUT_SECONDS": "20",
                **dotenv_values(project_root / ".env"),
                **os.environ,
            }
            raw_config = yaml.safe_load(resolved_config_path.read_text(encoding="utf-8"))
            raw_config = _expand_environment_variables(raw_config, environment)
            config = _ProjectConfigFile.model_validate(raw_config)
        except ConfigError:
            raise
        except (OSError, yaml.YAMLError, ValidationError) as exc:
            raise ConfigError(f"Invalid configuration: {resolved_config_path}: {exc}") from exc

        def resolve_path(value: str) -> Path:
            candidate = Path(value)
            return (candidate if candidate.is_absolute() else project_root / candidate).resolve()

        paths = config.paths
        code_explorer = config.code_explorer
        elasticsearch = config.knowledge.elasticsearch
        embedding = config.knowledge.embedding
        reranker = config.knowledge.reranker
        retrieval = config.knowledge.retrieval
        ingestion = config.knowledge.ingestion
        compaction = config.context.compaction
        memory = config.memory
        project_log_configs = {
            project_key: ProjectLogConfig(
                project_key=project_key,
                region_id=project.logs.region_id,
                project=project.logs.project,
                logstores=tuple(project.logs.logstores),
                module_logstore_map=dict(project.logs.module_logstore_map),
            )
            for project_key, project in config.projects.items()
        }
        return cls(
            config_path=resolved_config_path,
            app_name=config.application.name,
            server_host=config.application.host,
            server_port=config.application.port,
            base_dir=resolve_path(paths.backend_root),
            data_dir=resolve_path(paths.data_dir),
            sqlite_path=resolve_path(paths.sqlite_path),
            checkpoint_path=resolve_path(paths.checkpoint_path),
            code_root=resolve_path(paths.code_root),
            code_explorer=CodeExplorerConfig(
                allowed_extensions=frozenset(
                    extension.lower()
                    if extension.startswith(".")
                    else f".{extension.lower()}"
                    for extension in code_explorer.allowed_extensions
                ),
                excluded_directories=frozenset(code_explorer.excluded_directories),
                excluded_file_patterns=tuple(code_explorer.excluded_file_patterns),
                command_timeout_seconds=code_explorer.command_timeout_seconds,
                max_glob_results=code_explorer.max_glob_results,
                max_grep_results=code_explorer.max_grep_results,
                max_read_lines=code_explorer.max_read_lines,
                max_read_bytes=code_explorer.max_read_bytes,
            ),
            llm=cls._build_llm_config(
                config.llm.default_profile,
                config.llm.profiles[config.llm.default_profile],
                default_api_key=config.llm.api_key,
            ),
            llm_profiles={
                profile_id: cls._build_llm_config(
                    profile_id,
                    profile,
                    default_api_key=config.llm.api_key,
                )
                for profile_id, profile in config.llm.profiles.items()
            },
            llm_remote_enabled=config.llm.remote_enabled,
            llm_request_timeout_seconds=config.llm.request_timeout_seconds,
            knowledge_backend=config.knowledge.backend,
            elasticsearch_url=elasticsearch.url,
            elasticsearch_username=elasticsearch.username,
            elasticsearch_password=elasticsearch.password,
            elasticsearch_verify_certs=elasticsearch.verify_certs,
            elasticsearch_ca_certs=elasticsearch.ca_certs,
            rag=RagConfig(
                read_alias=elasticsearch.read_alias,
                write_alias=elasticsearch.write_alias,
                index_prefix=elasticsearch.index_prefix,
                schema_version=elasticsearch.schema_version,
                embedding_provider=embedding.provider,
                embedding_model_id=embedding.model_id,
                embedding_cache_dir=resolve_path(embedding.cache_dir),
                embedding_model_endpoint=embedding.model_endpoint.rstrip("/"),
                embedding_device=embedding.device,
                embedding_dimensions=embedding.dimensions,
                embedding_batch_size=embedding.batch_size,
                embedding_download_max_retries=embedding.download_max_retries,
                embedding_download_retry_delay_seconds=(
                    embedding.download_retry_delay_seconds
                ),
                embedding_download_parallelism=embedding.download_parallelism,
                embedding_download_segment_bytes=embedding.download_segment_bytes,
                reranker_enabled=reranker.enabled,
                reranker_provider=reranker.provider,
                reranker_model_id=reranker.model_id,
                reranker_device=reranker.device,
                reranker_candidate_limit=reranker.candidate_limit,
                reranker_rrf_weight=reranker.rrf_weight,
                retrieval_candidate_limit=retrieval.candidate_limit,
                retrieval_num_candidates=retrieval.num_candidates,
                rrf_rank_window_size=retrieval.rank_window_size,
                rrf_rank_constant=retrieval.rank_constant,
                rrf_lexical_weight=retrieval.lexical_weight,
                rrf_vector_weight=retrieval.vector_weight,
                retrieval_max_result_limit=retrieval.max_result_limit,
                retrieval_default_result_limit=retrieval.default_result_limit,
                retrieval_max_chunks_per_document=retrieval.max_chunks_per_document,
                evidence_snippet_max_chars=retrieval.evidence_snippet_max_chars,
                ingestion_chunk_token_limit=ingestion.chunk_token_limit,
                ingestion_chunk_overlap_tokens=ingestion.chunk_overlap_tokens,
                retained_index_versions=ingestion.retained_index_versions,
            ),
            log_mcp_enabled=config.mcp.logs.enabled,
            log_mcp_server_name=config.mcp.logs.server_name,
            log_mcp_url=(config.mcp.logs.url or "").strip() or None,
            log_mcp_request_timeout_seconds=config.mcp.logs.request_timeout_seconds,
            memory=MemoryConfig(
                enabled=memory.enabled,
                access_key_id=memory.access_key_id,
                access_key_secret=memory.access_key_secret,
                ots_endpoint=memory.ots_endpoint,
                ots_instance_name=memory.ots_instance_name,
                memory_store_name=memory.memory_store_name,
                app_id=memory.app_id,
                tenant_id=memory.tenant_id,
                agent_id=memory.agent_id,
                top_k=memory.top_k,
                enable_rerank=memory.enable_rerank,
                request_timeout_seconds=memory.request_timeout_seconds,
                max_context_chars=memory.max_context_chars,
            ),
            default_project_key=config.runtime.default_project_key,
            default_deployment_env=config.runtime.deployment_env,
            default_log_region_id=config.runtime.default_log_region_id,
            default_log_project=config.runtime.default_log_project,
            max_log_rows=config.runtime.max_log_rows,
            default_log_window_hours=config.runtime.default_log_window_hours,
            project_log_configs=project_log_configs,
            autonomous_agent_max_steps=config.agent.max_steps,
            autonomous_agent_max_calls_per_tool=config.agent.max_calls_per_tool,
            autonomous_agent_max_turn_seconds=config.agent.max_turn_seconds,
            final_answer_attempts=config.agent.final_answer_attempts,
            max_final_evidence_handoffs=config.agent.max_final_evidence_handoffs,
            manager_protocol_retries=config.agent.manager_protocol_retries,
            context_compaction_enabled=compaction.enabled,
            context_compaction_trigger_ratio=compaction.trigger_ratio,
            context_compaction_max_summary_tokens=compaction.max_summary_tokens,
            context_compaction_retain_recent_messages=compaction.retain_recent_messages,
            context_compaction_retain_current_tool_pairs=(
                compaction.retain_current_tool_pairs
            ),
            stream_chunk_size=config.agent.stream_chunk_size,
            cors_allow_origins=tuple(config.application.cors_allow_origins),
            frontend_host=config.frontend.host,
            frontend_port=config.frontend.port,
            frontend_api_base_url=config.frontend.api_base_url.rstrip("/"),
        )

    def with_overrides(self, **overrides: Any) -> "Settings":
        return replace(self, **overrides)

    @staticmethod
    def _build_llm_config(
        profile_id: str,
        profile: _LLMProfileFileConfig,
        *,
        default_api_key: str | None,
    ) -> LLMConfig:
        return LLMConfig(
            profile_id=profile_id,
            model_vendor=profile.model_vendor,
            api_provider=profile.api_provider,
            transport=profile.transport,
            adapter=profile.adapter,
            model_id=profile.model_id,
            base_url=profile.base_url,
            api_key=profile.api_key or default_api_key,
            context_window_tokens=profile.context_window_tokens,
            input_budget_tokens=profile.input_budget_tokens,
            reserve_output_tokens=profile.reserve_output_tokens,
            max_recent_messages=profile.max_recent_messages,
            max_recent_tool_results=profile.max_recent_tool_results,
            max_retries=profile.max_retries,
            supports_tools=profile.capabilities.tools,
            supports_parallel_tools=profile.capabilities.parallel_tools,
            structured_output_strategy=profile.capabilities.structured_output,
            continuation_mode=profile.capabilities.continuation,
        )

    def resolve_llm_profile(self, profile_id: str | None = None) -> LLMConfig:
        selected = profile_id or self.llm.profile_id
        if selected in self.llm_profiles:
            return self.llm_profiles[selected]
        matches = [
            profile
            for profile in self.llm_profiles.values()
            if profile.model_vendor == selected
        ]
        if len(matches) == 1:
            return matches[0]
        raise ConfigError(f"Unknown or ambiguous LLM profile: {selected}")

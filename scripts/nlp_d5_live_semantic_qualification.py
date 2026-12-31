"""Canonical D5 execution and bounded engineering qualification harness.

This module owns only the D5-4 orchestration and evidence boundary. It reuses
the accepted D4 cases, custody helpers, deterministic graders, and canonical
Direct Notebook adapter; it never creates a provider or performs network I/O
except when an explicitly requested engineering smoke or separately authorized
campaign supplies bounded provider operations through the canonical adapter.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import errno
import hashlib
import importlib.metadata
import inspect
import json
import os
import re
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit, urlunsplit

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from scripts import d5_5_final_population as final_population
from scripts import nlp_d4_live_acceptance as d4
from scripts.d5_5_c02_contract_grader import grade_c02_artifact
from wellplot.agent.code_mode.facade import CodeModeCompileResult
from wellplot.agent.code_mode.obligations import (
    RequestCompilationResult,
    compile_request_contract,
)
from wellplot.agent.code_mode.planner import (
    _H1_SYSTEM_PROMPT,
    _H1B_SYSTEM_PROMPT,
    _S03_SMOKE_CASE,
    _S03_SMOKE_FIXTURE_SHA256,
    _S03_SYSTEM_PROMPT,
    PlannerSemanticFailure,
    _H1BObservationResponse,
    _H1ObservationComplete,
    _H1ObservationResponse,
    _s03_observation_prompt,
    _S03ObservationResponse,
)
from wellplot.agent.providers.base import (
    ProviderFailureCategory,
    ProviderRequestError,
    StructuredGenerationRequest,
)
from wellplot.model.authoring import AuthoringDocumentSpec
from wellplot.project_config import ProjectConfig, load_project_config

D5_EXPERIMENT_VERSION = "WELLPLOT-NLP-D5-5I"
D5_DESIGN_CHECKPOINT = "1658c1593330620501baa4a551b965fa209cc95b"
D5_ENGINE_CHECKPOINT = "51fd23fe18ca77c067b0cdf702f88a57ba4c457d"
D5I_ACCEPTED_H_IMPLEMENTATION_CHECKPOINT = "e72e726b7f52c1975d862980543cd3f217ee6aa8"
EXPECTED_PROVIDER = "openai_compat"
EXPECTED_MODEL = "qwen3.6-35b-a3b"
EXPECTED_OPENAI_VERSION = "2.34.0"
EXPECTED_SDK_MAX_RETRIES = 2
EXPECTED_TIMEOUT_SECONDS = 900.0
EXPECTED_CONCURRENCY = 1
EXPECTED_STRUCTURED_OUTPUT = "json_schema"
MAX_LOGICAL_CALLS = 45
MAX_PHYSICAL_ATTEMPTS = 135
MAX_PLANNER_LOGICAL_CALLS = 2
MAX_REPORT_WORKER_LOGICAL_CALLS = 2
MAX_SECTION_WORKER_LOGICAL_CALLS = 4
ROLE_LOGICAL_CALL_LIMITS = {
    "planner": MAX_PLANNER_LOGICAL_CALLS,
    "report_worker": MAX_REPORT_WORKER_LOGICAL_CALLS,
    "section_worker": MAX_SECTION_WORKER_LOGICAL_CALLS,
}
SMOKE_ROLE = "smoke"
SMOKE_TURN_ID = "D5-5J-SMOKE"
SMOKE_BINDING_KIND = "binding_compile"
SMOKE_BINDING_TURN_ID = "D5-5J-BINDING-SMOKE-002"
SMOKE_PLANNER_KIND = "planner_only"
SMOKE_PLANNER_TURN_ID = "A10-SEM-02-PLANNER-SMOKE"
QWEN4_PLANNER_SCHEMA_PROFILE = "qwen4_schema_qualification"
QWEN4_PLANNER_SCHEMA_MODE = "qwen4_planner_schema_qualification"
QWEN4_PLANNER_SCHEMA_ROUTE = "qwen4-schema"
QWEN4_PLANNER_SCHEMA_CASE_ID = "K06-PLANNER-SCHEMA-COMPAT"
QWEN4_PLANNER_SCHEMA_REQUEST = "Set the report metadata to:\nWell: CBL Engineering Smoke"
QWEN4_PLANNER_SCHEMA_REQUEST_SHA256 = (
    "4a664d05a840afd04e1d3442039af63d50af69bbd1560c045ef6baecb7518cfc"
)
QWEN4_PLANNER_SCHEMA_ACCEPTED_SHA256 = (
    "0dd988c658139321e3862dd526210a560adf71b2631eaf95863831eecb35b773"
)
CBL_SCIENTIFIC_MODEL_CATALOG_URL = "http://192.168.2.140:8080/v1/models"
CBL_SCIENTIFIC_PROPS_URL = "http://192.168.2.140:8080/props"
SMOKE_SCHEMA_PROBE_KIND = "schema_behavior_probe"
SMOKE_SCHEMA_PROBE_TURN_ID = "A10-SEM-ADAPT-01-SCHEMA-PROBE"
CBL_NOTEBOOK_SMOKE_MODE = "cbl_construct_engineering"
S06_PQ_NOTEBOOK_SMOKE_MODE = "s06_pq_provider_compatibility"
S06_PQ_NOTEBOOK_SMOKE_ROUTE = "s06-pq"
INTEGRATED_NOTEBOOK_SMOKE_MODE = "integrated_product_demo"
ROUTINE_INTEGRATED_SMOKE_ID = "ROUTINE-ENGINEERING-SMOKE"
INTEGRATED_PROFILE_PATH = Path("tests/fixtures/s06_pq/integrated.json")
INTEGRATED_PROFILE_SHA256 = "514cdc9ae6625261bf10d87b62d224291a872632b4e866c2f3e8ea1dd675f265"
INTEGRATED_ROLE_LIMITS = {
    "planner": 2,
    "section_worker": 2,
    "report_worker": 0,
    "response_agent": 0,
}
S06_PQ_PROFILE_PATH = Path("tests/fixtures/s06_pq/profile.json")
S06_PQ_PROFILE_SHA256 = "9a2afb0b4f248f33067906dd67e42a9a0b0552699f7f078f548eefb22cf0bd2d"
S06_PQ_FIXTURE_ROOT = Path("tests/fixtures/s06_pq")
S06_PQ_HARNESS_EXTRA_PATHS = (
    Path("tests/test_s06_pq_notebook_smoke.py"),
    S06_PQ_PROFILE_PATH,
    S06_PQ_FIXTURE_ROOT / "fixture.las",
    S06_PQ_FIXTURE_ROOT / "starting_template.log.yaml",
)
S06_PQ_CASE_IDS = ("PQ-S01", "PQ-S02", "PQ-S03")
S06_PQ_CASE_LOGICAL_CALL_CEILING = 4
S06_PQ_LOGICAL_CALL_CEILING = 12
S06_PQ_PHYSICAL_ATTEMPT_CEILING = 12
S06_PQ_ROLE_LIMITS = {
    "planner": 2,
    "report_worker": 2,
    "section_worker": 2,
    "response_agent": 0,
}
S06_PQ_OUTPUT_TOKENS = 16384
S06_PQ_CONTEXT_TOKENS = 65536
S06_PQ_TIMEOUT_SECONDS = 900.0
S06_PQ_SOURCE_SHA256 = "564f89caa6a35742cfb91feba6511ab8eb0b7036a98af1541e2b6786bc7eca25"
S06_PQ_SEED_SHA256 = "e47692c85b23d8c1923447a4398b07425b6fb11614819fc8ca5135f81e0e2447"
CBL_NOTEBOOK_SMOKE_AUTHORIZATION_ID = "HA-CBL-CONSTRUCT-QWEN4-ENGINEERING-SMOKE-005"
CBL_NOTEBOOK_SMOKE_CAMPAIGN_ID = "wellplot-cbl-construct-qwen4-engineering-smoke-20261213-005"
CBL_NOTEBOOK_SMOKE_PROPOSAL_PATH = Path(
    "docs/research/WELLPLOT_CBL_CONSTRUCT_ENGINEERING_SMOKE_005_PROPOSAL.json"
)
CBL_NOTEBOOK_SMOKE_SEED_PATH = Path(
    "tests/fixtures/cbl_engineering_smoke_003_starting_scaffold.log.yaml"
)
CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS = {
    "chat_template_kwargs": {"enable_thinking": False},
    "reasoning_effort": "off",
}
CBL_NOTEBOOK_SMOKE_ROLE_LIMITS = {
    "planner": 2,
    "report_worker": 2,
    "section_worker": 2,
    "response_agent": 0,
}
CBL_NOTEBOOK_SMOKE_LOGICAL_CALL_CEILING = 6
CBL_NOTEBOOK_SMOKE_PHYSICAL_ATTEMPT_CEILING = 6
CBL_SCIENTIFIC_MODE = "cbl_construct_single_case"
CBL_SCIENTIFIC_TURN_ID = "D4-C01:C01"
CBL_SCIENTIFIC_REQUEST_SHA256 = "5ef3a1e528b2e539dcd895ec09767547151a7706eff911a99cc050c61d7d8f3c"
CBL_SCIENTIFIC_SCAFFOLD_SHA256 = "97837ceec78f1028adb454589de9e7d6748d9d9adb32ac65aefe094122d3eeb8"
CBL_SCIENTIFIC_CLARIFICATION_ANSWER = "Use 60B for both passes."
CBL_SCIENTIFIC_BASE_URL = "http://192.168.2.140:8080/v1"
CBL_SCIENTIFIC_MODEL = "qwen4-35b-a3b-ud-q4_k_xl"
CBL_SCIENTIFIC_MODEL_PATH_BASENAME = "Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf"
CBL_SCIENTIFIC_MODEL_PATH_SHA256 = (
    "d1e1fcee8e4ed5e52f4cd8958e5440c95cf1a9079d8090736156b61e63ad08c5"
)
# User-accepted operational pin for the descriptor-free integrated smoke only.
INTEGRATED_ROUTINE_MODEL_PATH_SHA256 = (
    "4be6443d028d44538ba85859706f620770c36f84b44f8bcd7f464ce37dddde5f"
)
CBL_SCIENTIFIC_BUILD_INFO = "PolyStrata 0.1.66"
CBL_SCIENTIFIC_CHAT_TEMPLATE_SHA256 = (
    "50383841da44f207c2963a785171af043576cd160e905140878537cf72dd4e78"
)
CBL_SCIENTIFIC_CONTEXT_TOKENS = 65536
CBL_SCIENTIFIC_OUTPUT_TOKENS = 16384
CBL_SCIENTIFIC_TEMPERATURE = 0.0
CBL_SCIENTIFIC_TIMEOUT_SECONDS = EXPECTED_TIMEOUT_SECONDS
CBL_SCIENTIFIC_PROJECT_CONFIG_SHA256 = (
    "14357a627f060572e73a822ab9efe9ed3a6cca6727b7247361a2a5adfa5bd498"
)
CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256 = (
    "2e086e33a95c7d0b2077a1ffc7185fc47e261cec3ec4b23e637722892bc68b4e"
)
CBL_SCIENTIFIC_LOGICAL_CALL_CEILING = 16
CBL_SCIENTIFIC_PHYSICAL_ATTEMPT_CEILING = 16
CBL_SCIENTIFIC_ROLE_CALL_LIMITS = {
    "planner": 4,
    "report_worker": 4,
    "section_worker": 8,
    "response_agent": 0,
}
CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS = {
    "planner": 2,
    "report_worker": 2,
    "section_worker": 4,
    "response_agent": 0,
}
CBL_SCIENTIFIC_PROPOSAL_PATH = Path(
    "docs/research/WELLPLOT_CBL_CONSTRUCT_QWEN4_SCIENTIFIC_PROPOSAL_005.md"
)
CBL_SCIENTIFIC_HARNESS_PATHS = (
    Path("scripts/nlp_d4_live_acceptance.py"),
    Path("scripts/nlp_d5_live_semantic_qualification.py"),
    Path("scripts/run_d5_live_campaign.sh"),
    Path("tests/test_cbl_scientific_campaign_rehearsal.py"),
)
CBL_SCIENTIFIC_ENDPOINT_IDENTITY = {
    "model_catalog": [CBL_SCIENTIFIC_MODEL],
    "model_path_basename": CBL_SCIENTIFIC_MODEL_PATH_BASENAME,
    "model_path_fingerprint_sha256": CBL_SCIENTIFIC_MODEL_PATH_SHA256,
    "context_size": CBL_SCIENTIFIC_CONTEXT_TOKENS,
    "build_info": CBL_SCIENTIFIC_BUILD_INFO,
    "total_slots": 1,
    "chat_template_sha256": CBL_SCIENTIFIC_CHAT_TEMPLATE_SHA256,
    "runtime_defaults_sha256": CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256,
    "structured_output_contract": EXPECTED_STRUCTURED_OUTPUT,
    "gguf_byte_identity": "NOT_AVAILABLE",
}
SMOKE_SYSTEM_PROMPT = "Return the smoke readiness object using the supplied JSON Schema."
SMOKE_USER_PROMPT = "Return exactly one JSON object with status READY and no other fields."
SMOKE_MAX_LOGICAL_CALLS = 1
SMOKE_MAX_PHYSICAL_ATTEMPTS = 3
SMOKE_BINDING_ROLE_LIMITS = {"planner": 2, "section_worker": 2, "report_worker": 0}
SMOKE_BINDING_MAX_LOGICAL_CALLS = 4
SMOKE_BINDING_MAX_PHYSICAL_ATTEMPTS_PER_CALL = 3
SMOKE_PLANNER_ROLE_LIMITS = {"planner": MAX_PLANNER_LOGICAL_CALLS}
SCHEMA_PROBE_MAX_LOGICAL_CALLS = 10
SMOKE_PLANNER_MAX_RETRIES = 0
# The production planner permits one invalid-response correction after the initial call.
SMOKE_PLANNER_MAX_PHYSICAL_ATTEMPTS = MAX_PLANNER_LOGICAL_CALLS
SMOKE_PLANNER_MAX_PHYSICAL_ATTEMPTS_PER_REQUEST = 1
A10_SEM_01_ROOT = "workspace/evaluations/a10-sem-01-20261110"
A10_SEM_01_BENCHMARK = f"{A10_SEM_01_ROOT}/benchmark.json"
A10_SEM_01_SOURCE_INVENTORY = f"{A10_SEM_01_ROOT}/source-inventory.json"
A10_SEM_53_POPULATION = "a10-53"
H1_POPULATION = "h1-development"
H1_SMOKE_MODE = "h1_observation"
H1_SMOKE_CASE = {
    "turn_id": "H1-SMOKE",
    "request": "Could you display the natural gamma radiation measurement?",
    "compiler_status": "NO_SUPPORTED_SEMANTICS",
    "context": {
        "synthetic_inspection": True,
        "document": {"title": "Smoke", "sections": [{"title": "Main Pass", "tracks": []}]},
        "sources": [
            {
                "label": "Smoke Survey",
                "inspection_state": "inspected",
                "inventory_complete": True,
                "channels": [
                    {
                        "mnemonic": "GR",
                        "unit": "gAPI",
                        "measurement": "Gamma Ray",
                        "kind": "scalar",
                        "addressable": True,
                    }
                ],
            }
        ],
    },
}
H1_SMOKE_FIXTURE_SHA256 = "22226372dcfe1bcc1f9fb6910a228de9a114d7e7b3c017db4192548bd8317df0"
H1_PANEL_PATH = "docs/research/WELLPLOT_V2_H1_PANEL.json"
H1_PANEL_SHA256 = "967b3f670e4d5763b8aaa37cdbf9805ef76a8e7f831ea5106567895126391402"
H1_TURN_IDS = tuple(f"H{index:02d}" for index in range(1, 11))
H1B_POPULATION = "h1b-development"
H1B_SMOKE_MODE = "h1b_observation"
H1B_PANEL_PATH = "docs/research/WELLPLOT_V2_H1B_PANEL.json"
H1B_PANEL_SHA256 = "62d1bd4e359399a18cbc59bd40932abb5e22f5df86ce8ddab52da463a9c5378c"
H1B_TURN_IDS = tuple(f"P{index:02d}" for index in range(1, 9))
H1B_SMOKE_CASE = {
    "turn_id": "H1B-SMOKE",
    "request": "Could you show borehole temperature?",
    "context": {
        "report": {"sections": [{"name": "Thermal Panel", "tracks": []}]},
        "sources": [
            {
                "name": "Thermal LAS",
                "section": "Thermal Panel",
                "inspected": True,
                "complete": True,
                "channels": [
                    {
                        "mnemonic": "TEMP",
                        "measurement": "borehole temperature",
                        "unit": "degC",
                        "kind": "scalar",
                        "addressable": True,
                    }
                ],
            }
        ],
    },
    "compiler_status": "NO_SUPPORTED_SEMANTICS",
}
H1B_SMOKE_FIXTURE_SHA256 = "afebbe8d3718801d33a58f31efacfec69b0c13855aeea13d39d9f963830d2d2d"
S03_POPULATION = "s03-revised-development"
S03_PANEL_PATH = "docs/research/WELLPLOT_V2_S03_REVISED_PANEL.json"
S03_PANEL_SHA256 = "890951d0f56d7464e88385131cd89537fb0175fbe17fe547a694c4ff83f0ba17"
S03_TURN_IDS = tuple(f"R{index:02d}" for index in range(1, 7))
SPECIALIST_POPULATION = "isolated-specialists"
SPECIALIST_PANEL_PATH = "docs/research/WELLPLOT_V2_SPECIALIST_PANEL.json"
SPECIALIST_PANEL_SHA256 = "729292eee9e54c3bb09705c30eca692b530ab28a7b285a8c5237ab83ef9f9817"
SPECIALIST_TURN_IDS = tuple(f"W{index:02d}" for index in range(1, 9))
SPECIALIST_INPUTS_SHA256 = "9b72e75dba95712aa04fb936ae6c5d3343303457413a564ea25887af0e1df613"
RESPONSE_AGENT_POPULATION = "response-agent-development"
RESPONSE_AGENT_PANEL_PATH = "docs/research/WELLPLOT_V2_RESPONSE_AGENT_PANEL.json"
RESPONSE_AGENT_PANEL_SHA256 = "1b8351647ee6802beb46f9b5bd5992df5b806a588d7e6faaaf2e876205c97e0b"
RESPONSE_AGENT_TURN_IDS = tuple(f"CR{index:02d}" for index in range(1, 7))
RESPONSE_AGENT_INPUTS_SHA256 = "ccf521c307f82f7f5ce75b7473d2b38f04a52342b79c461f85888053156e3185"
RESPONSE_AGENT_MANUAL_PATH = "docs/research/WELLPLOT_V2_RESPONSE_AGENT_INSTRUCTIONS.md"
RESPONSE_AGENT_MANUAL_SHA256 = "782a1cf6b463b57211d3231aeb62214b50a681d5e4e69b68e6781c2555d33bcd"
RESPONSE_AGENT_RUBRIC_PATH = "docs/research/WELLPLOT_V2_RESPONSE_AGENT_RUBRIC.md"
RESPONSE_AGENT_RUBRIC_SHA256 = "8f8c267f2941c26052ac59fec224135febb1e5d745f96f93717c4ed65983079f"
RESPONSE_AGENT_SCHEMA_SHA256 = "7cfe35615916d50c78f293870b72d72538b8e71b91d54c6ada4dc14a469f74ea"
REASONING_MODE_POPULATION = "reasoning-mode-development"
REASONING_MODE_PANEL_PATH = "docs/research/WELLPLOT_V2_REASONING_MODE_PANEL.json"
REASONING_MODE_PANEL_SHA256 = "bbad629ff86201d924a04869acfe5dc87325eda3fe6bd2bbc634ce19fd5a8e1c"
REASONING_MODE_INPUTS_SHA256 = "685ffac5090c90ceaeb421f84c7a78cb8516003fc7a8a141f07ad4f01e2262d0"
REASONING_MODE_RUBRIC_PATH = "docs/research/WELLPLOT_V2_REASONING_MODE_RUBRIC.md"
REASONING_MODE_RUBRIC_SHA256 = "a1ae9a052addd6ac09fb89046a42ea42a05ea540fbeccecbbfbd4605ecbd21a0"
REASONING_MODE_PROMPT_BUNDLE_SHA256 = (
    "09f06538949bbb077472f2b5c05756923dcb65f0a3f2b5d917657857215a8330"
)
REASONING_MODE_SCHEMA_BUNDLE_SHA256 = (
    "0790c3dc9ae06ed1a6964240e38593e8e63d6ed1acdf2906e5bb80b9368db6d6"
)
REASONING_MODE_SMOKE_FIXTURES_PATH = "docs/research/WELLPLOT_V2_REASONING_MODE_SMOKES.json"
REASONING_MODE_SMOKE_FIXTURES_SHA256 = (
    "7a24d26142c24409e3c37c7a741edad4b0c881801933b043b54776dc9a69dde3"
)
REASONING_PLANNER_SMOKE_MODE = "reasoning_planner_smoke"
REASONING_SECTION_SMOKE_MODE = "reasoning_section_smoke"
REASONING_MODE_SMOKE_IDS = {
    REASONING_PLANNER_SMOKE_MODE: "RM-PLANNER-SMOKE",
    REASONING_SECTION_SMOKE_MODE: "RM-SECTION-SMOKE",
}
REASONING_MODE_SMOKE_ROLE_BY_TURN = {
    "RM-PLANNER-SMOKE": "planner",
    "RM-SECTION-SMOKE": "section_worker",
}
REASONING_MODE_TURN_IDS = (
    "RM-P1-OFF",
    "RM-P1-ON",
    "RM-P2-ON",
    "RM-P2-OFF",
    "RM-P3-OFF",
    "RM-P3-ON",
    "RM-S1-ON",
    "RM-S1-OFF",
    "RM-S2-OFF",
    "RM-S2-ON",
    "RM-S3-ON",
    "RM-S3-OFF",
)
REASONING_MODE_ROLE_BY_TURN = {
    "RM-P1-OFF": "planner",
    "RM-P1-ON": "planner",
    "RM-P2-ON": "planner",
    "RM-P2-OFF": "planner",
    "RM-P3-OFF": "planner",
    "RM-P3-ON": "planner",
    "RM-S1-ON": "section_worker",
    "RM-S1-OFF": "section_worker",
    "RM-S2-OFF": "section_worker",
    "RM-S2-ON": "section_worker",
    "RM-S3-ON": "section_worker",
    "RM-S3-OFF": "section_worker",
    **REASONING_MODE_SMOKE_ROLE_BY_TURN,
}
H1_POPULATIONS = (
    H1_POPULATION,
    H1B_POPULATION,
    S03_POPULATION,
    SPECIALIST_POPULATION,
    REASONING_MODE_POPULATION,
)
OBSERVATION_POPULATIONS = (*H1_POPULATIONS, RESPONSE_AGENT_POPULATION)
S03_SMOKE_MODE = "s03_revised_observation"
_OBSERVATION_SMOKE_PROFILES = {
    H1_SMOKE_MODE: (
        H1_SMOKE_CASE,
        H1_SMOKE_FIXTURE_SHA256,
        H1_POPULATION,
        "h1_planner_observation",
    ),
    H1B_SMOKE_MODE: (
        H1B_SMOKE_CASE,
        H1B_SMOKE_FIXTURE_SHA256,
        H1B_POPULATION,
        "h1b_planner_observation",
    ),
    S03_SMOKE_MODE: (
        _S03_SMOKE_CASE,
        _S03_SMOKE_FIXTURE_SHA256,
        S03_POPULATION,
        "s03_planner_observation",
    ),
}
H1_SMOKE_MODES = tuple(_OBSERVATION_SMOKE_PROFILES)
SPECIALIST_SMOKE_ROLES = {
    "report_specialist_smoke": "report",
    "section_specialist_smoke": "section",
}
RESPONSE_AGENT_SMOKE_MODE = "response_agent_smoke"
RESPONSE_AGENT_SMOKE_CASE_ID = "RESPONSE-AGENT-SMOKE"
RESPONSE_AGENT_SMOKE_FIXTURE_PATH = "docs/research/WELLPLOT_V2_RESPONSE_AGENT_SMOKE_FIXTURE.json"
RESPONSE_AGENT_SMOKE_FIXTURE_SHA256 = (
    "1b13499a54b1871ac91b8022ffe9f9bff95a2d5ebab9683e10d026781eb7f834"
)
BOUNDED_SMOKE_MODES = (
    *H1_SMOKE_MODES,
    *SPECIALIST_SMOKE_ROLES,
    RESPONSE_AGENT_SMOKE_MODE,
    REASONING_PLANNER_SMOKE_MODE,
    REASONING_SECTION_SMOKE_MODE,
)
SPECIALIST_SMOKE_FIXTURES = "docs/research/WELLPLOT_V2_SPECIALIST_SMOKE_FIXTURES.json"
SPECIALIST_SMOKE_FIXTURES_SHA256 = (
    "743ab51d3f9f864d9048ce87aaae86f455cc4027233d3d26fdde78375c84118a"
)
PLANNER_POPULATIONS = (A10_SEM_53_POPULATION, *OBSERVATION_POPULATIONS)


def _reasoning_mode_schema_bundle() -> type[BaseModel]:
    """Return the two unchanged schemas used by the mixed-role diagnostic."""
    from wellplot.agent.code_mode.canonical_workers import SectionSpecialistObservation

    class ReasoningModeSchemaBundle(BaseModel):
        planner: _S03ObservationResponse
        section: SectionSpecialistObservation

    ReasoningModeSchemaBundle.model_rebuild(
        _types_namespace={
            "_S03ObservationResponse": _S03ObservationResponse,
            "SectionSpecialistObservation": SectionSpecialistObservation,
        }
    )
    return ReasoningModeSchemaBundle


def _h1_contract(population: str) -> tuple[str, str, tuple[str, ...], str, type[BaseModel]]:
    if population == REASONING_MODE_POPULATION:
        bundle = _reasoning_mode_schema_bundle()
        if _sha256_json(bundle.model_json_schema()) != REASONING_MODE_SCHEMA_BUNDLE_SHA256:
            raise D5StaticPreflightError("reasoning-mode schema bundle changed")
        return (
            REASONING_MODE_PANEL_PATH,
            REASONING_MODE_PANEL_SHA256,
            REASONING_MODE_TURN_IDS,
            REASONING_MODE_PROMPT_BUNDLE_SHA256,
            bundle,
        )
    if population == RESPONSE_AGENT_POPULATION:
        manual = (Path(__file__).resolve().parents[1] / RESPONSE_AGENT_MANUAL_PATH).read_text(
            encoding="utf-8"
        )
        if hashlib.sha256(manual.encode("utf-8")).hexdigest() != RESPONSE_AGENT_MANUAL_SHA256:
            raise D5StaticPreflightError("response-agent instructions changed from frozen identity")
        if _sha256_json(d4.ResponseAgentObservation.model_json_schema()) != (
            RESPONSE_AGENT_SCHEMA_SHA256
        ):
            raise D5StaticPreflightError("response-agent schema changed from frozen identity")
        return (
            RESPONSE_AGENT_PANEL_PATH,
            RESPONSE_AGENT_PANEL_SHA256,
            RESPONSE_AGENT_TURN_IDS,
            manual,
            d4.ResponseAgentObservation,
        )
    if population == SPECIALIST_POPULATION:
        from wellplot.agent.code_mode.canonical_workers import (
            ReportSpecialistObservation,
            SectionSpecialistObservation,
        )

        class SpecialistSchemaBundle(BaseModel):
            report: ReportSpecialistObservation
            section: SectionSpecialistObservation

        SpecialistSchemaBundle.model_rebuild(
            _types_namespace={
                "ReportSpecialistObservation": ReportSpecialistObservation,
                "SectionSpecialistObservation": SectionSpecialistObservation,
            }
        )
        return (
            SPECIALIST_PANEL_PATH,
            SPECIALIST_PANEL_SHA256,
            SPECIALIST_TURN_IDS,
            SPECIALIST_INPUTS_SHA256,
            SpecialistSchemaBundle,
        )
    if population == S03_POPULATION:
        return (
            S03_PANEL_PATH,
            S03_PANEL_SHA256,
            S03_TURN_IDS,
            _S03_SYSTEM_PROMPT,
            _S03ObservationResponse,
        )
    if population == H1B_POPULATION:
        return (
            H1B_PANEL_PATH,
            H1B_PANEL_SHA256,
            H1B_TURN_IDS,
            _H1B_SYSTEM_PROMPT,
            _H1BObservationResponse,
        )
    return H1_PANEL_PATH, H1_PANEL_SHA256, H1_TURN_IDS, _H1_SYSTEM_PROMPT, _H1ObservationResponse


A10_SEM_53_BENCHMARK_SHA256 = "595839779e9ca59d9ce8ff20cbbdaf006ad41138b4510acc0ea26733e080067a"
A10_SEM_53_SOURCE_INVENTORY_SHA256 = (
    "21f11462696af7a9f1d9b18d625a6a311794912b9ef10a70106f0267e83c19b0"
)
A10_SEM_53_CASE_COUNT = 53
A10_FIRST_PASS_TURN_IDS = tuple(
    f"A10-SEM-53:{case_id}"
    for case_id in ("A01", "B01", "C01", "D01", "D05", "E01", "F04", "G01", "G02", "H01")
)
A10_FIRST_PASS_MAX_OUTPUT_TOKENS = 4096
A10_SEM_53_DIAGNOSTIC_CASE_ID = "B01"
A10_SEM_02_SMOKE_CASE_ID = "B01"
A10_SEM_02_SMOKE_SOURCE_KEY = "approved_las"
A10_SEM_02_SMOKE_SOURCE_PATH = "workspace/data/30-23a-3 8117_d.las"
A10_SEM_02_SMOKE_SOURCE_SHA256 = "7e6c69c65713dc33303362ab91b767eb06371fd24a31856add8650e6d3bee1a9"
A10_SEM_02_SOURCE_PATH_BY_KEY = {
    "approved_las": A10_SEM_02_SMOKE_SOURCE_PATH,
    "cbl_repeat_dlis": "workspace/data/CBL_Repeat.dlis",
    "cbl_main_dlis": "workspace/data/CBL_Main.dlis",
}
A10_SEM_02_EXPECTED_WORKTREE_PORCELAIN = (
    " M examples/notebooks/user/agent_cbl_log_example_from_prompt.ipynb\n"
    " M examples/notebooks/user/agent_las_step_by_step.ipynb\n"
    "?? examples/families/FamiliesList.json\n"
    "?? examples/families/FamilyAssignment.json\n"
)
H1_EXPECTED_WORKTREE_PORCELAIN = (
    " M docs/architecture/PLANNER_WORKER_RESPONSIBILITY_REALIGNMENT_DESIGN.md\n"
    + A10_SEM_02_EXPECTED_WORKTREE_PORCELAIN
)
SMOKE_BINDING_REQUEST = (
    "In the Main Log section, add two normal tracks while preserving the existing tracks.\n"
    "Track Bond Index: normal, width 34 mm.\n"
    "Track Gamma Ray: normal, width 26 mm.\n"
    "On Bond Index: BI -> Bond Index, linear 0..1, #111111, width 0.8.\n"
    "On Gamma Ray: GR_STGC -> Gamma Ray, linear 0..150, #16a34a, width 0.8."
)
SMOKE_BINDING_REQUEST_SHA256 = "b60330264cf1037fec80a533bd0a7b96fdee70aa52101693a8da5c962b9914e7"
MAX_ENDPOINT_RESPONSE_BYTES = 1_048_576
MAX_SECTION_ACTION_EVIDENCE_BYTES = 65_536
MAX_PLANNER_DIAGNOSTIC_RECORD_BYTES = 1_048_576
MAX_PLANNER_DIAGNOSTIC_FILE_BYTES = 6 * MAX_PLANNER_DIAGNOSTIC_RECORD_BYTES
THINKING_CONTROL_MECHANISM = "chat_template_kwargs.enable_thinking"
THINKING_CONTROL_OPTIONS_SHA256 = "220b99e47feb82851cab428f86b8fe977ae7c605400d421a91e99d4a35ec9c26"
FROZEN_TURN_IDS = (
    "D4-C01:C01",
    "D4-L01:T1",
    "D4-L01:T2",
    "D4-L01:T3",
    "D4-L01:T4",
    "D4-L02:T1",
    "D4-L02:T2",
    "D4-L03:C01",
    "D4-L04:C01",
)
FROZEN_SOURCE_SHA256 = {
    d4.SOURCE_RELATIVE.as_posix(): d4.SOURCE_SHA256,
    "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Main.dlis": (
        "3ceb9100fd654d710155672a50a9e0f24ce9705db6ef8e424140f29bd02131f7"
    ),
    "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Repeat.dlis": (
        "a4a2e91b495172079fc47bc2e9c936f0ab60c9845bbed8e65bf56555a5e82640"
    ),
}
DECODER_POLICY = {
    "planner": {"temperature": 0.0, "max_output_tokens": None},
    "report_worker": {"temperature": None, "max_output_tokens": None},
    "section_worker": {"temperature": None, "max_output_tokens": None},
    "response_agent": {"temperature": 0.0, "max_output_tokens": 4096},
    "all_roles": {
        "top_p": "ABSENT",
        "top_k": "ABSENT",
        "seed": "ABSENT",
        "max_tokens": "ABSENT",
        "max_completion_tokens": "ABSENT",
        "model_substitution": "FORBIDDEN",
    },
}
STATE_SUFFIX = ".state.json"
JOURNAL_SUFFIX = ".journal.jsonl"
TERMINAL_SUFFIX = ".terminal.json"
SUMMARY_SUFFIX = ".summary.json"
EVIDENCE_SUFFIX = ".evidence.jsonl"
MODEL_IO_SUFFIX = ".model-io.jsonl"

D5I_SCIENTIFIC_TERMINALS = frozenset(
    {
        "PASS",
        "FAIL / RESIDUAL_SEMANTIC",
        "FAIL / CONTRACT_OR_INPUT",
        "INCONCLUSIVE / PROVIDER",
        "INCONCLUSIVE / HARNESS",
    }
)
D5I_FIRST_DIVERGENCES = frozenset(
    {
        "NONE",
        "PROVIDER_OR_STRUCTURED",
        "PLANNER_STRUCTURAL",
        "SEMANTIC",
        "TARGET_GROUNDING",
        "SOURCE_CHANNEL_GROUNDING",
        "CAPABILITY",
        "CORRECTION_PRESERVATION",
        "HOST_EXECUTION",
        "PERSISTENCE_RELOAD_RENDER",
        "DETERMINISTIC_GRADING",
        "HARNESS",
    }
)
D5I_DIMENSIONS = (
    "provider_structured",
    "planner_structural",
    "semantic",
    "target_grounding",
    "source_channel_grounding",
    "capability",
    "correction_preservation",
    "safe_negative",
    "mutation",
    "persistence_reload_render",
    "deterministic_grading",
)

SECRET_KEYS = frozenset(
    {
        "api_key",
        "authorization",
        "authorization_headers",
        "credentials",
        "environment_dump",
        "raw_provider_response",
        "raw_props_response",
        "raw_models_response",
        "raw_generated_program",
        "raw_structured_payload",
        "raw_prompt",
        "prompt_text",
        "hidden_reasoning",
        "absolute_model_path",
    }
)
SECRET_MARKERS = (
    "bearer ",
    "api_key",
    "openai_api_key",
    "authorization:",
    "sk-proj-",
)


class D5HarnessError(RuntimeError):
    """Base error for bounded D5-4 harness failures."""


class _PlannerOnlyWireCaptured(Exception):
    """Stop after the production planner's schema-validated wire DTO is captured."""


class _ResponseAgentOnlyCaptured(Exception):
    """Stop smoke post-processing after one valid response-agent observation."""


class _PlannerFirstResponseInvalid(Exception):
    """Stop before correction after the initial provider response fails validation."""


class D5StaticPreflightError(D5HarnessError):
    """Raised before readiness when static custody is invalid."""


class D5ReadinessError(D5HarnessError):
    """Raised when the two-observation operational readiness contract fails."""

    def __init__(
        self,
        reason: str,
        endpoint_calls: int = 0,
        *,
        http_status: int | None = None,
        mismatched_fields: Sequence[str] = (),
    ) -> None:
        """Retain a bounded reason and truthful endpoint call count."""
        super().__init__(reason)
        self.reason = reason
        self.endpoint_calls = endpoint_calls
        self.http_status = http_status
        self.mismatched_fields = tuple(sorted(set(mismatched_fields)))


class D5CallCapExceeded(D5HarnessError):
    """Raised before logical call 46 is delegated."""


class D5StructuredOutputRejected(D5HarnessError):
    """Raised when the first measured endpoint rejects frozen response_format."""


class D5TransportFailure(D5HarnessError):
    """Raised for a post-STARTED transport or runtime failure."""


class D5ProductionFailure(D5HarnessError):
    """Raised when deterministic WellPlot execution fails."""


class D5ProcessInterruption(D5HarnessError):
    """Represent an interruption after STARTED without exposing process details."""


def _thinking_control_options() -> dict[str, object]:
    """Return the one frozen request-level thinking control."""
    return {"chat_template_kwargs": {"enable_thinking": False}}


def _thinking_mode_options(enabled: bool) -> dict[str, object]:
    """Return the request control with only the diagnostic bit selected."""
    if type(enabled) is not bool:
        raise D5StaticPreflightError("thinking condition must be boolean")
    return {"chat_template_kwargs": {"enable_thinking": enabled}}


class SmokeReadyResponse(BaseModel):
    """Minimal structured response used only by the canonical smoke mode."""

    status: Literal["READY"]


class _ProbeMinItemsConstrained(BaseModel):
    items: list[int] = Field(json_schema_extra={"minItems": 1})

    model_config = ConfigDict(extra="forbid")


class _ProbeMinItemsControl(BaseModel):
    items: list[int]

    model_config = ConfigDict(extra="forbid")


class _ProbePatternConstrained(BaseModel):
    code: str = Field(json_schema_extra={"pattern": "^A[0-9]+$"})

    model_config = ConfigDict(extra="forbid")


class _ProbePatternControl(BaseModel):
    code: str

    model_config = ConfigDict(extra="forbid")


class _ProbeAnyOfConstrained(BaseModel):
    left: bool
    right: bool

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "anyOf": [
                {"properties": {"left": {"const": True}}},
                {"properties": {"right": {"const": True}}},
            ]
        },
    )


class _ProbeAnyOfControl(BaseModel):
    left: bool
    right: bool

    model_config = ConfigDict(extra="forbid")


class _ProbeAllOfConstrained(BaseModel):
    count: int

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "allOf": [
                {
                    "properties": {"count": {"minimum": 3}},
                    "required": ["count"],
                }
            ]
        },
    )


class _ProbeAllOfControl(BaseModel):
    count: int

    model_config = ConfigDict(extra="forbid")


class _ProbeNotConstrained(BaseModel):
    flag: bool

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "not": {
                "properties": {"flag": {"const": True}},
                "required": ["flag"],
            }
        },
    )


class _ProbeNotControl(BaseModel):
    flag: bool

    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True, slots=True)
class SchemaBehaviorProbe:
    """One neutral requested value paired with constrained and control schemas."""

    feature: str
    prompt_value: Mapping[str, object]
    constrained_model: type[BaseModel]
    control_model: type[BaseModel]


@dataclass(frozen=True, slots=True)
class SchemaProbeObservation:
    """Sanitized local assessment of one constrained/control probe pair."""

    classification: str
    constrained_matches_request: bool
    constrained_schema_valid: bool | None
    constrained_pydantic_valid: bool | None
    control_matches_request: bool
    control_schema_valid: bool | None
    control_pydantic_valid: bool | None
    constrained_validation_errors: tuple[str, ...]


def _schema_probe_prompt(value: Mapping[str, object]) -> str:
    """Build a neutral exact-output request shared by a probe and its control."""
    exact_json = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return f"Return exactly this JSON object and nothing else: {exact_json}"


def _schema_probe_local_validation(
    raw_content: object,
    response_model: type[BaseModel],
) -> tuple[dict[str, object] | None, tuple[str, ...], bool | None]:
    """Parse output and validate its exact schema without provider involvement."""
    if not isinstance(raw_content, str):
        return None, ("assistant_content_not_string",), None
    try:
        payload = json.loads(raw_content)
    except json.JSONDecodeError:
        return None, ("assistant_content_invalid_json",), None
    if not isinstance(payload, dict):
        return None, ("assistant_content_not_object",), None
    schema = response_model.model_json_schema()
    errors = tuple(
        sorted(
            ".".join(str(part) for part in error.absolute_path) + ":" + error.validator
            for error in Draft202012Validator(schema).iter_errors(payload)
        )
    )
    try:
        response_model.model_validate(payload)
        pydantic_valid = True
    except ValidationError:
        pydantic_valid = False
    return payload, errors, pydantic_valid


def _classify_schema_probe_pair(
    probe: SchemaBehaviorProbe,
    *,
    constrained_content: object,
    constrained_http_status: int | None,
    control_content: object | None,
    control_http_status: int | None,
) -> SchemaProbeObservation:
    """Classify only the tested schema feature, using the paired control."""
    if constrained_http_status in {400, 422}:
        return SchemaProbeObservation(
            "BACKEND_REJECTS_SCHEMA", False, None, None, False, None, None, ()
        )

    constrained_value, validation_errors, pydantic_valid = _schema_probe_local_validation(
        constrained_content, probe.constrained_model
    )
    control_value, control_validation_errors, control_pydantic_valid = (
        _schema_probe_local_validation(control_content, probe.control_model)
        if control_content is not None
        else (None, ("control_not_reached",), None)
    )
    constrained_matches = constrained_value == dict(probe.prompt_value)
    control_matches = control_value == dict(probe.prompt_value)
    schema_valid = constrained_value is not None and not validation_errors
    control_schema_valid = control_value is not None and not control_validation_errors

    if constrained_matches and not schema_valid and control_matches:
        classification = "NOT_ENFORCED_BY_DEPLOYED_DECODER"
    elif schema_valid and control_matches:
        classification = "ENFORCED_BY_DEPLOYED_DECODER"
    else:
        classification = "INCONCLUSIVE_MODEL_BEHAVIOR"

    return SchemaProbeObservation(
        classification=classification,
        constrained_matches_request=constrained_matches,
        constrained_schema_valid=None if constrained_value is None else schema_valid,
        constrained_pydantic_valid=pydantic_valid,
        control_matches_request=control_matches,
        control_schema_valid=None if control_value is None else control_schema_valid,
        control_pydantic_valid=control_pydantic_valid,
        constrained_validation_errors=validation_errors,
    )


def _schema_behavior_probes() -> tuple[SchemaBehaviorProbe, ...]:
    """Return five isolated constraint/control pairs with neutral outputs."""
    return (
        SchemaBehaviorProbe(
            "minItems",
            {"items": []},
            _ProbeMinItemsConstrained,
            _ProbeMinItemsControl,
        ),
        SchemaBehaviorProbe(
            "pattern",
            {"code": "bad"},
            _ProbePatternConstrained,
            _ProbePatternControl,
        ),
        SchemaBehaviorProbe(
            "root_anyOf",
            {"left": False, "right": False},
            _ProbeAnyOfConstrained,
            _ProbeAnyOfControl,
        ),
        SchemaBehaviorProbe(
            "root_allOf",
            {"count": 1},
            _ProbeAllOfConstrained,
            _ProbeAllOfControl,
        ),
        SchemaBehaviorProbe(
            "not",
            {"flag": True},
            _ProbeNotConstrained,
            _ProbeNotControl,
        ),
    )


def _smoke_schema_sha256() -> str:
    """Hash the exact Pydantic schema sent by the smoke request."""
    return _sha256_json(SmokeReadyResponse.model_json_schema())


SMOKE_SCHEMA_SHA256 = "1559e2f0e9da487297424da1fd94d65c877ce4c0a26b21658daed90c4f5680f6"


TERMINAL_DECISIONS = frozenset({"PASS", "FAIL", "INCONCLUSIVE", "ARCHITECTURAL_ESCALATION"})


def _validate_runtime_defaults_pins(
    runtime_defaults_sha256: str,
    endpoint_identity: Mapping[str, Any],
    *,
    required: bool,
) -> None:
    """Validate external runtime-default fingerprints before readiness I/O."""
    if not isinstance(endpoint_identity, Mapping):
        raise D5StaticPreflightError("authorized endpoint identity must be an object")

    endpoint_has_pin = "runtime_defaults_sha256" in endpoint_identity
    endpoint_pin = endpoint_identity.get("runtime_defaults_sha256")
    if runtime_defaults_sha256 and (
        not isinstance(runtime_defaults_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", runtime_defaults_sha256)
    ):
        raise D5StaticPreflightError(
            "runtime-default fingerprint must be 64 lowercase hex characters"
        )
    if endpoint_has_pin and (
        not isinstance(endpoint_pin, str) or not re.fullmatch(r"[0-9a-f]{64}", endpoint_pin)
    ):
        raise D5StaticPreflightError(
            "endpoint runtime-default fingerprint must be 64 lowercase hex characters"
        )

    if required and not runtime_defaults_sha256:
        raise D5StaticPreflightError("authorized runtime-default fingerprint is missing")
    if endpoint_has_pin and runtime_defaults_sha256 and endpoint_pin != runtime_defaults_sha256:
        raise D5StaticPreflightError("runtime-default fingerprints disagree")


@dataclass(frozen=True, slots=True)
class D5Authorization:
    """External facts required to qualify one exact harness checkout."""

    implementation_checkpoint: str
    authorization_id: str = ""
    campaign_id: str = ""
    project_config_fingerprint_sha256: str = ""
    accepted_d5_engine_checkpoint: str = D5_ENGINE_CHECKPOINT
    accepted_d5_design_checkpoint: str = D5_DESIGN_CHECKPOINT
    accepted_h_implementation_checkpoint: str = D5I_ACCEPTED_H_IMPLEMENTATION_CHECKPOINT
    provider: str = EXPECTED_PROVIDER
    model: str = EXPECTED_MODEL
    endpoint_identity: Mapping[str, Any] = field(default_factory=dict)
    source_sha256: Mapping[str, str] = field(default_factory=lambda: dict(FROZEN_SOURCE_SHA256))
    cases_sha256: str = d4.FROZEN_CASES_SHA256
    gold_sha256: str = d4.FROZEN_GOLD_SHA256
    uv_lock_sha256: str = d4.FROZEN_UV_LOCK_SHA256
    production_component_sha256: Mapping[str, str] = field(
        default_factory=lambda: dict(d4.FROZEN_PRODUCTION_COMPONENT_SHA256)
    )
    minimum_context_size: int = 0
    runtime_defaults_sha256: str = ""
    thinking_off: bool = True
    thinking_control_options: Mapping[str, object] = field(
        default_factory=_thinking_control_options
    )
    thinking_control_options_sha256: str = THINKING_CONTROL_OPTIONS_SHA256
    structured_output_contract: str = "json_schema"
    sdk_version: str = EXPECTED_OPENAI_VERSION
    sdk_max_retries: int = EXPECTED_SDK_MAX_RETRIES
    artifact_root: str = "workspace/evaluations/d5-4-live-qualification"
    section_action_capture_mode: Literal["off", "diagnostics", "validated_dto"] = "off"
    planner_smoke_mode: str = ""
    planner_smoke_profile: str = ""
    planner_smoke_case_id: str = ""
    planner_smoke_request_sha256: str = ""
    planner_smoke_benchmark_sha256: str = ""
    planner_smoke_source_inventory_sha256: str = ""
    planner_smoke_source_sha256: str = ""
    planner_smoke_harness_sha256: str = ""
    planner_smoke_wire_schema_sha256: str = ""
    planner_smoke_sdk_max_retries: int | None = None
    expected_worktree_porcelain: str = ""
    planner_population: str = ""
    planner_population_benchmark_sha256: str = ""
    planner_population_source_inventory_sha256: str = ""
    planner_population_system_prompt_sha256: str = ""
    planner_first_pass_max_output_tokens: int | None = None
    planner_first_pass_turn_ids: tuple[str, ...] | None = None
    notebook_smoke_mode: str = ""
    notebook_smoke_proposal_sha256: str = ""
    notebook_smoke_harness_sha256: str = ""
    notebook_smoke_worktree_porcelain_sha256: str = ""
    notebook_smoke_logical_call_ceiling: int | None = None
    notebook_smoke_physical_attempt_ceiling: int | None = None
    notebook_smoke_role_call_limits: Mapping[str, int] = field(default_factory=dict)
    cbl_scientific_mode: str = ""
    cbl_scientific_turn_id: str = ""
    cbl_scientific_request_sha256: str = ""
    cbl_scientific_scaffold_sha256: str = ""
    cbl_scientific_clarification_answer: str = ""
    cbl_scientific_base_url: str = ""
    cbl_scientific_timeout_seconds: float | None = None
    cbl_scientific_temperature: float | None = None
    cbl_scientific_max_output_tokens: int | None = None
    cbl_scientific_logical_call_ceiling: int | None = None
    cbl_scientific_physical_attempt_ceiling: int | None = None
    cbl_scientific_role_call_limits: Mapping[str, int] = field(default_factory=dict)
    cbl_scientific_proposal_sha256: str = ""
    cbl_scientific_harness_sha256: str = ""

    def __post_init__(self) -> None:
        """Require pinned controls when first-pass development is selected."""
        _validate_runtime_defaults_pins(
            self.runtime_defaults_sha256,
            self.endpoint_identity,
            required=bool(self.notebook_smoke_mode or self.planner_smoke_profile),
        )
        if self.planner_smoke_profile:
            _validate_qwen4_planner_schema_authority(self)
        notebook_smoke_fields = (
            self.notebook_smoke_proposal_sha256,
            self.notebook_smoke_harness_sha256,
            self.notebook_smoke_worktree_porcelain_sha256,
        )
        if self.notebook_smoke_mode:
            if self.notebook_smoke_mode not in {
                CBL_NOTEBOOK_SMOKE_MODE,
                S06_PQ_NOTEBOOK_SMOKE_MODE,
                INTEGRATED_NOTEBOOK_SMOKE_MODE,
            }:
                raise D5StaticPreflightError("unknown notebook-smoke authorization mode")
            selected_limits = (
                CBL_NOTEBOOK_SMOKE_ROLE_LIMITS
                if self.notebook_smoke_mode == CBL_NOTEBOOK_SMOKE_MODE
                else INTEGRATED_ROLE_LIMITS
                if self.notebook_smoke_mode == INTEGRATED_NOTEBOOK_SMOKE_MODE
                else S06_PQ_ROLE_LIMITS
            )
            selected_logical_ceiling = (
                CBL_NOTEBOOK_SMOKE_LOGICAL_CALL_CEILING
                if self.notebook_smoke_mode == CBL_NOTEBOOK_SMOKE_MODE
                else S06_PQ_LOGICAL_CALL_CEILING
            )
            selected_physical_ceiling = (
                CBL_NOTEBOOK_SMOKE_PHYSICAL_ATTEMPT_CEILING
                if self.notebook_smoke_mode == CBL_NOTEBOOK_SMOKE_MODE
                else S06_PQ_PHYSICAL_ATTEMPT_CEILING
            )
            if (
                self.sdk_max_retries != 0
                or self.notebook_smoke_logical_call_ceiling != selected_logical_ceiling
                or self.notebook_smoke_physical_attempt_ceiling != selected_physical_ceiling
                or set(self.notebook_smoke_role_call_limits) != set(selected_limits)
                or any(
                    type(value) is not int
                    for value in self.notebook_smoke_role_call_limits.values()
                )
                or dict(self.notebook_smoke_role_call_limits) != selected_limits
                or any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in notebook_smoke_fields)
            ):
                raise D5StaticPreflightError("incomplete notebook-smoke authority")
            if self.notebook_smoke_mode == CBL_NOTEBOOK_SMOKE_MODE and (
                self.authorization_id != CBL_NOTEBOOK_SMOKE_AUTHORIZATION_ID
                or self.campaign_id != CBL_NOTEBOOK_SMOKE_CAMPAIGN_ID
            ):
                raise D5StaticPreflightError("incomplete CBL notebook-smoke authority")
            if self.notebook_smoke_mode == S06_PQ_NOTEBOOK_SMOKE_MODE and (
                not re.fullmatch(r"HA-S06-PQ-[A-Z0-9-]+", self.authorization_id)
                or not re.fullmatch(r"wellplot-s06-pq-[a-z0-9-]+", self.campaign_id)
            ):
                raise D5StaticPreflightError("invalid S06 PQ notebook-smoke identity")
            if (
                dict(self.thinking_control_options) != CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
                or self.thinking_control_options_sha256
                != _sha256_json(CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS)
            ):
                raise D5StaticPreflightError("invalid CBL notebook-smoke thinking controls")
        elif (
            any(notebook_smoke_fields)
            or any(
                value is not None
                for value in (
                    self.notebook_smoke_logical_call_ceiling,
                    self.notebook_smoke_physical_attempt_ceiling,
                )
            )
            or self.notebook_smoke_role_call_limits
        ):
            raise D5StaticPreflightError("notebook-smoke pins require notebook-smoke mode")
        cbl_fields_present = any(
            (
                self.cbl_scientific_turn_id,
                self.cbl_scientific_request_sha256,
                self.cbl_scientific_scaffold_sha256,
                self.cbl_scientific_clarification_answer,
                self.cbl_scientific_base_url,
                self.cbl_scientific_timeout_seconds is not None,
                self.cbl_scientific_temperature is not None,
                self.cbl_scientific_max_output_tokens is not None,
                self.cbl_scientific_logical_call_ceiling is not None,
                self.cbl_scientific_physical_attempt_ceiling is not None,
                bool(self.cbl_scientific_role_call_limits),
                self.cbl_scientific_proposal_sha256,
                self.cbl_scientific_harness_sha256,
            )
        )
        if self.cbl_scientific_mode:
            if self.cbl_scientific_mode != CBL_SCIENTIFIC_MODE:
                raise D5StaticPreflightError("unknown CBL scientific authorization mode")
            if self.notebook_smoke_mode:
                raise D5StaticPreflightError("CBL scientific mode cannot use smoke authority")
            if (
                self.authorization_id == ""
                or not re.fullmatch(
                    r"wellplot-cbl-construct-qwen4-scientific-[a-z0-9-]+",
                    self.campaign_id,
                )
                or self.artifact_root != f"workspace/evaluations/{self.campaign_id}"
                or self.cbl_scientific_turn_id != CBL_SCIENTIFIC_TURN_ID
                or self.cbl_scientific_request_sha256 != CBL_SCIENTIFIC_REQUEST_SHA256
                or self.cbl_scientific_scaffold_sha256 != CBL_SCIENTIFIC_SCAFFOLD_SHA256
                or self.cbl_scientific_clarification_answer != CBL_SCIENTIFIC_CLARIFICATION_ANSWER
                or self.cbl_scientific_base_url != CBL_SCIENTIFIC_BASE_URL
                or type(self.cbl_scientific_timeout_seconds) is not float
                or self.cbl_scientific_timeout_seconds != CBL_SCIENTIFIC_TIMEOUT_SECONDS
                or type(self.cbl_scientific_temperature) is not float
                or self.cbl_scientific_temperature != CBL_SCIENTIFIC_TEMPERATURE
                or type(self.cbl_scientific_max_output_tokens) is not int
                or self.cbl_scientific_max_output_tokens != CBL_SCIENTIFIC_OUTPUT_TOKENS
                or type(self.cbl_scientific_logical_call_ceiling) is not int
                or self.cbl_scientific_logical_call_ceiling != CBL_SCIENTIFIC_LOGICAL_CALL_CEILING
                or type(self.cbl_scientific_physical_attempt_ceiling) is not int
                or self.cbl_scientific_physical_attempt_ceiling
                != CBL_SCIENTIFIC_PHYSICAL_ATTEMPT_CEILING
                or not re.fullmatch(r"[0-9a-f]{64}", self.cbl_scientific_proposal_sha256)
                or not re.fullmatch(r"[0-9a-f]{64}", self.cbl_scientific_harness_sha256)
                or set(self.cbl_scientific_role_call_limits) != set(CBL_SCIENTIFIC_ROLE_CALL_LIMITS)
                or any(
                    type(value) is not int
                    for value in self.cbl_scientific_role_call_limits.values()
                )
                or dict(self.cbl_scientific_role_call_limits) != CBL_SCIENTIFIC_ROLE_CALL_LIMITS
                or self.provider != EXPECTED_PROVIDER
                or self.model != CBL_SCIENTIFIC_MODEL
                or self.project_config_fingerprint_sha256 != CBL_SCIENTIFIC_PROJECT_CONFIG_SHA256
                or self.minimum_context_size != CBL_SCIENTIFIC_CONTEXT_TOKENS
                or self.runtime_defaults_sha256 != CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256
                or self.sdk_max_retries != 0
                or self.structured_output_contract != EXPECTED_STRUCTURED_OUTPUT
                or self.cases_sha256 != d4.FROZEN_CASES_SHA256
                or self.gold_sha256 != d4.FROZEN_GOLD_SHA256
                or dict(self.source_sha256) != FROZEN_SOURCE_SHA256
                or dict(self.thinking_control_options) != CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
                or self.thinking_control_options_sha256
                != _sha256_json(CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS)
                or not self.endpoint_identity
                or self.endpoint_identity.get("context_size") != CBL_SCIENTIFIC_CONTEXT_TOKENS
                or self.endpoint_identity.get("runtime_defaults_sha256")
                != CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256
                or self.endpoint_identity.get("structured_output_contract")
                != EXPECTED_STRUCTURED_OUTPUT
                or dict(self.endpoint_identity) != CBL_SCIENTIFIC_ENDPOINT_IDENTITY
                or self.planner_first_pass_max_output_tokens is not None
                or self.planner_first_pass_turn_ids is not None
            ):
                raise D5StaticPreflightError("incomplete CBL scientific authority binding")
            _validate_runtime_defaults_pins(
                self.runtime_defaults_sha256,
                self.endpoint_identity,
                required=True,
            )
        elif cbl_fields_present:
            raise D5StaticPreflightError("CBL scientific pins require CBL scientific mode")
        cap = self.planner_first_pass_max_output_tokens
        if cap is not None and (
            type(cap) is not int
            or cap != A10_FIRST_PASS_MAX_OUTPUT_TOKENS
            or self.planner_population not in PLANNER_POPULATIONS
            or self.sdk_max_retries != 0
        ):
            raise D5StaticPreflightError("invalid A10 first-pass authority")
        if self.planner_population in OBSERVATION_POPULATIONS:
            _, digest, ids, prompt, model = _h1_contract(self.planner_population)
            prompt_identity = (
                REASONING_MODE_PROMPT_BUNDLE_SHA256
                if self.planner_population == REASONING_MODE_POPULATION
                else prompt
                if self.planner_population == SPECIALIST_POPULATION
                else hashlib.sha256(prompt.encode("utf-8")).hexdigest()
            )
            if self.planner_population_system_prompt_sha256 != prompt_identity:
                raise D5StaticPreflightError(
                    "observation system prompt authority is missing or mismatched"
                )
            if (
                cap is None
                or self.planner_first_pass_turn_ids != ids
                or self.planner_population_benchmark_sha256 != digest
                or self.planner_population_source_inventory_sha256 != digest
                or self.planner_smoke_wire_schema_sha256 != _sha256_json(model.model_json_schema())
            ):
                raise D5StaticPreflightError("invalid frozen observation authority")
            if self.planner_population == REASONING_MODE_POPULATION and (
                self.sdk_max_retries != 0
                or self.planner_smoke_harness_sha256 != _sha256_file(Path(__file__).resolve())
            ):
                raise D5StaticPreflightError("invalid reasoning-mode harness authority")
        elif self.planner_first_pass_turn_ids is not None:
            selected = self.planner_first_pass_turn_ids
            if (
                cap is None
                or not selected
                or any(not isinstance(turn_id, str) for turn_id in selected)
                or len(set(selected)) != len(selected)
                or selected
                != tuple(turn_id for turn_id in A10_FIRST_PASS_TURN_IDS if turn_id in selected)
            ):
                raise D5StaticPreflightError("invalid A10 first-pass turn selection")

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> D5Authorization:
        """Parse required authorization facts without deriving them locally."""
        required = {
            "implementation_checkpoint",
            "authorization_id",
            "campaign_id",
            "project_config_fingerprint_sha256",
        }
        missing = required - set(value)
        if missing:
            raise D5StaticPreflightError(f"authorization is missing: {sorted(missing)!r}")
        control_fields = {
            "thinking_off",
            "thinking_control_options",
            "thinking_control_options_sha256",
        }
        missing_control = control_fields - set(value)
        if missing_control:
            raise D5StaticPreflightError(
                f"authorization is missing thinking control: {sorted(missing_control)!r}"
            )
        if value["thinking_off"] is not True:
            raise D5StaticPreflightError("thinking_off must be the literal boolean true")
        notebook_smoke_mode = str(value.get("notebook_smoke_mode", ""))
        planner_smoke_profile = str(value.get("planner_smoke_profile", ""))
        cbl_scientific_mode = str(value.get("cbl_scientific_mode", ""))
        uses_cbl_thinking_controls = (
            notebook_smoke_mode
            in (CBL_NOTEBOOK_SMOKE_MODE, S06_PQ_NOTEBOOK_SMOKE_MODE, INTEGRATED_NOTEBOOK_SMOKE_MODE)
            or cbl_scientific_mode == CBL_SCIENTIFIC_MODE
            or planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE
        )
        expected_thinking_options = (
            CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
            if uses_cbl_thinking_controls
            else _thinking_control_options()
        )
        expected_thinking_digest = (
            _sha256_json(expected_thinking_options)
            if uses_cbl_thinking_controls
            else THINKING_CONTROL_OPTIONS_SHA256
        )
        options = value["thinking_control_options"]
        if not isinstance(options, Mapping) or dict(options) != expected_thinking_options:
            raise D5StaticPreflightError("thinking-off request control drifted")
        digest = value["thinking_control_options_sha256"]
        if digest != expected_thinking_digest:
            raise D5StaticPreflightError("thinking-off request control digest drifted")
        selected_first_pass_turns = value.get("planner_first_pass_turn_ids")
        if selected_first_pass_turns is not None and (
            not isinstance(selected_first_pass_turns, list)
            or any(not isinstance(turn_id, str) for turn_id in selected_first_pass_turns)
        ):
            raise D5StaticPreflightError("invalid A10 first-pass turn selection")
        capture_mode = value.get("section_action_capture_mode", "off")
        if not isinstance(capture_mode, str) or capture_mode not in {
            "off",
            "diagnostics",
            "validated_dto",
        }:
            raise D5StaticPreflightError("invalid section action capture mode")
        notebook_role_limits = value.get("notebook_smoke_role_call_limits", {})
        if not isinstance(notebook_role_limits, Mapping):
            raise D5StaticPreflightError("notebook-smoke role limits must be an object")
        cbl_scientific_role_limits = value.get("cbl_scientific_role_call_limits", {})
        if not isinstance(cbl_scientific_role_limits, Mapping):
            raise D5StaticPreflightError("CBL scientific role limits must be an object")
        endpoint_identity = value.get("endpoint_identity", {})
        if not isinstance(endpoint_identity, Mapping):
            raise D5StaticPreflightError("authorized endpoint identity must be an object")
        return cls(
            implementation_checkpoint=str(value["implementation_checkpoint"]),
            authorization_id=str(value["authorization_id"]),
            campaign_id=str(value["campaign_id"]),
            project_config_fingerprint_sha256=str(value["project_config_fingerprint_sha256"]),
            accepted_d5_engine_checkpoint=str(
                value.get("accepted_d5_engine_checkpoint", D5_ENGINE_CHECKPOINT)
            ),
            accepted_d5_design_checkpoint=str(
                value.get("accepted_d5_design_checkpoint", D5_DESIGN_CHECKPOINT)
            ),
            accepted_h_implementation_checkpoint=str(
                value.get(
                    "accepted_h_implementation_checkpoint",
                    D5I_ACCEPTED_H_IMPLEMENTATION_CHECKPOINT,
                )
            ),
            provider=str(value.get("provider", EXPECTED_PROVIDER)),
            model=str(value.get("model", EXPECTED_MODEL)),
            endpoint_identity=dict(endpoint_identity),
            source_sha256=dict(
                value.get(
                    "source_sha256",
                    {} if planner_smoke_profile else FROZEN_SOURCE_SHA256,
                )
            ),
            cases_sha256=str(
                value.get("cases_sha256", "" if planner_smoke_profile else d4.FROZEN_CASES_SHA256)
            ),
            gold_sha256=str(
                value.get("gold_sha256", "" if planner_smoke_profile else d4.FROZEN_GOLD_SHA256)
            ),
            uv_lock_sha256=str(value.get("uv_lock_sha256", d4.FROZEN_UV_LOCK_SHA256)),
            production_component_sha256=dict(
                value.get(
                    "production_component_sha256",
                    d4.FROZEN_PRODUCTION_COMPONENT_SHA256,
                )
            ),
            minimum_context_size=int(value.get("minimum_context_size", 0)),
            runtime_defaults_sha256=str(value.get("runtime_defaults_sha256", "")),
            thinking_off=value["thinking_off"],
            thinking_control_options=dict(options),
            thinking_control_options_sha256=digest,
            structured_output_contract=str(value.get("structured_output_contract", "json_schema")),
            sdk_version=str(value.get("sdk_version", EXPECTED_OPENAI_VERSION)),
            sdk_max_retries=int(value.get("sdk_max_retries", EXPECTED_SDK_MAX_RETRIES)),
            artifact_root=str(
                value.get("artifact_root", "workspace/evaluations/d5-4-live-qualification")
            ),
            section_action_capture_mode=capture_mode,
            planner_smoke_mode=str(value.get("planner_smoke_mode", "")),
            planner_smoke_profile=planner_smoke_profile,
            planner_smoke_case_id=str(value.get("planner_smoke_case_id", "")),
            planner_smoke_request_sha256=str(value.get("planner_smoke_request_sha256", "")),
            planner_smoke_benchmark_sha256=str(value.get("planner_smoke_benchmark_sha256", "")),
            planner_smoke_source_inventory_sha256=str(
                value.get("planner_smoke_source_inventory_sha256", "")
            ),
            planner_smoke_source_sha256=str(value.get("planner_smoke_source_sha256", "")),
            planner_smoke_harness_sha256=str(value.get("planner_smoke_harness_sha256", "")),
            planner_smoke_wire_schema_sha256=str(value.get("planner_smoke_wire_schema_sha256", "")),
            planner_smoke_sdk_max_retries=value.get("planner_smoke_sdk_max_retries"),
            expected_worktree_porcelain=str(value.get("expected_worktree_porcelain", "")),
            planner_population=str(value.get("planner_population", "")),
            planner_population_benchmark_sha256=str(
                value.get("planner_population_benchmark_sha256", "")
            ),
            planner_population_source_inventory_sha256=str(
                value.get("planner_population_source_inventory_sha256", "")
            ),
            planner_population_system_prompt_sha256=str(
                value.get("planner_population_system_prompt_sha256", "")
            ),
            planner_first_pass_max_output_tokens=value.get("planner_first_pass_max_output_tokens"),
            planner_first_pass_turn_ids=(
                tuple(selected_first_pass_turns) if selected_first_pass_turns is not None else None
            ),
            notebook_smoke_mode=notebook_smoke_mode,
            notebook_smoke_proposal_sha256=str(value.get("notebook_smoke_proposal_sha256", "")),
            notebook_smoke_harness_sha256=str(value.get("notebook_smoke_harness_sha256", "")),
            notebook_smoke_worktree_porcelain_sha256=str(
                value.get("notebook_smoke_worktree_porcelain_sha256", "")
            ),
            notebook_smoke_logical_call_ceiling=value.get("notebook_smoke_logical_call_ceiling"),
            notebook_smoke_physical_attempt_ceiling=value.get(
                "notebook_smoke_physical_attempt_ceiling"
            ),
            notebook_smoke_role_call_limits=dict(notebook_role_limits),
            cbl_scientific_mode=str(value.get("cbl_scientific_mode", "")),
            cbl_scientific_turn_id=str(value.get("cbl_scientific_turn_id", "")),
            cbl_scientific_request_sha256=str(value.get("cbl_scientific_request_sha256", "")),
            cbl_scientific_scaffold_sha256=str(value.get("cbl_scientific_scaffold_sha256", "")),
            cbl_scientific_clarification_answer=str(
                value.get("cbl_scientific_clarification_answer", "")
            ),
            cbl_scientific_base_url=str(value.get("cbl_scientific_base_url", "")),
            cbl_scientific_timeout_seconds=value.get("cbl_scientific_timeout_seconds"),
            cbl_scientific_temperature=value.get("cbl_scientific_temperature"),
            cbl_scientific_max_output_tokens=value.get("cbl_scientific_max_output_tokens"),
            cbl_scientific_logical_call_ceiling=value.get("cbl_scientific_logical_call_ceiling"),
            cbl_scientific_physical_attempt_ceiling=value.get(
                "cbl_scientific_physical_attempt_ceiling"
            ),
            cbl_scientific_role_call_limits=dict(cbl_scientific_role_limits),
            cbl_scientific_proposal_sha256=str(value.get("cbl_scientific_proposal_sha256", "")),
            cbl_scientific_harness_sha256=str(value.get("cbl_scientific_harness_sha256", "")),
        )


def _select_first_pass_turns(
    authorization: D5Authorization,
    population: str,
    mode: str,
    turn_ids: Sequence[str] | None,
) -> Sequence[str] | None:
    """Constrain the opt-in first-pass authority to the exposed development panel."""
    if authorization.cbl_scientific_mode:
        if population != "d4" or mode != "scientific":
            raise D5StaticPreflightError(
                "CBL scientific authority requires the D4 scientific campaign path"
            )
        selected = (authorization.cbl_scientific_turn_id,)
        if turn_ids is not None and tuple(turn_ids) != selected:
            raise D5StaticPreflightError("selected D4 turn differs from CBL authority")
        return selected
    if population in OBSERVATION_POPULATIONS or authorization.planner_population in (
        OBSERVATION_POPULATIONS
    ):
        ids = _h1_contract(population)[2]
        if (
            population != authorization.planner_population
            or mode != "planner_only"
            or (turn_ids is not None and tuple(turn_ids) != ids)
        ):
            raise D5StaticPreflightError("H1 requires the complete authorized planner-only panel")
        return ids
    if authorization.planner_first_pass_max_output_tokens is None:
        return turn_ids
    if population != A10_SEM_53_POPULATION or mode != "planner_only":
        raise D5StaticPreflightError("first-pass authority requires the A10 planner population")
    authorized_turns = authorization.planner_first_pass_turn_ids or A10_FIRST_PASS_TURN_IDS
    if turn_ids is not None and tuple(turn_ids) != authorized_turns:
        raise D5StaticPreflightError("first-pass turn selection differs from the authority")
    return authorized_turns


def _authorized_artifact_root(repo_root: Path, authorization: D5Authorization) -> Path:
    """Resolve the one artifact namespace allowed by external authorization."""
    configured = Path(authorization.artifact_root).expanduser()
    return (configured if configured.is_absolute() else repo_root / configured).resolve()


@dataclass(frozen=True, slots=True)
class D5ReadinessProjection:
    """Sanitized runtime identity and declared structured-output contract."""

    model_catalog: tuple[str, ...]
    model_path_basename: str
    model_path_fingerprint_sha256: str
    context_size: int
    build_info: str
    total_slots: int
    chat_template_sha256: str
    runtime_defaults_sha256: str
    thinking_off: bool
    structured_output_contract: str
    gguf_byte_identity: str = "NOT_AVAILABLE"

    def as_dict(self) -> dict[str, Any]:
        """Return the only runtime fields allowed into evidence."""
        return {
            "model_catalog": list(self.model_catalog),
            "model_path_basename": self.model_path_basename,
            "model_path_fingerprint_sha256": self.model_path_fingerprint_sha256,
            "context_size": self.context_size,
            "build_info": self.build_info,
            "total_slots": self.total_slots,
            "chat_template_sha256": self.chat_template_sha256,
            "runtime_defaults_sha256": self.runtime_defaults_sha256,
            "thinking_off": self.thinking_off,
            "structured_output_contract": self.structured_output_contract,
            "gguf_byte_identity": self.gguf_byte_identity,
        }


class D5ReadinessProjectionProtocol(Protocol):
    """Sanitized readiness projection accepted by shared campaign custody."""

    def as_dict(self) -> dict[str, Any]:
        """Return redacted readiness evidence."""
        ...


def _sha256_json(value: object) -> str:
    """Hash a deterministic JSON projection."""
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _qwen4_planner_schema_source_summary() -> dict[str, Any]:
    """Return the exact empty source projection used by the source-free profile."""
    return {"version": "cm56r3.source-summary.v1", "sources": []}


def _qwen4_planner_schema_profile_fingerprint() -> str:
    """Bind the fixed request and empty context without a benchmark or source asset."""
    return _sha256_json(
        {
            "profile": QWEN4_PLANNER_SCHEMA_PROFILE,
            "case_id": QWEN4_PLANNER_SCHEMA_CASE_ID,
            "request": QWEN4_PLANNER_SCHEMA_REQUEST,
            "request_sha256": QWEN4_PLANNER_SCHEMA_REQUEST_SHA256,
            "document_summary": {},
            "source_summary": _qwen4_planner_schema_source_summary(),
        }
    )


def _validate_qwen4_planner_schema_authority(authorization: D5Authorization) -> None:
    """Reject any profile authority that can escape the fixed source-free smoke."""
    expected_fields = (
        authorization.planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE,
        authorization.planner_smoke_mode == SMOKE_PLANNER_KIND,
        authorization.planner_smoke_case_id == QWEN4_PLANNER_SCHEMA_CASE_ID,
        authorization.planner_smoke_request_sha256 == QWEN4_PLANNER_SCHEMA_REQUEST_SHA256,
        authorization.planner_smoke_benchmark_sha256 == _qwen4_planner_schema_profile_fingerprint(),
        authorization.planner_smoke_source_inventory_sha256
        == _sha256_json(_qwen4_planner_schema_source_summary()),
        authorization.planner_smoke_source_sha256 == "",
        authorization.planner_smoke_harness_sha256 == _sha256_file(Path(__file__).resolve()),
        authorization.planner_smoke_wire_schema_sha256
        == QWEN4_PLANNER_SCHEMA_ACCEPTED_SHA256
        == _planner_wire_schema_sha256(),
        type(authorization.planner_smoke_sdk_max_retries) is int
        and authorization.planner_smoke_sdk_max_retries == 0,
        type(authorization.sdk_max_retries) is int and authorization.sdk_max_retries == 0,
        authorization.provider == EXPECTED_PROVIDER,
        authorization.model == CBL_SCIENTIFIC_MODEL,
        authorization.project_config_fingerprint_sha256 == CBL_SCIENTIFIC_PROJECT_CONFIG_SHA256,
        authorization.minimum_context_size == CBL_SCIENTIFIC_CONTEXT_TOKENS,
        authorization.runtime_defaults_sha256 == CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256,
        authorization.endpoint_identity == CBL_SCIENTIFIC_ENDPOINT_IDENTITY,
        authorization.structured_output_contract == EXPECTED_STRUCTURED_OUTPUT,
        authorization.thinking_off is True,
        dict(authorization.thinking_control_options) == CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS,
        authorization.thinking_control_options_sha256
        == _sha256_json(CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS),
        authorization.source_sha256 == {},
        authorization.cases_sha256 == "",
        authorization.gold_sha256 == "",
        authorization.production_component_sha256 == d4.FROZEN_PRODUCTION_COMPONENT_SHA256,
        not authorization.planner_population,
        not authorization.planner_population_benchmark_sha256,
        not authorization.planner_population_source_inventory_sha256,
        not authorization.planner_population_system_prompt_sha256,
        not authorization.planner_first_pass_turn_ids,
        authorization.planner_first_pass_max_output_tokens is None,
        not authorization.notebook_smoke_mode,
        not authorization.cbl_scientific_mode,
        authorization.section_action_capture_mode == "off",
    )
    if not all(expected_fields):
        raise D5StaticPreflightError("Qwen4 planner-schema profile authority drifted")


def _validated_thinking_control_options(
    request_options: Mapping[str, object] | None,
    *,
    expected_options: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Require the exact frozen request control and return an isolated copy."""
    if request_options is None:
        raise D5StaticPreflightError("thinking-off request control is missing")
    expected = (
        _thinking_control_options()
        if expected_options is None
        else json.loads(json.dumps(dict(expected_options), sort_keys=True))
    )
    if expected not in (
        _thinking_control_options(),
        CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS,
    ):
        raise D5StaticPreflightError("unsupported thinking-off request control profile")
    candidate = dict(request_options)
    expected_digest = (
        THINKING_CONTROL_OPTIONS_SHA256
        if expected == _thinking_control_options()
        else _sha256_json(expected)
    )
    if candidate != expected or _sha256_json(candidate) != expected_digest:
        raise D5StaticPreflightError("thinking-off request control drifted")
    return json.loads(json.dumps(expected, sort_keys=True, separators=(",", ":")))


def _authorized_thinking_controls(authorization: D5Authorization) -> dict[str, object]:
    """Validate and return the bounded control profile selected by authority."""
    if (
        authorization.notebook_smoke_mode == CBL_NOTEBOOK_SMOKE_MODE
        or authorization.notebook_smoke_mode
        in {S06_PQ_NOTEBOOK_SMOKE_MODE, INTEGRATED_NOTEBOOK_SMOKE_MODE}
        or authorization.cbl_scientific_mode == CBL_SCIENTIFIC_MODE
        or authorization.planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE
    ):
        expected = CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
        expected_digest = _sha256_json(expected)
    else:
        expected = _thinking_control_options()
        expected_digest = THINKING_CONTROL_OPTIONS_SHA256
    if authorization.thinking_control_options_sha256 != expected_digest:
        raise D5StaticPreflightError("thinking-off request control digest drifted")
    return _validated_thinking_control_options(
        authorization.thinking_control_options,
        expected_options=expected,
    )


def _git(repo_root: Path, *args: str) -> str:
    """Run one read-only Git query in the target checkout."""
    return subprocess.check_output(["git", *args], cwd=repo_root, text=True).strip()


def _git_porcelain_raw(repo_root: Path) -> str:
    """Return Git porcelain exactly, including status columns and final newline."""
    return subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=repo_root,
        text=True,
    )


def _require_exact_planner_worktree(repo_root: Path, expected: str) -> None:
    """Accept only the frozen, reviewed unrelated worktree entries for A10 smoke."""
    if expected != A10_SEM_02_EXPECTED_WORKTREE_PORCELAIN:
        raise D5StaticPreflightError("planner smoke worktree allowlist is not the reviewed state")
    if _git_porcelain_raw(repo_root) != expected:
        raise D5StaticPreflightError("planner smoke worktree differs from the exact allowlist")


def _sha256_file(path: Path) -> str:
    """Hash one local file without retaining its contents."""
    return d4.sha256_file(path)


def _assert_hash(path: Path, expected: str, label: str) -> None:
    """Require one immutable custody hash."""
    if not path.is_file() or _sha256_file(path) != expected:
        raise D5StaticPreflightError(f"{label} custody drifted")


def _validate_project_config(project_config: ProjectConfig) -> None:
    """Require the checked-in config to match the frozen D5 runtime contract."""
    if project_config.provider.name != EXPECTED_PROVIDER:
        raise D5StaticPreflightError("project provider contract drifted")
    if project_config.provider.model != EXPECTED_MODEL:
        raise D5StaticPreflightError("project model contract drifted")
    if project_config.provider.timeout_seconds != EXPECTED_TIMEOUT_SECONDS:
        raise D5StaticPreflightError("project timeout contract drifted")
    if project_config.provider.max_retries != EXPECTED_SDK_MAX_RETRIES:
        raise D5StaticPreflightError("project retry contract drifted")
    if project_config.runtime.concurrency != EXPECTED_CONCURRENCY:
        raise D5StaticPreflightError("project concurrency contract drifted")
    if project_config.runtime.structured_output != EXPECTED_STRUCTURED_OUTPUT:
        raise D5StaticPreflightError("project structured-output contract drifted")


def _run_static_attestation(repo_root: Path) -> dict[str, Any]:
    """Run the accepted D5 attestation and reachability checks without network."""
    environment = {**os.environ, "PYTHONPATH": str(repo_root / "src")}
    checks = (
        [
            "scripts/d5_single_engine_attestation.py",
            "--repo-root",
            str(repo_root),
            "--check",
        ],
        [
            "scripts/check_d5_single_engine_reachability.py",
            "--repo-root",
            str(repo_root),
        ],
    )
    results: list[dict[str, Any]] = []
    for command in checks:
        completed = subprocess.run(
            [sys.executable, os.fspath(repo_root / command[0]), *command[1:]],
            cwd=repo_root,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise D5StaticPreflightError(f"static D5 check failed: {command[0]}")
        results.append({"command": command[0], "status": "PASS"})
    return {"status": "PASS", "checks": results}


def _inspect_openai_sdk() -> tuple[str, int]:
    """Inspect the installed SDK version and constructor retry default."""
    try:
        version = importlib.metadata.version("openai")
        from openai import AsyncOpenAI

        retries = inspect.signature(AsyncOpenAI).parameters["max_retries"].default
    except (ImportError, KeyError, TypeError, ValueError, importlib.metadata.PackageNotFoundError):
        raise D5StaticPreflightError("OpenAI SDK retry contract cannot be inspected") from None
    if version != EXPECTED_OPENAI_VERSION or retries != EXPECTED_SDK_MAX_RETRIES:
        raise D5StaticPreflightError("OpenAI SDK version/retry contract drifted")
    return version, retries


def _default_static_checks(
    repo_root: Path,
    authorization: D5Authorization,
    artifact_paths: EvidencePaths,
) -> dict[str, Any]:
    """Execute fail-closed repository, source, dependency, and path checks."""
    current = _git(repo_root, "rev-parse", "HEAD")
    if current != authorization.implementation_checkpoint:
        raise D5StaticPreflightError("implementation checkpoint mismatch")
    if authorization.cbl_scientific_mode:
        if (
            not authorization.expected_worktree_porcelain
            or _git_porcelain_raw(repo_root) != authorization.expected_worktree_porcelain
        ):
            raise D5StaticPreflightError("CBL scientific worktree differs from its authority")
    elif _git(repo_root, "status", "--porcelain"):
        raise D5StaticPreflightError("working tree is not clean")
    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    if (
        not authorization.project_config_fingerprint_sha256
        or authorization.project_config_fingerprint_sha256 != project_config.fingerprint_sha256
    ):
        raise D5StaticPreflightError("project configuration fingerprint mismatch")
    if authorization.accepted_d5_engine_checkpoint != D5_ENGINE_CHECKPOINT:
        raise D5StaticPreflightError("accepted D5 engine checkpoint drifted")
    if authorization.accepted_d5_design_checkpoint != D5_DESIGN_CHECKPOINT:
        raise D5StaticPreflightError("accepted D5 design checkpoint drifted")
    if (
        authorization.accepted_h_implementation_checkpoint
        != D5I_ACCEPTED_H_IMPLEMENTATION_CHECKPOINT
    ):
        raise D5StaticPreflightError("accepted H implementation checkpoint drifted")
    if (
        subprocess.run(
            [
                "git",
                "merge-base",
                "--is-ancestor",
                D5I_ACCEPTED_H_IMPLEMENTATION_CHECKPOINT,
                current,
            ],
            cwd=repo_root,
            check=False,
        ).returncode
        != 0
    ):
        raise D5StaticPreflightError("accepted H implementation is not an ancestor")
    expected_model = CBL_SCIENTIFIC_MODEL if authorization.cbl_scientific_mode else EXPECTED_MODEL
    if authorization.provider != EXPECTED_PROVIDER or authorization.model != expected_model:
        raise D5StaticPreflightError("provider/model contract drifted")
    if authorization.sdk_version != EXPECTED_OPENAI_VERSION:
        raise D5StaticPreflightError("OpenAI package contract drifted")
    expected_authorized_retries = (
        0
        if authorization.notebook_smoke_mode or authorization.cbl_scientific_mode
        else EXPECTED_SDK_MAX_RETRIES
    )
    if authorization.sdk_max_retries != expected_authorized_retries:
        raise D5StaticPreflightError("SDK retry contract drifted")
    if authorization.structured_output_contract != "json_schema":
        raise D5StaticPreflightError("structured-output contract drifted")
    if not authorization.thinking_off:
        raise D5StaticPreflightError("thinking-off request contract is absent")
    _authorized_thinking_controls(authorization)
    if not authorization.endpoint_identity:
        raise D5StaticPreflightError("authorized endpoint identity is missing")
    if not authorization.runtime_defaults_sha256:
        raise D5StaticPreflightError("authorized runtime-default fingerprint is missing")
    if authorization.minimum_context_size <= 0:
        raise D5StaticPreflightError("authorized minimum context size is missing")
    if not authorization.authorization_id or not authorization.campaign_id:
        raise D5StaticPreflightError("authorization/campaign identity is missing")
    if artifact_paths.campaign_id != authorization.campaign_id:
        raise D5StaticPreflightError("campaign path is not bound to authorization")
    for path in (
        artifact_paths.state,
        artifact_paths.journal,
        artifact_paths.terminal,
        artifact_paths.summary,
        artifact_paths.evidence,
    ):
        if path.exists():
            raise D5StaticPreflightError(f"fresh artifact path already exists: {path.name}")

    for relative in authorization.source_sha256:
        if not (repo_root / relative).is_file():
            raise D5StaticPreflightError("LOCAL_ASSET_NOT_PROVISIONED_IN_THIS_CHECKOUT")
    _assert_hash(repo_root / d4.CASES_PATH, authorization.cases_sha256, "case fixture")
    _assert_hash(repo_root / d4.GOLD_PATH, authorization.gold_sha256, "gold fixture")
    _assert_hash(repo_root / d4.UV_LOCK_PATH, authorization.uv_lock_sha256, "uv.lock")
    for relative, digest in authorization.source_sha256.items():
        _assert_hash(repo_root / relative, digest, relative)
    try:
        las = d4.preflight_las_source(repo_root)
        dlis = d4.preflight_dlis_sources(repo_root)
    except d4.PreflightError as error:
        raise D5StaticPreflightError("frozen source parse/custody failed") from error
    observed_sources = {
        las.relative_path: las.sha256,
        **{item["relative_path"]: item["sha256"] for item in dlis},
    }
    if observed_sources != dict(authorization.source_sha256):
        raise D5StaticPreflightError("source custody manifest drifted")
    current_manifest = d4.production_component_hashes(repo_root)
    if current_manifest != dict(authorization.production_component_sha256):
        raise D5StaticPreflightError("production component attestation drifted")

    version, retries = _inspect_openai_sdk()

    static_attestation = _run_static_attestation(repo_root)
    return {
        "status": "PASS",
        "current_checkout": current,
        "accepted_d5_engine_checkpoint": D5_ENGINE_CHECKPOINT,
        "accepted_d5_design_checkpoint": D5_DESIGN_CHECKPOINT,
        "accepted_h_implementation_checkpoint": D5I_ACCEPTED_H_IMPLEMENTATION_CHECKPOINT,
        "openai_version": version,
        "sdk_max_retries": retries,
        "logical_call_ceiling": MAX_LOGICAL_CALLS,
        "physical_attempt_upper_bound": MAX_PHYSICAL_ATTEMPTS,
        "concurrency": project_config.runtime.concurrency,
        "generation_timeout_seconds": project_config.provider.timeout_seconds,
        "project_config_fingerprint_sha256": project_config.fingerprint_sha256,
        "server_origin": project_config.server_origin,
        "model_catalog_url": project_config.model_catalog_url,
        "props_url": project_config.props_url,
        "thinking_control_mechanism": THINKING_CONTROL_MECHANISM,
        "thinking_control_options_sha256": THINKING_CONTROL_OPTIONS_SHA256,
        "fallback": "NONE",
        "model_substitution": "FORBIDDEN",
        "d5_attestation": static_attestation,
    }


def _default_smoke_static_checks(
    repo_root: Path,
    authorization: D5Authorization,
    artifact_paths: EvidencePaths,
    *,
    expected_worktree_porcelain: str | None = None,
    expected_schema_sha256: str = SMOKE_SCHEMA_SHA256,
    mode: str = "canonical_live_smoke",
    expected_sdk_max_retries: int = EXPECTED_SDK_MAX_RETRIES,
) -> dict[str, Any]:
    """Validate smoke custody without loading scientific cases or sources."""
    if mode in {
        CBL_NOTEBOOK_SMOKE_MODE,
        S06_PQ_NOTEBOOK_SMOKE_MODE,
        INTEGRATED_NOTEBOOK_SMOKE_MODE,
        QWEN4_PLANNER_SCHEMA_MODE,
    }:
        _validate_runtime_defaults_pins(
            authorization.runtime_defaults_sha256,
            authorization.endpoint_identity,
            required=True,
        )
    current = _git(repo_root, "rev-parse", "HEAD")
    if current != authorization.implementation_checkpoint:
        raise D5StaticPreflightError("implementation checkpoint mismatch")
    if mode in {
        CBL_NOTEBOOK_SMOKE_MODE,
        S06_PQ_NOTEBOOK_SMOKE_MODE,
        INTEGRATED_NOTEBOOK_SMOKE_MODE,
    }:
        current_worktree = _git_porcelain_raw(repo_root)
        if hashlib.sha256(current_worktree.encode("utf-8")).hexdigest() != (
            authorization.notebook_smoke_worktree_porcelain_sha256
        ):
            raise D5StaticPreflightError("notebook-smoke worktree differs from its allowlist")
    elif expected_worktree_porcelain is None:
        if _git(repo_root, "status", "--porcelain"):
            raise D5StaticPreflightError("working tree is not clean")
    elif mode == "canonical_schema_behavior_probe":
        if _git_porcelain_raw(repo_root) != expected_worktree_porcelain:
            raise D5StaticPreflightError("working tree differs from schema-probe authorization")
    elif mode in {REASONING_PLANNER_SMOKE_MODE, REASONING_SECTION_SMOKE_MODE}:
        if expected_worktree_porcelain is None or _git_porcelain_raw(repo_root) != (
            expected_worktree_porcelain
        ):
            raise D5StaticPreflightError("reasoning-mode smoke worktree differs from authority")
    elif mode in {
        "h1_planner_observation",
        "h1b_planner_observation",
        "s03_planner_observation",
        "specialist_observation",
        "response_agent_observation",
        RESPONSE_AGENT_SMOKE_MODE,
        *SPECIALIST_SMOKE_ROLES,
    }:
        if (
            expected_worktree_porcelain != H1_EXPECTED_WORKTREE_PORCELAIN
            or _git_porcelain_raw(repo_root) != expected_worktree_porcelain
        ):
            raise D5StaticPreflightError("H1 worktree differs from the reviewed allowlist")
    elif mode == "reasoning_mode_observation":
        if _git_porcelain_raw(repo_root) != expected_worktree_porcelain:
            raise D5StaticPreflightError("reasoning-mode worktree differs from its authority")
    elif mode == QWEN4_PLANNER_SCHEMA_MODE:
        if _git_porcelain_raw(repo_root) != expected_worktree_porcelain:
            raise D5StaticPreflightError("Qwen4 planner-schema worktree differs from authority")
    else:
        _require_exact_planner_worktree(repo_root, expected_worktree_porcelain)
    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    if authorization.project_config_fingerprint_sha256 != project_config.fingerprint_sha256:
        raise D5StaticPreflightError("project configuration fingerprint mismatch")
    expected_mode_model = (
        CBL_SCIENTIFIC_MODEL
        if mode
        in {
            CBL_NOTEBOOK_SMOKE_MODE,
            S06_PQ_NOTEBOOK_SMOKE_MODE,
            INTEGRATED_NOTEBOOK_SMOKE_MODE,
            QWEN4_PLANNER_SCHEMA_MODE,
        }
        else EXPECTED_MODEL
    )
    if authorization.provider != EXPECTED_PROVIDER or authorization.model != expected_mode_model:
        raise D5StaticPreflightError("provider/model contract drifted")
    if not isinstance(authorization.section_action_capture_mode, str) or (
        authorization.section_action_capture_mode not in {"off", "diagnostics", "validated_dto"}
    ):
        raise D5StaticPreflightError("invalid section action capture mode")
    if authorization.sdk_version != EXPECTED_OPENAI_VERSION:
        raise D5StaticPreflightError("OpenAI package contract drifted")
    if authorization.sdk_max_retries != expected_sdk_max_retries:
        raise D5StaticPreflightError("SDK retry contract drifted")
    version, retries = _inspect_openai_sdk()
    if authorization.structured_output_contract != EXPECTED_STRUCTURED_OUTPUT:
        raise D5StaticPreflightError("structured-output contract drifted")
    if not authorization.thinking_off:
        raise D5StaticPreflightError("thinking-off request contract is absent")
    _authorized_thinking_controls(authorization)
    if artifact_paths.campaign_id != authorization.campaign_id:
        raise D5StaticPreflightError("smoke path is not bound to authorization")
    if not authorization.authorization_id or not authorization.campaign_id:
        raise D5StaticPreflightError("authorization/campaign identity is missing")
    expected_mode_schema = {
        "canonical_live_smoke": SMOKE_SCHEMA_SHA256,
        "canonical_planner_only_smoke": _planner_wire_schema_sha256(),
        "h1_planner_observation": _sha256_json(_H1ObservationResponse.model_json_schema()),
        "h1b_planner_observation": _sha256_json(_H1BObservationResponse.model_json_schema()),
        "s03_planner_observation": _sha256_json(_S03ObservationResponse.model_json_schema()),
        "specialist_observation": _sha256_json(
            _h1_contract(SPECIALIST_POPULATION)[4].model_json_schema()
        ),
        "response_agent_observation": _sha256_json(d4.ResponseAgentObservation.model_json_schema()),
        REASONING_PLANNER_SMOKE_MODE: _sha256_json(_S03ObservationResponse.model_json_schema()),
        REASONING_SECTION_SMOKE_MODE: _sha256_json(
            _specialist_smoke_model("section").model_json_schema()
        ),
        "reasoning_mode_observation": REASONING_MODE_SCHEMA_BUNDLE_SHA256,
        RESPONSE_AGENT_SMOKE_MODE: _sha256_json(d4.ResponseAgentObservation.model_json_schema()),
        "canonical_schema_behavior_probe": _schema_probe_bundle_sha256(),
        CBL_NOTEBOOK_SMOKE_MODE: _cbl_notebook_smoke_schema_bundle_sha256(),
        S06_PQ_NOTEBOOK_SMOKE_MODE: _cbl_notebook_smoke_schema_bundle_sha256(),
        INTEGRATED_NOTEBOOK_SMOKE_MODE: _integrated_schema_sha256(),
        QWEN4_PLANNER_SCHEMA_MODE: _planner_wire_schema_sha256(),
        **{
            name: _sha256_json(_specialist_smoke_model(role).model_json_schema())
            for name, role in SPECIALIST_SMOKE_ROLES.items()
        },
    }.get(mode)
    if expected_mode_schema is None or expected_schema_sha256 != expected_mode_schema:
        raise D5StaticPreflightError("smoke schema fingerprint drifted")
    for path in artifact_paths.all_paths():
        if path.exists():
            raise D5StaticPreflightError(f"fresh smoke artifact path already exists: {path.name}")
    if mode == CBL_NOTEBOOK_SMOKE_MODE and artifact_paths.root.exists():
        raise D5StaticPreflightError("notebook-smoke namespace already exists")
    if mode == S06_PQ_NOTEBOOK_SMOKE_MODE and artifact_paths.root.exists():
        raise D5StaticPreflightError("S06 PQ notebook-smoke namespace already exists")
    if mode == QWEN4_PLANNER_SCHEMA_MODE and artifact_paths.root.exists():
        raise D5StaticPreflightError("Qwen4 planner-schema namespace already exists")
    attestation = _run_static_attestation(repo_root)
    return {
        "status": "PASS",
        "mode": mode,
        "current_checkout": current,
        "project_config_fingerprint_sha256": project_config.fingerprint_sha256,
        "provider": authorization.provider,
        "model": authorization.model,
        "sdk_version": version,
        "sdk_max_retries": retries,
        "effective_sdk_max_retries": authorization.sdk_max_retries,
        "structured_output_contract": authorization.structured_output_contract,
        "thinking_control_mechanism": THINKING_CONTROL_MECHANISM,
        "thinking_control_options_sha256": (
            authorization.thinking_control_options_sha256
            if mode
            in {
                CBL_NOTEBOOK_SMOKE_MODE,
                S06_PQ_NOTEBOOK_SMOKE_MODE,
                INTEGRATED_NOTEBOOK_SMOKE_MODE,
                QWEN4_PLANNER_SCHEMA_MODE,
            }
            else THINKING_CONTROL_OPTIONS_SHA256
        ),
        "smoke_schema_sha256": expected_schema_sha256,
        "scientific_population_loaded": False,
        "scientific_campaign_started": False,
        "d5_attestation": attestation,
    }


def _planner_wire_schema_sha256() -> str:
    """Hash the production planner's actual structured wire schema."""
    from wellplot.agent.code_mode.planner import _PlannerWirePlan

    return _sha256_json(_PlannerWirePlan.model_json_schema())


def _schema_probe_bundle_sha256() -> str:
    """Hash the exact ordered synthetic schemas and requested invalid values."""
    return _sha256_json(
        [
            {
                "feature": probe.feature,
                "prompt_value": dict(probe.prompt_value),
                "constrained_schema": probe.constrained_model.model_json_schema(),
                "control_schema": probe.control_model.model_json_schema(),
            }
            for probe in _schema_behavior_probes()
        ]
    )


def _cbl_notebook_smoke_schema_bundle_sha256() -> str:
    """Bind the supported mixed notebook role schemas for the smoke mode."""
    schemas = {
        "planner": d4._PlannerWirePlan.model_json_schema(),
        "report_worker": d4.DeliveryReportResponse.model_json_schema(),
        "section_worker": {
            model.__name__: model.model_json_schema()
            for model in sorted(d4._ACTION_RESPONSE_MODELS.values(), key=lambda item: item.__name__)
        },
    }
    return _sha256_json(schemas)


def _notebook_smoke_harness_sha256(repo_root: Path) -> str:
    """Hash the existing launcher, runner, rehearsal and scaffold owner."""
    paths = (
        Path("scripts/run_d5_live_campaign.sh"),
        Path("scripts/nlp_d5_live_semantic_qualification.py"),
        Path("scripts/nlp_d4_live_acceptance.py"),
        Path("tests/test_cbl_engineering_rehearsal.py"),
    )
    identities = {
        path.as_posix(): _sha256_file(repo_root / path)
        for path in paths
        if (repo_root / path).is_file()
    }
    if len(identities) != len(paths):
        raise D5StaticPreflightError("notebook-smoke harness component is missing")
    return _sha256_json(identities)


def _s06_pq_notebook_smoke_harness_sha256(repo_root: Path) -> str:
    """Bind the shared notebook path plus the S06 PQ profile and fixtures."""
    extra = {
        path.as_posix(): _sha256_file(repo_root / path)
        for path in S06_PQ_HARNESS_EXTRA_PATHS
        if (repo_root / path).is_file()
    }
    if len(extra) != len(S06_PQ_HARNESS_EXTRA_PATHS):
        raise D5StaticPreflightError("S06 PQ notebook-smoke component is missing")
    return _sha256_json(
        {
            "shared_notebook_smoke_harness_sha256": _notebook_smoke_harness_sha256(repo_root),
            "s06_pq_components": extra,
        }
    )


def _integrated_schema_sha256() -> str:
    from wellplot.agent.code_mode.semantic_actions import SparseOperationBatchResponse

    return _sha256_json(
        {
            "mixed_role_bundle": _cbl_notebook_smoke_schema_bundle_sha256(),
            "sparse": SparseOperationBatchResponse.model_json_schema(),
        }
    )


def _notebook_smoke_custody_provenance(
    repo_root: Path,
    authorization: D5Authorization,
    proposal: Mapping[str, Any],
    static: Mapping[str, Any],
    *,
    is_s06_pq: bool,
) -> dict[str, Any]:
    """Bind custody to the actual manifest and already-validated worktree."""
    provenance: dict[str, Any] = {
        "execution_kind": "canonical_notebook_smoke",
        "implementation_checkpoint": authorization.implementation_checkpoint,
        "proposal_sha256": authorization.notebook_smoke_proposal_sha256,
        "harness_sha256": authorization.notebook_smoke_harness_sha256,
        "production_manifest_sha256": _sha256_file(repo_root / d4.D5_PRODUCTION_MANIFEST_PATH),
        "worktree_porcelain_sha256": authorization.notebook_smoke_worktree_porcelain_sha256,
        "static_preflight_status": static["status"],
    }
    if is_s06_pq:
        provenance.update(
            {
                "profile_id": proposal["profile_id"],
                "profile_sha256": S06_PQ_PROFILE_SHA256,
            }
        )
    return provenance


def _load_integrated_profile(
    repo_root: Path,
    authorization: D5Authorization,
    *,
    allow_routine_engineering_smoke: bool = False,
) -> dict[str, Any]:
    path = repo_root / INTEGRATED_PROFILE_PATH
    _assert_hash(path, INTEGRATED_PROFILE_SHA256, "frozen integrated profile")
    _assert_hash(path, authorization.notebook_smoke_proposal_sha256, "integrated profile")
    profile = json.loads(path.read_text(encoding="utf-8"))
    pq_path = repo_root / S06_PQ_PROFILE_PATH
    _assert_hash(pq_path, S06_PQ_PROFILE_SHA256, "runtime foundation")
    profile["runtime"] = json.loads(pq_path.read_text(encoding="utf-8"))["runtime"]
    runtime = profile["runtime"]
    expected_endpoint_identity = dict(runtime["endpoint_identity"])
    if allow_routine_engineering_smoke:
        expected_endpoint_identity["model_path_fingerprint_sha256"] = (
            INTEGRATED_ROUTINE_MODEL_PATH_SHA256
        )
    # Routine smoke attests the current manifest in _default_smoke_static_checks.
    # Formal executions must also match the profile's historical binding.
    if not allow_routine_engineering_smoke:
        _assert_hash(
            repo_root / d4.D5_PRODUCTION_MANIFEST_PATH,
            profile["production_manifest_sha256"],
            "production manifest",
        )
    for key in ("source", "seed", "template"):
        artifact = profile[key]
        _assert_hash(repo_root / artifact["path"], artifact["sha256"], key)
    if authorization.notebook_smoke_mode != INTEGRATED_NOTEBOOK_SMOKE_MODE:
        raise D5StaticPreflightError("authority is not for the integrated profile")
    valid_run_identity = bool(
        re.fullmatch(r"HA-INTEGRATED-PRODUCT-[A-Z0-9-]+", authorization.authorization_id)
    ) or (
        allow_routine_engineering_smoke
        and authorization.authorization_id == ROUTINE_INTEGRATED_SMOKE_ID
    )
    if (
        authorization.notebook_smoke_harness_sha256 != _notebook_smoke_harness_sha256(repo_root)
        or authorization.minimum_context_size != runtime["context_tokens"]
        or dict(authorization.endpoint_identity) != expected_endpoint_identity
        or authorization.runtime_defaults_sha256 != runtime["runtime_defaults_sha256"]
        or not valid_run_identity
        or not re.fullmatch(r"wellplot-integrated-product-[a-z0-9-]+", authorization.campaign_id)
    ):
        raise D5StaticPreflightError("integrated profile authority mismatch")
    return profile


def _routine_integrated_smoke_authorization(repo_root: Path) -> D5Authorization:
    """Bind a user-requested routine smoke to the frozen profile in memory."""
    profile_path = repo_root / INTEGRATED_PROFILE_PATH
    _assert_hash(profile_path, INTEGRATED_PROFILE_SHA256, "frozen integrated profile")
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    if not isinstance(profile, Mapping) or profile.get("profile_id") != "PD-F01-INTEGRATED":
        raise D5StaticPreflightError("integrated profile identity drifted")
    runtime_path = repo_root / S06_PQ_PROFILE_PATH
    _assert_hash(runtime_path, S06_PQ_PROFILE_SHA256, "integrated runtime foundation")
    runtime = json.loads(runtime_path.read_text(encoding="utf-8")).get("runtime")
    if not isinstance(runtime, Mapping):
        raise D5StaticPreflightError("integrated runtime profile is malformed")

    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    campaign_id = f"wellplot-integrated-product-routine-{uuid.uuid4().hex}"
    worktree_digest = hashlib.sha256(_git_porcelain_raw(repo_root).encode("utf-8")).hexdigest()
    endpoint_identity = dict(runtime["endpoint_identity"])
    endpoint_identity["model_path_fingerprint_sha256"] = INTEGRATED_ROUTINE_MODEL_PATH_SHA256
    return D5Authorization(
        implementation_checkpoint=_git(repo_root, "rev-parse", "HEAD"),
        authorization_id=ROUTINE_INTEGRATED_SMOKE_ID,
        campaign_id=campaign_id,
        project_config_fingerprint_sha256=project_config.fingerprint_sha256,
        provider=str(runtime["provider"]),
        model=str(runtime["model"]),
        endpoint_identity=endpoint_identity,
        minimum_context_size=int(runtime["context_tokens"]),
        runtime_defaults_sha256=str(runtime["runtime_defaults_sha256"]),
        thinking_off=True,
        thinking_control_options=dict(runtime["thinking_controls"]),
        thinking_control_options_sha256=_sha256_json(runtime["thinking_controls"]),
        structured_output_contract=str(runtime["structured_output_contract"]),
        sdk_max_retries=0,
        artifact_root=str(Path("workspace/evaluations") / campaign_id),
        notebook_smoke_mode=INTEGRATED_NOTEBOOK_SMOKE_MODE,
        notebook_smoke_proposal_sha256=INTEGRATED_PROFILE_SHA256,
        notebook_smoke_harness_sha256=_notebook_smoke_harness_sha256(repo_root),
        notebook_smoke_worktree_porcelain_sha256=worktree_digest,
        notebook_smoke_logical_call_ceiling=S06_PQ_LOGICAL_CALL_CEILING,
        notebook_smoke_physical_attempt_ceiling=S06_PQ_PHYSICAL_ATTEMPT_CEILING,
        notebook_smoke_role_call_limits=INTEGRATED_ROLE_LIMITS,
    )


def _default_integrated_static_checks(
    repo_root: Path,
    authorization: D5Authorization,
    paths: EvidencePaths,
    *,
    allow_routine_engineering_smoke: bool = False,
) -> dict[str, Any]:
    canonical = Path("/home/user/projects/well_log_os")
    if (
        repo_root.resolve() != canonical
        or Path(_git(repo_root, "rev-parse", "--show-toplevel")).resolve() != canonical
        or paths.root.resolve() != canonical / "workspace/evaluations" / authorization.campaign_id
    ):
        raise D5StaticPreflightError("integrated demonstration must use canonical custody")
    _load_integrated_profile(
        repo_root,
        authorization,
        allow_routine_engineering_smoke=allow_routine_engineering_smoke,
    )
    return _default_smoke_static_checks(
        repo_root,
        authorization,
        paths,
        expected_schema_sha256=_integrated_schema_sha256(),
        mode=INTEGRATED_NOTEBOOK_SMOKE_MODE,
        expected_sdk_max_retries=0,
    )


def _load_s06_pq_notebook_smoke_profile(
    repo_root: Path,
    authorization: D5Authorization,
    artifact_paths: EvidencePaths,
) -> dict[str, Any]:
    """Validate the frozen three-case profile and all source/seed fingerprints."""
    if authorization.notebook_smoke_mode != S06_PQ_NOTEBOOK_SMOKE_MODE:
        raise D5StaticPreflightError("authorization is not for the S06 PQ profile")
    if artifact_paths.campaign_id != authorization.campaign_id:
        raise D5StaticPreflightError("S06 PQ namespace does not match authorization")
    profile_path = repo_root / S06_PQ_PROFILE_PATH
    _assert_hash(profile_path, S06_PQ_PROFILE_SHA256, "S06 PQ profile")
    _assert_hash(
        profile_path,
        authorization.notebook_smoke_proposal_sha256,
        "S06 PQ authorization profile",
    )
    if authorization.notebook_smoke_harness_sha256 != (
        _s06_pq_notebook_smoke_harness_sha256(repo_root)
    ):
        raise D5StaticPreflightError("S06 PQ notebook-smoke harness digest mismatch")
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    if (
        not isinstance(profile, dict)
        or profile.get("profile_id") != "S06-PQ-H01"
        or profile.get("status") != "FROZEN_PROFILE_NOT_AUTHORIZED"
        or profile.get("accepted_checkpoint") != "fe6c755d858eaf401fde7bba29681d8143efd9a8"
    ):
        raise D5StaticPreflightError("S06 PQ frozen profile identity drifted")
    runtime = profile.get("runtime")
    limits = profile.get("limits")
    source = profile.get("source")
    starting_template = profile.get("starting_document_template")
    cases = profile.get("cases")
    if not all(isinstance(item, Mapping) for item in (runtime, limits, source, starting_template)):
        raise D5StaticPreflightError("S06 PQ frozen profile is malformed")
    if (
        not isinstance(cases, list)
        or tuple(item.get("case_id") for item in cases if isinstance(item, Mapping))
        != S06_PQ_CASE_IDS
    ):
        raise D5StaticPreflightError("S06 PQ case inventory drifted")

    expected_runtime = {
        "provider": EXPECTED_PROVIDER,
        "model": CBL_SCIENTIFIC_MODEL,
        "base_url": CBL_SCIENTIFIC_BASE_URL,
        "project_config_fingerprint_sha256": CBL_SCIENTIFIC_PROJECT_CONFIG_SHA256,
        "runtime_defaults_sha256": CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256,
        "endpoint_identity": CBL_SCIENTIFIC_ENDPOINT_IDENTITY,
        "context_tokens": S06_PQ_CONTEXT_TOKENS,
        "max_output_tokens": S06_PQ_OUTPUT_TOKENS,
        "temperature": 0.0,
        "thinking_controls": CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS,
        "sdk_retries": 0,
        "transport_retries": 0,
        "timeout_seconds": S06_PQ_TIMEOUT_SECONDS,
        "structured_output_contract": EXPECTED_STRUCTURED_OUTPUT,
    }
    if dict(runtime) != expected_runtime:
        raise D5StaticPreflightError("S06 PQ runtime profile drifted")
    if (
        authorization.provider != EXPECTED_PROVIDER
        or authorization.model != CBL_SCIENTIFIC_MODEL
        or authorization.project_config_fingerprint_sha256 != CBL_SCIENTIFIC_PROJECT_CONFIG_SHA256
        or authorization.runtime_defaults_sha256 != CBL_SCIENTIFIC_RUNTIME_DEFAULTS_SHA256
        or authorization.minimum_context_size != S06_PQ_CONTEXT_TOKENS
        or dict(authorization.endpoint_identity) != CBL_SCIENTIFIC_ENDPOINT_IDENTITY
        or authorization.sdk_max_retries != 0
        or authorization.structured_output_contract != EXPECTED_STRUCTURED_OUTPUT
        or dict(authorization.thinking_control_options) != CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
    ):
        raise D5StaticPreflightError("S06 PQ runtime authorization drifted")
    expected_limits = {
        "case_count": 3,
        "first_pass_generations_per_case": 2,
        "logical_generations_per_case": S06_PQ_CASE_LOGICAL_CALL_CEILING,
        "logical_generations_total": S06_PQ_LOGICAL_CALL_CEILING,
        "physical_attempts_total": S06_PQ_PHYSICAL_ATTEMPT_CEILING,
        "role_generations_per_case": S06_PQ_ROLE_LIMITS,
        "publications_per_case": 1,
        "response_agent_generations": 0,
    }
    if dict(limits) != expected_limits:
        raise D5StaticPreflightError("S06 PQ generation or publication limits drifted")
    if (
        authorization.notebook_smoke_logical_call_ceiling != S06_PQ_LOGICAL_CALL_CEILING
        or authorization.notebook_smoke_physical_attempt_ceiling != S06_PQ_PHYSICAL_ATTEMPT_CEILING
        or dict(authorization.notebook_smoke_role_call_limits) != S06_PQ_ROLE_LIMITS
    ):
        raise D5StaticPreflightError("S06 PQ call limits differ from authorization")
    if profile.get("production_manifest_sha256") != _sha256_file(
        repo_root / d4.D5_PRODUCTION_MANIFEST_PATH
    ):
        raise D5StaticPreflightError("S06 PQ production manifest identity drifted")
    for description, item, expected_digest in (
        ("S06 PQ source fixture", source, S06_PQ_SOURCE_SHA256),
        ("S06 PQ starting-document template", starting_template, S06_PQ_SEED_SHA256),
    ):
        relative = item.get("relative_path")
        if not isinstance(relative, str) or Path(relative).is_absolute():
            raise D5StaticPreflightError(f"{description} path is invalid")
        path = (repo_root / relative).resolve()
        try:
            path.relative_to(repo_root.resolve())
        except ValueError as error:
            raise D5StaticPreflightError(f"{description} escapes checkout") from error
        if item.get("sha256") != expected_digest:
            raise D5StaticPreflightError(f"{description} fingerprint drifted")
        _assert_hash(path, expected_digest, description)
    expected_case_shapes = {
        "PQ-S01": ("no_gr_binding", "Add GR to Main."),
        "PQ-S02": (
            "existing_gr_scale_0_100",
            "In Main Log, set the GR curve to a linear scale expanded by approximately "
            "25% on either side of its current midpoint.",
        ),
        "PQ-S03": (
            "company_original",
            "Set the report metadata to:\nCompany: Compiler Lab.",
        ),
    }
    for case in cases:
        if not isinstance(case, Mapping):
            raise D5StaticPreflightError("S06 PQ case definition is malformed")
        case_id = str(case.get("case_id", ""))
        expected_shape = expected_case_shapes.get(case_id)
        if (
            expected_shape is None
            or (
                case.get("starting_variant"),
                case.get("request"),
            )
            != expected_shape
        ):
            raise D5StaticPreflightError("S06 PQ request or starting variant drifted")
        if not isinstance(case.get("expected"), Mapping):
            raise D5StaticPreflightError("S06 PQ expected outcome is malformed")
    return profile


def _materialize_s06_pq_starting_document(
    *,
    repo_root: Path,
    profile: Mapping[str, Any],
    case: Mapping[str, Any],
    case_dir: Path,
    source_path: Path,
) -> Path:
    """Prepare a pinned case seed with only its declared physical source path bound."""
    from copy import deepcopy

    import yaml

    template_path = repo_root / str(profile["starting_document_template"]["relative_path"])
    mapping = yaml.safe_load(template_path.read_text(encoding="utf-8"))
    if not isinstance(mapping, dict):
        raise D5StaticPreflightError("S06 PQ starting-document template is invalid")
    variant = str(case["starting_variant"])
    channels = mapping["document"]["bindings"]["channels"]
    if variant == "existing_gr_scale_0_100":
        source_digest = str(profile["source"]["sha256"])
        for binding in channels:
            curve_index = {"CBL": 1, "VDL": 2, "CALI": 4, "RT": 5}.get(str(binding["channel"]))
            if curve_index is None:
                raise D5StaticPreflightError("S06 PQ base binding inventory drifted")
            binding["physical_ref"] = {
                "source_id": "$SOURCE_PATH",
                "address": {"curve_index": curve_index},
                "source_sha256": source_digest,
            }
        mapping["version"] = 2
        channels.append(
            {
                "id": "pq-gr-existing",
                "channel": "GR",
                "track_id": "gr",
                "section": "main",
                "kind": "curve",
                "label": "Gamma Ray",
                "style": {"color": "#008000"},
                "scale": {"kind": "linear", "min": 0.0, "max": 100.0},
                "physical_ref": {
                    "source_id": "$SOURCE_PATH",
                    "address": {"curve_index": 3},
                    "source_sha256": source_digest,
                },
            }
        )
    elif variant == "company_original":
        mapping["document"]["layout"]["heading"] = {
            "enabled": True,
            "general_fields": [{"key": "company", "label": "Company", "value": "Original Company"}],
            "service_titles": [],
            "tail_enabled": False,
        }
    elif variant != "no_gr_binding":
        raise D5StaticPreflightError("unknown S06 PQ starting-document variant")

    mapping = deepcopy(mapping)
    if mapping.get("template", {}).get("path") != (
        "$REPO_ROOT/templates/wireline_base.template.yaml"
    ):
        raise D5StaticPreflightError("S06 PQ template locator drifted")
    mapping["template"]["path"] = str(
        (repo_root / "templates/wireline_base.template.yaml").resolve()
    )
    for binding in mapping["document"]["bindings"]["channels"]:
        physical_ref = binding.get("physical_ref")
        if physical_ref is not None:
            if physical_ref.get("source_id") != "$SOURCE_PATH":
                raise D5StaticPreflightError("S06 PQ seed has an unapproved physical source")
            physical_ref["source_id"] = str(source_path.resolve())
    destination = case_dir / "starting-scaffold.log.yaml"
    destination.write_text(yaml.safe_dump(mapping, sort_keys=False), encoding="utf-8")
    return destination


def _cbl_scientific_harness_components(repo_root: Path) -> dict[str, str]:
    """Return exact identities for the launcher, adapters, and qualification test."""
    identities = {
        path.as_posix(): _sha256_file(repo_root / path)
        for path in CBL_SCIENTIFIC_HARNESS_PATHS
        if (repo_root / path).is_file()
    }
    if len(identities) != len(CBL_SCIENTIFIC_HARNESS_PATHS):
        raise D5StaticPreflightError("CBL scientific harness component is missing")
    return identities


def _cbl_scientific_harness_sha256(repo_root: Path) -> str:
    """Fingerprint the exact scientific harness component identity mapping."""
    return _sha256_json(_cbl_scientific_harness_components(repo_root))


def _load_cbl_notebook_smoke_proposal(
    repo_root: Path,
    authorization: D5Authorization,
    artifact_paths: EvidencePaths,
) -> dict[str, Any]:
    """Validate the exact accepted proposal and assets bound by smoke authority."""
    if authorization.notebook_smoke_mode != CBL_NOTEBOOK_SMOKE_MODE:
        raise D5StaticPreflightError("authorization is not for a CBL notebook smoke")
    if (
        authorization.authorization_id != CBL_NOTEBOOK_SMOKE_AUTHORIZATION_ID
        or authorization.campaign_id != CBL_NOTEBOOK_SMOKE_CAMPAIGN_ID
        or artifact_paths.campaign_id != CBL_NOTEBOOK_SMOKE_CAMPAIGN_ID
    ):
        raise D5StaticPreflightError("CBL notebook-smoke authority identity mismatch")
    proposal_path = repo_root / CBL_NOTEBOOK_SMOKE_PROPOSAL_PATH
    _assert_hash(
        proposal_path,
        authorization.notebook_smoke_proposal_sha256,
        "CBL notebook-smoke proposal",
    )
    if authorization.notebook_smoke_harness_sha256 != _notebook_smoke_harness_sha256(repo_root):
        raise D5StaticPreflightError("CBL notebook-smoke harness digest mismatch")
    if not proposal_path.is_file():
        raise D5StaticPreflightError("CBL notebook-smoke proposal is missing")
    proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
    if not isinstance(proposal, dict) or proposal.get("status") != "PROPOSED_NOT_AUTHORIZED":
        raise D5StaticPreflightError("CBL notebook-smoke proposal status drifted")
    if proposal.get("qualified_harness_sha256") != authorization.notebook_smoke_harness_sha256:
        raise D5StaticPreflightError("CBL notebook-smoke proposal harness pin mismatch")
    if (
        proposal.get("authority_id") != authorization.authorization_id
        or proposal.get("namespace") != authorization.campaign_id
    ):
        raise D5StaticPreflightError("CBL notebook-smoke proposal identity mismatch")
    runtime = proposal.get("runtime")
    limits = proposal.get("limits")
    stimulus = proposal.get("stimulus")
    source = proposal.get("source")
    starting_document = proposal.get("starting_document")
    if not all(
        isinstance(value, Mapping) for value in (runtime, limits, source, starting_document)
    ):
        raise D5StaticPreflightError("CBL notebook-smoke proposal contract is malformed")
    if not isinstance(stimulus, str) or not stimulus:
        raise D5StaticPreflightError("CBL notebook-smoke stimulus is missing")
    if hashlib.sha256(stimulus.encode("utf-8")).hexdigest() != proposal.get("stimulus_sha256"):
        raise D5StaticPreflightError("CBL notebook-smoke stimulus digest mismatch")
    expected_runtime = {
        "provider": authorization.provider,
        "model": authorization.model,
        "project_config_fingerprint_sha256": authorization.project_config_fingerprint_sha256,
        "runtime_defaults_sha256": authorization.runtime_defaults_sha256,
        "sdk_max_retries": authorization.sdk_max_retries,
        "thinking_controls": dict(authorization.thinking_control_options),
    }
    if any(runtime.get(key) != value for key, value in expected_runtime.items()):
        raise D5StaticPreflightError("CBL notebook-smoke runtime controls differ from authority")
    if (
        runtime.get("context_tokens") != authorization.minimum_context_size
        or runtime.get("max_output_tokens") != 4096
        or runtime.get("temperature") != 0.0
        or runtime.get("serialized_token_limit_field") != "max_completion_tokens"
        or runtime.get("base_url") != "http://192.168.2.140:8080/v1"
        or runtime.get("timeout_seconds") != EXPECTED_TIMEOUT_SECONDS
        or runtime.get("service_build_reference")
        != authorization.endpoint_identity.get("build_info")
    ):
        raise D5StaticPreflightError("CBL notebook-smoke generation settings drifted")
    expected_limits = {
        "run_invocations": 1,
        "per_role_maximum_including_native_correction": 2,
        "maximum_logical_generations": CBL_NOTEBOOK_SMOKE_LOGICAL_CALL_CEILING,
        "maximum_physical_attempts": CBL_NOTEBOOK_SMOKE_PHYSICAL_ATTEMPT_CEILING,
        "sdk_retries": 0,
        "publications_max": 1,
        "response_agent_generations": 0,
    }
    if any(limits.get(key) != value for key, value in expected_limits.items()):
        raise D5StaticPreflightError("CBL notebook-smoke call limits drifted")
    if dict(authorization.notebook_smoke_role_call_limits) != CBL_NOTEBOOK_SMOKE_ROLE_LIMITS:
        raise D5StaticPreflightError("CBL notebook-smoke role budget drifted")
    manifest_path = repo_root / d4.D5_PRODUCTION_MANIFEST_PATH
    _assert_hash(
        manifest_path,
        str(proposal.get("production_manifest_sha256", "")),
        "CBL notebook-smoke production manifest",
    )
    source_path_text = source.get("relative_path")
    if not isinstance(source_path_text, str) or Path(source_path_text).is_absolute():
        raise D5StaticPreflightError("CBL notebook-smoke source path is invalid")
    source_path = (repo_root / source_path_text).resolve()
    try:
        source_path.relative_to(repo_root.resolve())
    except ValueError as error:
        raise D5StaticPreflightError("CBL notebook-smoke source escapes checkout") from error
    _assert_hash(source_path, str(source.get("sha256", "")), "CBL notebook-smoke source")
    repeat_path = (
        repo_root / "workspace/tutorials/agent_cbl_log_example_from_prompt/CBL_Repeat.dlis"
    )
    _assert_hash(
        repeat_path,
        FROZEN_SOURCE_SHA256[repeat_path.relative_to(repo_root).as_posix()],
        "CBL notebook-smoke preservation source",
    )
    if not isinstance(starting_document.get("source_scaffold_sha256"), str):
        raise D5StaticPreflightError("CBL notebook-smoke scaffold digest is missing")
    _assert_hash(
        repo_root / CBL_NOTEBOOK_SMOKE_SEED_PATH,
        str(starting_document["source_scaffold_sha256"]),
        "CBL notebook-smoke accepted seed",
    )
    return proposal


def _default_cbl_notebook_smoke_static_checks(
    repo_root: Path,
    authorization: D5Authorization,
    artifact_paths: EvidencePaths,
) -> dict[str, Any]:
    """Run existing smoke static checks plus the frozen CBL notebook contract."""
    proposal = _load_cbl_notebook_smoke_proposal(repo_root, authorization, artifact_paths)
    expected_artifact_root = (
        repo_root / "workspace/evaluations" / authorization.campaign_id
    ).resolve()
    if artifact_paths.root.resolve() != expected_artifact_root:
        raise D5StaticPreflightError("CBL notebook-smoke namespace path is not canonical")
    current = _git(repo_root, "rev-parse", "HEAD")
    proposal_checkpoint = str(proposal.get("implementation_checkpoint", ""))
    if (
        not proposal_checkpoint
        or subprocess.run(
            ["git", "merge-base", "--is-ancestor", proposal_checkpoint, current],
            cwd=repo_root,
            check=False,
        ).returncode
        != 0
    ):
        raise D5StaticPreflightError("accepted notebook executable is not an ancestor")
    if hashlib.sha256(_git_porcelain_raw(repo_root).encode("utf-8")).hexdigest() != (
        authorization.notebook_smoke_worktree_porcelain_sha256
    ):
        raise D5StaticPreflightError("notebook-smoke worktree differs from its allowlist")
    static = _default_smoke_static_checks(
        repo_root,
        authorization,
        artifact_paths,
        expected_schema_sha256=_cbl_notebook_smoke_schema_bundle_sha256(),
        mode=CBL_NOTEBOOK_SMOKE_MODE,
        expected_sdk_max_retries=0,
    )
    static.update(
        {
            "notebook_smoke_proposal_sha256": authorization.notebook_smoke_proposal_sha256,
            "notebook_smoke_harness_sha256": authorization.notebook_smoke_harness_sha256,
            "notebook_smoke_worktree_porcelain_sha256": (
                authorization.notebook_smoke_worktree_porcelain_sha256
            ),
            "production_manifest_sha256": _sha256_file(repo_root / d4.D5_PRODUCTION_MANIFEST_PATH),
            "notebook_smoke_stimulus_sha256": str(proposal["stimulus_sha256"]),
            "notebook_smoke_scaffold_sha256": str(
                proposal["starting_document"]["source_scaffold_sha256"]
            ),
            "notebook_smoke_source_sha256": str(proposal["source"]["sha256"]),
        }
    )
    return static


def _default_s06_pq_notebook_smoke_static_checks(
    repo_root: Path,
    authorization: D5Authorization,
    artifact_paths: EvidencePaths,
) -> dict[str, Any]:
    """Apply the canonical notebook-smoke preflight to the frozen PQ profile."""
    canonical_root = Path("/home/user/projects/well_log_os").resolve()
    if repo_root.resolve() != canonical_root:
        raise D5StaticPreflightError("S06 PQ smoke is not running in the canonical checkout")
    if Path(_git(repo_root, "rev-parse", "--show-toplevel")).resolve() != canonical_root:
        raise D5StaticPreflightError("S06 PQ Git top-level is not canonical")
    expected_artifact_root = (
        repo_root / "workspace/evaluations" / authorization.campaign_id
    ).resolve()
    if artifact_paths.root.resolve() != expected_artifact_root:
        raise D5StaticPreflightError("S06 PQ namespace path is not canonical")
    profile = _load_s06_pq_notebook_smoke_profile(repo_root, authorization, artifact_paths)
    static = _default_smoke_static_checks(
        repo_root,
        authorization,
        artifact_paths,
        expected_schema_sha256=_cbl_notebook_smoke_schema_bundle_sha256(),
        mode=S06_PQ_NOTEBOOK_SMOKE_MODE,
        expected_sdk_max_retries=0,
    )
    static.update(
        {
            "notebook_smoke_profile_id": profile["profile_id"],
            "notebook_smoke_profile_sha256": S06_PQ_PROFILE_SHA256,
            "notebook_smoke_harness_sha256": authorization.notebook_smoke_harness_sha256,
            "notebook_smoke_worktree_porcelain_sha256": (
                authorization.notebook_smoke_worktree_porcelain_sha256
            ),
            "production_manifest_sha256": _sha256_file(repo_root / d4.D5_PRODUCTION_MANIFEST_PATH),
            "case_ids": list(S06_PQ_CASE_IDS),
            "source_sha256": S06_PQ_SOURCE_SHA256,
            "starting_document_template_sha256": S06_PQ_SEED_SHA256,
            "scientific_population_loaded": False,
            "scientific_campaign_started": False,
        }
    )
    return static


def _default_schema_probe_static_checks(
    repo_root: Path,
    authorization: D5Authorization,
    artifact_paths: EvidencePaths,
) -> dict[str, Any]:
    """Preflight the exact synthetic probe bundle in the canonical checkout."""
    canonical_root = Path("/home/user/projects/well_log_os").resolve()
    if Path.cwd().resolve() != canonical_root or repo_root.resolve() != canonical_root:
        raise D5StaticPreflightError("schema probe is not running in the canonical checkout")
    if Path(_git(repo_root, "rev-parse", "--show-toplevel")).resolve() != canonical_root:
        raise D5StaticPreflightError("schema probe Git top-level is not canonical")
    if artifact_paths.root.exists():
        raise D5StaticPreflightError("schema probe evidence namespace already exists")
    if authorization.planner_smoke_mode != SMOKE_SCHEMA_PROBE_KIND:
        raise D5StaticPreflightError("authorization is not for schema behavior probing")
    if type(authorization.planner_smoke_sdk_max_retries) is not int:
        raise D5StaticPreflightError("schema probe must pin an SDK retry count")
    if authorization.planner_smoke_sdk_max_retries != 0:
        raise D5StaticPreflightError("schema probe requires zero SDK retries")
    if authorization.planner_smoke_harness_sha256 != _sha256_file(Path(__file__).resolve()):
        raise D5StaticPreflightError("schema probe harness digest mismatch")
    if authorization.planner_smoke_wire_schema_sha256 != _schema_probe_bundle_sha256():
        raise D5StaticPreflightError("schema probe schema bundle digest mismatch")
    current_umask = os.umask(0)
    os.umask(current_umask)
    if current_umask & 0o077 != 0o077:
        raise D5StaticPreflightError("schema probe requires umask 077 for raw-I/O custody")
    return _default_smoke_static_checks(
        repo_root,
        authorization,
        artifact_paths,
        expected_worktree_porcelain=authorization.expected_worktree_porcelain,
        expected_schema_sha256=_schema_probe_bundle_sha256(),
        mode="canonical_schema_behavior_probe",
    )


def _planner_generation_purpose(logical_index: int) -> str:
    """Classify the bounded initial or native correction generation request."""
    if logical_index == 1:
        return "INITIAL_GENERATION"
    if logical_index == 2:
        return "STRUCTURED_OUTPUT_CORRECTION"
    raise D5HarnessError("planner generation exceeded its production correction policy")


def _specialist_smoke_model(role: str) -> type[BaseModel]:
    from wellplot.agent.code_mode.canonical_workers import (
        ReportSpecialistObservation,
        SectionSpecialistObservation,
    )

    models: dict[str, type[BaseModel]] = {
        "report": ReportSpecialistObservation,
        "section": SectionSpecialistObservation,
    }
    return models[role]


def _planner_smoke_case(
    repo_root: Path,
    authorization: D5Authorization,
    *,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Resolve one authority-pinned case from the immutable SEM-01 inputs."""
    if authorization.planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE:
        _validate_qwen4_planner_schema_authority(authorization)
        if case_id not in {None, QWEN4_PLANNER_SCHEMA_CASE_ID}:
            raise D5StaticPreflightError("selected planner case does not match its authority")
        from wellplot.agent.code_mode.obligations import compile_request_contract

        compilation = compile_request_contract(QWEN4_PLANNER_SCHEMA_REQUEST)
        facts = compilation.requirements.requirements
        if (
            compilation.status.value != "EXTRACTION_COMPLETE"
            or compilation.diagnostic_codes
            or compilation.requirements.dependencies
            or compilation.requirements.scopes.scopes
            or len(compilation.anchors) != 1
            or compilation.anchors[0].text != "Well: CBL Engineering Smoke"
            or compilation.anchors[0].kind != "explicit"
            or compilation.anchors[0].field != "metadata"
            or compilation.anchors[0].family != "report_metadata"
            or compilation.anchors[0].required_fields
            or compilation.sparse_revision_production
            or len(facts) != 1
            or facts[0].kind.value != "explicit_field"
            or facts[0].owner_kind.value != "report"
            or facts[0].owner_ref != "well"
            or facts[0].field != "metadata"
            or facts[0].state.value != "SET"
            or facts[0].value != "CBL Engineering Smoke"
        ):
            raise D5StaticPreflightError("source-free planner-schema request contract drifted")
        source_summary = _qwen4_planner_schema_source_summary()
        schema_digest = _planner_wire_schema_sha256()
        return {
            "profile": QWEN4_PLANNER_SCHEMA_PROFILE,
            "case_id": QWEN4_PLANNER_SCHEMA_CASE_ID,
            "request": QWEN4_PLANNER_SCHEMA_REQUEST,
            "request_sha256": QWEN4_PLANNER_SCHEMA_REQUEST_SHA256,
            "benchmark_sha256": _qwen4_planner_schema_profile_fingerprint(),
            "source_inventory_sha256": _sha256_json(source_summary),
            "source_sha256": None,
            "wire_schema_sha256": schema_digest,
            "sdk_max_retries": 0,
            "physical_attempt_limit": 1,
        }
    if authorization.planner_smoke_mode == RESPONSE_AGENT_SMOKE_MODE:
        path = repo_root / RESPONSE_AGENT_SMOKE_FIXTURE_PATH
        _assert_hash(path, RESPONSE_AGENT_SMOKE_FIXTURE_SHA256, "response-agent smoke fixture")
        fixture = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(fixture, Mapping):
            raise D5StaticPreflightError("response-agent smoke fixture is not an object")
        if fixture.get("id") != RESPONSE_AGENT_SMOKE_CASE_ID or fixture.get("role") != (
            "response_agent"
        ):
            raise D5StaticPreflightError("response-agent smoke fixture identity drifted")
        schema_digest = _sha256_json(d4.ResponseAgentObservation.model_json_schema())
        fixture_digest = _sha256_json(fixture)
        rendered_digest = _sha256_json(
            _response_agent_observation_input(repo_root, fixture, allow_smoke_fixture=True)
        )
        request = fixture["request"]
        request_digest = hashlib.sha256(request.encode()).hexdigest()
        if (
            authorization.planner_smoke_case_id != fixture["id"]
            or case_id not in {None, fixture["id"]}
            or authorization.planner_population
            or authorization.planner_first_pass_max_output_tokens is not None
            or authorization.planner_smoke_sdk_max_retries != 0
            or authorization.sdk_max_retries != 0
            or authorization.planner_smoke_source_inventory_sha256 != fixture_digest
            or authorization.planner_smoke_benchmark_sha256 != rendered_digest
            or authorization.planner_smoke_request_sha256 != request_digest
            or authorization.planner_smoke_wire_schema_sha256 != schema_digest
            or authorization.planner_smoke_harness_sha256 != _sha256_file(Path(__file__).resolve())
        ):
            raise D5StaticPreflightError("response-agent smoke authority or fixture drifted")
        return {
            "case_id": fixture["id"],
            "request": request,
            "request_sha256": request_digest,
            "benchmark_sha256": rendered_digest,
            "source_inventory_sha256": fixture_digest,
            "source_sha256": None,
            "wire_schema_sha256": schema_digest,
            "sdk_max_retries": 0,
            "physical_attempt_limit": 1,
            "h1_case": fixture,
            "specialist_role": "response_agent",
        }
    if authorization.planner_smoke_mode in REASONING_MODE_SMOKE_IDS:
        path = repo_root / REASONING_MODE_SMOKE_FIXTURES_PATH
        _assert_hash(
            path,
            REASONING_MODE_SMOKE_FIXTURES_SHA256,
            "reasoning-mode smoke fixtures",
        )
        selected_id = REASONING_MODE_SMOKE_IDS[authorization.planner_smoke_mode]
        matches = [
            row
            for row in json.loads(path.read_text(encoding="utf-8"))
            if isinstance(row, Mapping) and row.get("id") == selected_id
        ]
        if len(matches) != 1:
            raise D5StaticPreflightError("reasoning-mode smoke fixture is missing or duplicate")
        fixture = dict(matches[0])
        role = fixture.get("role")
        response_model = (
            _S03ObservationResponse
            if role == "planner"
            else _specialist_smoke_model("section")
            if role == "section"
            else None
        )
        if response_model is None:
            raise D5StaticPreflightError("reasoning-mode smoke role is invalid")
        rendered = (
            (_S03_SYSTEM_PROMPT, _s03_observation_prompt(fixture["request"], fixture["context"]))
            if role == "planner"
            else _specialist_observation_input(repo_root, fixture)
        )
        schema_digest = _sha256_json(response_model.model_json_schema())
        fixture_digest = _sha256_json(fixture)
        rendered_digest = _sha256_json(rendered)
        request = fixture["request"]
        request_digest = hashlib.sha256(request.encode("utf-8")).hexdigest()
        from wellplot.agent.code_mode.obligations import compile_request_contract

        compilation = compile_request_contract(request)
        if (
            authorization.planner_smoke_case_id != selected_id
            or case_id not in {None, selected_id}
            or authorization.planner_population
            or authorization.planner_first_pass_max_output_tokens is not None
            or authorization.planner_smoke_sdk_max_retries != 0
            or authorization.sdk_max_retries != 0
            or authorization.planner_smoke_source_inventory_sha256 != fixture_digest
            or authorization.planner_smoke_benchmark_sha256 != rendered_digest
            or authorization.planner_smoke_request_sha256 != request_digest
            or authorization.planner_smoke_wire_schema_sha256 != schema_digest
            or authorization.planner_smoke_harness_sha256 != _sha256_file(Path(__file__).resolve())
            or compilation.status.value != fixture.get("compiler_status")
            or compilation.requirements.dependencies
        ):
            raise D5StaticPreflightError("reasoning-mode smoke authority or fixture drifted")
        return {
            "case_id": selected_id,
            "turn_id": selected_id,
            "role": role,
            "condition": "thinking_enabled",
            "request": request,
            "request_sha256": request_digest,
            "benchmark_sha256": rendered_digest,
            "source_inventory_sha256": fixture_digest,
            "source_sha256": None,
            "wire_schema_sha256": schema_digest,
            "sdk_max_retries": 0,
            "physical_attempt_limit": 1,
            "h1_case": fixture,
            **({"specialist_role": "section"} if role == "section" else {}),
        }
    if authorization.planner_smoke_mode in SPECIALIST_SMOKE_ROLES:
        role = SPECIALIST_SMOKE_ROLES[authorization.planner_smoke_mode]
        path = repo_root / SPECIALIST_SMOKE_FIXTURES
        _assert_hash(path, SPECIALIST_SMOKE_FIXTURES_SHA256, "specialist smoke fixtures")
        (fixture,) = (
            row for row in json.loads(path.read_text(encoding="utf-8")) if row["role"] == role
        )
        schema_digest = _sha256_json(_specialist_smoke_model(role).model_json_schema())
        fixture_digest = _sha256_json(fixture)
        rendered_digest = _sha256_json(_specialist_observation_input(repo_root, fixture))
        request = fixture["request"]
        request_digest = hashlib.sha256(request.encode()).hexdigest()
        if (
            authorization.planner_smoke_case_id != fixture["id"]
            or case_id not in {None, fixture["id"]}
            or authorization.planner_population
            or authorization.planner_first_pass_max_output_tokens is not None
            or authorization.planner_smoke_sdk_max_retries != 0
            or authorization.sdk_max_retries != 0
            or authorization.planner_smoke_source_inventory_sha256 != fixture_digest
            or authorization.planner_smoke_benchmark_sha256 != rendered_digest
            or authorization.planner_smoke_request_sha256 != request_digest
            or authorization.planner_smoke_wire_schema_sha256 != schema_digest
            or authorization.planner_smoke_harness_sha256 != _sha256_file(Path(__file__).resolve())
        ):
            raise D5StaticPreflightError("specialist smoke authority or fixture drifted")
        return {
            "case_id": fixture["id"],
            "request": request,
            "request_sha256": request_digest,
            "benchmark_sha256": rendered_digest,
            "source_inventory_sha256": fixture_digest,
            "source_sha256": None,
            "wire_schema_sha256": schema_digest,
            "sdk_max_retries": 0,
            "physical_attempt_limit": 1,
            "h1_case": fixture,
            "specialist_role": role,
        }
    if authorization.planner_smoke_mode in H1_SMOKE_MODES:
        from wellplot.agent.code_mode.obligations import compile_request_contract

        fixture, fixture_digest, population, _ = _OBSERVATION_SMOKE_PROFILES[
            authorization.planner_smoke_mode
        ]
        _, _, _, prompt, model = _h1_contract(population)
        request = fixture["request"]
        compilation = compile_request_contract(request)
        schema_digest = _sha256_json(model.model_json_schema())
        request_digest = hashlib.sha256(request.encode()).hexdigest()
        if (
            authorization.planner_smoke_case_id != fixture["turn_id"]
            or case_id not in {None, fixture["turn_id"]}
            or authorization.planner_population
            or authorization.planner_first_pass_max_output_tokens is not None
            or authorization.planner_smoke_sdk_max_retries != 0
            or authorization.sdk_max_retries != 0
            or _sha256_json(fixture) != fixture_digest
            or authorization.planner_smoke_source_inventory_sha256 != fixture_digest
            or authorization.planner_smoke_benchmark_sha256
            != hashlib.sha256(prompt.encode()).hexdigest()
            or authorization.planner_smoke_request_sha256 != request_digest
            or authorization.planner_smoke_wire_schema_sha256 != schema_digest
            or authorization.planner_smoke_harness_sha256 != _sha256_file(Path(__file__).resolve())
            or compilation.status.value != "NO_SUPPORTED_SEMANTICS"
            or compilation.requirements.dependencies
        ):
            raise D5StaticPreflightError("H1 smoke authority or fixture drifted")
        return {
            "case_id": fixture["turn_id"],
            "request": request,
            "request_sha256": request_digest,
            "benchmark_sha256": authorization.planner_smoke_benchmark_sha256,
            "source_inventory_sha256": fixture_digest,
            "source_sha256": None,
            "wire_schema_sha256": schema_digest,
            "sdk_max_retries": 0,
            "physical_attempt_limit": 1,
            "h1_case": fixture,
        }
    required_digests = {
        "benchmark": authorization.planner_smoke_benchmark_sha256,
        "source inventory": authorization.planner_smoke_source_inventory_sha256,
        "source": authorization.planner_smoke_source_sha256,
        "harness": authorization.planner_smoke_harness_sha256,
        "wire schema": authorization.planner_smoke_wire_schema_sha256,
        "request": authorization.planner_smoke_request_sha256,
    }
    if authorization.planner_smoke_mode != SMOKE_PLANNER_KIND:
        raise D5StaticPreflightError("planner-only smoke mode is not authorized")
    selected_case_id = authorization.planner_smoke_case_id if case_id is None else case_id
    if not selected_case_id or selected_case_id != authorization.planner_smoke_case_id:
        raise D5StaticPreflightError("selected planner case does not match its authority")
    if type(authorization.planner_smoke_sdk_max_retries) is not int or (
        authorization.planner_smoke_sdk_max_retries != SMOKE_PLANNER_MAX_RETRIES
    ):
        raise D5StaticPreflightError("planner smoke authority must pin zero SDK retries")
    if any(not re.fullmatch(r"[0-9a-f]{64}", digest) for digest in required_digests.values()):
        raise D5StaticPreflightError("planner smoke authority is missing a pinned digest")
    if authorization.expected_worktree_porcelain != A10_SEM_02_EXPECTED_WORKTREE_PORCELAIN:
        raise D5StaticPreflightError("planner smoke worktree authority is not the reviewed state")

    benchmark_path = repo_root / A10_SEM_01_BENCHMARK
    inventory_path = repo_root / A10_SEM_01_SOURCE_INVENTORY
    _assert_hash(benchmark_path, authorization.planner_smoke_benchmark_sha256, "benchmark")
    _assert_hash(
        inventory_path,
        authorization.planner_smoke_source_inventory_sha256,
        "source inventory",
    )
    benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
    cases = benchmark.get("cases")
    if not isinstance(cases, list):
        raise D5StaticPreflightError("frozen benchmark case set is invalid")
    matches = [
        case for case in cases if isinstance(case, Mapping) and case.get("id") == selected_case_id
    ]
    if len(matches) != 1:
        raise D5StaticPreflightError("frozen planner case is missing or not unique")
    case = dict(matches[0])
    request = case.get("request")
    source_key = case.get("source")
    if not isinstance(source_key, str):
        raise D5StaticPreflightError("frozen planner case has no source reference")
    relative_source_path = A10_SEM_02_SOURCE_PATH_BY_KEY.get(source_key)
    if relative_source_path is None:
        raise D5StaticPreflightError("frozen planner case names an unknown source")
    if (
        not isinstance(request, str)
        or not request.strip()
        or hashlib.sha256(request.encode("utf-8")).hexdigest()
        != authorization.planner_smoke_request_sha256
    ):
        raise D5StaticPreflightError("frozen planner case request differs from authority")

    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    sources = inventory.get("sources")
    if not isinstance(sources, list):
        raise D5StaticPreflightError("frozen source inventory is invalid")
    source_rows = [
        source
        for source in sources
        if isinstance(source, Mapping) and source.get("path") == relative_source_path
    ]
    if len(source_rows) != 1:
        raise D5StaticPreflightError("frozen planner source is missing or not unique")
    source_row = source_rows[0]
    source_sha256 = source_row.get("sha256")
    source_format = source_row.get("format")
    if (
        not isinstance(source_sha256, str)
        or source_sha256 != authorization.planner_smoke_source_sha256
        or source_format not in {"LAS", "DLIS"}
    ):
        raise D5StaticPreflightError("planner source identity differs from authority")
    source_path = (repo_root / relative_source_path).resolve()
    if not source_path.is_relative_to(repo_root.resolve()):
        raise D5StaticPreflightError("frozen planner source escapes the repository")
    _assert_hash(source_path, authorization.planner_smoke_source_sha256, "source")
    _assert_hash(Path(__file__).resolve(), authorization.planner_smoke_harness_sha256, "harness")
    if _planner_wire_schema_sha256() != authorization.planner_smoke_wire_schema_sha256:
        raise D5StaticPreflightError("production planner wire schema differs from authority")
    return {
        "case_id": selected_case_id,
        "request": request,
        "request_sha256": authorization.planner_smoke_request_sha256,
        "source_key": source_key,
        "source_path": relative_source_path,
        "source_format": source_format.lower(),
        "source_sha256": authorization.planner_smoke_source_sha256,
        "benchmark_sha256": authorization.planner_smoke_benchmark_sha256,
        "source_inventory_sha256": authorization.planner_smoke_source_inventory_sha256,
        "wire_schema_sha256": authorization.planner_smoke_wire_schema_sha256,
        "sdk_max_retries": authorization.planner_smoke_sdk_max_retries,
        "physical_attempt_limit": SMOKE_PLANNER_MAX_PHYSICAL_ATTEMPTS,
    }


def _specialist_observation_input(repo_root: Path, case: Mapping[str, Any]) -> tuple[str, str]:
    """Render a synthetic specialist input using canonical inspection projections."""
    from wellplot.agent.code_mode.enrichment import (
        _existing_tracks,
        inspect_report_context,
    )
    from wellplot.model.authoring import AuthoringDocumentSpec

    role = case["role"]
    if role not in {"report", "section"}:
        raise D5StaticPreflightError("unknown isolated specialist role")
    document = AuthoringDocumentSpec.model_validate(case["document"])
    payload = {
        "request": case["request"],
        "objective": case["objective"],
        "scope": case["scope"],
        "document": document.model_dump(mode="json"),
        "sources": case["sources"],
        "dialogue": case.get("dialogue", []),
        "workflow": case.get("workflow", {"pending": [], "verified_results": []}),
    }
    if role == "report":
        payload["report_inspection"] = inspect_report_context(document, str(case["id"])).model_dump(
            mode="json", exclude={"metadata_bindings"}
        )
    else:
        payload["existing_tracks"] = [
            track.model_dump(mode="json") for track in _existing_tracks(document, case["scope"])
        ]
    manual = repo_root / "docs/research" / f"WELLPLOT_V2_SPECIALIST_{role.upper()}.md"
    return manual.read_text(encoding="utf-8"), json.dumps(payload, ensure_ascii=False)


def _reasoning_mode_observation_input(repo_root: Path, case: Mapping[str, Any]) -> tuple[str, str]:
    """Render one frozen diagnostic cell through its existing canonical boundary."""
    if case.get("role") == "planner":
        return (
            _S03_SYSTEM_PROMPT,
            _s03_observation_prompt(str(case["request"]), case["context"]),
        )
    if case.get("role") == "section":
        return _specialist_observation_input(repo_root, case)
    raise D5StaticPreflightError("reasoning-mode cell has an unknown role")


def _response_agent_observation_input(
    repo_root: Path,
    case: Mapping[str, Any],
    *,
    allow_smoke_fixture: bool = False,
) -> tuple[str, str]:
    """Render one response observation from frozen state and outcome records."""
    is_panel_case = case.get("id") in RESPONSE_AGENT_TURN_IDS
    is_smoke_case = (
        allow_smoke_fixture
        and case.get("id") == RESPONSE_AGENT_SMOKE_CASE_ID
        and case.get("role") == "response_agent"
    )
    if not (is_panel_case or is_smoke_case):
        raise D5StaticPreflightError("response-agent case identity is not frozen")
    document = AuthoringDocumentSpec.model_validate(case["saved_document"])
    payload = {
        "original_request": case["request"],
        "ordered_dialogue": case["dialogue"],
        "saved_document": document.model_dump(mode="json"),
        "inspected_facts": case["inspected_facts"],
        "verified_outcome": case["verified_outcome"],
    }
    manual = repo_root / RESPONSE_AGENT_MANUAL_PATH
    return manual.read_text(encoding="utf-8"), json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def _load_planner_population(repo_root: Path, population: str) -> list[dict[str, Any]]:
    if population in OBSERVATION_POPULATIONS:
        filename, digest, ids, _, _ = _h1_contract(population)
        path = repo_root / filename
        _assert_hash(path, digest, "frozen observation panel")
        cases = json.loads(path.read_text(encoding="utf-8"))
        if population == RESPONSE_AGENT_POPULATION:
            identities = [_response_agent_observation_input(repo_root, case) for case in cases]
            if _sha256_json(identities) != RESPONSE_AGENT_INPUTS_SHA256:
                raise D5StaticPreflightError("response-agent rendered input custody drifted")
            cases = [
                {**case, "turn_id": case["id"], "compiler_status": "NOT_INVOKED"} for case in cases
            ]
        if population == SPECIALIST_POPULATION:
            identities = [_specialist_observation_input(repo_root, case) for case in cases]
            if _sha256_json(identities) != SPECIALIST_INPUTS_SHA256:
                raise D5StaticPreflightError("specialist rendered input custody drifted")
            cases = [
                {**case, "turn_id": case["id"], "compiler_status": "NOT_INVOKED"} for case in cases
            ]
        if population == REASONING_MODE_POPULATION:
            identities = [_reasoning_mode_observation_input(repo_root, case) for case in cases]
            if _sha256_json(identities) != REASONING_MODE_INPUTS_SHA256:
                raise D5StaticPreflightError("reasoning-mode rendered input custody drifted")
            seen_pairs: dict[str, list[dict[str, Any]]] = {}
            for case in cases:
                turn_id = case.get("turn_id")
                role = case.get("role")
                if (
                    turn_id not in REASONING_MODE_ROLE_BY_TURN
                    or REASONING_MODE_ROLE_BY_TURN[turn_id]
                    != ("planner" if role == "planner" else "section_worker")
                    or case.get("condition") not in {"thinking_enabled", "thinking_disabled"}
                    or type(case.get("pair_order")) is not int
                ):
                    raise D5StaticPreflightError("reasoning-mode cell identity drifted")
                compilation = compile_request_contract(str(case["request"]))
                if compilation.status.value != case.get("compiler_status"):
                    raise D5StaticPreflightError("reasoning-mode compiler disposition drifted")
                if role == "planner" and (
                    compilation.status.value
                    not in {"NO_SUPPORTED_SEMANTICS", "EXTRACTION_COMPLETE"}
                    or compilation.requirements.dependencies
                ):
                    raise D5StaticPreflightError("planner diagnostic request is not admissible")
                seen_pairs.setdefault(str(case["pair_id"]), []).append(case)
            if len(seen_pairs) != 6:
                raise D5StaticPreflightError("reasoning-mode panel must contain six pairs")
            for pair_rows in seen_pairs.values():
                if len(pair_rows) != 2 or pair_rows[0]["pair_order"] == pair_rows[1]["pair_order"]:
                    raise D5StaticPreflightError("reasoning-mode pair is incomplete")

                def normalized(row: Mapping[str, Any]) -> dict[str, Any]:
                    return {
                        key: value
                        for key, value in row.items()
                        if key not in {"id", "turn_id", "condition", "pair_order"}
                    }

                if normalized(pair_rows[0]) != normalized(pair_rows[1]):
                    raise D5StaticPreflightError("paired reasoning-mode inputs differ")
            cases = [{**case, "turn_id": case["turn_id"]} for case in cases]
        if tuple(case["turn_id"] for case in cases) != ids:
            raise D5StaticPreflightError("H1 panel order drifted")
        return cases
    return _load_a10_planner_population(repo_root)


def _load_a10_planner_population(repo_root: Path) -> list[dict[str, Any]]:
    """Load the immutable A10 cases without loading numerical samples or gold into prompts."""
    benchmark_path = repo_root / A10_SEM_01_BENCHMARK
    inventory_path = repo_root / A10_SEM_01_SOURCE_INVENTORY
    _assert_hash(benchmark_path, A10_SEM_53_BENCHMARK_SHA256, "A10 benchmark")
    _assert_hash(inventory_path, A10_SEM_53_SOURCE_INVENTORY_SHA256, "A10 source inventory")
    benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    cases = benchmark.get("cases")
    sources = inventory.get("sources")
    if not isinstance(cases, list) or len(cases) != A10_SEM_53_CASE_COUNT:
        raise D5StaticPreflightError("A10 planner population must contain exactly 53 cases")
    if not isinstance(sources, list):
        raise D5StaticPreflightError("A10 source inventory is invalid")
    source_rows = {
        str(row.get("path")): row
        for row in sources
        if isinstance(row, Mapping) and isinstance(row.get("path"), str)
    }
    if len(source_rows) != len(sources):
        raise D5StaticPreflightError("A10 source inventory contains duplicate paths")

    result: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    validated_source_hashes: dict[str, str] = {}
    for item in cases:
        if not isinstance(item, Mapping):
            raise D5StaticPreflightError("A10 planner case is not an object")
        case_id = item.get("id")
        request = item.get("request")
        source_key = item.get("source")
        if (
            not isinstance(case_id, str)
            or not re.fullmatch(r"[A-H]\d{2}", case_id)
            or case_id in seen_ids
            or not isinstance(request, str)
            or not request.strip()
            or not isinstance(source_key, str)
        ):
            raise D5StaticPreflightError("A10 planner case identity or request is invalid")
        seen_ids.add(case_id)
        relative_source_path = A10_SEM_02_SOURCE_PATH_BY_KEY.get(source_key)
        if relative_source_path is None:
            raise D5StaticPreflightError(f"A10 planner case names unknown source: {source_key}")
        source_row = source_rows.get(relative_source_path)
        if source_row is None:
            raise D5StaticPreflightError("A10 planner source is missing from inventory")
        source_sha256 = source_row.get("sha256")
        source_format = source_row.get("format")
        if not isinstance(source_sha256, str) or source_format not in {"LAS", "DLIS"}:
            raise D5StaticPreflightError("A10 planner source identity is invalid")
        source_path = repo_root / relative_source_path
        if not source_path.is_file():
            raise D5StaticPreflightError("A10 planner source is not provisioned")
        if relative_source_path not in validated_source_hashes:
            _assert_hash(source_path, source_sha256, relative_source_path)
            validated_source_hashes[relative_source_path] = source_sha256
        result.append(
            {
                "case_id": case_id,
                "turn_id": f"A10-SEM-53:{case_id}",
                "request": request,
                "request_sha256": hashlib.sha256(request.encode("utf-8")).hexdigest(),
                "source_key": source_key,
                "source_path": relative_source_path,
                "source_format": source_format.lower(),
                "source_sha256": source_sha256,
                "benchmark_class": item.get("class"),
                "benchmark_exposure": item.get("gold"),
                "benchmark_expected": item.get("expected"),
                "diagnostic_case": case_id == A10_SEM_53_DIAGNOSTIC_CASE_ID,
            }
        )
    if len(seen_ids) != A10_SEM_53_CASE_COUNT or A10_SEM_53_DIAGNOSTIC_CASE_ID not in seen_ids:
        raise D5StaticPreflightError("A10 planner population identity is incomplete")
    return result


def _default_planner_smoke_static_checks(
    repo_root: Path,
    authorization: D5Authorization,
    artifact_paths: EvidencePaths,
    *,
    case_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate the selected, exact planner-smoke profile before provider setup."""
    canonical_root = Path("/home/user/projects/well_log_os").resolve()
    if Path.cwd().resolve() != canonical_root or repo_root.resolve() != canonical_root:
        raise D5StaticPreflightError("planner smoke is not running in the canonical checkout")
    if Path(_git(repo_root, "rev-parse", "--show-toplevel")).resolve() != canonical_root:
        raise D5StaticPreflightError("planner smoke Git top-level is not canonical")
    is_qwen4_profile = bool(authorization.planner_smoke_profile)
    is_h1 = authorization.planner_smoke_mode in BOUNDED_SMOKE_MODES
    specialist = authorization.planner_smoke_mode in SPECIALIST_SMOKE_ROLES or (
        authorization.planner_smoke_mode
        in {RESPONSE_AGENT_SMOKE_MODE, REASONING_SECTION_SMOKE_MODE}
    )
    if is_qwen4_profile:
        _validate_qwen4_planner_schema_authority(authorization)
        if _git_porcelain_raw(repo_root) != authorization.expected_worktree_porcelain:
            raise D5StaticPreflightError("Qwen4 planner-schema worktree differs from authority")
    elif not is_h1 and authorization.planner_smoke_mode != SMOKE_PLANNER_KIND:
        raise D5StaticPreflightError("planner-only smoke mode is not authorized")
    if not is_qwen4_profile:
        if authorization.planner_smoke_mode in REASONING_MODE_SMOKE_IDS:
            if _git_porcelain_raw(repo_root) != authorization.expected_worktree_porcelain:
                raise D5StaticPreflightError("reasoning-mode smoke worktree differs from authority")
        else:
            expected = (
                H1_EXPECTED_WORKTREE_PORCELAIN if is_h1 else A10_SEM_02_EXPECTED_WORKTREE_PORCELAIN
            )
            if authorization.expected_worktree_porcelain != expected:
                raise D5StaticPreflightError(
                    "planner smoke worktree allowlist is not the reviewed state"
                )
    case = _planner_smoke_case(repo_root, authorization, case_id=case_id)
    if is_qwen4_profile:
        static_mode = QWEN4_PLANNER_SCHEMA_MODE
    elif specialist or authorization.planner_smoke_mode == REASONING_PLANNER_SMOKE_MODE:
        static_mode = authorization.planner_smoke_mode
    elif is_h1:
        static_mode = _OBSERVATION_SMOKE_PROFILES[authorization.planner_smoke_mode][3]
    else:
        static_mode = "canonical_planner_only_smoke"
    static = _default_smoke_static_checks(
        repo_root,
        authorization,
        artifact_paths,
        expected_worktree_porcelain=authorization.expected_worktree_porcelain,
        expected_schema_sha256=authorization.planner_smoke_wire_schema_sha256,
        mode=static_mode,
        **({"expected_sdk_max_retries": 0} if is_h1 or is_qwen4_profile else {}),
    )
    static.update(
        {
            "planner_entrypoint": (
                None if specialist else "wellplot.agent.code_mode.planner.SemanticPlanner.plan"
            ),
            "planner_smoke_case_id": case["case_id"],
            "planner_smoke_request_sha256": case["request_sha256"],
            "planner_smoke_benchmark_sha256": case["benchmark_sha256"],
            "planner_smoke_source_inventory_sha256": case["source_inventory_sha256"],
            "planner_smoke_source_sha256": case["source_sha256"],
            "planner_smoke_harness_sha256": authorization.planner_smoke_harness_sha256,
            "planner_smoke_wire_schema_sha256": case["wire_schema_sha256"],
            "planner_smoke_sdk_max_retries": case["sdk_max_retries"],
            "planner_smoke_physical_attempt_limit": case["physical_attempt_limit"],
            "expected_worktree_porcelain_sha256": hashlib.sha256(
                authorization.expected_worktree_porcelain.encode("utf-8")
            ).hexdigest(),
        }
    )
    if is_qwen4_profile:
        static.update(
            {
                "planner_smoke_profile": QWEN4_PLANNER_SCHEMA_PROFILE,
                "planner_smoke_profile_fingerprint_sha256": case["benchmark_sha256"],
                "server_origin": "http://192.168.2.140:8080",
                "model_catalog_url": CBL_SCIENTIFIC_MODEL_CATALOG_URL,
                "props_url": CBL_SCIENTIFIC_PROPS_URL,
                "temperature": 0.0,
                "thinking_off": True,
                "max_completion_tokens": CBL_SCIENTIFIC_OUTPUT_TOKENS,
                "logical_generation_call_limit": 1,
                "physical_generation_attempt_limit": 1,
                "worker_generations": 0,
                "response_agent_generations": 0,
                "publication_attempts": 0,
            }
        )
    return static, case


@dataclass(frozen=True, slots=True)
class EvidencePaths:
    """Fresh custody namespace for one D5-4 campaign."""

    root: Path
    campaign_id: str

    @property
    def state(self) -> Path:
        """Return the campaign state path."""
        return self.root / f"{self.campaign_id}{STATE_SUFFIX}"

    @property
    def journal(self) -> Path:
        """Return the append-only campaign journal path."""
        return self.root / f"{self.campaign_id}{JOURNAL_SUFFIX}"

    @property
    def terminal(self) -> Path:
        """Return the immutable terminal artifact path."""
        return self.root / f"{self.campaign_id}{TERMINAL_SUFFIX}"

    @property
    def summary(self) -> Path:
        """Return the bounded campaign summary path."""
        return self.root / f"{self.campaign_id}{SUMMARY_SUFFIX}"

    @property
    def evidence(self) -> Path:
        """Return the redacted per-turn evidence path."""
        return self.root / f"{self.campaign_id}{EVIDENCE_SUFFIX}"

    @property
    def model_io(self) -> Path:
        """Return the optional exact model-I/O custody path."""
        return self.root / f"{self.campaign_id}{MODEL_IO_SUFFIX}"

    @property
    def compile_result(self) -> Path:
        """Return the safe host-facing compile result for binding smoke."""
        return self.root / f"{self.campaign_id}.compile-result.json"

    @property
    def planner_wire(self) -> Path:
        """Return validated planner wire DTOs, one per line."""
        return self.root / f"{self.campaign_id}.planner-wire-response.jsonl"

    @property
    def planner_wire_diagnostics(self) -> Path:
        """Return private raw planner request/response diagnostics."""
        return self.root / f"{self.campaign_id}.planner-wire-diagnostics.jsonl"

    @property
    def request_compilation(self) -> Path:
        """Return the deterministic host request compilation projection."""
        return self.root / f"{self.campaign_id}.request-compilation.json"

    @property
    def planner_context(self) -> Path:
        """Return the sanitized planner context needed for provider-free replay."""
        return self.root / f"{self.campaign_id}.planner-context.json"

    @property
    def section_actions(self) -> Path:
        """Return validated section-worker action DTOs captured for diagnosis."""
        return self.root / f"{self.campaign_id}.section-actions.jsonl"

    @property
    def validated_section_dtos(self) -> Path:
        """Return the private, independently expirable DTO directory."""
        return self.root / f"{self.campaign_id}.validated-section-dtos"

    @property
    def dto_deletion_receipt(self) -> Path:
        """Return the separate authorization receipt for expired DTO deletion."""
        return self.root / f"{self.campaign_id}.dto-deletion.json"

    @property
    def stage_trace(self) -> Path:
        """Return pre-dispatch and planner stage transitions, one per line."""
        return self.root / f"{self.campaign_id}.stage-trace.jsonl"

    @property
    def binding_request(self) -> Path:
        """Return the exact non-scientific binding-smoke request record."""
        return self.root / f"{self.campaign_id}.binding-request.json"

    @property
    def binding_request_compilation(self) -> Path:
        """Return provider-free compilation evidence for the binding request."""
        return self.root / f"{self.campaign_id}.binding-request-compilation.json"

    @property
    def notebook_starting_scaffold(self) -> Path:
        """Return the preserved disposable notebook input for a CBL smoke."""
        return self.root / f"{self.campaign_id}.starting-scaffold.log.yaml"

    @property
    def notebook_saved_document(self) -> Path:
        """Return the canonical notebook publication copied into evidence custody."""
        return self.root / f"{self.campaign_id}.saved.log.yaml"

    @property
    def notebook_report_preview(self) -> Path:
        """Return the report preview emitted by the canonical notebook transaction."""
        return self.root / f"{self.campaign_id}.report-preview.png"

    @property
    def notebook_section_preview(self) -> Path:
        """Return the section preview emitted by the canonical notebook transaction."""
        return self.root / f"{self.campaign_id}.section-preview.png"

    @property
    def notebook_cases_root(self) -> Path:
        """Return the isolated case-artifact root for a multi-case notebook smoke."""
        return self.root / "cases"

    def notebook_case_dir(self, case_id: str) -> Path:
        """Return the case directory for one fixed S06 PQ profile case."""
        if case_id not in (*S06_PQ_CASE_IDS, "composition", "scale", "addition"):
            raise D5HarnessError("unknown S06 PQ case identity")
        return self.notebook_cases_root / case_id.lower().replace("-", "_")

    def all_paths(self) -> tuple[Path, ...]:
        """Return all collision-sensitive paths in deterministic order."""
        return (
            self.state,
            self.journal,
            self.terminal,
            self.summary,
            self.evidence,
            self.model_io,
            self.compile_result,
            self.planner_wire,
            self.planner_wire_diagnostics,
            self.request_compilation,
            self.planner_context,
            self.section_actions,
            self.validated_section_dtos,
            self.dto_deletion_receipt,
            self.stage_trace,
            self.binding_request,
            self.binding_request_compilation,
            self.notebook_starting_scaffold,
            self.notebook_saved_document,
            self.notebook_report_preview,
            self.notebook_section_preview,
            self.notebook_cases_root,
        )


@dataclass(slots=True)
class D5SmokeCallLedger:
    """Bound smoke calls and physical attempts under the canonical call roles."""

    mode: Literal[
        "structured_ready", "binding_compile", "planner_only", "schema_behavior_probe"
    ] = "structured_ready"
    max_logical_calls: int = SMOKE_MAX_LOGICAL_CALLS
    max_physical_attempts: int = SMOKE_MAX_PHYSICAL_ATTEMPTS
    one_shot_observation: bool = False
    logical_calls: int = 0
    physical_attempts: int = 0
    calls_by_role: dict[str, int] = field(default_factory=dict)
    roles_by_index: dict[int, str] = field(default_factory=dict)
    attempts_by_index: dict[int, int] = field(default_factory=dict)
    specialist_role: Literal["report_worker", "section_worker", "response_agent"] | None = None

    def __post_init__(self) -> None:
        """Set the logical-call ceiling for the selected smoke mode."""
        if self.one_shot_observation:
            if self.mode != SMOKE_PLANNER_KIND or self.specialist_role not in {
                None,
                "section_worker",
            }:
                raise D5HarnessError("one-shot observation requires the planner smoke boundary")
            self.max_logical_calls = self.max_physical_attempts = 1
            return
        if self.specialist_role is not None:
            if self.mode != SMOKE_PLANNER_KIND or self.specialist_role not in {
                "report_worker",
                "section_worker",
                "response_agent",
            }:
                raise D5HarnessError("invalid specialist smoke ledger role")
            self.max_logical_calls = self.max_physical_attempts = 1
            return
        if self.mode in {SMOKE_BINDING_KIND, SMOKE_PLANNER_KIND}:
            self.max_logical_calls = (
                SMOKE_PLANNER_ROLE_LIMITS["planner"]
                if self.mode == SMOKE_PLANNER_KIND
                else SMOKE_BINDING_MAX_LOGICAL_CALLS
            )
        elif self.mode == SMOKE_SCHEMA_PROBE_KIND:
            self.max_logical_calls = SCHEMA_PROBE_MAX_LOGICAL_CALLS
            self.max_physical_attempts = SCHEMA_PROBE_MAX_LOGICAL_CALLS
        elif self.mode != "structured_ready":
            raise D5HarnessError("unknown smoke accounting mode")

    def reserve(self) -> int:
        """Reserve the READY smoke call before provider delegation."""
        if self.mode not in {"structured_ready", SMOKE_SCHEMA_PROBE_KIND}:
            raise D5HarnessError("binding smoke calls require canonical role events")
        next_index = self.logical_calls + 1
        if next_index > self.max_logical_calls:
            if self.mode == SMOKE_SCHEMA_PROBE_KIND:
                raise D5CallCapExceeded("schema probe call ceiling rejected before delegation")
            if self.mode == "structured_ready":
                raise D5CallCapExceeded("smoke logical call 2 rejected before delegation")
            raise D5CallCapExceeded("smoke logical call ceiling rejected before delegation")
        self.logical_calls = next_index
        role = "schema_probe" if self.mode == SMOKE_SCHEMA_PROBE_KIND else SMOKE_ROLE
        self.roles_by_index[next_index] = role
        self.calls_by_role[role] = self.calls_by_role.get(role, 0) + 1
        self.attempts_by_index[next_index] = 0
        return next_index

    def record_canonical_call_started(self, index: int, role: str) -> None:
        """Admit a canonical planner/worker call before provider delegation."""
        if self.mode not in {SMOKE_BINDING_KIND, SMOKE_PLANNER_KIND}:
            raise D5HarnessError("canonical role events require binding-smoke mode")
        if index != self.logical_calls + 1:
            raise D5HarnessError("binding smoke logical identity is not sequential")
        role_limits = (
            SMOKE_PLANNER_ROLE_LIMITS
            if self.mode == SMOKE_PLANNER_KIND
            else SMOKE_BINDING_ROLE_LIMITS
        )
        if self.mode == SMOKE_PLANNER_KIND and self.specialist_role is not None:
            role_limits = {self.specialist_role: 1}
        if role not in role_limits:
            raise D5CallCapExceeded("binding smoke generation role is not authorized")
        if self.logical_calls >= self.max_logical_calls:
            if self.mode == SMOKE_PLANNER_KIND:
                raise D5CallCapExceeded(
                    "planner-only correction budget exhausted before provider delegation"
                )
            raise D5CallCapExceeded("binding smoke logical call 5 rejected before delegation")
        role_count = self.calls_by_role.get(role, 0)
        if role_count >= role_limits[role]:
            raise D5CallCapExceeded(f"binding smoke {role} call limit rejected before delegation")
        self.logical_calls = index
        self.roles_by_index[index] = role
        self.calls_by_role[role] = role_count + 1
        self.attempts_by_index[index] = 0

    def validate_call_event(self, index: int, role: str | None) -> None:
        """Reject lifecycle events that do not match an admitted call identity."""
        if self.roles_by_index.get(index) != role:
            raise D5HarnessError("binding smoke lifecycle event identity mismatch")

    def physical_attempt(self, logical_index: int) -> int:
        """Count an SDK attempt under the mode-specific per-call ceiling."""
        role = self.roles_by_index.get(logical_index)
        if role is None:
            raise D5HarnessError("smoke physical attempt references unknown call")
        next_attempt = self.attempts_by_index[logical_index] + 1
        if self.one_shot_observation or (
            self.mode == SMOKE_PLANNER_KIND and self.specialist_role == "response_agent"
        ):
            limit = 1
        elif self.mode == SMOKE_PLANNER_KIND:
            limit = SMOKE_PLANNER_MAX_PHYSICAL_ATTEMPTS_PER_REQUEST
        elif self.mode == SMOKE_BINDING_KIND:
            limit = SMOKE_BINDING_MAX_PHYSICAL_ATTEMPTS_PER_CALL
        elif self.mode == SMOKE_SCHEMA_PROBE_KIND:
            limit = 1
        else:
            limit = self.max_physical_attempts
        if next_attempt > limit:
            if self.mode == SMOKE_PLANNER_KIND:
                raise D5CallCapExceeded("planner-only smoke forbids transport retries")
            raise D5CallCapExceeded("smoke physical attempt 4 rejected before delegation")
        self.attempts_by_index[logical_index] = next_attempt
        self.physical_attempts = next_attempt
        if self.mode in {
            SMOKE_BINDING_KIND,
            SMOKE_PLANNER_KIND,
            SMOKE_SCHEMA_PROBE_KIND,
        }:
            self.physical_attempts = sum(self.attempts_by_index.values())
        return next_attempt


@dataclass(slots=True)
class D5SmokeCustody:
    """Persist one non-scientific smoke result without scientific STARTED state."""

    paths: EvidencePaths
    authorization: D5Authorization
    state: dict[str, Any]
    ledger: D5SmokeCallLedger = field(default_factory=D5SmokeCallLedger)
    terminal_written: bool = False

    @classmethod
    def start(
        cls,
        paths: EvidencePaths,
        *,
        authorization: D5Authorization,
        static_preflight: Mapping[str, Any],
        readiness: D5ReadinessProjectionProtocol,
        endpoint_calls: int,
        smoke_kind: str = "structured_ready",
        source_asset_identities: Sequence[Mapping[str, Any]] = (),
        binding_input_preflighted: bool = False,
    ) -> D5SmokeCustody:
        """Create smoke custody only after static checks and readiness pass."""
        if authorization.section_action_capture_mode != "off" or (
            smoke_kind == SMOKE_SCHEMA_PROBE_KIND
        ):
            _prepare_private_campaign_root(paths.root)
        ensure_fresh_namespace(
            paths,
            existing_allowed=(
                (paths.binding_request, paths.binding_request_compilation)
                if binding_input_preflighted
                else ()
            ),
        )
        safe_asset_identities = _sanitize_source_asset_identities(source_asset_identities)
        ledger_mode = (
            smoke_kind
            if smoke_kind in {SMOKE_BINDING_KIND, SMOKE_PLANNER_KIND, SMOKE_SCHEMA_PROBE_KIND}
            else "structured_ready"
        )
        custody_mode = (
            "canonical_planner_only_smoke"
            if smoke_kind == SMOKE_PLANNER_KIND
            else "canonical_backend_schema_probe"
            if smoke_kind == SMOKE_SCHEMA_PROBE_KIND
            else "canonical_live_smoke"
        )
        observation_role = SPECIALIST_SMOKE_ROLES.get(authorization.planner_smoke_mode)
        if authorization.planner_smoke_mode == REASONING_SECTION_SMOKE_MODE:
            observation_role = "section"
        if authorization.planner_smoke_mode == RESPONSE_AGENT_SMOKE_MODE:
            observation_role = "response_agent"
        ledger = D5SmokeCallLedger(
            mode=ledger_mode,
            one_shot_observation=(
                authorization.planner_smoke_mode in REASONING_MODE_SMOKE_IDS
                or authorization.planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE
            ),
            specialist_role=(
                None
                if observation_role is None
                else observation_role
                if observation_role == "response_agent"
                else observation_role + "_worker"
            ),
        )
        state = {
            "experiment_version": D5_EXPERIMENT_VERSION,
            "mode": custody_mode,
            "smoke_kind": smoke_kind,
            "campaign_id": paths.campaign_id,
            "authorization_id": authorization.authorization_id,
            "status": "SMOKE_STARTED",
            "provider": authorization.provider,
            "model": authorization.model,
            "endpoint_calls": endpoint_calls,
            "identity_endpoint_calls": endpoint_calls,
            "logical_generation_calls": 0,
            "physical_generation_attempts": 0,
            "provider_calls": 0,
            "model_calls": 0,
            "logical_generation_call_limit": ledger.max_logical_calls,
            "physical_generation_attempt_limit": ledger.max_physical_attempts,
            "scientific_population_loaded": False,
            "scientific_campaign_started": False,
            "readiness": readiness.as_dict(),
            "static_preflight": dict(static_preflight),
            "source_asset_identities": safe_asset_identities,
        }
        if ledger.mode in {SMOKE_BINDING_KIND, SMOKE_PLANNER_KIND, SMOKE_SCHEMA_PROBE_KIND}:
            state["logical_calls_by_role"] = {}
            if authorization.section_action_capture_mode != "off":
                state["section_action_capture_mode"] = authorization.section_action_capture_mode
                state["validated_dto_retention_days"] = 30
        if ledger.mode == SMOKE_PLANNER_KIND:
            state.update(
                {
                    "logical_planner_invocations": 0,
                    "initial_generation_requests": 0,
                    "correction_generation_requests": 0,
                    "initial_physical_generation_requests": 0,
                    "correction_physical_generation_requests": 0,
                    "transport_retries": 0,
                    "correction_path_entered": False,
                    "first_pass_schema_valid": None,
                    "eventual_schema_valid": False,
                    "correction_success": False,
                    "final_structured_output_status": "NOT_REACHED",
                    "planner_wire_diagnostic_capture_status": "READY",
                    "planner_wire_diagnostic_records": 0,
                }
            )
        if ledger.mode == SMOKE_SCHEMA_PROBE_KIND:
            state.update(
                {
                    "schema_probe_max_logical_calls": SCHEMA_PROBE_MAX_LOGICAL_CALLS,
                    "schema_probe_results": [],
                    "planner_wire_diagnostic_capture_status": "READY",
                    "planner_wire_diagnostic_records": 0,
                }
            )
        if not evidence_is_redacted(state):
            raise D5HarnessError("smoke state redaction failure")
        _atomic_json(paths.state, state, exclusive=True)
        _append_jsonl(
            paths.journal,
            {
                "event": "smoke_started",
                "mode": custody_mode,
                "campaign_id": paths.campaign_id,
                "authorization_id": authorization.authorization_id,
                "status": "SMOKE_STARTED",
            },
            exclusive=True,
        )
        paths.model_io.touch(exist_ok=False)
        if ledger.mode in {SMOKE_PLANNER_KIND, SMOKE_SCHEMA_PROBE_KIND}:
            _write_private_exclusive(paths.planner_wire_diagnostics, b"")
        return cls(
            paths=paths,
            authorization=authorization,
            state=state,
            ledger=ledger,
        )

    @classmethod
    def pre_smoke_failure(
        cls,
        paths: EvidencePaths,
        *,
        authorization: D5Authorization,
        static_preflight: Mapping[str, Any],
        endpoint_calls: int,
        reason: str,
        binding_input_preflighted: bool = False,
        smoke_kind: str | None = None,
    ) -> D5SmokeCustody:
        """Create durable pre-smoke evidence without asserting smoke started."""
        if authorization.section_action_capture_mode != "off":
            _prepare_private_campaign_root(paths.root)
        ensure_fresh_namespace(
            paths,
            existing_allowed=(
                (paths.binding_request, paths.binding_request_compilation)
                if binding_input_preflighted
                else ()
            ),
        )
        state = {
            "experiment_version": D5_EXPERIMENT_VERSION,
            "mode": (
                "canonical_planner_only_smoke"
                if smoke_kind == SMOKE_PLANNER_KIND
                else "canonical_backend_schema_probe"
                if smoke_kind == SMOKE_SCHEMA_PROBE_KIND
                else "canonical_live_smoke"
            ),
            "campaign_id": paths.campaign_id,
            "authorization_id": authorization.authorization_id,
            "status": "SMOKE_NOT_STARTED",
            "provider": authorization.provider,
            "model": authorization.model,
            "endpoint_calls": endpoint_calls,
            "identity_endpoint_calls": endpoint_calls,
            "logical_generation_calls": 0,
            "physical_generation_attempts": 0,
            "provider_calls": 0,
            "model_calls": 0,
            "scientific_population_loaded": False,
            "scientific_campaign_started": False,
            "readiness": None,
            "static_preflight": dict(static_preflight),
            "reason": reason,
        }
        if smoke_kind is not None:
            state["smoke_kind"] = smoke_kind
        if not evidence_is_redacted(state):
            raise D5HarnessError("smoke state redaction failure")
        _atomic_json(paths.state, state, exclusive=True)
        _append_jsonl(
            paths.journal,
            {
                "event": "smoke_not_started",
                "mode": state["mode"],
                "campaign_id": paths.campaign_id,
                "authorization_id": authorization.authorization_id,
                "status": "SMOKE_NOT_STARTED",
                "endpoint_calls": endpoint_calls,
                "reason": reason,
            },
            exclusive=True,
        )
        paths.model_io.touch(exist_ok=False)
        return cls(paths=paths, authorization=authorization, state=state)

    def record_binding_request(self, request: str) -> None:
        """Persist the exact safe engineering request before compiling it."""
        request_hash = hashlib.sha256(request.encode("utf-8")).hexdigest()
        request_record = {
            "smoke_kind": SMOKE_BINDING_KIND,
            "request_sha256": request_hash,
            "request": request,
        }
        if not evidence_is_redacted(request_record):
            raise D5HarnessError("binding-smoke input redaction failure")
        _atomic_json(self.paths.binding_request, request_record, exclusive=True)

    def record_binding_request_compilation(
        self,
        compilation: RequestCompilationResult,
    ) -> None:
        """Persist the deterministic provider-free request compilation result."""
        compilation_record = compilation.model_dump(mode="json")
        if not evidence_is_redacted(compilation_record):
            raise D5HarnessError("binding-smoke compilation redaction failure")
        _atomic_json(
            self.paths.binding_request_compilation,
            compilation_record,
            exclusive=True,
        )

    def record_unexpected_host_exception(
        self,
        error: BaseException,
        *,
        last_completed_stage: str,
        event_name: str = "BINDING_SMOKE_HOST_EXCEPTION",
    ) -> None:
        """Record bounded exception location without locals or traceback text."""
        traceback = error.__traceback__
        last_frame = None
        while traceback is not None:
            last_frame = traceback.tb_frame
            line_number = traceback.tb_lineno
            traceback = traceback.tb_next
        if last_frame is None:
            location = {
                "source_file_basename": None,
                "function": None,
                "line_number": None,
            }
        else:
            location = {
                "source_file_basename": Path(last_frame.f_code.co_filename).name,
                "function": last_frame.f_code.co_name,
                "line_number": line_number,
            }
        self.record_planner_observability(
            {
                "event": event_name,
                "exception_type": type(error).__name__,
                "exception_module": type(error).__module__,
                **location,
                "last_completed_stage": last_completed_stage,
            }
        )

    def record_section_action(self, event: Mapping[str, Any]) -> None:
        """Persist one bounded, schema-validated worker action DTO."""
        mode = self.authorization.section_action_capture_mode
        if mode != "off":
            self._record_section_action_observation(event, mode=mode)
            return
        action = event.get("action")
        if not isinstance(action, Mapping):
            raise D5HarnessError("validated section action is not an object")
        row = {
            "event": "SECTION_ACTION_VALIDATED",
            "attempt": event.get("attempt"),
            "response_schema": "SectionSemanticActionResponse",
        }
        encoded = json.dumps(row, sort_keys=True, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > MAX_SECTION_ACTION_EVIDENCE_BYTES:
            raise D5HarnessError("validated section action evidence exceeds its bound")
        if not evidence_is_redacted(row):
            raise D5HarnessError("validated section action redaction failure")
        with self.paths.section_actions.open("a", encoding="utf-8") as handle:
            handle.write(encoded + "\n")

    def _record_section_action_observation(self, event: Mapping[str, Any], *, mode: str) -> None:
        """Retain opt-in metadata and, when authorized, one complete screened DTO."""
        name = event.get("event")
        created_dto: Path | None = None
        if name in {
            "SECTION_ACTION_SCHEMA_VALIDATED",
            "SECTION_ACTION_CONTRACT_RESULT",
            "SECTION_ACTION_VALIDATED",
        }:
            allowed = {
                "event",
                "event_version",
                "worker_role",
                "task_index",
                "attempt",
                "logical_call_index",
                "response_schema",
                "dto_sha256",
                "dto_size_bytes",
                "snapshot_id",
                "request_sha256",
                "work_contract_sha256",
                "operation_contract_sha256",
                "validation_result_sha256",
                "capture_state",
                "contract_outcome",
                "diagnostic_code",
                "mismatch",
            }
            row = {key: value for key, value in event.items() if key in allowed}
            index = row.get("logical_call_index")
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or self.ledger.roles_by_index.get(index) != "section_worker"
            ):
                raise D5HarnessError("section observation call identity mismatch")
            if row.get("worker_role") != "section_worker" or row.get("attempt") not in {1, 2}:
                raise D5HarnessError("section observation identity is invalid")
            if (
                not isinstance(row.get("task_index"), int)
                or isinstance(row["task_index"], bool)
                or row["task_index"] < 0
            ):
                raise D5HarnessError("section observation task identity is invalid")
            if row.get("event_version") != "wellplot.section-action-observation.v1":
                raise D5HarnessError("section observation version is invalid")
            if row.get("response_schema") not in {
                "ReconstructSectionAction",
                "AddTrackAction",
                "AddTracksAction",
                "UpdateCurveScaleAction",
                "AddFillAction",
            }:
                raise D5HarnessError("section observation schema is invalid")
            if not isinstance(row.get("dto_size_bytes"), int) or row["dto_size_bytes"] < 0:
                raise D5HarnessError("section observation size is invalid")
            if not isinstance(row.get("dto_sha256"), str) or not re.fullmatch(
                r"[0-9a-f]{64}", row["dto_sha256"]
            ):
                raise D5HarnessError("section observation digest is invalid")
            for field_name in (
                "request_sha256",
                "work_contract_sha256",
                "operation_contract_sha256",
                "validation_result_sha256",
            ):
                digest = row.get(field_name)
                if digest is not None and (
                    not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                ):
                    raise D5HarnessError("section evidence digest is invalid")
            if row.get("snapshot_id") is not None and not isinstance(row["snapshot_id"], str):
                raise D5HarnessError("section snapshot identity is invalid")
            if name == "SECTION_ACTION_SCHEMA_VALIDATED":
                expected_state = "complete" if mode == "validated_dto" else "metadata_only"
                if (
                    row.get("capture_state") != expected_state
                    or row.get("contract_outcome") != "NOT_EVALUATED"
                ):
                    raise D5HarnessError("section observation capture state is invalid")
                if mode == "diagnostics" and "action" in event:
                    raise D5HarnessError("diagnostics-only capture cannot retain a DTO")
            if name == "SECTION_ACTION_SCHEMA_VALIDATED" and mode == "validated_dto":
                action = event.get("action")
                if not isinstance(action, Mapping):
                    raise D5HarnessError("complete validated action is unavailable")
                encoded = json.dumps(
                    action, sort_keys=True, separators=(",", ":"), ensure_ascii=True
                ).encode("utf-8")
                if hashlib.sha256(encoded).hexdigest() != row["dto_sha256"] or len(
                    encoded
                ) != row.get("dto_size_bytes"):
                    raise D5HarnessError("validated action digest mismatch")
                directory = self.paths.validated_section_dtos
                filename = f"task-{row['task_index']}-call-{index}-attempt-{row['attempt']}.json"
                destination = directory / filename
                now = _utc_now()
                complete_metadata = {
                    "authorization_id": self.authorization.authorization_id,
                    "campaign_id": self.paths.campaign_id,
                    "dto_path": destination.relative_to(self.paths.root).as_posix(),
                    "captured_at_utc": now.isoformat(),
                    "retention_until_utc": (now + timedelta(days=30)).isoformat(),
                    "retention_days": 30,
                }
                full_size = len(
                    json.dumps(
                        {**row, **complete_metadata, "action": action},
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=True,
                    ).encode("utf-8")
                )
                reason = None
                if full_size > MAX_SECTION_ACTION_EVIDENCE_BYTES:
                    reason = "DTO_OVERSIZE"
                elif not _safe_validated_action(action):
                    reason = "DTO_SCREENING_REJECTED"
                if reason is not None:
                    row["capture_state"] = "INCOMPLETE"
                    row["capture_failure"] = reason
                    self._append_section_observation(row)
                    raise D5HarnessError("validated action capture rejected")
                directory.mkdir(mode=0o700, exist_ok=True)
                _require_private_directory(directory)
                _write_private_exclusive(destination, encoded)
                created_dto = destination
                row.update(complete_metadata)
        else:
            raise D5HarnessError("unknown section observation event")
        try:
            self._append_section_observation(row)
        except Exception:
            if created_dto is not None:
                created_dto.unlink()
            raise

    def _append_section_observation(self, row: Mapping[str, Any]) -> None:
        """Append bounded observation metadata without persisting model-controlled text."""
        bounded = dict(row)
        bounded.update(
            {
                "authorization_id": self.authorization.authorization_id,
                "campaign_id": self.paths.campaign_id,
            }
        )
        encoded = json.dumps(
            bounded, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ).encode("utf-8")
        if len(encoded) > MAX_SECTION_ACTION_EVIDENCE_BYTES or not _safe_validated_action(bounded):
            raise D5HarnessError("section observation metadata rejected")
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.paths.section_actions, flags, 0o600)
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid()
            ):
                raise D5HarnessError("section observation file is not private")
            with os.fdopen(fd, "ab", closefd=False) as handle:
                handle.write(encoded + b"\n")
        finally:
            os.close(fd)

    def record_readiness(self, readiness: D5ReadinessProjectionProtocol) -> None:
        """Persist the bounded readiness projection before generation."""
        self.state["readiness"] = readiness.as_dict()
        _atomic_json(self.paths.state, self.state)

    def record_model_io(self, row: Mapping[str, Any]) -> None:
        """Persist observer output under the smoke namespace."""
        bounded = dict(row)
        bounded.update(
            {
                "campaign_id": self.paths.campaign_id,
                "authorization_id": self.authorization.authorization_id,
                "turn_id": (
                    SMOKE_SCHEMA_PROBE_TURN_ID
                    if self.state.get("smoke_kind") == SMOKE_SCHEMA_PROBE_KIND
                    else SMOKE_TURN_ID
                ),
            }
        )
        if not evidence_is_redacted(bounded):
            raise D5HarnessError("smoke model-I/O redaction failure")
        with self.paths.model_io.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(bounded, sort_keys=True, separators=(",", ":")) + "\n")

    def record_planner_wire_diagnostic(self, row: Mapping[str, Any]) -> None:
        """Persist exact planner wire evidence in a private bounded artifact."""
        if self.state.get("smoke_kind") not in {
            SMOKE_PLANNER_KIND,
            SMOKE_SCHEMA_PROBE_KIND,
        }:
            raise D5HarnessError("raw structured-wire diagnostics require smoke custody")
        encoded = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
        record = encoded + b"\n"
        if len(record) > MAX_PLANNER_DIAGNOSTIC_RECORD_BYTES:
            self._fail_planner_wire_diagnostics("RECORD_LIMIT_EXCEEDED")
            raise D5HarnessError("planner wire diagnostic record limit exceeded")
        flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.paths.planner_wire_diagnostics, flags)
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid()
            ):
                self._fail_planner_wire_diagnostics("PRIVATE_FILE_CHECK_FAILED")
                raise D5HarnessError("planner wire diagnostic file is not private")
            if info.st_size + len(record) > MAX_PLANNER_DIAGNOSTIC_FILE_BYTES:
                self._fail_planner_wire_diagnostics("FILE_LIMIT_EXCEEDED")
                raise D5HarnessError("planner wire diagnostic file limit exceeded")
            with os.fdopen(fd, "ab", closefd=False) as handle:
                handle.write(record)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            os.close(fd)
        self.state["planner_wire_diagnostic_records"] = (
            int(self.state.get("planner_wire_diagnostic_records", 0)) + 1
        )
        _atomic_json(self.paths.state, self.state)

    def _fail_planner_wire_diagnostics(self, reason: str) -> None:
        self.state["planner_wire_diagnostic_capture_status"] = "INCOMPLETE"
        self.state["planner_wire_diagnostic_failure"] = reason
        _atomic_json(self.paths.state, self.state)

    def record_bounded_model_io(self, row: Mapping[str, Any]) -> None:
        """Persist request/response hashes and metadata without raw payloads."""
        allowed = {
            "event",
            "turn_id",
            "logical_call_index",
            "role",
            "model",
            "physical_attempt",
            "request_sha256",
            "response_sha256",
            "http_status",
            "engine_outcome",
            "failure_category",
            "response_reason",
            "validation_shape",
            "termination_kind",
            "exception_type",
            "exception_module",
        }
        bounded = {key: row[key] for key in allowed if key in row}
        smoke_kind = self.state.get("smoke_kind")
        if smoke_kind == SMOKE_PLANNER_KIND:
            logical_index = bounded.get("logical_call_index")
            if isinstance(logical_index, int) and not isinstance(logical_index, bool):
                bounded["generation_purpose"] = _planner_generation_purpose(logical_index)
        turn_id = (
            self.authorization.planner_smoke_case_id
            if self.ledger.specialist_role
            else (
                SMOKE_PLANNER_TURN_ID
                if smoke_kind == SMOKE_PLANNER_KIND
                else SMOKE_BINDING_TURN_ID
                if smoke_kind == SMOKE_BINDING_KIND
                else SMOKE_TURN_ID
            )
        )
        bounded.update(
            {
                "campaign_id": self.paths.campaign_id,
                "authorization_id": self.authorization.authorization_id,
                "turn_id": turn_id,
            }
        )
        if not evidence_is_redacted(bounded):
            raise D5HarnessError("smoke model-I/O redaction failure")
        with self.paths.model_io.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(bounded, sort_keys=True, separators=(",", ":")) + "\n")

    def record_planner_observability(self, event: Mapping[str, Any]) -> None:
        """Route opt-in canonical planner events to bounded, replayable artifacts."""
        name = event.get("event")
        if name in {"PLANNER_GENERATION_PASS", "RESPONSE_AGENT_GENERATION_PASS"}:
            row = {
                "attempt": event.get("attempt"),
                "response_schema": event.get("response_schema"),
                "validated_response": event.get("validated_response"),
            }
            if not evidence_is_redacted(row):
                raise D5HarnessError("planner wire response redaction failure")
            with self.paths.planner_wire.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
            return
        if name == "REQUEST_COMPILATION_PASS":
            payload = {"result": event.get("result")}
            if not evidence_is_redacted(payload):
                raise D5HarnessError("request compilation redaction failure")
            _atomic_json(self.paths.request_compilation, payload, exclusive=True)
            return
        if name == "PLANNER_CONTEXT":
            payload = _sanitize_planner_context(event.get("context"))
            payload["source_asset_identities"] = self.state.get("source_asset_identities", [])
            if not evidence_is_redacted(payload):
                raise D5HarnessError("planner context redaction failure")
            _atomic_json(self.paths.planner_context, payload, exclusive=True)
            return
        bounded = dict(event)
        if not evidence_is_redacted(bounded):
            raise D5HarnessError("planner stage trace redaction failure")
        with self.paths.stage_trace.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(bounded, sort_keys=True, separators=(",", ":")) + "\n")

    def record_compile_result(self, result: object) -> None:
        """Persist public compile diagnostics even when the graph dispatched no workers."""
        diagnostics = [item.model_dump(mode="json") for item in getattr(result, "diagnostics", ())]
        workers = [item.model_dump(mode="json") for item in getattr(result, "workers", ())]
        metrics = getattr(result, "metrics", None)
        payload = {
            "success": bool(getattr(result, "success", False)),
            "diagnostics": diagnostics,
            "workers": workers,
            "metrics": None if metrics is None else metrics.model_dump(mode="json"),
            "obligations": [
                item.model_dump(mode="json") for item in getattr(result, "obligations", ())
            ],
            "merged_intent_present": getattr(result, "merged_intent", None) is not None,
        }
        if not evidence_is_redacted(payload):
            raise D5HarnessError("compile result redaction failure")
        _atomic_json(self.paths.compile_result, payload, exclusive=True)

    def record_attempt(self, logical_index: int) -> None:
        """Persist one physical attempt after the observer accepts it."""
        attempt = self.ledger.physical_attempt(logical_index)
        binding_event = self.ledger.mode in {
            SMOKE_BINDING_KIND,
            SMOKE_PLANNER_KIND,
            SMOKE_SCHEMA_PROBE_KIND,
        }
        row = {
            "event": "smoke_physical_attempt",
            "campaign_id": self.paths.campaign_id,
            "authorization_id": self.authorization.authorization_id,
            "logical_call_index": logical_index,
            "physical_attempt": attempt,
        }
        if binding_event:
            row["generation_role"] = self.ledger.roles_by_index[logical_index]
            self.state["physical_generation_attempts"] = self.ledger.physical_attempts
            if self.ledger.mode == SMOKE_PLANNER_KIND:
                purpose = _planner_generation_purpose(logical_index)
                row["generation_purpose"] = purpose
                counter = (
                    "initial_physical_generation_requests"
                    if logical_index == 1
                    else "correction_physical_generation_requests"
                )
                self.state[counter] = int(self.state.get(counter, 0)) + 1
                if attempt > 1:
                    self.state["transport_retries"] = (
                        int(self.state.get("transport_retries", 0)) + 1
                    )
            elif self.ledger.mode == SMOKE_SCHEMA_PROBE_KIND and attempt > 1:
                raise D5CallCapExceeded("schema probe forbids SDK transport retries")
            _atomic_json(self.paths.state, self.state)
        _append_jsonl(
            self.paths.journal,
            row,
        )

    def record_binding_call_started(self, event: Mapping[str, Any]) -> None:
        """Record a canonical logical index and role before provider delegation."""
        smoke_kind = self.state.get("smoke_kind")
        if smoke_kind not in {SMOKE_BINDING_KIND, SMOKE_PLANNER_KIND}:
            raise D5HarnessError("canonical smoke callback used outside role-accounted mode")
        index = int(event["index"])
        role = str(event.get("generation_role", ""))
        self.ledger.record_canonical_call_started(index, role)
        self.state["logical_generation_calls"] = self.ledger.logical_calls
        self.state["logical_calls_by_role"] = dict(self.ledger.calls_by_role)
        generation_purpose = None
        if self.ledger.mode == SMOKE_PLANNER_KIND:
            generation_purpose = _planner_generation_purpose(index)
            counter = (
                "initial_generation_requests" if index == 1 else "correction_generation_requests"
            )
            self.state[counter] = int(self.state.get(counter, 0)) + 1
        _atomic_json(self.paths.state, self.state)
        row = {
            "event": "logical_call_started",
            "mode": smoke_kind,
            "campaign_id": self.paths.campaign_id,
            "authorization_id": self.authorization.authorization_id,
            "logical_call_index": index,
            "generation_role": role,
            "provider": event.get("provider"),
            "model": event.get("model"),
        }
        if generation_purpose is not None:
            row["generation_purpose"] = generation_purpose
        _append_jsonl(self.paths.journal, row)

    def record_binding_call_completed(self, event: Mapping[str, Any]) -> None:
        """Record bounded completion metadata for one admitted canonical call."""
        index = int(event.get("index", 0))
        role = str(event.get("generation_role", ""))
        self.ledger.validate_call_event(index, role)
        _append_jsonl(
            self.paths.journal,
            {
                "event": "logical_call_completed",
                "mode": self.state["smoke_kind"],
                "campaign_id": self.paths.campaign_id,
                "authorization_id": self.authorization.authorization_id,
                "logical_call_index": index,
                "generation_role": role,
                **(
                    {"generation_purpose": _planner_generation_purpose(index)}
                    if self.ledger.mode == SMOKE_PLANNER_KIND
                    else {}
                ),
                "outcome": event.get("outcome"),
                "failure_category": event.get("failure_category"),
            },
        )

    def record_binding_call_aborted(self, event: Mapping[str, Any]) -> None:
        """Record bounded termination metadata for one admitted canonical call."""
        index = int(event.get("index", 0))
        role = str(event.get("generation_role", ""))
        self.ledger.validate_call_event(index, role)
        _append_jsonl(
            self.paths.journal,
            {
                "event": "logical_call_aborted",
                "mode": self.state["smoke_kind"],
                "campaign_id": self.paths.campaign_id,
                "authorization_id": self.authorization.authorization_id,
                "logical_call_index": index,
                "generation_role": role,
                **(
                    {"generation_purpose": _planner_generation_purpose(index)}
                    if self.ledger.mode == SMOKE_PLANNER_KIND
                    else {}
                ),
                "termination_kind": event.get("termination_kind"),
                "exception_type": event.get("exception_type"),
                "exception_module": event.get("exception_module"),
            },
        )

    def bind_binding_smoke_observability(self, adapter: object) -> None:
        """Bind canonical lifecycle callbacks to role-accounted smoke custody."""
        smoke_kind = self.state.get("smoke_kind")
        if smoke_kind not in {SMOKE_BINDING_KIND, SMOKE_PLANNER_KIND}:
            raise D5HarnessError("role-accounted smoke wiring requires canonical smoke custody")
        binders = {
            "bind_call_started": self.record_binding_call_started,
            "bind_call_completed": self.record_binding_call_completed,
            "bind_call_aborted": self.record_binding_call_aborted,
            "bind_physical_attempt": self.record_attempt,
            "bind_model_io": self.record_bounded_model_io,
        }
        for name, callback in binders.items():
            binder = getattr(adapter, name, None)
            if not callable(binder):
                raise D5HarnessError("canonical binding-smoke observer is unavailable")
            binder(callback)
        if smoke_kind == SMOKE_PLANNER_KIND:
            planner_binder = getattr(adapter, "bind_planner_diagnostic", None)
            if not callable(planner_binder):
                raise D5HarnessError("canonical planner diagnostic observer is unavailable")
            planner_binder(self.record_planner_wire_diagnostic)
        set_active_turn = getattr(adapter, "set_active_turn", None)
        if not callable(set_active_turn):
            raise D5HarnessError("canonical binding-smoke observer is unavailable")
        turn_id = (
            self.authorization.planner_smoke_case_id
            if self.ledger.specialist_role
            else (
                SMOKE_PLANNER_TURN_ID if smoke_kind == SMOKE_PLANNER_KIND else SMOKE_BINDING_TURN_ID
            )
        )
        set_active_turn(turn_id)

    def finish(
        self,
        outcome: str,
        *,
        reason: str | None = None,
        failure_boundary: str | None = None,
    ) -> dict[str, Any]:
        """Seal one bounded smoke terminal and its digest summary."""
        allowed = {
            "SMOKE_PASS",
            "SMOKE_ENVIRONMENT_BLOCKED",
            "SMOKE_NOT_READY",
            "SMOKE_PROVIDER_INCONCLUSIVE",
            "SMOKE_HARNESS_FAIL",
            "SMOKE_CONTRACT_FAIL",
        }
        if outcome not in allowed or self.terminal_written or self.paths.terminal.exists():
            raise D5HarnessError("invalid or duplicate smoke terminal")
        dto_paths: list[Path] = []
        if (
            self.paths.validated_section_dtos.is_symlink()
            or self.paths.validated_section_dtos.exists()
        ):
            if self.authorization.section_action_capture_mode != "validated_dto":
                raise D5HarnessError("validated DTO capture was not authorized")
            _require_private_directory(self.paths.validated_section_dtos)
            dto_paths = sorted(self.paths.validated_section_dtos.iterdir())
        for path in dto_paths:
            info = path.lstat()
            if (
                not re.fullmatch(r"task-\d+-call-\d+-attempt-[12]\.json", path.name)
                or path.is_symlink()
                or not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid()
            ):
                raise D5HarnessError("validated DTO file is not private")
        if dto_paths and not self.paths.section_actions.is_file():
            raise D5HarnessError("validated DTO metadata is unavailable")
        if (
            self.authorization.section_action_capture_mode == "validated_dto"
            and self.paths.section_actions.is_file()
        ):
            captured: dict[str, str] = {}
            for line in self.paths.section_actions.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if (
                    row.get("event") == "SECTION_ACTION_SCHEMA_VALIDATED"
                    and row.get("capture_state") == "complete"
                ):
                    relative = str(row.get("dto_path", ""))
                    if relative in captured:
                        raise D5HarnessError("duplicate validated DTO metadata")
                    captured[relative] = str(row.get("dto_sha256", ""))
            actual = {path.relative_to(self.paths.root).as_posix(): path for path in dto_paths}
            if set(actual) != set(captured):
                raise D5HarnessError("validated DTO custody set does not match metadata")
            if any(_sha256_file(path) != captured[relative] for relative, path in actual.items()):
                raise D5HarnessError("validated DTO custody digest mismatch")
        state = json.loads(self.paths.state.read_text(encoding="utf-8"))
        endpoint_calls = int(state.get("endpoint_calls", 0))
        if failure_boundary is not None:
            state["failure_boundary"] = failure_boundary
        state.update(
            {
                "status": "SMOKE_TERMINAL",
                "outcome": outcome,
                "reason": reason,
                "logical_generation_calls": self.ledger.logical_calls,
                "physical_generation_attempts": self.ledger.physical_attempts,
                "provider_calls": self.ledger.logical_calls,
                "model_calls": self.ledger.logical_calls,
                "logical_generation_call_limit": self.ledger.max_logical_calls,
                "physical_generation_attempt_limit": self.ledger.max_physical_attempts,
                "campaign_consumed": self.ledger.logical_calls > 0,
            }
        )
        if self.ledger.one_shot_observation and (
            self.ledger.logical_calls > 1 or self.ledger.physical_attempts > 1
        ):
            raise D5HarnessError("one-shot planner smoke exceeded its custody call limits")
        if self.ledger.mode in {
            SMOKE_BINDING_KIND,
            SMOKE_PLANNER_KIND,
            SMOKE_SCHEMA_PROBE_KIND,
        }:
            state["logical_calls_by_role"] = dict(self.ledger.calls_by_role)
        if self.ledger.mode == SMOKE_PLANNER_KIND:
            reliability_fields = (
                "logical_planner_invocations",
                "initial_generation_requests",
                "correction_generation_requests",
                "initial_physical_generation_requests",
                "correction_physical_generation_requests",
                "transport_retries",
                "correction_path_entered",
                "first_pass_schema_valid",
                "eventual_schema_valid",
                "correction_success",
                "final_structured_output_status",
            )
            terminal_fields = {
                field_name: state.get(field_name) for field_name in reliability_fields
            }
            state.update(terminal_fields)
        _atomic_json(self.paths.state, state)
        journal_terminal = {
            "event": "smoke_terminal",
            "campaign_id": self.paths.campaign_id,
            "authorization_id": self.authorization.authorization_id,
            "outcome": outcome,
            "reason": reason,
            "logical_generation_calls": self.ledger.logical_calls,
            "physical_generation_attempts": self.ledger.physical_attempts,
        }
        if failure_boundary is not None:
            journal_terminal["failure_boundary"] = failure_boundary
        if self.ledger.mode in {
            SMOKE_BINDING_KIND,
            SMOKE_PLANNER_KIND,
            SMOKE_SCHEMA_PROBE_KIND,
        }:
            journal_terminal["logical_calls_by_role"] = dict(self.ledger.calls_by_role)
        _append_jsonl(self.paths.journal, journal_terminal)
        terminal = {
            "experiment_version": D5_EXPERIMENT_VERSION,
            "mode": state["mode"],
            "campaign_id": self.paths.campaign_id,
            "authorization_id": self.authorization.authorization_id,
            "outcome": outcome,
            "reason": reason,
            "logical_generation_calls": self.ledger.logical_calls,
            "physical_generation_attempts": self.ledger.physical_attempts,
            "endpoint_calls": endpoint_calls,
            "identity_endpoint_calls": endpoint_calls,
            "provider_calls": self.ledger.logical_calls,
            "model_calls": self.ledger.logical_calls,
            "logical_generation_call_limit": self.ledger.max_logical_calls,
            "physical_generation_attempt_limit": self.ledger.max_physical_attempts,
            "campaign_consumed": self.ledger.logical_calls > 0,
            "scientific_population_loaded": False,
            "scientific_campaign_started": False,
            "state_sha256": _sha256_file(self.paths.state),
            "journal_sha256": _sha256_file(self.paths.journal),
            "model_io_sha256": _sha256_file(self.paths.model_io),
            "observability_artifacts": {
                path.relative_to(self.paths.root).as_posix(): _sha256_file(path)
                for path in (
                    self.paths.compile_result,
                    self.paths.planner_wire,
                    self.paths.planner_wire_diagnostics,
                    self.paths.request_compilation,
                    self.paths.planner_context,
                    self.paths.section_actions,
                    self.paths.stage_trace,
                    self.paths.binding_request,
                    self.paths.binding_request_compilation,
                    *dto_paths,
                )
                if path.is_file()
            },
        }
        if failure_boundary is not None:
            terminal["failure_boundary"] = failure_boundary
        for field_name in (
            "case_dispositions",
            "logical_call_ceiling",
            "physical_attempt_upper_bound",
            "role_logical_call_limits",
            "notebook_run_invocations",
            "publication_attempts",
            "publication_count",
        ):
            if field_name in state:
                terminal[field_name] = state[field_name]
        if self.ledger.mode in {
            SMOKE_BINDING_KIND,
            SMOKE_PLANNER_KIND,
            SMOKE_SCHEMA_PROBE_KIND,
        }:
            terminal["logical_calls_by_role"] = dict(self.ledger.calls_by_role)
        if self.ledger.mode == SMOKE_PLANNER_KIND:
            terminal.update(terminal_fields)
        if self.authorization.planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE:
            for key in (
                "planner_smoke_profile",
                "planner_report_representation",
                "primary_failure",
                "protective_correction_block",
            ):
                if key in state:
                    terminal[key] = state[key]
        _atomic_json(self.paths.terminal, terminal, exclusive=True)
        summary = dict(terminal)
        summary["terminal_sha256"] = _sha256_file(self.paths.terminal)
        _atomic_json(self.paths.summary, summary, exclusive=True)
        self.terminal_written = True
        return terminal


def ensure_fresh_namespace(
    paths: EvidencePaths,
    *,
    existing_allowed: Sequence[Path] = (),
) -> None:
    """Reject any collision before readiness or campaign creation."""
    allowed = set(existing_allowed)
    if any(path.exists() for path in paths.all_paths() if path not in allowed):
        raise D5StaticPreflightError("campaign artifact collision")
    paths.root.mkdir(parents=True, exist_ok=True)


def _atomic_json(path: Path, value: Mapping[str, Any], *, exclusive: bool = False) -> None:
    """Write one bounded JSON artifact atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if exclusive and path.exists():
        temporary.unlink(missing_ok=True)
        raise D5HarnessError(f"artifact already exists: {path.name}")
    os.replace(temporary, path)


def _append_jsonl(path: Path, value: Mapping[str, Any], *, exclusive: bool = False) -> None:
    """Append one redacted event, refusing a pre-existing journal when requested."""
    if not evidence_is_redacted(value):
        raise D5HarnessError("redaction failure before evidence append")
    if exclusive and path.exists():
        raise D5HarnessError("journal already exists")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n")


def evidence_is_redacted(value: object) -> bool:
    """Reject secrets, raw provider material, prompts, paths, and dump fields."""
    if isinstance(value, Mapping):
        return all(
            str(key) not in SECRET_KEYS and evidence_is_redacted(item)
            for key, item in value.items()
        )
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return all(evidence_is_redacted(item) for item in value)
    if isinstance(value, str):
        lowered = value.casefold()
        return not any(marker in lowered for marker in SECRET_MARKERS)
    return True


def _safe_validated_action(value: object) -> bool:
    """Best-effort secret and absolute-path screening of untrusted DTO strings."""
    if isinstance(value, Mapping):
        return all(
            str(key).casefold() not in {item.casefold() for item in SECRET_KEYS}
            and _safe_validated_action(str(key))
            and _safe_validated_action(item)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return all(_safe_validated_action(item) for item in value)
    if isinstance(value, str):
        if not evidence_is_redacted(value):
            return False
        if any(ord(character) < 32 or ord(character) == 127 for character in value):
            return False
        if re.search(
            r"(?i)\b(?:sk-[a-z0-9_-]{12,}|akia[a-z0-9]{16})\b|-----begin [^-]*private key-----",
            value,
        ):
            return False
        return (
            re.search(r"(?<![A-Za-z0-9])/(?!/)|(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\", value) is None
        )
    return value is None or isinstance(value, (bool, int, float))


def _utc_now() -> datetime:
    """Return the current UTC time for the local retention boundary."""
    return datetime.now(UTC)


def _require_private_directory(path: Path) -> None:
    """Require an owned real directory that is inaccessible to group and others."""
    info = path.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or stat.S_IMODE(info.st_mode) != 0o700
        or info.st_uid != os.geteuid()
    ):
        raise D5HarnessError("validated DTO directory is not private")


def _prepare_private_campaign_root(root: Path) -> None:
    """Require private campaign files and a process umask that keeps new files private."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    _require_private_directory(root)
    try:
        status = Path("/proc/self/status").read_text(encoding="utf-8")
        umask_line = next(line for line in status.splitlines() if line.startswith("Umask:"))
        current_umask = int(umask_line.split()[1], 8)
    except (OSError, StopIteration, ValueError, IndexError):
        raise D5HarnessError("private campaign umask cannot be verified") from None
    if current_umask & 0o077 != 0o077:
        raise D5HarnessError("private campaign requires umask 077")
    for child in root.iterdir():
        info = child.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_uid != os.geteuid()
        ):
            raise D5HarnessError("pre-existing campaign entry is not a private file")


def _validate_section_capture_location(repo_root: Path, root: Path) -> None:
    """Keep opt-in section custody under the ignored local evaluation workspace."""
    repository = repo_root.resolve()
    workspace = (repository / "workspace/evaluations").resolve()
    destination = root.resolve()
    if destination == workspace or not destination.is_relative_to(workspace):
        raise D5StaticPreflightError("section capture must be under workspace/evaluations")
    probe = (destination / "validated-dto-probe.json").relative_to(repository)
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", "--", str(probe)],
        cwd=repository,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if ignored.returncode != 0:
        raise D5StaticPreflightError("section capture is not Git-ignored")


def _write_private_exclusive(path: Path, data: bytes) -> None:
    """Create a private DTO atomically without following an existing path."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise D5HarnessError("validated DTO file is not private")
        with os.fdopen(fd, "wb", closefd=False) as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except BaseException:
        os.unlink(path)
        raise
    finally:
        os.close(fd)


def verify_smoke_observability(paths: EvidencePaths) -> dict[str, object]:
    """Verify sealed smoke evidence, allowing only recorded DTO retention deletions."""
    terminal = json.loads(paths.terminal.read_text(encoding="utf-8"))
    summary = json.loads(paths.summary.read_text(encoding="utf-8"))
    terminal_sha = _sha256_file(paths.terminal)
    if summary.get("terminal_sha256") != terminal_sha:
        raise D5HarnessError("smoke terminal digest mismatch")
    for path, digest_field in (
        (paths.state, "state_sha256"),
        (paths.journal, "journal_sha256"),
        (paths.model_io, "model_io_sha256"),
    ):
        if _sha256_file(path) != terminal.get(digest_field):
            raise D5HarnessError("smoke custody digest mismatch")
    deleted: dict[str, str] = {}
    if paths.dto_deletion_receipt.is_symlink() or paths.dto_deletion_receipt.exists():
        receipt_info = paths.dto_deletion_receipt.lstat()
        if (
            not stat.S_ISREG(receipt_info.st_mode)
            or stat.S_IMODE(receipt_info.st_mode) != 0o600
            or receipt_info.st_uid != os.geteuid()
        ):
            raise D5HarnessError("DTO deletion receipt is not private")
        receipt = json.loads(paths.dto_deletion_receipt.read_text(encoding="utf-8"))
        if (
            receipt.get("terminal_sha256") != terminal_sha
            or receipt.get("campaign_id") != paths.campaign_id
            or not re.fullmatch(
                r"[A-Za-z0-9_-]{1,128}", str(receipt.get("deletion_authorization_id", ""))
            )
        ):
            raise D5HarnessError("DTO deletion receipt is invalid")
        deleted = dict(receipt.get("authorized_files", {}))
    artifacts = terminal.get("observability_artifacts", {})
    if deleted:
        if artifacts.get(paths.section_actions.name) != _sha256_file(paths.section_actions):
            raise D5HarnessError("DTO metadata digest mismatch")
        try:
            authorized_at = datetime.fromisoformat(str(receipt.get("authorized_at_utc", "")))
        except ValueError:
            raise D5HarnessError("DTO deletion receipt time is invalid") from None
        if authorized_at.tzinfo is None:
            raise D5HarnessError("DTO deletion receipt time is invalid")
        rows = [
            json.loads(line)
            for line in paths.section_actions.read_text(encoding="utf-8").splitlines()
        ]
        captured = {
            row.get("dto_path"): row
            for row in rows
            if row.get("event") == "SECTION_ACTION_SCHEMA_VALIDATED"
            and row.get("capture_state") == "complete"
        }
        for name, digest in deleted.items():
            row = captured.get(name)
            if row is None or row.get("dto_sha256") != digest:
                raise D5HarnessError("DTO deletion receipt lacks matching capture metadata")
            try:
                expiry = datetime.fromisoformat(str(row.get("retention_until_utc", "")))
            except ValueError:
                raise D5HarnessError("DTO retention time is invalid") from None
            if expiry.tzinfo is None or authorized_at < expiry:
                raise D5HarnessError("DTO deletion receipt predates retention expiry")
    missing_dtos = 0
    if paths.validated_section_dtos.is_symlink() or paths.validated_section_dtos.exists():
        _require_private_directory(paths.validated_section_dtos)
        for path in paths.validated_section_dtos.iterdir():
            relative = path.relative_to(paths.root).as_posix()
            if relative not in artifacts or path.is_symlink():
                raise D5HarnessError("unsealed validated DTO entry")
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
                raise D5HarnessError("validated DTO file is not private")
    for relative, expected in artifacts.items():
        path = paths.root / relative
        if path.is_symlink() or not path.resolve().is_relative_to(paths.root.resolve()):
            raise D5HarnessError("smoke evidence path is unsafe")
        if path.is_file():
            if _sha256_file(path) != expected:
                raise D5HarnessError("smoke observation digest mismatch")
        elif (
            relative.startswith(paths.validated_section_dtos.name + "/")
            and deleted.get(relative) == expected
        ):
            missing_dtos += 1
        else:
            raise D5HarnessError("smoke observation is missing")
    if any(artifacts.get(name) != digest for name, digest in deleted.items()):
        raise D5HarnessError("DTO deletion receipt does not match the terminal")
    state = json.loads(paths.state.read_text(encoding="utf-8"))
    if state.get("section_action_capture_mode") in {"diagnostics", "validated_dto"}:
        _require_private_directory(paths.root)
        for path in paths.root.rglob("*"):
            info = path.lstat()
            if path.is_symlink() or info.st_uid != os.geteuid():
                raise D5HarnessError("private campaign entry is unsafe")
            expected_mode = 0o700 if stat.S_ISDIR(info.st_mode) else 0o600
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                raise D5HarnessError("private campaign entry is unsafe")
            if stat.S_IMODE(info.st_mode) != expected_mode:
                raise D5HarnessError("private campaign entry permissions drifted")
    if state.get("section_action_capture_mode") in {"diagnostics", "validated_dto"}:
        starts = {
            row.get("logical_call_index"): row.get("generation_role")
            for row in (
                json.loads(line) for line in paths.journal.read_text(encoding="utf-8").splitlines()
            )
            if row.get("event") == "logical_call_started"
        }
        observed: dict[tuple[object, ...], str | None] = {}
        observation_bindings: dict[tuple[object, ...], dict[str, object]] = {}
        metadata_dtos: set[str] = set()
        if paths.section_actions.exists():
            for line in paths.section_actions.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if (
                    row.get("campaign_id") != paths.campaign_id
                    or row.get("authorization_id") != terminal.get("authorization_id")
                    or row.get("worker_role") != "section_worker"
                    or starts.get(row.get("logical_call_index")) != "section_worker"
                ):
                    raise D5HarnessError("section observation identity mismatch")
                key = tuple(
                    row.get(name)
                    for name in ("task_index", "attempt", "logical_call_index", "dto_sha256")
                )
                if row.get("event") == "SECTION_ACTION_SCHEMA_VALIDATED":
                    if key in observed:
                        raise D5HarnessError("duplicate section observation")
                    observed[key] = None
                    observation_bindings[key] = {
                        name: row.get(name)
                        for name in (
                            "snapshot_id",
                            "request_sha256",
                            "work_contract_sha256",
                            "operation_contract_sha256",
                        )
                    }
                    if row.get("capture_state") == "complete" and artifacts.get(
                        row.get("dto_path")
                    ) != row.get("dto_sha256"):
                        raise D5HarnessError("validated DTO digest is not sealed")
                    if row.get("capture_state") == "complete":
                        expected_path = (
                            f"{paths.validated_section_dtos.name}/task-{row['task_index']}"
                            f"-call-{row['logical_call_index']}-attempt-{row['attempt']}.json"
                        )
                        if row.get("dto_path") != expected_path:
                            raise D5HarnessError("validated DTO path is uncorrelated")
                        metadata_dtos.add(expected_path)
                        try:
                            captured_at = datetime.fromisoformat(
                                str(row.get("captured_at_utc", ""))
                            )
                            expiry = datetime.fromisoformat(str(row.get("retention_until_utc", "")))
                        except ValueError:
                            raise D5HarnessError(
                                "validated DTO retention metadata is invalid"
                            ) from None
                        if (
                            captured_at.tzinfo is None
                            or expiry.tzinfo is None
                            or row.get("retention_days") != 30
                            or expiry - captured_at != timedelta(days=30)
                        ):
                            raise D5HarnessError("validated DTO retention metadata is invalid")
                elif row.get("event") == "SECTION_ACTION_CONTRACT_RESULT":
                    if key not in observed or observed[key] is not None:
                        raise D5HarnessError("section contract result is uncorrelated")
                    if any(
                        row.get(field) != value
                        for field, value in observation_bindings[key].items()
                    ):
                        raise D5HarnessError("section contract evidence binding changed")
                    outcome = row.get("contract_outcome")
                    if outcome not in {"PASS", "FAIL"}:
                        raise D5HarnessError("section contract outcome is invalid")
                    if not isinstance(row.get("validation_result_sha256"), str) or not re.fullmatch(
                        r"[0-9a-f]{64}", row["validation_result_sha256"]
                    ):
                        raise D5HarnessError("section validation result digest is invalid")
                    validation_result = {
                        name: row.get(name)
                        for name in ("contract_outcome", "diagnostic_code", "mismatch")
                    }
                    if row["validation_result_sha256"] != _sha256_json(validation_result):
                        raise D5HarnessError("section validation result digest mismatch")
                    observed[key] = outcome
                elif row.get("event") == "SECTION_ACTION_VALIDATED":
                    if observed.get(key) != "PASS":
                        raise D5HarnessError("accepted section action lacks a passing contract")
                else:
                    raise D5HarnessError("unknown section observation")
        sealed_dtos = {
            name for name in artifacts if name.startswith(paths.validated_section_dtos.name + "/")
        }
        if sealed_dtos != metadata_dtos:
            raise D5HarnessError("sealed DTO set does not match observation metadata")
        if (
            any(outcome is None for outcome in observed.values())
            and terminal.get("reason") != "section_action_evidence_integrity"
        ):
            raise D5HarnessError("section observation lacks a contract outcome")
    return {"terminal_sha256": terminal_sha, "authorized_deleted_dtos": missing_dtos}


def delete_expired_validated_dtos(
    paths: EvidencePaths,
    *,
    deletion_authorization_id: str,
) -> dict[str, object]:
    """Delete expired private DTOs only under an explicit local authorization."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", deletion_authorization_id):
        raise D5HarnessError("DTO deletion authorization is invalid")
    if paths.dto_deletion_receipt.exists():
        raise D5HarnessError("DTO deletion was already authorized")
    verification = verify_smoke_observability(paths)
    terminal = json.loads(paths.terminal.read_text(encoding="utf-8"))
    current = _utc_now()
    if current.tzinfo is None:
        raise D5HarnessError("DTO deletion time must include a timezone")
    files: dict[str, str] = {}
    for line in paths.section_actions.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if (
            row.get("event") != "SECTION_ACTION_SCHEMA_VALIDATED"
            or row.get("capture_state") != "complete"
        ):
            continue
        relative = str(row.get("dto_path", ""))
        if not relative.startswith(paths.validated_section_dtos.name + "/"):
            raise D5HarnessError("DTO retention path is invalid")
        try:
            expiry = datetime.fromisoformat(str(row.get("retention_until_utc", "")))
        except ValueError:
            raise D5HarnessError("DTO retention time is invalid") from None
        if expiry.tzinfo is None or current < expiry:
            raise D5HarnessError("DTO retention period has not expired")
        digest = terminal.get("observability_artifacts", {}).get(relative)
        if digest != row.get("dto_sha256"):
            raise D5HarnessError("DTO retention digest mismatch")
        files[relative] = digest
    if not files:
        raise D5HarnessError("no retained DTOs are eligible for deletion")
    receipt = {
        "campaign_id": paths.campaign_id,
        "deletion_authorization_id": deletion_authorization_id,
        "terminal_sha256": verification["terminal_sha256"],
        "authorized_at_utc": current.isoformat(),
        "authorized_files": files,
    }
    if not evidence_is_redacted(receipt):
        raise D5HarnessError("DTO deletion receipt failed screening")
    _write_private_exclusive(
        paths.dto_deletion_receipt,
        (json.dumps(receipt, sort_keys=True, indent=2) + "\n").encode("utf-8"),
    )
    for relative in files:
        (paths.root / relative).unlink()
    return receipt


def _sanitize_planner_context(value: object) -> dict[str, Any]:
    """Retain replay context while reducing filesystem paths to safe relative labels."""
    if not isinstance(value, Mapping):
        raise D5HarnessError("planner context is not a mapping")

    path_keys = {"path", "source_path", "canonical_path", "absolute_path"}

    def sanitize(item: object, *, key: str | None = None) -> object:
        if isinstance(item, Mapping):
            return {str(name): sanitize(child, key=str(name)) for name, child in item.items()}
        if isinstance(item, (list, tuple)):
            return [sanitize(child) for child in item]
        if isinstance(item, str) and key in path_keys and Path(item).is_absolute():
            return Path(item).name
        return item

    safe = sanitize(value)
    if not isinstance(safe, dict):
        raise D5HarnessError("planner context projection failed")
    return safe


def _sanitize_source_asset_identities(
    identities: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Retain bounded source identity fields without absolute filesystem paths."""
    allowed = {"asset_id", "relative_path", "path_basename", "format", "size_bytes", "sha256"}
    result: list[dict[str, Any]] = []
    for identity in identities:
        bounded = {key: value for key, value in identity.items() if key in allowed}
        if "relative_path" in bounded and Path(str(bounded["relative_path"])).is_absolute():
            raise D5HarnessError("source asset identity contains an absolute path")
        if not evidence_is_redacted(bounded):
            raise D5HarnessError("source asset identity redaction failure")
        result.append(bounded)
    return result


@dataclass(slots=True)
class D5LogicalCallLedger:
    """Reserve logical calls before delegation and track physical attempts."""

    max_logical_calls: int = MAX_LOGICAL_CALLS
    max_physical_attempts: int = MAX_PHYSICAL_ATTEMPTS
    logical_calls: int = 0
    physical_attempts: int = 0
    calls: list[dict[str, Any]] = field(default_factory=list)
    active_turn_id: str | None = None
    turn_role_counts: dict[str, int] = field(default_factory=dict)
    turn_logical_call_ceiling: int | None = None
    turn_logical_calls: int = 0
    planner_first_pass: bool = False
    specialist_first_pass: bool = False
    response_agent_first_pass: bool = False
    reasoning_mode_first_pass: bool = False
    role_call_limits: Mapping[str, int] = field(default_factory=dict)
    compilation_role_call_limits: Mapping[str, int] = field(default_factory=dict)
    compilation_role_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    active_compilation_phase: str | None = None

    @property
    def calls_by_role(self) -> dict[str, int]:
        """Return aggregate role counts, including configured zero-call roles."""
        counts = dict.fromkeys(self.role_call_limits, 0)
        for call in self.calls:
            role = str(call["role"])
            counts[role] = counts.get(role, 0) + 1
        return counts

    def begin_turn(self, turn_id: str) -> None:
        """Reset per-turn role accounting at the frozen turn boundary."""
        self.active_turn_id = str(turn_id)
        self.turn_role_counts = {}
        self.turn_logical_calls = 0
        self.active_compilation_phase = None
        if self.compilation_role_call_limits:
            self.compilation_role_counts = {
                phase: dict.fromkeys(self.compilation_role_call_limits, 0)
                for phase in ("initial", "continuation")
            }

    @property
    def logical_calls_by_compilation(self) -> dict[str, dict[str, int]]:
        """Return phase-specific role counts without losing configured zeroes."""
        return {phase: dict(counts) for phase, counts in self.compilation_role_counts.items()}

    def reserve(self, role: str, *, compilation_phase: object = None) -> int:
        """Reserve a role-tagged logical call before provider delegation."""
        if role not in {"planner", "report_worker", "section_worker", "response_agent"}:
            raise D5HarnessError("unknown generation role")
        selected_phase: str | None = None
        if self.compilation_role_call_limits:
            if compilation_phase not in {"initial", "continuation"}:
                raise D5HarnessError("CBL logical call is missing its compilation phase")
            selected_phase = str(compilation_phase)
            if self.active_compilation_phase is None:
                if selected_phase != "initial":
                    raise D5HarnessError("CBL continuation preceded initial compilation")
                self.active_compilation_phase = selected_phase
            elif selected_phase != self.active_compilation_phase:
                if self.active_compilation_phase != "initial" or selected_phase != "continuation":
                    raise D5HarnessError("CBL compilation phase order drifted")
                self.active_compilation_phase = selected_phase
            phase_counts = self.compilation_role_counts[selected_phase]
            phase_used = phase_counts.get(role, 0)
            phase_limit = self.compilation_role_call_limits.get(role, 0)
            if phase_used >= phase_limit:
                raise D5CallCapExceeded(
                    f"{role} logical call limit {phase_limit} exceeded for "
                    f"{selected_phase} compilation"
                )
        if self.active_turn_id is not None:
            used = self.turn_role_counts.get(role, 0)
            limit = self.role_call_limits.get(
                role,
                1 if role == "response_agent" else ROLE_LOGICAL_CALL_LIMITS[role],
            )
            if self.reasoning_mode_first_pass:
                expected = REASONING_MODE_ROLE_BY_TURN.get(self.active_turn_id)
                limit = int(role == expected)
            elif self.planner_first_pass:
                limit = 1 if role == "planner" else 0
            if self.specialist_first_pass:
                expected = (
                    "report_worker"
                    if self.active_turn_id in SPECIALIST_TURN_IDS[:3]
                    else "section_worker"
                    if self.active_turn_id in SPECIALIST_TURN_IDS[3:]
                    else None
                )
                limit = int(role == expected)
            if self.response_agent_first_pass:
                limit = int(role == "response_agent")
            if used >= limit:
                raise D5CallCapExceeded(
                    f"{role} logical call limit {limit} exceeded for turn {self.active_turn_id}"
                )
            if (
                self.turn_logical_call_ceiling is not None
                and self.turn_logical_calls >= self.turn_logical_call_ceiling
            ):
                raise D5CallCapExceeded(
                    f"logical call limit {self.turn_logical_call_ceiling} exceeded "
                    f"for turn {self.active_turn_id}"
                )
        next_index = self.logical_calls + 1
        if next_index > self.max_logical_calls:
            raise D5CallCapExceeded(
                f"logical call {next_index} rejected before provider delegation"
            )
        self.logical_calls = next_index
        self.calls.append(
            {
                "logical_call_index": next_index,
                "role": role,
                "compilation_phase": selected_phase,
                "physical_attempt_count": 0,
                "outcome": "reserved",
                "reserved_turn_id": self.active_turn_id,
            }
        )
        if selected_phase is not None:
            phase_counts[role] = phase_counts.get(role, 0) + 1
        if self.active_turn_id is not None:
            self.turn_role_counts[role] = self.turn_role_counts.get(role, 0) + 1
            self.turn_logical_calls += 1
        return next_index

    def physical_attempt(self, logical_index: int) -> None:
        """Record one SDK-level attempt without reserving a new logical call."""
        if logical_index < 1 or logical_index > self.logical_calls:
            raise D5HarnessError("physical attempt references unknown logical call")
        row = self.calls[logical_index - 1]
        if row["outcome"] != "reserved":
            raise D5CallCapExceeded("physical attempt references a closed logical call")
        if row.get("reserved_turn_id") != self.active_turn_id:
            raise D5CallCapExceeded("physical attempt belongs to a different turn")
        if self.planner_first_pass and row["physical_attempt_count"] > 0:
            raise D5CallCapExceeded("first-pass request forbids SDK retries")
        next_attempt = self.physical_attempts + 1
        if next_attempt > self.max_physical_attempts:
            raise D5CallCapExceeded(
                f"physical attempt {next_attempt} rejected before provider delegation"
            )
        self.physical_attempts += 1
        row["physical_attempt_count"] += 1

    def complete(self, logical_index: int, outcome: str) -> None:
        """Close one logical call with bounded outcome metadata."""
        outcome = {"success": "completed", "failure": "failed"}.get(outcome, outcome)
        if outcome not in {"completed", "failed", "rejected"}:
            raise D5HarnessError("unknown logical-call outcome")
        self.calls[logical_index - 1]["outcome"] = outcome

    def annotate_completion(
        self,
        logical_index: int,
        *,
        failure_category: str | None = None,
        metrics: Mapping[str, Any] | None = None,
    ) -> None:
        """Retain bounded completion metrics without provider payloads."""
        row = self.calls[logical_index - 1]
        if failure_category is not None:
            row["failure_category"] = str(failure_category)
        if metrics:
            row["metrics"] = {
                key: value
                for key, value in metrics.items()
                if key
                in {
                    "latency_ms",
                    "input_tokens",
                    "output_tokens",
                    "total_tokens",
                    "reasoning_tokens",
                    "cached_input_tokens",
                    "finish_reason",
                }
                and (
                    (isinstance(value, (int, float)) and not isinstance(value, bool))
                    or (key == "finish_reason" and isinstance(value, str))
                )
            }

    def record_d4_event(self, event: Mapping[str, Any]) -> None:
        """Attach D4 CountingBackend events to this D5 ledger."""
        event_name = event.get("event")
        index = int(event.get("index", 0))
        role = str(event.get("generation_role", ""))
        if event_name == "logical_call_started":
            expected = self.reserve(role, compilation_phase=event.get("compilation_phase"))
            if expected != index:
                raise D5HarnessError("D4/D5 logical call index drift")
        elif event_name == "logical_call_completed":
            self.complete(index, str(event.get("outcome", "failed")))


def _safe_hash(value: object) -> str | None:
    """Return a local artifact hash without retaining its path in evidence."""
    if isinstance(value, Path) and value.is_file():
        return _sha256_file(value)
    if isinstance(value, str):
        path = Path(value)
        if path.is_file():
            return _sha256_file(path)
    return None


@dataclass(slots=True)
class D5CampaignCustody:
    """Durable one-shot campaign state, journal, evidence, and terminal record."""

    paths: EvidencePaths
    campaign_id: str
    state: dict[str, Any]
    ledger: D5LogicalCallLedger
    authorization_id: str
    mode: str = "scientific"
    live: bool = False
    endpoint_call_count: int = 2
    started: bool = False
    legacy_eager: bool = False
    require_physical_observer: bool = False
    _failure_candidates: list[dict[str, Any]] = field(default_factory=list)
    _active_logical_index: int | None = None
    _active_turn_id: str | None = None
    _terminal_written: bool = False

    @classmethod
    def prepare(
        cls,
        paths: EvidencePaths,
        *,
        authorization: D5Authorization,
        provenance: Mapping[str, Any],
        readiness: D5ReadinessProjectionProtocol,
        live: bool = False,
        endpoint_call_count: int = 2,
        mode: str = "scientific",
        logical_call_ceiling: int | None = None,
        physical_attempt_ceiling: int | None = None,
        role_call_limits: Mapping[str, int] | None = None,
        compilation_role_call_limits: Mapping[str, int] | None = None,
        turn_logical_call_ceiling: int | None = None,
    ) -> D5CampaignCustody:
        """Prepare custody without consuming it before the first generation."""
        ensure_fresh_namespace(paths)
        if paths.campaign_id != authorization.campaign_id:
            raise D5HarnessError("campaign path does not match authorization")
        if mode not in {"smoke", "scientific", "planner_only"}:
            raise D5HarnessError("unknown campaign mode")
        logical_limit = logical_call_ceiling or MAX_LOGICAL_CALLS
        physical_limit = physical_attempt_ceiling or MAX_PHYSICAL_ATTEMPTS
        if logical_limit < 1 or physical_limit < 1:
            raise D5HarnessError("campaign call ceilings must be positive")
        if turn_logical_call_ceiling is not None and turn_logical_call_ceiling < 1:
            raise D5HarnessError("per-turn logical call ceiling must be positive")
        selected_role_limits = dict(role_call_limits or {})
        allowed_roles = {"planner", "report_worker", "section_worker", "response_agent"}
        if any(
            role not in allowed_roles or type(limit) is not int or limit < 0
            for role, limit in selected_role_limits.items()
        ):
            raise D5HarnessError("campaign role limits are invalid")
        selected_compilation_limits = dict(compilation_role_call_limits or {})
        if selected_compilation_limits and (
            set(selected_compilation_limits) != allowed_roles
            or any(
                type(limit) is not int or limit < 0
                for limit in selected_compilation_limits.values()
            )
            or not selected_role_limits
        ):
            raise D5HarnessError("campaign compilation role limits are invalid")
        state = {
            "experiment_version": D5_EXPERIMENT_VERSION,
            "mode": mode,
            "campaign_id": paths.campaign_id,
            "authorization_id": authorization.authorization_id,
            "status": "NOT_STARTED",
            "readiness_status": "LIVE_READY",
            "provider": authorization.provider,
            "model": authorization.model,
            "logical_generation_calls": 0,
            "physical_generation_attempts": 0,
            "identity_endpoint_calls": endpoint_call_count,
            "endpoint_calls": endpoint_call_count if live else 0,
            "provider_calls": 0,
            "model_calls": 0,
            "live_execution": live,
            "endpoint_identity": readiness.as_dict(),
            "provenance": dict(provenance),
            "started": False,
            "campaign_consumed": False,
            "logical_call_ceiling": logical_limit,
            "physical_attempt_upper_bound": physical_limit,
        }
        if selected_role_limits:
            state["role_logical_call_limits"] = selected_role_limits
        if selected_compilation_limits:
            state["compilation_role_logical_call_limits"] = selected_compilation_limits
        if turn_logical_call_ceiling is not None:
            state["turn_logical_call_ceiling"] = turn_logical_call_ceiling
        first_pass = authorization.planner_first_pass_max_output_tokens is not None
        if first_pass:
            state["planner_first_pass_max_output_tokens"] = (
                authorization.planner_first_pass_max_output_tokens
            )
        if not evidence_is_redacted(state):
            raise D5HarnessError("state redaction failure")
        return cls(
            paths=paths,
            campaign_id=paths.campaign_id,
            state=state,
            ledger=D5LogicalCallLedger(
                max_logical_calls=logical_limit,
                max_physical_attempts=physical_limit,
                planner_first_pass=first_pass,
                specialist_first_pass=authorization.planner_population == SPECIALIST_POPULATION,
                response_agent_first_pass=(
                    authorization.planner_population == RESPONSE_AGENT_POPULATION
                ),
                reasoning_mode_first_pass=(
                    authorization.planner_population == REASONING_MODE_POPULATION
                ),
                role_call_limits=selected_role_limits,
                compilation_role_call_limits=selected_compilation_limits,
                turn_logical_call_ceiling=turn_logical_call_ceiling,
            ),
            authorization_id=authorization.authorization_id,
            mode=mode,
            live=live,
            endpoint_call_count=endpoint_call_count,
        )

    # Preserve the existing custody construction name while keeping activation lazy.
    @classmethod
    def start(
        cls,
        paths: EvidencePaths,
        *,
        authorization: D5Authorization,
        provenance: Mapping[str, Any],
        readiness: D5ReadinessProjectionProtocol,
        live: bool = False,
        endpoint_call_count: int = 2,
        mode: str = "scientific",
        logical_call_ceiling: int | None = None,
        physical_attempt_ceiling: int | None = None,
    ) -> D5CampaignCustody:
        """Retain the historical constructor for legacy custody tests only."""
        custody = cls.prepare(
            paths,
            authorization=authorization,
            provenance=provenance,
            readiness=readiness,
            live=live,
            endpoint_call_count=endpoint_call_count,
            mode=mode,
            logical_call_ceiling=logical_call_ceiling,
            physical_attempt_ceiling=physical_attempt_ceiling,
        )
        custody.paths.model_io.touch(exist_ok=False)
        custody.legacy_eager = True
        return custody

    def _activate(self) -> None:
        """Consume custody immediately before the first provider delegation."""
        if self.started:
            return
        self.state.update(
            {
                "status": "STARTED",
                "started": True,
                "campaign_consumed": True,
            }
        )
        _atomic_json(self.paths.state, self.state, exclusive=True)
        _append_jsonl(
            self.paths.journal,
            {
                "event": "campaign_started",
                "mode": self.mode,
                "experiment_version": D5_EXPERIMENT_VERSION,
                "campaign_id": self.campaign_id,
                "authorization_id": self.authorization_id,
                "status": "STARTED",
            },
            exclusive=True,
        )
        self.paths.model_io.touch(exist_ok=True)
        self.started = True

    def begin_planner_observation(self) -> None:
        """Activate planner-only custody before pre-provider compilation begins."""
        if self.mode != "planner_only":
            raise D5HarnessError("planner observation activation used outside planner-only mode")
        self._activate()

    def record_call_started(self, event: Mapping[str, Any]) -> None:
        """Persist one role-aware logical call before delegation."""
        self.ledger.record_d4_event(event)
        self._activate()
        self._active_logical_index = int(event["index"])
        self.state["logical_generation_calls"] = self.ledger.logical_calls
        self.state["physical_generation_attempts"] = self.ledger.physical_attempts
        _atomic_json(self.paths.state, self.state)
        bounded = {
            "event": "logical_call_started",
            "experiment_version": D5_EXPERIMENT_VERSION,
            "campaign_id": self.campaign_id,
            "authorization_id": self.authorization_id,
            "index": event.get("index"),
            "generation_role": event.get("generation_role"),
            "provider": event.get("provider"),
            "model": event.get("model"),
        }
        if event.get("compilation_phase") is not None:
            bounded["compilation_phase"] = event["compilation_phase"]
        _append_jsonl(self.paths.journal, bounded)

    def record_call_completed(self, event: Mapping[str, Any]) -> None:
        """Persist bounded completion metadata without payload material."""
        index = int(event.get("index", 0))
        call = self.ledger.calls[index - 1]
        if call["physical_attempt_count"] == 0:
            if self.require_physical_observer:
                raise D5HarnessError("physical attempt was not observed")
            self.ledger.physical_attempt(index)
        self.ledger.complete(index, str(event.get("outcome", "failed")))
        self.ledger.annotate_completion(
            index,
            failure_category=event.get("failure_category"),
            metrics=event,
        )
        self.state["logical_generation_calls"] = self.ledger.logical_calls
        self.state["physical_generation_attempts"] = self.ledger.physical_attempts
        _atomic_json(self.paths.state, self.state)
        bounded = {
            "event": "logical_call_completed",
            "experiment_version": D5_EXPERIMENT_VERSION,
            "campaign_id": self.campaign_id,
            "authorization_id": self.authorization_id,
            "index": index,
            "generation_role": event.get("generation_role"),
            "provider": event.get("provider"),
            "model": event.get("model"),
            "outcome": event.get("outcome"),
            "failure_category": event.get("failure_category"),
            "physical_attempt_count": call["physical_attempt_count"],
            "latency_ms": event.get("latency_ms"),
            "input_tokens": event.get("input_tokens"),
            "output_tokens": event.get("output_tokens"),
            "total_tokens": event.get("total_tokens"),
        }
        _append_jsonl(self.paths.journal, bounded)

    def record_call_aborted(self, event: Mapping[str, Any]) -> None:
        """Persist bounded termination evidence without inventing completion."""
        self._failure_candidates.append(
            {
                "failure_kind": (
                    "cancellation"
                    if event.get("termination_kind") == "cancelled"
                    else "logical_abort"
                ),
                "index": event.get("index"),
                "role": event.get("generation_role"),
                "exception_type": event.get("exception_type"),
                "exception_module": event.get("exception_module"),
                "termination_kind": event.get("termination_kind"),
            }
        )
        _append_jsonl(
            self.paths.journal,
            {
                "event": "logical_call_aborted",
                "experiment_version": D5_EXPERIMENT_VERSION,
                "campaign_id": self.campaign_id,
                "authorization_id": self.authorization_id,
                "index": event.get("index"),
                "generation_role": event.get("generation_role"),
                "provider": event.get("provider"),
                "model": event.get("model"),
                "termination_kind": event.get("termination_kind"),
                "exception_type": event.get("exception_type"),
                "exception_module": event.get("exception_module"),
                "status_code": event.get("status_code"),
                "timeout": event.get("timeout"),
                "primary_or_secondary": "PROVISIONAL",
            },
        )

    def record_worker_diagnostic(self, event: Mapping[str, Any]) -> None:
        """Persist bounded canonical worker exception evidence."""
        self._failure_candidates.append(
            {
                "failure_kind": "worker_exception",
                "index": None,
                "role": event.get("worker_kind"),
                "plan_order": event.get("plan_order"),
                "exception_type": event.get("exception_type"),
                "exception_module": event.get("exception_module"),
            }
        )
        _append_jsonl(
            self.paths.journal,
            {
                "event": "worker_exception",
                "experiment_version": D5_EXPERIMENT_VERSION,
                "campaign_id": self.campaign_id,
                "authorization_id": self.authorization_id,
                "worker_kind": event.get("worker_kind"),
                "plan_order": event.get("plan_order"),
                "stage": event.get("stage"),
                "exception_type": event.get("exception_type"),
                "exception_module": event.get("exception_module"),
                "provider_call_in_flight": event.get("provider_call_in_flight"),
                "provider_call_state": event.get("provider_call_state"),
                "primary_or_secondary": "PROVISIONAL",
            },
        )

    def record_campaign_exception(
        self,
        error: BaseException,
        *,
        active_turn: str | None,
        completed_worker_outcomes: Sequence[Mapping[str, Any]],
    ) -> None:
        """Persist top-level exception context before terminal classification."""
        self._failure_candidates.append(
            {
                "failure_kind": "campaign_exception",
                "index": self._active_logical_index,
                "role": None,
                "exception_type": type(error).__name__,
                "exception_module": type(error).__module__,
            }
        )
        started = [call for call in self.ledger.calls if call.get("outcome") != "reserved"]
        completed = [call for call in started if call.get("outcome") in {"completed", "failed"}]
        outstanding = [
            {
                "index": call.get("logical_call_index"),
                "role": call.get("role"),
            }
            for call in self.ledger.calls
            if call.get("outcome") == "reserved"
        ]
        outcomes = []
        for outcome in completed_worker_outcomes:
            outcomes.append(
                {
                    "turn_id": outcome.get("turn_id"),
                    "grader_status": outcome.get("grader_status"),
                    "attribution": outcome.get("attribution"),
                    "first_divergence": outcome.get("first_divergence"),
                }
            )
        _append_jsonl(
            self.paths.journal,
            {
                "event": "campaign_exception",
                "experiment_version": D5_EXPERIMENT_VERSION,
                "campaign_id": self.campaign_id,
                "authorization_id": self.authorization_id,
                "exception_type": type(error).__name__,
                "exception_module": type(error).__module__,
                "active_turn": active_turn,
                "last_started_logical_call": (
                    self.ledger.calls[-1].get("logical_call_index") if self.ledger.calls else None
                ),
                "last_completed_logical_call": (
                    completed[-1].get("logical_call_index") if completed else None
                ),
                "outstanding_logical_calls": outstanding,
                "completed_worker_outcomes": outcomes,
                "primary_or_secondary": "PROVISIONAL",
            },
        )

    def _record_failure_adjudication(self) -> None:
        """Seal order-independent primary/secondary ownership for candidates."""
        if not self._failure_candidates:
            return
        candidates = list(enumerate(self._failure_candidates))
        primary_index, primary = min(
            candidates,
            key=lambda item: (
                item[1].get("failure_kind") == "cancellation",
                item[0],
            ),
        )
        secondary = [candidate for index, candidate in candidates if index != primary_index]
        _append_jsonl(
            self.paths.journal,
            {
                "event": "failure_adjudication",
                "experiment_version": D5_EXPERIMENT_VERSION,
                "campaign_id": self.campaign_id,
                "authorization_id": self.authorization_id,
                "primary": primary,
                "secondary": secondary,
                "rule": "non_cancellation_precedes_cancellation",
            },
        )

    def record_physical_attempt(self, index: int | None = None) -> None:
        """Record one observed SDK/HTTP attempt for the active logical call."""
        logical_index = index if index is not None else self._active_logical_index
        if logical_index is None:
            raise D5HarnessError("physical attempt has no active logical call")
        self.ledger.physical_attempt(logical_index)
        _append_jsonl(
            self.paths.journal,
            {
                "event": "physical_attempt",
                "experiment_version": D5_EXPERIMENT_VERSION,
                "campaign_id": self.campaign_id,
                "authorization_id": self.authorization_id,
                "index": logical_index,
                "physical_attempt_count": self.ledger.calls[logical_index - 1][
                    "physical_attempt_count"
                ],
            },
        )

    def begin_turn(self, turn_id: str) -> None:
        """Bind subsequent model-I/O observations to the active frozen turn."""
        self._active_turn_id = str(turn_id)
        self.ledger.begin_turn(turn_id)

    def append_model_io(self, row: Mapping[str, Any]) -> None:
        """Append exact request/response bodies without headers or credentials."""
        forbidden = {"headers", "request_headers", "response_headers", "authorization"}
        if forbidden.intersection(row) or _contains_forbidden_key(row, forbidden):
            raise D5HarnessError("model-I/O custody cannot contain headers")
        if row.get("campaign_id") != self.campaign_id:
            raise D5HarnessError("model-I/O campaign identity mismatch")
        with self.paths.model_io.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(dict(row), sort_keys=True, separators=(",", ":")) + "\n")

    def record_model_io(self, row: Mapping[str, Any]) -> None:
        """Append one observer event with the current turn and custody identity."""
        if self._active_turn_id is None:
            raise D5HarnessError("model-I/O observation has no active turn")
        bounded = dict(row)
        bounded.update(
            {
                "campaign_id": self.campaign_id,
                "authorization_id": self.authorization_id,
                "turn_id": self._active_turn_id,
            }
        )
        self.append_model_io(bounded)

    def record_planner_observability(self, event: Mapping[str, Any]) -> None:
        """Append planner observations without collapsing multiple case contexts."""
        if self.mode != "planner_only":
            raise D5HarnessError("planner campaign observability used outside planner-only mode")
        name = event.get("event")
        wire_events = {
            "PLANNER_GENERATION_PASS",
            "SPECIALIST_GENERATION_PASS",
            "RESPONSE_AGENT_GENERATION_PASS",
        }
        if name in wire_events:
            payload = {
                "turn_id": self._active_turn_id,
                "attempt": event.get("attempt"),
                "response_schema": event.get("response_schema"),
                "validated_response": event.get("validated_response"),
            }
            if name in {"SPECIALIST_GENERATION_PASS", "RESPONSE_AGENT_GENERATION_PASS"}:
                payload["generation_role"] = event["generation_role"]
        elif name == "PLANNER_CONTEXT":
            payload = {
                "event": name,
                "turn_id": self._active_turn_id,
                "context": _sanitize_planner_context(event.get("context")),
            }
        elif name == "REQUEST_COMPILATION_PASS":
            payload = {
                "event": name,
                "turn_id": self._active_turn_id,
                "result": event.get("result"),
            }
        else:
            payload = {"turn_id": self._active_turn_id, **dict(event)}
        if not evidence_is_redacted(payload):
            raise D5HarnessError("planner campaign observability redaction failure")
        destination = self.paths.planner_wire if name in wire_events else self.paths.stage_trace
        _append_jsonl(destination, payload)

    def record_logical_model_result(self, event: Mapping[str, Any]) -> None:
        """Persist canonical parse/validation outcome after backend consumption."""
        if self._active_turn_id is None:
            raise D5HarnessError("logical model result has no active turn")
        self.record_model_io(
            {
                "event": "logical_call_result",
                "logical_call_index": event.get("index"),
                "role": event.get("generation_role"),
                "model": event.get("model"),
                "engine_outcome": event.get("outcome"),
                "failure_category": event.get("failure_category"),
                "response_reason": event.get("response_reason"),
                "validation_shape": event.get("validation_shape"),
                "json_parse": (
                    "PASS" if event.get("outcome") == "success" else event.get("response_reason")
                ),
                "response_model_validation": (
                    "PASS"
                    if event.get("outcome") == "success"
                    else (
                        "FAIL"
                        if event.get("response_reason") == "schema_validation"
                        else "NOT_ESTABLISHED"
                    )
                ),
            }
        )

    def append_turn(self, row: Mapping[str, Any]) -> None:
        """Append one redacted bounded turn result."""
        if not evidence_is_redacted(row):
            raise D5HarnessError("turn evidence failed redaction")
        _append_jsonl(self.paths.evidence, dict(row))

    def finish(
        self,
        decision: str,
        *,
        attribution: str,
        rows: Sequence[Mapping[str, Any]],
        scientific_terminal: str | None = None,
        first_divergence: str = "NONE",
        allow_unstarted: bool = False,
    ) -> dict[str, Any]:
        """Write exactly one terminal artifact and close the campaign."""
        if decision not in TERMINAL_DECISIONS:
            raise D5HarnessError("unknown terminal decision")
        if scientific_terminal is not None and scientific_terminal not in D5I_SCIENTIFIC_TERMINALS:
            raise D5HarnessError("unknown scientific terminal")
        if first_divergence not in D5I_FIRST_DIVERGENCES:
            raise D5HarnessError("unknown first divergence")
        if self._terminal_written or self.paths.terminal.exists():
            raise D5HarnessError("terminal artifact already written")
        if not self.started and not self.legacy_eager and not allow_unstarted:
            raise D5HarnessError("cannot seal custody before first logical call")
        if not self.started:
            self.state.update(
                {
                    "status": "TERMINAL",
                    "decision": decision,
                    "attribution": attribution,
                    "scientific_terminal": scientific_terminal,
                    "first_divergence": first_divergence,
                    "completed_turns": len(rows),
                    "started": False,
                    "campaign_consumed": False,
                }
            )
            _atomic_json(self.paths.state, self.state, exclusive=True)
            self.paths.evidence.touch()
            self.paths.model_io.touch()
        self._record_failure_adjudication()
        _append_jsonl(
            self.paths.journal,
            {
                "event": "campaign_terminal",
                "mode": self.mode,
                "experiment_version": D5_EXPERIMENT_VERSION,
                "campaign_id": self.campaign_id,
                "authorization_id": self.authorization_id,
                "decision": decision,
                "attribution": attribution,
                "scientific_terminal": scientific_terminal,
                "first_divergence": first_divergence,
                "completed_turns": len(rows),
            },
        )
        self.state.update(
            {
                "status": "TERMINAL",
                "decision": decision,
                "attribution": attribution,
                "scientific_terminal": scientific_terminal,
                "first_divergence": first_divergence,
                "completed_turns": len(rows),
                "logical_generation_calls": self.ledger.logical_calls,
                "physical_generation_attempts": self.ledger.physical_attempts,
                "endpoint_calls": self.endpoint_call_count if self.live else 0,
                "provider_calls": self.ledger.logical_calls if self.live else 0,
                "model_calls": self.ledger.logical_calls if self.live else 0,
                "mode": self.mode,
                "started": self.started,
                "campaign_consumed": self.started,
            }
        )
        if self.ledger.role_call_limits:
            self.state["logical_calls_by_role"] = dict(self.ledger.calls_by_role)
        if self.ledger.compilation_role_call_limits:
            self.state["logical_calls_by_compilation"] = self.ledger.logical_calls_by_compilation
        _atomic_json(self.paths.state, self.state)
        planner_observability_digests: dict[str, str] = {}
        if self.mode == "planner_only":
            # An empty planner-wire file is valid when no response passed the
            # wire boundary; both planner custody files still need a bound hash.
            self.paths.planner_wire.touch(exist_ok=True)
            self.paths.stage_trace.touch(exist_ok=True)
            planner_observability_digests = {
                "planner_wire_sha256": _sha256_file(self.paths.planner_wire),
                "stage_trace_sha256": _sha256_file(self.paths.stage_trace),
            }
        if not self.paths.evidence.exists():
            self.paths.evidence.touch()
        evidence_digest = (
            _sha256_file(self.paths.evidence) if self.paths.evidence.exists() else None
        )
        journal_digest = _sha256_file(self.paths.journal)
        state_digest = _sha256_file(self.paths.state)
        model_io_digest = (
            _sha256_file(self.paths.model_io) if self.paths.model_io.exists() else None
        )
        terminal = {
            "experiment_version": D5_EXPERIMENT_VERSION,
            "mode": self.mode,
            "campaign_id": self.campaign_id,
            "authorization_id": self.authorization_id,
            "decision": decision,
            "attribution": attribution,
            "scientific_terminal": scientific_terminal,
            "first_divergence": first_divergence,
            "completed_turns": len(rows),
            "logical_generation_calls": self.ledger.logical_calls,
            "physical_generation_attempts": self.ledger.physical_attempts,
            "endpoint_calls": self.endpoint_call_count if self.live else 0,
            "provider_calls": self.ledger.logical_calls if self.live else 0,
            "model_calls": self.ledger.logical_calls if self.live else 0,
            "started": self.started,
            "campaign_consumed": self.started,
            "state_snapshot_sha256": state_digest,
            "journal_sha256": journal_digest,
            "evidence_sha256": evidence_digest,
        }
        if self.ledger.role_call_limits:
            terminal["logical_calls_by_role"] = dict(self.ledger.calls_by_role)
        if self.ledger.compilation_role_call_limits:
            terminal["logical_calls_by_compilation"] = self.ledger.logical_calls_by_compilation
        if isinstance(self.state.get("client_cleanup"), Mapping):
            terminal["client_cleanup"] = dict(self.state["client_cleanup"])
        if model_io_digest is not None:
            terminal["model_io_sha256"] = model_io_digest
        terminal.update(planner_observability_digests)
        _atomic_json(self.paths.terminal, terminal, exclusive=True)
        summary = {
            "experiment_version": D5_EXPERIMENT_VERSION,
            "mode": self.mode,
            "campaign_id": self.campaign_id,
            "authorization_id": self.authorization_id,
            "decision": decision,
            "attribution": attribution,
            "scientific_terminal": scientific_terminal,
            "first_divergence": first_divergence,
            "completed_turns": len(rows),
            "logical_generation_calls": self.ledger.logical_calls,
            "physical_generation_attempts": self.ledger.physical_attempts,
            "endpoint_calls": self.endpoint_call_count if self.live else 0,
            "provider_calls": self.ledger.logical_calls if self.live else 0,
            "model_calls": self.ledger.logical_calls if self.live else 0,
            "terminal_sha256": _sha256_file(self.paths.terminal),
        }
        if model_io_digest is not None:
            summary["model_io_sha256"] = model_io_digest
        summary.update(planner_observability_digests)
        _atomic_json(self.paths.summary, summary, exclusive=True)
        self._terminal_written = True
        return terminal


def verify_custody_artifacts(paths: EvidencePaths) -> dict[str, str]:
    """Recompute campaign custody, including planner-only observability when present."""
    required = (paths.state, paths.journal, paths.terminal, paths.summary, paths.evidence)
    if not all(path.is_file() for path in required):
        raise D5HarnessError("custody artifact set is incomplete")
    state = json.loads(paths.state.read_text(encoding="utf-8"))
    terminal = json.loads(paths.terminal.read_text(encoding="utf-8"))
    summary = json.loads(paths.summary.read_text(encoding="utf-8"))
    if not isinstance(state, Mapping) or not isinstance(terminal, Mapping):
        raise D5HarnessError("custody JSON shape is invalid")
    if not isinstance(summary, Mapping) or not evidence_is_redacted(state):
        raise D5HarnessError("custody redaction failed")
    if not evidence_is_redacted(terminal) or not evidence_is_redacted(summary):
        raise D5HarnessError("custody redaction failed")
    if state.get("status") != "TERMINAL":
        raise D5HarnessError("final state is not terminal")
    if state.get("campaign_id") != paths.campaign_id:
        raise D5HarnessError("state campaign identity mismatch")
    if terminal.get("campaign_id") != paths.campaign_id:
        raise D5HarnessError("terminal campaign identity mismatch")
    if summary.get("campaign_id") != paths.campaign_id:
        raise D5HarnessError("summary campaign identity mismatch")
    digests = {
        "state_sha256": _sha256_file(paths.state),
        "journal_sha256": _sha256_file(paths.journal),
        "evidence_sha256": _sha256_file(paths.evidence),
        "terminal_sha256": _sha256_file(paths.terminal),
    }
    if paths.model_io.exists():
        digests["model_io_sha256"] = _sha256_file(paths.model_io)
        if terminal.get("model_io_sha256") != digests["model_io_sha256"]:
            raise D5HarnessError("terminal model-I/O digest mismatch")
        if summary.get("model_io_sha256") != digests["model_io_sha256"]:
            raise D5HarnessError("summary model-I/O digest mismatch")
    if terminal.get("state_snapshot_sha256") != digests["state_sha256"]:
        raise D5HarnessError("terminal state digest mismatch")
    if terminal.get("journal_sha256") != digests["journal_sha256"]:
        raise D5HarnessError("terminal journal digest mismatch")
    if terminal.get("evidence_sha256") != digests["evidence_sha256"]:
        raise D5HarnessError("terminal evidence digest mismatch")
    if summary.get("terminal_sha256") != digests["terminal_sha256"]:
        raise D5HarnessError("summary terminal digest mismatch")
    if state.get("mode") == "planner_only":
        planner_paths = (paths.planner_wire, paths.stage_trace)
        if not all(path.is_file() for path in planner_paths):
            raise D5HarnessError("planner observability artifact set is incomplete")
        planner_digests = {
            "planner_wire_sha256": _sha256_file(paths.planner_wire),
            "stage_trace_sha256": _sha256_file(paths.stage_trace),
        }
        for key, digest in planner_digests.items():
            if terminal.get(key) != digest or summary.get(key) != digest:
                raise D5HarnessError(f"planner observability digest mismatch: {key}")
        digests.update(planner_digests)
    return digests


def _project_model_catalog(payload: object, expected_model: str) -> tuple[str, ...]:
    """Project exactly one model ID without retaining the response body."""
    if not isinstance(payload, Mapping) or not isinstance(payload.get("data"), list):
        raise D5ReadinessError(
            "endpoint_identity_mismatch",
            1,
            mismatched_fields=("model_catalog",),
        )
    identifiers = tuple(
        str(item.get("id", "")).strip() for item in payload["data"] if isinstance(item, Mapping)
    )
    if expected_model and identifiers != (expected_model,):
        raise D5ReadinessError(
            "endpoint_identity_mismatch",
            1,
            mismatched_fields=("model_catalog",),
        )
    return identifiers


def _project_props(payload: object, expected_contract: str) -> dict[str, Any]:
    """Project documented llama.cpp `/props` fields without synthetic flags."""
    if not isinstance(payload, Mapping):
        raise D5ReadinessError("endpoint_identity_mismatch", 2)
    path = payload.get("model_path")
    generation = payload.get("default_generation_settings")
    build_info = payload.get("build_info")
    slots = payload.get("total_slots")
    chat_template = payload.get("chat_template")
    if (
        not isinstance(path, str)
        or not path.strip()
        or not isinstance(generation, Mapping)
        or not isinstance(build_info, str)
        or not build_info.strip()
        or not isinstance(slots, int)
        or isinstance(slots, bool)
        or slots <= 0
        or not isinstance(chat_template, str)
        or not chat_template.strip()
    ):
        raise D5ReadinessError("endpoint_identity_mismatch", 2)
    if expected_contract != "json_schema":
        raise D5ReadinessError("endpoint_identity_mismatch", 2)
    runtime_defaults = _normalize_runtime_defaults(generation)
    context_size = runtime_defaults.get("n_ctx")
    if not isinstance(context_size, int) or isinstance(context_size, bool) or context_size <= 0:
        raise D5ReadinessError("endpoint_identity_mismatch", 2)
    normalized_path = path.strip()
    basename = Path(normalized_path).name
    return {
        "model_path_basename": basename,
        "model_path_fingerprint_sha256": d4.sha256_text(normalized_path),
        "context_size": context_size,
        "build_info": build_info.strip(),
        "total_slots": slots,
        "chat_template_sha256": hashlib.sha256(chat_template.encode("utf-8")).hexdigest(),
        "runtime_defaults_sha256": _sha256_json(runtime_defaults),
        "structured_output_contract": expected_contract,
        "gguf_byte_identity": str(payload.get("gguf_byte_identity", "NOT_AVAILABLE")),
    }


def _normalize_runtime_defaults(generation: Mapping[str, Any]) -> dict[str, Any]:
    """Flatten the one supported top-level params wrapper without losing facts."""
    if any(not isinstance(key, str) for key in generation):
        raise D5ReadinessError("endpoint_identity_mismatch", 2)
    outer = dict(generation)
    if "params" not in outer:
        return outer

    nested = outer.pop("params")
    if not isinstance(nested, Mapping) or any(not isinstance(key, str) for key in nested):
        raise D5ReadinessError("endpoint_identity_mismatch", 2)
    inner = dict(nested)
    if "params" in inner or set(outer).intersection(inner):
        raise D5ReadinessError("endpoint_identity_mismatch", 2)
    outer.update(inner)
    return outer


def validate_readiness_projection(
    observed: Mapping[str, Any],
    authorization: D5Authorization,
) -> D5ReadinessProjection:
    """Require runtime identity plus the statically authorized request control."""
    try:
        _validate_runtime_defaults_pins(
            authorization.runtime_defaults_sha256,
            authorization.endpoint_identity,
            required=True,
        )
    except D5StaticPreflightError as error:
        raise D5ReadinessError("runtime_defaults_authorization_invalid", 0) from error
    required = {
        "model_catalog",
        "model_path_basename",
        "model_path_fingerprint_sha256",
        "context_size",
        "build_info",
        "total_slots",
        "chat_template_sha256",
        "runtime_defaults_sha256",
        "structured_output_contract",
    }
    if not required <= set(observed):
        raise D5ReadinessError("endpoint_identity_mismatch", 2)
    if (
        authorization.minimum_context_size
        and int(observed["context_size"]) < authorization.minimum_context_size
    ):
        raise D5ReadinessError("context_budget_insufficient", 2)
    if (
        authorization.runtime_defaults_sha256
        and observed["runtime_defaults_sha256"] != authorization.runtime_defaults_sha256
    ):
        raise D5ReadinessError("runtime_defaults_mismatch", 2)
    if observed["structured_output_contract"] != authorization.structured_output_contract:
        raise D5ReadinessError("structured_output_contract_mismatch", 2)
    expected = dict(authorization.endpoint_identity)
    if not isinstance(expected.get("chat_template_sha256"), str):
        raise D5ReadinessError("endpoint_identity_mismatch", 2)
    try:
        _authorized_thinking_controls(authorization)
    except D5StaticPreflightError:
        raise D5ReadinessError("thinking_off_not_established", 2) from None
    mismatched_fields: list[str] = []
    for key, value in expected.items():
        observed_value = observed.get(key)
        if isinstance(observed_value, tuple) and isinstance(value, list):
            observed_value = list(observed_value)
        if observed_value != value:
            mismatched_fields.append(key)
    if mismatched_fields:
        raise D5ReadinessError(
            "endpoint_identity_mismatch",
            2,
            mismatched_fields=mismatched_fields,
        )
    if not authorization.thinking_off:
        raise D5ReadinessError("thinking_off_not_established", 2)
    return D5ReadinessProjection(**dict(observed), thinking_off=True)


@dataclass(frozen=True, slots=True)
class D5OperationalReadiness:
    """Successful two-GET readiness result with no generation probe."""

    projection: D5ReadinessProjectionProtocol
    endpoint_calls: tuple[str, ...]
    adapter: object | None = None
    live: bool = False
    provider_calls: int = 0
    model_calls: int = 0


def prepare_readiness(
    *,
    authorization: D5Authorization,
    project_config: ProjectConfig,
    api_key_loader: Callable[[], str],
    endpoint_get: Callable[[str, str], object],
    static_preflight: Mapping[str, Any],
    provider_factory: Callable[[str], object] | None = None,
    model_catalog_url: str | None = None,
    props_url: str | None = None,
) -> D5OperationalReadiness:
    """Perform exactly two injectable identity observations after static checks."""
    if static_preflight.get("status") != "PASS":
        raise D5ReadinessError("static_preflight_failed", 0)
    try:
        _validate_runtime_defaults_pins(
            authorization.runtime_defaults_sha256,
            authorization.endpoint_identity,
            required=True,
        )
    except D5StaticPreflightError as error:
        raise D5ReadinessError("runtime_defaults_authorization_invalid", 0) from error
    _validate_project_config(project_config)
    try:
        token = api_key_loader()
    except d4.ReadinessFailure as error:
        raise D5ReadinessError(error.reason_code, error.identity_endpoint_calls) from None
    if not isinstance(token, str) or not token.strip():
        raise D5ReadinessError("credential_unavailable", 0)
    catalog_url = model_catalog_url or project_config.model_catalog_url
    runtime_props_url = props_url or project_config.props_url
    calls: list[str] = []

    def get(url: str) -> object:
        calls.append(url)
        return endpoint_get(url, token)

    try:
        # Keep the established two-GET sequence; exact identity is checked below.
        catalog = _project_model_catalog(get(catalog_url), "")
        props = _project_props(get(runtime_props_url), authorization.structured_output_contract)
        observed = {"model_catalog": catalog, **props}
        projection = validate_readiness_projection(observed, authorization)
    except D5ReadinessError as error:
        raise D5ReadinessError(
            error.reason,
            len(calls),
            http_status=error.http_status,
            mismatched_fields=error.mismatched_fields,
        ) from None
    except Exception:
        raise D5ReadinessError("endpoint_unreachable", len(calls)) from None
    if tuple(calls) != (catalog_url, runtime_props_url):
        raise D5ReadinessError("endpoint_order_mismatch", len(calls))
    adapter = None
    if provider_factory is not None:
        try:
            adapter = provider_factory(token)
        except D5ReadinessError:
            raise
        except Exception:
            raise D5ReadinessError("provider_construction_failed", len(calls)) from None
    return D5OperationalReadiness(
        projection=projection,
        endpoint_calls=("/v1/models", "/props"),
        adapter=adapter,
        live=provider_factory is not None,
    )


class _PhysicalAttemptObserver:
    """Observe generation HTTP bodies while one logical call is active."""

    def __init__(self) -> None:
        self.active_logical_index: int | None = None
        self.callback: Callable[[int], None] | None = None
        self.model_io_callback: Callable[[dict[str, Any]], None] | None = None
        self.planner_diagnostic_callback: Callable[[dict[str, Any]], None] | None = None
        self.worker_diagnostic_callback: Callable[[dict[str, Any]], None] | None = None
        self.active_turn_id: str | None = None
        self.active_role: str | None = None
        self.active_model: str | None = None
        self.active_generation_purpose: str | None = None
        self.last_response: dict[str, Any] | None = None
        self._attempts: dict[int, int] = {}
        self._pending_responses: dict[int, dict[str, Any]] = {}

    async def __call__(self, request: object) -> None:
        """Remain compatible with existing injected request event hooks."""
        await self.on_request(request)

    async def on_request(self, request: object) -> None:
        """Count and capture only generation requests, never readiness GETs."""
        url = getattr(request, "url", None)
        path = str(getattr(url, "path", ""))
        if not path.endswith("/chat/completions"):
            return
        logical_context = d4.current_logical_call_context()
        if logical_context is None:
            if self.active_logical_index is None:
                raise D5HarnessError("generation attempt has no active logical call")
            logical_context = {
                "index": self.active_logical_index,
                "generation_role": self.active_role,
                "model": self.active_model,
                "generation_purpose": self.active_generation_purpose,
            }
        if self.callback is None:
            raise D5HarnessError("generation attempt has no active logical call")
        logical_index = int(logical_context["index"])
        role = logical_context.get("generation_role")
        model = logical_context.get("model")
        attempt = self._attempts.get(logical_index, 0) + 1
        body = bytes(getattr(request, "content", b""))
        self._pending_responses[id(request)] = {
            "event": "physical_request",
            "turn_id": self.active_turn_id,
            "logical_call_index": logical_index,
            "role": role,
            "model": model,
            "physical_attempt": attempt,
            "request_sha256": hashlib.sha256(body).hexdigest(),
            "request_body_base64": base64.b64encode(body).decode("ascii"),
            "request_body": body.decode("utf-8", errors="replace"),
            "request_json": _json_body(body),
        }
        if self.planner_diagnostic_callback is not None:
            self.planner_diagnostic_callback(
                {
                    "event": "physical_request",
                    "generation_purpose": logical_context.get("generation_purpose")
                    or self.active_generation_purpose
                    or _planner_generation_purpose(logical_index),
                    "logical_call_index": logical_index,
                    "physical_attempt": attempt,
                    "request_sha256": hashlib.sha256(body).hexdigest(),
                    "request_body_base64": base64.b64encode(body).decode("ascii"),
                    "request_json": _json_body(body),
                }
            )
        self.callback(logical_index)
        self._attempts[logical_index] = attempt
        if self.model_io_callback is not None:
            self.model_io_callback(dict(self._pending_responses[id(request)]))

    async def on_response(self, response: object) -> None:
        """Capture the matching response body without headers."""
        request = getattr(response, "request", None)
        pending = self._pending_responses.pop(id(request), None)
        if pending is None:
            return
        aread = getattr(response, "aread", None)
        body = await aread() if callable(aread) else bytes(getattr(response, "content", b""))
        response_row = {
            key: value
            for key, value in pending.items()
            if key not in {"event", "request_body", "request_body_base64", "request_json"}
        }
        response_row.update(
            {
                "event": "physical_response",
                "http_status": getattr(response, "status_code", None),
                "response_sha256": hashlib.sha256(body).hexdigest(),
                "response_body_base64": base64.b64encode(body).decode("ascii"),
                "response_body": body.decode("utf-8", errors="replace"),
                "response_json": _json_body(body),
            }
        )
        response_json = _json_body(body)
        assistant_content = None
        if isinstance(response_json, Mapping):
            choices = response_json.get("choices")
            if isinstance(choices, list) and choices:
                first_choice = choices[0]
                if isinstance(first_choice, Mapping):
                    message = first_choice.get("message")
                    if isinstance(message, Mapping):
                        assistant_content = message.get("content")
        self.last_response = {
            "http_status": response_row["http_status"],
            "response_sha256": response_row["response_sha256"],
            "assistant_content": assistant_content,
        }
        if self.planner_diagnostic_callback is not None:
            self.planner_diagnostic_callback(
                {
                    "event": "physical_response",
                    "generation_purpose": response_row.get("generation_purpose")
                    or self.active_generation_purpose
                    or _planner_generation_purpose(int(response_row["logical_call_index"])),
                    "logical_call_index": response_row["logical_call_index"],
                    "physical_attempt": response_row["physical_attempt"],
                    "http_status": response_row["http_status"],
                    "response_sha256": response_row["response_sha256"],
                    "response_body_base64": base64.b64encode(body).decode("ascii"),
                    "assistant_content": assistant_content,
                }
            )
        if self.model_io_callback is not None:
            self.model_io_callback(response_row)

    def logical_call_aborted(self, event: Mapping[str, Any]) -> None:
        """Close unresolved physical requests without fabricating responses."""
        logical_index = int(event["index"])
        pending_keys = [
            request_id
            for request_id, row in self._pending_responses.items()
            if row.get("logical_call_index") == logical_index
        ]
        for request_id in pending_keys:
            pending = self._pending_responses.pop(request_id)
            if self.model_io_callback is not None:
                self.model_io_callback(
                    {
                        "event": "physical_termination",
                        "turn_id": self.active_turn_id,
                        "logical_call_index": logical_index,
                        "role": pending.get("role"),
                        "model": pending.get("model"),
                        "physical_attempt": pending.get("physical_attempt"),
                        "request_sha256": pending.get("request_sha256"),
                        "termination_kind": event.get("termination_kind"),
                        "exception_type": event.get("exception_type"),
                        "exception_module": event.get("exception_module"),
                        "status_code": event.get("status_code"),
                        "timeout": event.get("timeout"),
                    }
                )
        if self.model_io_callback is not None:
            self.model_io_callback(
                {
                    "event": "logical_call_aborted",
                    "logical_call_index": logical_index,
                    "role": event.get("generation_role"),
                    "model": event.get("model"),
                    "termination_kind": event.get("termination_kind"),
                    "exception_type": event.get("exception_type"),
                    "exception_module": event.get("exception_module"),
                    "status_code": event.get("status_code"),
                    "timeout": event.get("timeout"),
                }
            )

    def set_active_turn(self, turn_id: str) -> None:
        """Set the current frozen turn without entering the provider body."""
        self.active_turn_id = str(turn_id)

    def bind_model_io(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind append-only model-I/O custody."""
        self.model_io_callback = callback

    def bind_planner_diagnostic(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind private planner-only raw request/response custody."""
        self.planner_diagnostic_callback = callback

    def bind_worker_diagnostic(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind canonical graph exception diagnostics to campaign custody."""
        self.worker_diagnostic_callback = callback

    def capture_worker_diagnostic(self, event: Mapping[str, Any]) -> None:
        """Forward bounded worker diagnostics without changing graph behavior."""
        if self.worker_diagnostic_callback is not None:
            self.worker_diagnostic_callback(dict(event))

    def logical_call_started(self, event: Mapping[str, Any]) -> None:
        """Track role and model alongside the existing logical identity."""
        self.active_logical_index = int(event["index"])
        self.active_role = str(event.get("generation_role", ""))
        self.active_model = str(event.get("model", ""))
        self.active_generation_purpose = (
            str(event["generation_purpose"])
            if event.get("generation_purpose") is not None
            else None
        )
        self._attempts[self.active_logical_index] = 0

    def logical_call_completed(self, event: Mapping[str, Any]) -> None:
        """Persist the canonical backend parse/validation result."""
        if self.model_io_callback is not None:
            response_reason = event.get("response_reason")
            if hasattr(response_reason, "value"):
                response_reason = response_reason.value
            validation_shape = event.get("validation_shape")
            to_json = getattr(validation_shape, "to_json", None)
            if callable(to_json):
                validation_shape = to_json()
            row = {
                "event": "logical_call_result",
                "logical_call_index": event.get("index"),
                "role": event.get("generation_role"),
                "model": event.get("model"),
                "engine_outcome": event.get("outcome"),
                "failure_category": event.get("failure_category"),
                "response_reason": response_reason,
                "validation_shape": validation_shape,
            }
            if self.planner_diagnostic_callback is not None:
                self.planner_diagnostic_callback(
                    {
                        **row,
                        "generation_purpose": event.get("generation_purpose")
                        or self.active_generation_purpose
                        or _planner_generation_purpose(int(event.get("index", 0))),
                    }
                )
            self.model_io_callback(row)


def _json_body(body: bytes) -> object:
    """Parse a captured JSON body without changing its separately hashed bytes."""
    try:
        return json.loads(body)
    except (TypeError, ValueError):
        return None


def _contains_forbidden_key(value: object, forbidden: set[str]) -> bool:
    """Reject header-like keys anywhere in structured model-I/O data."""
    if isinstance(value, Mapping):
        return any(
            str(key).casefold() in forbidden or _contains_forbidden_key(item, forbidden)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_forbidden_key(item, forbidden) for item in value)
    return False


class _ObservedLiveAdapter:
    """Add D5 custody hooks around the accepted D4 canonical adapter."""

    observes_physical_attempts = True

    def __init__(
        self,
        inner: object,
        observer: _PhysicalAttemptObserver,
        *,
        planner_first_pass_max_output_tokens: int | None = None,
    ) -> None:
        self.inner = inner
        self.observer = observer
        self.planner_first_pass_max_output_tokens = planner_first_pass_max_output_tokens
        self._trace_events: list[dict[str, Any]] = []
        self._stop_after_wire = False

    def enable_planner_only_boundary(self) -> None:
        """Stop the canonical planner after a validated wire response."""
        self._stop_after_wire = True

    def stop_at_planner_boundary(self, event: Mapping[str, Any]) -> None:
        """End observation on validated wire or, opt-in, initial structural rejection."""
        if not self._stop_after_wire:
            return
        if event.get("event") == "PLANNER_GENERATION_PASS":
            raise _PlannerOnlyWireCaptured
        if (
            self.planner_first_pass_max_output_tokens is not None
            and event.get("event") == "PLANNER_GENERATION_FAIL"
            and event.get("attempt") == 1
            and event.get("category") == ProviderFailureCategory.INVALID_RESPONSE.value
        ):
            raise _PlannerFirstResponseInvalid

    def consume_planner_trace_events(self) -> tuple[dict[str, Any], ...]:
        """Return and clear planner trace events collected since the last case."""
        events = tuple(self._trace_events)
        self._trace_events.clear()
        return events

    def bind_call_started(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind logical custody and select the active HTTP call."""

        def wrapped(event: dict[str, Any]) -> None:
            self.observer.logical_call_started(event)
            callback(event)

        self.inner.bind_call_started(wrapped)

    def bind_call_completed(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Forward bounded logical completion custody."""

        def wrapped(event: dict[str, Any]) -> None:
            self.observer.logical_call_completed(event)
            try:
                callback(event)
            finally:
                if self.observer.active_logical_index == event.get("index"):
                    self.observer.active_logical_index = None

        self.inner.bind_call_completed(wrapped)

    def bind_call_aborted(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Forward logical aborts while closing unresolved transport observations."""

        def wrapped(event: dict[str, Any]) -> None:
            self.observer.logical_call_aborted(event)
            try:
                callback(event)
            finally:
                if self.observer.active_logical_index == event.get("index"):
                    self.observer.active_logical_index = None

        self.inner.bind_call_aborted(wrapped)

    def bind_worker_diagnostic(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind canonical compile-worker exception evidence."""
        self.observer.bind_worker_diagnostic(callback)

    def bind_physical_attempt(self, callback: Callable[[int], None]) -> None:
        """Bind the D5 ledger to each observed SDK transport attempt."""
        self.observer.callback = callback

    def set_active_turn(self, turn_id: str) -> None:
        """Bind model-I/O records to the current campaign turn."""
        self.observer.set_active_turn(turn_id)

    def set_reasoning_mode_condition(self, case: Mapping[str, Any]) -> None:
        """Switch only the frozen reasoning bit on the existing D5 provider."""
        turn_id = str(case.get("turn_id", ""))
        if (
            self.planner_first_pass_max_output_tokens != 4096
            or turn_id not in REASONING_MODE_ROLE_BY_TURN
        ):
            raise D5HarnessError("reasoning-mode case custody drifted")
        expected_role = REASONING_MODE_ROLE_BY_TURN[turn_id]
        if case.get("role") != ("planner" if expected_role == "planner" else "section"):
            raise D5HarnessError("reasoning-mode role differs from frozen case")
        condition = case.get("condition")
        if condition not in {"thinking_enabled", "thinking_disabled"}:
            raise D5HarnessError("reasoning-mode condition is invalid")
        if len(self.inner.call_source.backends) != 1:
            raise D5HarnessError("reasoning-mode provider topology changed")
        counted = self.inner.call_source.backends[0]
        from wellplot.agent.providers.openai_compat_v2 import OpenAICompatibleBackendV2

        if not isinstance(counted.delegate, OpenAICompatibleBackendV2):
            raise D5HarnessError("reasoning-mode provider implementation changed")
        current = counted.delegate.request_options
        if current not in (_thinking_mode_options(False), _thinking_mode_options(True)):
            raise D5HarnessError("reasoning-mode request options drifted")
        counted.delegate = replace(
            counted.delegate,
            request_options=_thinking_mode_options(condition == "thinking_enabled"),
        )
        counted.specialist_observation = expected_role == "section_worker"

    def bind_model_io(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind exact transport body capture to campaign custody."""
        self.observer.bind_model_io(callback)

    def bind_planner_diagnostic(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Bind private raw planner wire capture to smoke custody."""
        self.observer.bind_planner_diagnostic(callback)

    async def execute_smoke(self, custody: D5SmokeCustody) -> SmokeReadyResponse:
        """Issue one smoke call through the adapter's existing provider backend."""
        backend = self.inner.session.session.compiler.dependencies.planner.backend
        delegate = getattr(backend, "delegate", None)
        if delegate is None or not callable(getattr(delegate, "generate_structured", None)):
            raise D5HarnessError("canonical provider backend is unavailable")
        logical_index = custody.ledger.reserve()
        self.set_active_turn(SMOKE_TURN_ID)
        self.observer.logical_call_started(
            {
                "index": logical_index,
                "generation_role": SMOKE_ROLE,
                "model": getattr(delegate, "model", ""),
            }
        )
        request = StructuredGenerationRequest(
            system_prompt=SMOKE_SYSTEM_PROMPT,
            user_prompt=SMOKE_USER_PROMPT,
            timeout_seconds=EXPECTED_TIMEOUT_SECONDS,
            temperature=0.0,
        )
        try:
            result = await delegate.generate_structured(
                request,
                response_model=SmokeReadyResponse,
            )
        except ProviderRequestError as error:
            self.observer.logical_call_completed(
                {
                    "index": logical_index,
                    "generation_role": SMOKE_ROLE,
                    "model": getattr(delegate, "model", ""),
                    "outcome": "failure",
                    "failure_category": error.category.value,
                    "response_reason": getattr(error, "response_reason", None),
                    "validation_shape": getattr(error, "validation_shape", None),
                }
            )
            raise
        except Exception:
            self.observer.logical_call_completed(
                {
                    "index": logical_index,
                    "generation_role": SMOKE_ROLE,
                    "model": getattr(delegate, "model", ""),
                    "outcome": "failure",
                    "failure_category": "invalid_response",
                }
            )
            raise
        self.observer.logical_call_completed(
            {
                "index": logical_index,
                "generation_role": SMOKE_ROLE,
                "model": getattr(delegate, "model", ""),
                "outcome": "success",
            }
        )
        if result.value.status != "READY":
            raise D5HarnessError("smoke response did not establish READY")
        return result.value

    @property
    def logical_call_count(self) -> int:
        """Expose the canonical adapter's logical cursor."""
        return int(self.inner.logical_call_count)

    async def execute_turn(
        self,
        case: Mapping[str, Any],
        expected: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        """Execute through the accepted Direct Notebook adapter."""
        return await self.inner.execute_turn(case, expected)

    async def execute_planner_case(self, case: Mapping[str, Any]) -> Mapping[str, Any]:
        """Dispatch one frozen observation through its canonical D5 boundary."""
        if case["turn_id"] in RESPONSE_AGENT_TURN_IDS:
            return await self._observe_response_agent(case)
        if case["turn_id"] in SPECIALIST_TURN_IDS:
            return await self._observe_specialist(case)
        if (
            str(case.get("turn_id", "")) in REASONING_MODE_ROLE_BY_TURN
            and case.get("role") == "section"
        ):
            return await self._observe_specialist(case)
        observation_population = next(
            (p for p in H1_POPULATIONS if case["turn_id"] in _h1_contract(p)[2]), None
        )
        is_h1 = observation_population is not None
        if observation_population is not None:
            frozen = _load_planner_population(self.inner.repo_root, observation_population)
            if self.planner_first_pass_max_output_tokens != 4096 or case not in frozen:
                raise D5HarnessError("H1 observation case custody drifted")
            context = {
                "document_summary": {},
                "source_summary": {},
                "source_asset_identity": {
                    "kind": "synthetic_inspection",
                    "context_sha256": _sha256_json(case["context"]),
                },
                "source_channel_count": sum(
                    len(source["channels"]) for source in case["context"].get("sources", ())
                ),
                "numeric_sample_apis_invoked": False,
            }
        else:
            context = _build_planner_smoke_inputs(self.inner.repo_root, case)
        session = self.inner.session.session
        planner = session.compiler.dependencies.planner
        from wellplot.agent.code_mode.planner import SemanticPlanner

        if not isinstance(planner, SemanticPlanner):
            raise D5HarnessError("canonical semantic planner is unavailable")
        self.set_active_turn(str(case["turn_id"]))
        if observation_population == REASONING_MODE_POPULATION:
            self.set_reasoning_mode_condition(case)
        self.enable_planner_only_boundary()
        source_evidence = {
            "source_asset_identity": context["source_asset_identity"],
            "source_channel_count": context["source_channel_count"],
            "numeric_sample_apis_invoked": context["numeric_sample_apis_invoked"],
        }
        try:
            await planner.plan(
                request=str(case["request"]),
                mode="revise",
                current_document_summary=context["document_summary"],
                source_summary=context["source_summary"],
                timeout_seconds=session.config.timeout_seconds,
                temperature=0 if is_h1 else session.config.planner_temperature,
                max_output_tokens=(
                    self.planner_first_pass_max_output_tokens or session.config.max_output_tokens
                ),
                **({"_h1_case": case} if is_h1 else {}),
            )
            if is_h1:
                raise D5HarnessError("H1 planner unexpectedly returned an executable result")
        except (_PlannerOnlyWireCaptured, _H1ObservationComplete):
            return {
                "observation_status": "SCHEMA_VALID_WIRE_CAPTURED",
                "schema_valid": True,
                **source_evidence,
            }
        except _PlannerFirstResponseInvalid:
            return {
                "observation_status": "MODEL_STRUCTURAL_FAILURE",
                "schema_valid": False,
                "failure_category": "MODEL_STRUCTURAL_INVALID_RESPONSE",
                **source_evidence,
            }
        except ProviderRequestError as error:
            if error.category is not ProviderFailureCategory.INVALID_RESPONSE:
                raise
            return {
                "observation_status": "MODEL_STRUCTURAL_FAILURE",
                "schema_valid": False,
                "failure_category": "MODEL_STRUCTURAL_INVALID_RESPONSE",
                "provider_response_reason": getattr(
                    getattr(error, "response_reason", None), "value", None
                ),
                **source_evidence,
            }
        except PlannerSemanticFailure as error:
            if not error.code.startswith("request_compilation_"):
                raise
            return {
                "observation_status": "REQUEST_COMPILATION_REJECTION",
                "schema_valid": None,
                "correction_usage": {
                    "initial_generation": 0,
                    "native_correction": 0,
                },
                "failure_category": error.code,
                "request_compilation_code": error.code,
                "source_asset_identity": context["source_asset_identity"],
                "source_channel_count": context["source_channel_count"],
                "numeric_sample_apis_invoked": context["numeric_sample_apis_invoked"],
            }
        finally:
            self._stop_after_wire = False
        return {
            "observation_status": "PLANNER_COMPLETED_BEFORE_WIRE_CAPTURE",
            "schema_valid": False,
            "source_asset_identity": context["source_asset_identity"],
            "source_channel_count": context["source_channel_count"],
            "numeric_sample_apis_invoked": context["numeric_sample_apis_invoked"],
        }

    async def _observe_specialist(self, case: Mapping[str, Any]) -> Mapping[str, Any]:
        from wellplot.agent.code_mode.canonical_workers import CanonicalReportWorker
        from wellplot.agent.code_mode.typed_section_worker import CanonicalSectionWorker

        root = self.inner.repo_root
        population = (
            REASONING_MODE_POPULATION
            if case.get("turn_id") in REASONING_MODE_ROLE_BY_TURN
            else SPECIALIST_POPULATION
        )
        if self.planner_first_pass_max_output_tokens != 4096 or case not in (
            _load_planner_population(root, population)
        ):
            raise D5HarnessError("specialist case custody drifted")
        if population == REASONING_MODE_POPULATION:
            self.set_reasoning_mode_condition(case)
        (backend,) = self.inner.call_source.backends
        if not backend.specialist_observation:
            raise D5HarnessError("specialist backend controls not bound")
        role = case["role"] + "_worker"
        worker = (
            CanonicalReportWorker(backend)
            if role == "report_worker"
            else CanonicalSectionWorker(backend)
        )
        prompt, user = _specialist_observation_input(root, case)
        request = StructuredGenerationRequest(
            prompt, user, self.inner.session.session.config.timeout_seconds, 0, 4096
        )
        self._trace_events.append(
            {
                "event": "SPECIALIST_GENERATION_ENTER",
                "generation_role": role,
                "input_sha256": _sha256_json((prompt, user)),
            }
        )
        try:
            response = await worker.observe_first_response(request)
        except ProviderRequestError as error:
            self._trace_events.append(
                {
                    "event": "SPECIALIST_GENERATION_FAIL",
                    "generation_role": role,
                    "category": error.category.value,
                }
            )
            if error.category != ProviderFailureCategory.INVALID_RESPONSE:
                raise
            return {
                "observation_status": "MODEL_STRUCTURAL_FAILURE",
                "schema_valid": False,
                "failure_category": "MODEL_STRUCTURAL_INVALID_RESPONSE",
            }
        self._trace_events.append(
            {
                "event": "SPECIALIST_GENERATION_PASS",
                "generation_role": role,
                "attempt": 1,
                "response_schema": _sha256_json(type(response.value).model_json_schema()),
                "validated_response": response.value.model_dump(mode="json"),
            }
        )
        return {"observation_status": "SCHEMA_VALID_WIRE_CAPTURED", "schema_valid": True}

    async def _observe_response_agent(self, case: Mapping[str, Any]) -> Mapping[str, Any]:
        """Capture one response-agent DTO without planner or authoring dispatch."""
        if (
            self.planner_first_pass_max_output_tokens != 4096
            or case not in _load_planner_population(self.inner.repo_root, RESPONSE_AGENT_POPULATION)
        ):
            raise D5HarnessError("response-agent case custody drifted")
        (backend,) = self.inner.call_source.backends
        if not backend.response_observation:
            raise D5HarnessError("response-agent backend controls not bound")
        prompt, user = _response_agent_observation_input(self.inner.repo_root, case)
        request = StructuredGenerationRequest(
            prompt,
            user,
            self.inner.session.session.config.timeout_seconds,
            0,
            4096,
        )
        role = "response_agent"
        self._trace_events.append(
            {
                "event": "RESPONSE_AGENT_GENERATION_ENTER",
                "generation_role": role,
                "input_sha256": _sha256_json((prompt, user)),
            }
        )
        try:
            response = await backend.generate_structured(
                request,
                response_model=d4.ResponseAgentObservation,
            )
        except ProviderRequestError as error:
            self._trace_events.append(
                {
                    "event": "RESPONSE_AGENT_GENERATION_FAIL",
                    "generation_role": role,
                    "category": error.category.value,
                }
            )
            if error.category is not ProviderFailureCategory.INVALID_RESPONSE:
                raise
            return {
                "observation_status": "MODEL_STRUCTURAL_FAILURE",
                "schema_valid": False,
                "failure_category": "MODEL_STRUCTURAL_INVALID_RESPONSE",
            }
        value = response.value.model_dump(mode="json")
        self._trace_events.append(
            {
                "event": "RESPONSE_AGENT_GENERATION_PASS",
                "generation_role": role,
                "attempt": 1,
                "response_schema": _sha256_json(d4.ResponseAgentObservation.model_json_schema()),
                "validated_response": value,
            }
        )
        return {
            "observation_status": "SCHEMA_VALID_WIRE_CAPTURED",
            "schema_valid": True,
            "generation_role": role,
            "response": value["response"],
        }


def create_live_adapter(
    *,
    repo_root: Path,
    artifact_root: Path,
    api_key: str,
    project_config: ProjectConfig,
    http_client_factory: Callable[[Callable[[object], Any]], object] | None = None,
    base_url: str | None = None,
    model: str | None = None,
    provider_name: str | None = None,
    request_options: Mapping[str, object] | None = None,
    require_thinking_control: bool = False,
    notebook_smoke_mode: str = "",
    planner_smoke_profile: str = "",
    max_retries_override: int | None = None,
    logical_call_ceiling: int | None = None,
    planner_first_pass_max_output_tokens: int | None = None,
    specialist_observation: bool = False,
    response_observation: bool = False,
    mixed_role_observation: bool = False,
    mixed_role_max_output_tokens: int = 4096,
    session_config: object | None = None,
    trace_callback: Callable[[Mapping[str, Any]], None] | None = None,
    compile_result_callback: Callable[[Any], None] | None = None,
    section_action_callback: Callable[[Mapping[str, object]], None] | None = None,
    section_action_capture_mode: Literal["off", "diagnostics", "validated_dto"] = "off",
) -> _ObservedLiveAdapter:
    """Build the canonical adapter with optional harness-scoped retry control."""
    import httpx
    from openai import AsyncOpenAI

    from wellplot.agent.providers.openai_compat_v2 import OpenAICompatibleBackendV2

    _validate_project_config(project_config)
    if planner_smoke_profile and planner_smoke_profile != QWEN4_PLANNER_SCHEMA_PROFILE:
        raise D5StaticPreflightError("unsupported planner-smoke adapter profile")
    if planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE and (
        notebook_smoke_mode
        or base_url != CBL_SCIENTIFIC_BASE_URL
        or model != CBL_SCIENTIFIC_MODEL
        or provider_name != EXPECTED_PROVIDER
        or max_retries_override != 0
        or logical_call_ceiling != 1
        or planner_first_pass_max_output_tokens is not None
        or not require_thinking_control
        or request_options != CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
        or specialist_observation
        or response_observation
        or mixed_role_observation
    ):
        raise D5StaticPreflightError("Qwen4 planner-schema adapter controls drifted")
    if section_action_capture_mode not in {"off", "diagnostics", "validated_dto"}:
        raise D5StaticPreflightError("invalid section action capture mode")
    if section_action_capture_mode != "off" and section_action_callback is None:
        raise D5StaticPreflightError("section action observer is required")
    if require_thinking_control:
        if notebook_smoke_mode not in {
            "",
            CBL_NOTEBOOK_SMOKE_MODE,
            S06_PQ_NOTEBOOK_SMOKE_MODE,
            INTEGRATED_NOTEBOOK_SMOKE_MODE,
        } or (notebook_smoke_mode and planner_smoke_profile):
            raise D5StaticPreflightError("unsupported adapter thinking-control profile")
        expected_options = (
            CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
            if notebook_smoke_mode
            in {CBL_NOTEBOOK_SMOKE_MODE, S06_PQ_NOTEBOOK_SMOKE_MODE, INTEGRATED_NOTEBOOK_SMOKE_MODE}
            or planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE
            or request_options == CBL_NOTEBOOK_SMOKE_THINKING_CONTROLS
            else _thinking_control_options()
        )
        request_options = _validated_thinking_control_options(
            request_options,
            expected_options=expected_options,
        )
    max_retries = project_config.provider.max_retries
    if max_retries_override is not None:
        if type(max_retries_override) is not int or max_retries_override < 0:
            raise D5StaticPreflightError("max retries override must be a non-negative integer")
        max_retries = max_retries_override
    if planner_first_pass_max_output_tokens is not None and (
        planner_first_pass_max_output_tokens != A10_FIRST_PASS_MAX_OUTPUT_TOKENS or max_retries != 0
    ):
        raise D5StaticPreflightError("invalid first-pass adapter controls")
    d4_logical_call_ceiling = d4.MAX_LOGICAL_CALLS
    if logical_call_ceiling is not None:
        if type(logical_call_ceiling) is not int or logical_call_ceiling < 1:
            raise D5StaticPreflightError("logical call ceiling must be a positive integer")
        d4_logical_call_ceiling = logical_call_ceiling
    observer = _PhysicalAttemptObserver()
    http_client = (
        http_client_factory(observer)
        if http_client_factory is not None
        else httpx.AsyncClient(
            event_hooks={"request": [observer.on_request], "response": [observer.on_response]}
        )
    )
    resolved_base_url = base_url or project_config.openai_compat_base_url
    resolved_model = model or project_config.provider.model
    resolved_provider = provider_name or project_config.provider.name
    client = AsyncOpenAI(
        api_key=api_key,
        base_url=resolved_base_url,
        timeout=project_config.provider.timeout_seconds,
        max_retries=max_retries,
        http_client=http_client,
    )
    backend = OpenAICompatibleBackendV2(
        model=resolved_model,
        client=client,
        structured_output=project_config.runtime.structured_output,
        request_options=request_options,
        max_tokens_parameter=(
            "max_tokens"
            if planner_first_pass_max_output_tokens is not None
            else "max_completion_tokens"
        ),
    )
    calls: list[Any] = []
    ledger = d4.LogicalCallLedger(max_calls=d4_logical_call_ceiling)
    counted = d4.CountingBackend(
        delegate=backend,
        provider=resolved_provider,
        model=resolved_model,
        max_calls=d4_logical_call_ceiling,
        calls=calls,
        ledger=ledger,
        capture_logical_identity=section_action_capture_mode != "off",
        planner_max_output_tokens=(
            CBL_SCIENTIFIC_OUTPUT_TOKENS
            if planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE
            else planner_first_pass_max_output_tokens
        ),
        specialist_observation=specialist_observation,
        response_observation=response_observation,
        mixed_role_observation=mixed_role_observation,
        mixed_role_max_output_tokens=mixed_role_max_output_tokens,
    )
    trace_events: list[dict[str, Any]] = []

    def relay_trace(event: Mapping[str, Any]) -> None:
        trace_events.append(dict(event))
        if trace_callback is not None:
            trace_callback(event)
        adapter.stop_at_planner_boundary(event)

    session = d4.build_notebook_session(
        backend=counted,
        provider=resolved_provider,
        model=resolved_model,
        server_root=repo_root,
        credential_source="configured",
        timeout=project_config.provider.timeout_seconds,
        diagnostic_callback=observer.capture_worker_diagnostic,
        trace_callback=relay_trace,
        compile_result_callback=compile_result_callback,
        section_action_callback=section_action_callback,
        section_action_capture_mode=section_action_capture_mode,
    )
    if session_config is not None:
        from wellplot.agent.session import AgentSessionConfig

        if not isinstance(session_config, AgentSessionConfig):
            raise D5StaticPreflightError("notebook session configuration is invalid")
        session = replace(session, session=replace(session.session, config=session_config))
    inner = d4.D4CampaignAdapter(
        repo_root=repo_root,
        artifact_root=artifact_root,
        session=session,
        call_source=d4.CampaignCallSource(backends=(counted,), calls=calls, ledger=ledger),
        provider_backed=True,
    )
    adapter = _ObservedLiveAdapter(
        inner,
        observer,
        planner_first_pass_max_output_tokens=planner_first_pass_max_output_tokens,
    )
    adapter._trace_events = trace_events
    return adapter


def _credential_bearing_json_get(url: str, api_key: str) -> object:
    """Read one bounded readiness response without retaining its raw body."""
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {api_key}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=20.0) as response:
            if response.geturl() != url:
                raise D5ReadinessError("endpoint_identity_mismatch", 0)
            body = response.read(MAX_ENDPOINT_RESPONSE_BYTES + 1)
    except D5ReadinessError:
        raise
    except urllib.error.HTTPError as error:
        if error.code in {401, 403}:
            reason = "endpoint_authentication_failed"
        elif error.code == 404:
            reason = "endpoint_path_not_found"
        elif 500 <= error.code <= 599:
            reason = "endpoint_server_error"
        else:
            reason = "endpoint_http_error"
        raise D5ReadinessError(reason, 0, http_status=error.code) from None
    except urllib.error.URLError as error:
        cause = error.reason
        if isinstance(cause, (TimeoutError,)):
            reason = "endpoint_timeout"
        elif isinstance(cause, ConnectionRefusedError):
            reason = "endpoint_connection_refused"
        elif isinstance(cause, OSError) and cause.errno in {
            errno.ENETUNREACH,
            errno.EHOSTUNREACH,
        }:
            reason = "endpoint_network_unreachable"
        else:
            reason = "endpoint_transport_error"
        raise D5ReadinessError(reason, 0) from None
    except TimeoutError:
        raise D5ReadinessError("endpoint_timeout", 0) from None
    except ConnectionRefusedError:
        raise D5ReadinessError("endpoint_connection_refused", 0) from None
    except OSError as error:
        reason = (
            "endpoint_network_unreachable"
            if error.errno in {errno.ENETUNREACH, errno.EHOSTUNREACH}
            else "endpoint_transport_error"
        )
        raise D5ReadinessError(reason, 0) from None
    if len(body) > MAX_ENDPOINT_RESPONSE_BYTES:
        raise D5ReadinessError("endpoint_identity_mismatch", 0)
    try:
        return json.loads(body)
    except (TypeError, ValueError):
        raise D5ReadinessError("endpoint_identity_mismatch", 0) from None


def execute_live_campaign(
    *,
    repo_root: Path,
    authorization: D5Authorization,
    artifact_root: Path,
    endpoint_get: Callable[[str, str], object] = _credential_bearing_json_get,
    api_key_loader: Callable[[], str] | None = None,
    static_checker: Callable[[Path, D5Authorization, EvidencePaths], dict[str, Any]] | None = None,
    provider_factory: Callable[[Path, Path, str], object] | None = None,
    turn_ids: Sequence[str] | None = None,
    mode: str = "scientific",
    population: str = "d4",
) -> dict[str, Any]:
    """Run selected frozen turns after static/readiness interlocks."""
    if authorization.planner_smoke_profile:
        raise D5StaticPreflightError("planner-schema qualification cannot execute a campaign")
    if authorization.cbl_scientific_mode and (population != "d4" or mode != "scientific"):
        raise D5StaticPreflightError("CBL scientific authority is limited to the D4 case path")
    if authorization.planner_smoke_mode in BOUNDED_SMOKE_MODES:
        raise D5StaticPreflightError("H1 smoke authority cannot execute a campaign")
    if population in PLANNER_POPULATIONS and mode != "planner_only":
        raise D5StaticPreflightError("Planner population requires planner-only campaign mode")
    cbl_scientific = authorization.cbl_scientific_mode == CBL_SCIENTIFIC_MODE
    turn_ids = _select_first_pass_turns(authorization, population, mode, turn_ids)
    first_pass_cap = authorization.planner_first_pass_max_output_tokens
    if artifact_root.resolve() != _authorized_artifact_root(repo_root, authorization):
        raise D5StaticPreflightError("artifact root is not authorized")
    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    if authorization.project_config_fingerprint_sha256 != project_config.fingerprint_sha256:
        raise D5StaticPreflightError("project configuration fingerprint mismatch")
    campaign_logical_call_ceiling: int | None = None
    if cbl_scientific:
        campaign_logical_call_ceiling = authorization.cbl_scientific_logical_call_ceiling
    elif population in PLANNER_POPULATIONS and mode == "planner_only":
        planner_cases = _load_planner_population(repo_root, population)
        selected_turns = (
            tuple(turn_ids)
            if turn_ids is not None
            else tuple(str(case["turn_id"]) for case in planner_cases)
        )
        if selected_turns:
            calls_per_case = 1 if first_pass_cap is not None else MAX_PLANNER_LOGICAL_CALLS
            campaign_logical_call_ceiling = len(selected_turns) * calls_per_case
    paths = EvidencePaths(artifact_root, authorization.campaign_id)
    static = provider_free_preflight(
        repo_root,
        authorization,
        paths,
        static_checker=static_checker,
        population=population,
        turn_ids=turn_ids,
    )
    load_key = api_key_loader or (lambda: d4.load_d4_api_key(repo_root))
    if provider_factory is not None:
        build_provider = provider_factory
    elif cbl_scientific:
        from wellplot.agent.session import AgentSessionConfig

        def build_provider(key_root: Path, key_artifact_root: Path, token: str) -> object:
            return create_live_adapter(
                repo_root=key_root,
                artifact_root=key_artifact_root,
                api_key=token,
                project_config=project_config,
                base_url=authorization.cbl_scientific_base_url,
                model=authorization.model,
                provider_name=authorization.provider,
                request_options=authorization.thinking_control_options,
                require_thinking_control=True,
                max_retries_override=authorization.sdk_max_retries,
                logical_call_ceiling=authorization.cbl_scientific_logical_call_ceiling,
                mixed_role_observation=True,
                mixed_role_max_output_tokens=authorization.cbl_scientific_max_output_tokens,
                session_config=AgentSessionConfig(
                    timeout_seconds=authorization.cbl_scientific_timeout_seconds,
                    planner_temperature=authorization.cbl_scientific_temperature,
                    temperature=authorization.cbl_scientific_temperature,
                    max_output_tokens=authorization.cbl_scientific_max_output_tokens,
                ),
            )
    else:

        def build_provider(key_root: Path, key_artifact_root: Path, token: str) -> object:
            return create_live_adapter(
                repo_root=key_root,
                artifact_root=key_artifact_root,
                api_key=token,
                project_config=project_config,
                request_options=authorization.thinking_control_options,
                require_thinking_control=True,
                max_retries_override=authorization.sdk_max_retries,
                logical_call_ceiling=campaign_logical_call_ceiling,
                planner_first_pass_max_output_tokens=first_pass_cap,
                specialist_observation=population == SPECIALIST_POPULATION,
                response_observation=population == RESPONSE_AGENT_POPULATION,
            )

    readiness_urls: dict[str, str] = {}
    if cbl_scientific:
        base_parts = urlsplit(authorization.cbl_scientific_base_url)
        if (
            base_parts.scheme != "http"
            or not base_parts.netloc
            or base_parts.username is not None
            or base_parts.password is not None
            or base_parts.path != "/v1"
            or base_parts.query
            or base_parts.fragment
        ):
            raise D5StaticPreflightError("CBL scientific provider endpoint is malformed")
        origin = urlunsplit((base_parts.scheme, base_parts.netloc, "", "", ""))
        readiness_urls = {
            "model_catalog_url": f"{authorization.cbl_scientific_base_url}/models",
            "props_url": f"{origin}/props",
        }
    readiness = prepare_readiness(
        authorization=authorization,
        project_config=project_config,
        api_key_loader=load_key,
        endpoint_get=endpoint_get,
        static_preflight=static,
        provider_factory=lambda token: build_provider(repo_root, artifact_root, token),
        **readiness_urls,
    )
    if readiness.adapter is None:
        raise D5ReadinessError("provider_construction_failed", 2)
    if cbl_scientific:
        if not isinstance(readiness.adapter, _ObservedLiveAdapter) or not (
            readiness.adapter.observes_physical_attempts
        ):
            raise D5ReadinessError("provider_construction_failed", 2)
        inner = readiness.adapter.inner
        session_config = inner.session.session.config
        (counted_backend,) = inner.call_source.backends
        backend = counted_backend.delegate
        client = backend.client
        if (
            inner.session.provider != authorization.provider
            or inner.session.model != authorization.model
            or not counted_backend.mixed_role_observation
            or counted_backend.response_observation
            or backend.model != authorization.model
            or backend.max_tokens_parameter != "max_completion_tokens"
            or dict(backend.request_options or {}) != dict(authorization.thinking_control_options)
            or getattr(client, "max_retries", None) != 0
            or session_config.timeout_seconds != authorization.cbl_scientific_timeout_seconds
            or session_config.planner_temperature != authorization.cbl_scientific_temperature
            or session_config.temperature != authorization.cbl_scientific_temperature
            or session_config.max_output_tokens != authorization.cbl_scientific_max_output_tokens
        ):
            close = getattr(client, "close", None)
            if callable(close):
                asyncio.run(close())
            raise D5ReadinessError("provider_construction_failed", 2)
        source_paths = {
            Path(relative).name: repo_root / relative
            for relative in authorization.source_sha256
            if Path(relative).name in {"CBL_Main.dlis", "CBL_Repeat.dlis"}
        }
        if set(source_paths) != {"CBL_Main.dlis", "CBL_Repeat.dlis"}:
            close = getattr(client, "close", None)
            if callable(close):
                asyncio.run(close())
            raise D5StaticPreflightError("CBL scientific source mapping is incomplete")
        inner.cbl_clarification_answer = authorization.cbl_scientific_clarification_answer
        inner.cbl_scaffold_source_path = repo_root / CBL_NOTEBOOK_SMOKE_SEED_PATH
        inner.cbl_scaffold_source_sha256 = authorization.cbl_scientific_scaffold_sha256
        inner.cbl_source_paths = source_paths
    runner = D5CampaignRunner(
        repo_root=repo_root,
        authorization=authorization,
        paths=paths,
        readiness=readiness,
        provenance={
            "authorization_id": authorization.authorization_id,
            "implementation_checkpoint": authorization.implementation_checkpoint,
            **(
                {
                    "cbl_scientific_proposal_sha256": (
                        authorization.cbl_scientific_proposal_sha256
                    ),
                    "cbl_scientific_harness_sha256": (authorization.cbl_scientific_harness_sha256),
                }
                if cbl_scientific
                else {}
            ),
            **(
                {
                    "specialist_panel_sha256": SPECIALIST_PANEL_SHA256,
                    "specialist_inputs_sha256": SPECIALIST_INPUTS_SHA256,
                    "specialist_schema_bundle_sha256": (
                        authorization.planner_smoke_wire_schema_sha256
                    ),
                    "specialist_harness_sha256": authorization.planner_smoke_harness_sha256,
                }
                if population == SPECIALIST_POPULATION
                else {}
            ),
            **(
                {
                    "response_agent_panel_sha256": RESPONSE_AGENT_PANEL_SHA256,
                    "response_agent_inputs_sha256": RESPONSE_AGENT_INPUTS_SHA256,
                    "response_agent_manual_sha256": (
                        authorization.planner_population_system_prompt_sha256
                    ),
                    "response_agent_schema_sha256": authorization.planner_smoke_wire_schema_sha256,
                    "response_agent_harness_sha256": authorization.planner_smoke_harness_sha256,
                }
                if population == RESPONSE_AGENT_POPULATION
                else {}
            ),
            "accepted_d5_engine_checkpoint": authorization.accepted_d5_engine_checkpoint,
            "accepted_d5_design_checkpoint": authorization.accepted_d5_design_checkpoint,
            "accepted_h_implementation_checkpoint": (
                authorization.accepted_h_implementation_checkpoint
            ),
        },
    )
    runner_kwargs: dict[str, Any] = {"turn_ids": turn_ids, "mode": mode}
    if population != "d4":
        runner_kwargs["population"] = population
    if population in {
        SPECIALIST_POPULATION,
        RESPONSE_AGENT_POPULATION,
        REASONING_MODE_POPULATION,
    }:

        async def run_observation_and_close() -> dict[str, Any]:
            try:
                return await runner.run(readiness.adapter, **runner_kwargs)
            finally:
                (backend,) = readiness.adapter.inner.call_source.backends
                await backend.delegate.client.close()

        return asyncio.run(run_observation_and_close())
    return asyncio.run(runner.run(readiness.adapter, **runner_kwargs))


async def _run_smoke_and_close(
    adapter: _ObservedLiveAdapter,
    custody: D5SmokeCustody,
) -> SmokeReadyResponse:
    """Run one smoke generation and close the existing async client."""
    try:
        return await adapter.execute_smoke(custody)
    finally:
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
        close = getattr(client, "close", None)
        if callable(close):
            result = close()
            if inspect.isawaitable(result):
                await result


def execute_live_smoke(
    *,
    repo_root: Path,
    authorization: D5Authorization,
    artifact_root: Path,
    endpoint_get: Callable[[str, str], object] = _credential_bearing_json_get,
    api_key_loader: Callable[[], str] | None = None,
    static_checker: Callable[[Path, D5Authorization, EvidencePaths], dict[str, Any]] | None = None,
    provider_factory: Callable[[Path, Path, str], object] | None = None,
) -> dict[str, Any]:
    """Run one non-scientific structured generation through the canonical adapter."""
    if authorization.section_action_capture_mode != "off":
        raise D5StaticPreflightError("section action capture requires binding-smoke mode")
    if artifact_root.resolve() != _authorized_artifact_root(repo_root, authorization):
        raise D5StaticPreflightError("artifact root is not authorized")
    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    if authorization.project_config_fingerprint_sha256 != project_config.fingerprint_sha256:
        raise D5StaticPreflightError("project configuration fingerprint mismatch")
    paths = EvidencePaths(artifact_root, authorization.campaign_id)
    static = (static_checker or _default_smoke_static_checks)(repo_root, authorization, paths)
    if static.get("status") != "PASS":
        raise D5StaticPreflightError("smoke static preflight failed")
    load_key = api_key_loader or (lambda: d4.load_d4_api_key(repo_root))
    build_provider = provider_factory or (
        lambda key_root, key_artifact_root, token: create_live_adapter(
            repo_root=key_root,
            artifact_root=key_artifact_root,
            api_key=token,
            project_config=project_config,
            request_options=authorization.thinking_control_options,
            require_thinking_control=True,
        )
    )
    try:
        readiness = prepare_readiness(
            authorization=authorization,
            project_config=project_config,
            api_key_loader=load_key,
            endpoint_get=endpoint_get,
            static_preflight=static,
            provider_factory=lambda token: build_provider(repo_root, artifact_root, token),
        )
    except D5ReadinessError as error:
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=error.endpoint_calls,
            reason=error.reason,
        )
        terminal = custody.finish("SMOKE_NOT_READY", reason=error.reason)
        return {
            "status": "SMOKE_NOT_READY",
            "terminal": terminal,
            "readiness": _readiness_failure_result(error),
            "provider_calls": 0,
            "model_calls": 0,
        }
    if not isinstance(readiness.adapter, _ObservedLiveAdapter):
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=len(readiness.endpoint_calls),
            reason="canonical_adapter_unavailable",
        )
        terminal = custody.finish("SMOKE_HARNESS_FAIL", reason="canonical adapter unavailable")
        return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}
    custody = D5SmokeCustody.start(
        paths,
        authorization=authorization,
        static_preflight=static,
        readiness=readiness.projection,
        endpoint_calls=len(readiness.endpoint_calls),
    )
    custody.record_readiness(readiness.projection)
    readiness.adapter.bind_model_io(custody.record_model_io)
    readiness.adapter.bind_physical_attempt(custody.record_attempt)
    try:
        asyncio.run(_run_smoke_and_close(readiness.adapter, custody))
    except ProviderRequestError as error:
        terminal = custody.finish("SMOKE_PROVIDER_INCONCLUSIVE", reason=error.category.value)
        return {
            "status": "SMOKE_PROVIDER_INCONCLUSIVE",
            "terminal": terminal,
            "readiness": readiness.projection.as_dict(),
        }
    except D5CallCapExceeded as error:
        terminal = custody.finish("SMOKE_CONTRACT_FAIL", reason=str(error))
        return {"status": "SMOKE_CONTRACT_FAIL", "terminal": terminal}
    except D5HarnessError as error:
        terminal = custody.finish("SMOKE_HARNESS_FAIL", reason=str(error))
        return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}
    except Exception:
        terminal = custody.finish("SMOKE_HARNESS_FAIL", reason="unclassified_failure")
        return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}
    terminal = custody.finish("SMOKE_PASS")
    return {
        "status": "SMOKE_PASS",
        "terminal": terminal,
        "readiness": readiness.projection.as_dict(),
    }


def _notebook_result_diagnostics(result: object) -> list[dict[str, Any]]:
    """Project only stable, non-sensitive diagnostic identity fields."""
    report_facts = getattr(result, "report_facts", None)
    compilation = report_facts.get("compilation") if isinstance(report_facts, Mapping) else None
    raw_diagnostics = (
        compilation.get("diagnostics", ())
        if isinstance(compilation, Mapping)
        else getattr(result, "diagnostics", ())
    )
    if not isinstance(raw_diagnostics, Sequence) or isinstance(raw_diagnostics, (str, bytes)):
        return []

    diagnostics: list[dict[str, Any]] = []
    string_fields = ("stage", "code", "severity", "failure_owner", "worker_kind")

    def diagnostic_value(item: object, key: str) -> object:
        if isinstance(item, Mapping):
            return item.get(key)
        return getattr(item, key, None)

    for item in raw_diagnostics:
        row = {
            key: value
            for key in string_fields
            if isinstance((value := diagnostic_value(item, key)), str)
        }
        plan_order = diagnostic_value(item, "plan_order")
        if isinstance(plan_order, int) and not isinstance(plan_order, bool):
            row["plan_order"] = plan_order
        retryable = diagnostic_value(item, "retryable")
        if isinstance(retryable, bool):
            row["retryable"] = retryable
        if row:
            diagnostics.append(row)
    return diagnostics


def _verify_cbl_notebook_smoke_result(
    *,
    proposal: Mapping[str, Any],
    result: object,
    scaffold_path: Path,
    saved_path: Path,
    publication_candidates: Sequence[object],
    publication_count: int,
) -> dict[str, Any]:
    """Apply the already-qualified CBL rehearsal's canonical postconditions."""
    import yaml

    from wellplot.agent.direct_notebook import _canonical_document_sha256
    from wellplot.authoring import (
        authoring_document_to_logfile_mapping,
        load_authoring_document,
    )

    failures: list[str] = []
    facts = getattr(result, "report_facts", {})
    diagnostics = _notebook_result_diagnostics(result)
    failed_stage = next(
        (
            item["stage"]
            for item in diagnostics
            if item.get("severity") == "error" and isinstance(item.get("stage"), str)
        ),
        None,
    )
    if not isinstance(facts, Mapping) or facts.get("success") is not True:
        failures.append("canonical_notebook_transaction_not_successful")
    if publication_count != 1 or len(publication_candidates) != 1:
        failures.append("publication_count_mismatch")
    report_preview = getattr(result, "report_preview_png", None)
    section_preview = getattr(result, "section_preview_png", None)
    if not isinstance(report_preview, bytes) or not report_preview:
        failures.append("report_preview_missing")
    if not isinstance(section_preview, bytes) or not section_preview:
        failures.append("section_preview_missing")
    host_stages = facts.get("host_stage_evidence", {}) if isinstance(facts, Mapping) else {}
    for stage in ("persistence", "reload", "render"):
        if not isinstance(host_stages, Mapping) or host_stages.get(stage) != "PASS":
            failures.append(f"host_{stage}_not_passed")

    if not scaffold_path.is_file() or not saved_path.is_file():
        failures.append("saved_input_or_output_missing")
        return {
            "status": "FAIL",
            "failures": failures,
            "diagnostics": diagnostics,
            "failed_stage": failed_stage,
        }

    seed_mapping = yaml.safe_load(scaffold_path.read_text(encoding="utf-8"))
    saved_text = saved_path.read_text(encoding="utf-8")
    saved_mapping = yaml.safe_load(saved_text)
    if getattr(result, "draft_text", None) != saved_text:
        failures.append("saved_yaml_differs_from_notebook_result")
    if len(publication_candidates) == 1 and isinstance(facts, Mapping):
        candidate = publication_candidates[0]
        expected_candidate_sha = facts.get("private_candidate_sha256")
        if _canonical_document_sha256(candidate) != expected_candidate_sha:
            failures.append("private_candidate_identity_mismatch")
        if saved_mapping != authoring_document_to_logfile_mapping(candidate):
            failures.append("persisted_mapping_differs_from_private_candidate")
    if not isinstance(saved_mapping, Mapping) or not isinstance(seed_mapping, Mapping):
        failures.append("saved_document_shape_invalid")
        return {
            "status": "FAIL",
            "failures": failures,
            "diagnostics": diagnostics,
            "failed_stage": failed_stage,
        }

    seed_doc = load_authoring_document(scaffold_path)
    saved_doc = load_authoring_document(saved_path)
    seed_sections = authoring_document_to_logfile_mapping(seed_doc)["document"]["layout"][
        "log_sections"
    ]
    saved_sections = authoring_document_to_logfile_mapping(saved_doc)["document"]["layout"][
        "log_sections"
    ]
    if len(seed_sections) != 2 or len(saved_sections) != 2:
        failures.append("section_cardinality_changed")
    else:
        if saved_sections[1] != seed_sections[1]:
            failures.append("repeat_pass_not_preserved")
        main = saved_doc.sections[0]
        named_tracks = [track for track in main.tracks if track.title == "Combo"]
        if len(named_tracks) != 1:
            failures.append("combo_track_identity_mismatch")
        else:
            cbl_bindings = [
                binding for binding in named_tracks[0].bindings if binding.channel == "CBL"
            ]
            if len(cbl_bindings) != 1:
                failures.append("main_combo_cbl_cardinality_mismatch")
            else:
                physical_ref = cbl_bindings[0].physical_ref
                expected_physical = proposal["source"]["physical_channel"]
                if (
                    physical_ref is None
                    or Path(physical_ref.source_id).name != "CBL_Main.dlis"
                    or physical_ref.source_sha256 != proposal["source"]["sha256"]
                    or physical_ref.address.channel_fingerprint
                    != expected_physical["object_fingerprint"]
                    or physical_ref.address.logical_file_index
                    != expected_physical["logical_file_index"]
                    or physical_ref.address.frame_fingerprint
                    != expected_physical["frame_fingerprint"]
                ):
                    failures.append("physical_cbl_identity_mismatch")
        if any(
            binding.channel == "CBL"
            for section in saved_doc.sections[1:]
            for track in section.tracks
            for binding in track.bindings
        ):
            failures.append("unexpected_repeat_pass_cbl_binding")
    general_well_values = [
        field.value.value
        for field in saved_doc.header.general_fields
        if field.slot_id == "general.well"
    ]
    if general_well_values != ["CBL Engineering Smoke"]:
        failures.append("well_header_value_mismatch")
    return {
        "status": "PASS" if not failures else "FAIL",
        "failures": failures,
        "diagnostics": diagnostics,
        "failed_stage": failed_stage,
        "host_stage_evidence": {
            str(key): str(value) for key, value in host_stages.items() if isinstance(value, str)
        }
        if isinstance(host_stages, Mapping)
        else {},
        "private_candidate_sha256": (
            facts.get("private_candidate_sha256") if isinstance(facts, Mapping) else None
        ),
        "saved_document_sha256": _sha256_file(saved_path),
        "report_preview_sha256": (
            hashlib.sha256(report_preview).hexdigest()
            if isinstance(report_preview, bytes)
            else None
        ),
        "section_preview_sha256": (
            hashlib.sha256(section_preview).hexdigest()
            if isinstance(section_preview, bytes)
            else None
        ),
        "publication_count": publication_count,
    }


def _s06_pq_case_role_progression_is_valid(
    request_roles: Sequence[str],
    expected_worker: str,
) -> bool:
    """Allow one native planner correction before bounded worker execution."""
    if (
        not request_roles
        or request_roles[0] != "planner"
        or expected_worker not in S06_PQ_ROLE_LIMITS
        or len(request_roles) > S06_PQ_CASE_LOGICAL_CALL_CEILING
    ):
        return False

    first_worker_index = next(
        (index for index, role in enumerate(request_roles) if role == expected_worker),
        None,
    )
    if first_worker_index is None:
        return False

    planner_roles = request_roles[:first_worker_index]
    worker_roles = request_roles[first_worker_index:]
    return (
        1 <= len(planner_roles) <= S06_PQ_ROLE_LIMITS["planner"]
        and all(role == "planner" for role in planner_roles)
        and 1 <= len(worker_roles) <= S06_PQ_ROLE_LIMITS[expected_worker]
        and all(role == expected_worker for role in worker_roles)
    )


def _verify_s06_pq_notebook_smoke_result(
    *,
    case: Mapping[str, Any],
    result: object,
    scaffold_path: Path,
    saved_path: Path,
    source_path: Path,
    publication_candidates: Sequence[object],
    publication_count: int,
    model_io_rows: Sequence[Mapping[str, Any]],
    runtime: Mapping[str, Any],
) -> dict[str, Any]:
    """Verify one frozen PQ case through persisted canonical notebook output."""
    import copy
    import math

    import yaml

    from wellplot.agent.direct_notebook import _canonical_document_sha256
    from wellplot.authoring import (
        authoring_document_to_logfile_mapping,
        load_authoring_document,
    )

    case_id = str(case["case_id"])
    expected = case["expected"]
    failures: list[str] = []
    facts = getattr(result, "report_facts", {})
    diagnostics = _notebook_result_diagnostics(result)
    host_stages = facts.get("host_stage_evidence", {}) if isinstance(facts, Mapping) else {}
    if not isinstance(facts, Mapping) or facts.get("success") is not True:
        failures.append("canonical_notebook_transaction_not_successful")
    if not isinstance(facts, Mapping) or facts.get("changed") is not True:
        failures.append("expected_mutating_objective_did_not_change_document")
    if publication_count != 1 or len(publication_candidates) != 1:
        failures.append("publication_count_mismatch")
    for stage in ("persistence", "reload", "render"):
        if not isinstance(host_stages, Mapping) or host_stages.get(stage) != "PASS":
            failures.append(f"host_{stage}_not_passed")
    report_preview = getattr(result, "report_preview_png", None)
    section_preview = getattr(result, "section_preview_png", None)
    if not isinstance(report_preview, bytes) or not report_preview.startswith(b"\x89PNG\r\n\x1a\n"):
        failures.append("report_preview_missing_or_invalid")
    if not isinstance(section_preview, bytes) or not section_preview.startswith(
        b"\x89PNG\r\n\x1a\n"
    ):
        failures.append("section_preview_missing_or_invalid")
    if not scaffold_path.is_file() or not saved_path.is_file() or not source_path.is_file():
        failures.append("case_input_or_saved_output_missing")
        return {
            "case_id": case_id,
            "status": "FAIL",
            "failures": failures,
            "diagnostics": diagnostics,
        }

    seed_doc = load_authoring_document(scaffold_path)
    saved_text = saved_path.read_text(encoding="utf-8")
    saved_mapping = yaml.safe_load(saved_text)
    seed_mapping = authoring_document_to_logfile_mapping(seed_doc)
    saved_doc = load_authoring_document(saved_path)
    canonical_mapping = authoring_document_to_logfile_mapping(saved_doc)
    if getattr(result, "draft_text", None) != saved_text:
        failures.append("saved_yaml_differs_from_notebook_result")
    if not isinstance(saved_mapping, Mapping) or saved_mapping != canonical_mapping:
        failures.append("saved_document_did_not_reload_to_canonical_mapping")

    candidate_sha = facts.get("private_candidate_sha256") if isinstance(facts, Mapping) else None
    if len(publication_candidates) == 1:
        candidate = publication_candidates[0]
        if _canonical_document_sha256(candidate) != candidate_sha:
            failures.append("private_candidate_identity_mismatch")
        if saved_mapping != authoring_document_to_logfile_mapping(candidate):
            failures.append("persisted_mapping_differs_from_private_candidate")

    bindings = {
        binding.binding_id: binding
        for section in saved_doc.sections
        for track in section.tracks
        for binding in track.bindings
    }
    seed_bindings = {
        binding.binding_id: binding
        for section in seed_doc.sections
        for track in section.tracks
        for binding in track.bindings
    }
    binding_owners = {
        binding.binding_id: (section.id, track.id)
        for section in saved_doc.sections
        for track in section.tracks
        for binding in track.bindings
    }
    seed_binding_owners = {
        binding.binding_id: (section.id, track.id)
        for section in seed_doc.sections
        for track in section.tracks
        for binding in track.bindings
    }
    source_digest = S06_PQ_SOURCE_SHA256
    selected_binding = None
    if case_id == "PQ-S01":
        matching = [
            binding
            for section in saved_doc.sections
            for track in section.tracks
            for binding in track.bindings
            if binding.channel == "GR"
        ]
        if len(matching) != 1:
            failures.append("scalar_addition_binding_cardinality_mismatch")
        else:
            selected_binding = matching[0]
            track = next(
                track
                for section in saved_doc.sections
                for track in section.tracks
                if any(item.binding_id == selected_binding.binding_id for item in track.bindings)
            )
            if track.title != str(expected["target_track_title"]):
                failures.append("scalar_addition_destination_mismatch")
            scale = selected_binding.scale
            if (
                selected_binding.style.color.casefold() != str(expected["color"]).casefold()
                or scale is None
                or scale.kind.value != expected["scale"]["kind"]
                or scale.minimum != expected["scale"]["minimum"]
                or scale.maximum != expected["scale"]["maximum"]
            ):
                failures.append("scalar_addition_presentation_mismatch")
        if not set(seed_bindings).issubset(bindings):
            failures.append("scalar_addition_changed_existing_binding_identity")
    elif case_id == "PQ-S02":
        binding_id = str(expected["binding_id"])
        selected_binding = bindings.get(binding_id)
        if selected_binding is None or binding_id not in seed_bindings:
            failures.append("scale_update_binding_identity_mismatch")
        else:
            before = seed_bindings[binding_id]
            after = selected_binding
            expected_scale = expected["scale"]
            scale = after.scale
            if (
                scale is None
                or scale.kind.value != expected_scale["kind"]
                or not math.isclose(
                    scale.minimum,
                    float(expected_scale["minimum"]),
                    rel_tol=float(expected["relative_tolerance"]),
                    abs_tol=float(expected["absolute_tolerance"]),
                )
                or not math.isclose(
                    scale.maximum,
                    float(expected_scale["maximum"]),
                    rel_tol=float(expected["relative_tolerance"]),
                    abs_tol=float(expected["absolute_tolerance"]),
                )
            ):
                failures.append("scale_update_value_mismatch")
            if (
                after.physical_ref != before.physical_ref
                or after.binding_id != before.binding_id
                or after.channel != before.channel
                or after.style != before.style
                or binding_owners.get(binding_id) != seed_binding_owners.get(binding_id)
                or after.label != before.label
            ):
                failures.append("scale_update_changed_identity_or_presentation")
        if set(bindings) != set(seed_bindings):
            failures.append("scale_update_changed_binding_inventory")
    elif case_id == "PQ-S03":
        company_values = [
            item.value.value
            for item in saved_doc.header.general_fields
            if item.key.casefold() == str(expected["report_field"])
        ]
        if company_values != [str(expected["final_value"])]:
            failures.append("report_metadata_value_mismatch")
        if set(bindings) != set(seed_bindings):
            failures.append("report_metadata_changed_binding_inventory")
    else:
        failures.append("unknown_s06_pq_case")

    if selected_binding is not None:
        physical_ref = selected_binding.physical_ref
        if (
            physical_ref is None
            or Path(physical_ref.source_id).resolve() != source_path.resolve()
            or physical_ref.source_sha256 != source_digest
            or physical_ref.address.curve_index != int(expected["curve_index"])
        ):
            failures.append("exact_physical_gr_identity_mismatch")

    normalized_seed = copy.deepcopy(seed_mapping)
    normalized_saved = copy.deepcopy(canonical_mapping)
    seed_document_version = normalized_seed.get("version")
    normalized_seed["version"] = normalized_saved.get("version")
    # Normalize only equivalent relative paths and omitted optional None fields.
    seed_render_path = normalized_seed.get("render", {}).get("output_path")
    saved_render_path = normalized_saved.get("render", {}).get("output_path")
    if (
        isinstance(seed_render_path, str)
        and isinstance(saved_render_path, str)
        and (scaffold_path.parent / seed_render_path).resolve()
        == (saved_path.parent / saved_render_path).resolve()
    ):
        normalized_saved["render"]["output_path"] = seed_render_path
    seed_sections = normalized_seed["document"]["layout"]["log_sections"]
    saved_sections = normalized_saved["document"]["layout"]["log_sections"]
    if len(seed_sections) != len(saved_sections):
        failures.append("section_inventory_changed")
    else:
        for seed_section, saved_section in zip(seed_sections, saved_sections, strict=True):
            seed_data = seed_section.get("data", {})
            saved_data = saved_section.get("data", {})
            seed_source = seed_data.get("source_path")
            saved_source = saved_data.get("source_path")
            if not isinstance(seed_source, str) or not isinstance(saved_source, str):
                failures.append("source_path_missing_from_document")
                continue
            if (scaffold_path.parent / seed_source).resolve() != (
                saved_path.parent / saved_source
            ).resolve():
                failures.append("source_path_changed")
                continue
            saved_data["source_path"] = seed_source
    if case_id == "PQ-S01" and selected_binding is not None:
        saved_channels = normalized_saved["document"]["bindings"]["channels"]
        normalized_saved["document"]["bindings"]["channels"] = [
            binding
            for binding in saved_channels
            if binding.get("channel") != "GR" or binding.get("id") in seed_bindings
        ]
    elif case_id == "PQ-S02":
        before_channel = next(
            item
            for item in normalized_seed["document"]["bindings"]["channels"]
            if item.get("id") == str(expected["binding_id"])
        )
        after_channel = next(
            item
            for item in normalized_saved["document"]["bindings"]["channels"]
            if item.get("id") == str(expected["binding_id"])
        )
        after_channel["scale"] = copy.deepcopy(before_channel.get("scale"))
    elif case_id == "PQ-S03":
        before_fields = normalized_seed["document"]["layout"]["heading"]["general_fields"]
        after_fields = normalized_saved["document"]["layout"]["heading"]["general_fields"]
        before_company = next(
            item for item in before_fields if item.get("key", "").casefold() == "company"
        )
        after_company = next(
            item for item in after_fields if item.get("key", "").casefold() == "company"
        )
        after_company["value"] = before_company["value"]
    seed_channels = normalized_seed["document"]["bindings"]["channels"]
    saved_channels = normalized_saved["document"]["bindings"]["channels"]
    if seed_document_version == 1 and normalized_saved.get("version") == 2:
        saved_by_id = {item.get("id"): item for item in saved_channels}
        for seed_binding in seed_channels:
            saved_binding = saved_by_id.get(seed_binding.get("id"))
            if saved_binding is None or seed_binding.get("physical_ref") is not None:
                continue
            if (
                saved_binding.get("physical_ref") is not None
                or saved_binding.get("legacy_mnemonic") is not True
            ):
                failures.append("legacy_address_mode_migration_mismatch")
                continue
            saved_binding.pop("legacy_mnemonic", None)
    elif len(seed_channels) == len(saved_channels):
        for seed_binding, saved_binding in zip(seed_channels, saved_channels, strict=True):
            if seed_binding.get("legacy_mnemonic") is None:
                seed_binding.pop("legacy_mnemonic", None)
            if saved_binding.get("legacy_mnemonic") is None:
                saved_binding.pop("legacy_mnemonic", None)
    if normalized_saved != normalized_seed:
        failures.append("unrelated_document_state_changed")

    case_requests = [
        row
        for row in model_io_rows
        if row.get("event") == "physical_request" and row.get("turn_id") == case_id
    ]
    case_responses = [
        row
        for row in model_io_rows
        if row.get("event") == "physical_response" and row.get("turn_id") == case_id
    ]
    if len(case_requests) != len(case_responses):
        failures.append("physical_request_response_accounting_mismatch")
    expected_worker = "report_worker" if case_id == "PQ-S03" else "section_worker"
    request_roles = [str(row.get("role")) for row in case_requests]
    if not _s06_pq_case_role_progression_is_valid(request_roles, expected_worker):
        failures.append("role_progression_or_case_call_ceiling_mismatch")
    for row in case_requests:
        body = row.get("request_json")
        if not isinstance(body, Mapping) or (
            body.get("model") != runtime["model"]
            or body.get("temperature") != 0
            or body.get("max_completion_tokens") != S06_PQ_OUTPUT_TOKENS
            or body.get("chat_template_kwargs") != {"enable_thinking": False}
            or body.get("reasoning_effort") != "off"
            or row.get("physical_attempt") != 1
        ):
            failures.append("serialized_request_controls_or_retry_count_mismatch")

    if case_id == "PQ-S03":
        planner_response = next(
            (row for row in case_responses if row.get("role") == "planner"),
            None,
        )
        report_request = next(
            (row for row in case_requests if row.get("role") == "report_worker"),
            None,
        )
        report_response = next(
            (row for row in case_responses if row.get("role") == "report_worker"),
            None,
        )
        try:
            planner_content = planner_response["response_json"]["choices"][0]["message"]["content"]
            planner_payload = json.loads(planner_content)
            report_payload = json.loads(report_request["request_json"]["messages"][1]["content"])
            (descriptor,) = report_payload["operation_descriptors"]
            sparse_response = json.loads(
                report_response["response_json"]["choices"][0]["message"]["content"]
            )
            delegated = (
                planner_payload.get("report_task", {}).get("delegation") == "compiled_obligations"
                and descriptor.get("family") == "set_report_metadata"
                and any(
                    item.get("name") == "metadata"
                    and item.get("value") == expected["final_value"]
                    and item.get("owner") == "COMPILER_ESTABLISHED_FACT"
                    for item in descriptor["parameters"]
                )
                and sparse_response["invocations"][0].get("arguments", {}) == {}
            )
        except (KeyError, TypeError, ValueError, StopIteration):
            delegated = False
        if not delegated:
            failures.append("compiler_owned_report_delegation_not_qualified")

    if case_id == "PQ-S02":
        section_request = next(
            (row for row in case_requests if row.get("role") == "section_worker"),
            None,
        )
        section_response = next(
            (row for row in case_responses if row.get("role") == "section_worker"),
            None,
        )
        try:
            section_payload = json.loads(section_request["request_json"]["messages"][1]["content"])
            descriptors = section_payload["operation_descriptors"]
            (descriptor,) = descriptors
            params = {item["name"]: item for item in descriptor["parameters"]}
            worker_response = json.loads(
                section_response["response_json"]["choices"][0]["message"]["content"]
            )
            invocation_args = worker_response["invocations"][0]["arguments"]
            interpreted = (
                descriptor["family"] == "update_curve_scale"
                and all(
                    params[f"scale.{field}"]["owner"] == "MODEL_SCIENTIFIC_ARGUMENT"
                    and params[f"scale.{field}"]["provenance"] == "MODEL_SCIENTIFIC_INTERPRETATION"
                    for field in ("minimum", "maximum")
                )
                and invocation_args
                == {
                    "minimum": expected["scale"]["minimum"],
                    "maximum": expected["scale"]["maximum"],
                }
            )
        except (KeyError, TypeError, ValueError, StopIteration):
            interpreted = False
        if not interpreted:
            failures.append("model_owned_scale_interpretation_not_qualified")

    if case_id == "PQ-S01":
        section_responses = [row for row in case_responses if row.get("role") == "section_worker"]
        try:
            sparse_response = json.loads(
                section_responses[-1]["response_json"]["choices"][0]["message"]["content"]
            )
            invocation = sparse_response["invocations"][0]
            descriptor_request = next(
                row for row in case_requests if row.get("role") == "section_worker"
            )
            worker_payload = json.loads(
                descriptor_request["request_json"]["messages"][1]["content"]
            )
            (descriptor,) = worker_payload["operation_descriptors"]
            parameters = {item["name"]: item for item in descriptor["parameters"]}
            compiler_owned = (
                descriptor["family"] == "add_scalar_curve"
                and invocation["operation_handle"] == descriptor["operation_handle"]
                and invocation.get("arguments", {}) == {}
                and parameters["style.color"]["owner"] == "APPROVED_HOST_POLICY"
                and parameters["style.color"]["value"] == expected["color"]
                and parameters["scale"]["value"]
                == {
                    "kind": expected["scale"]["kind"],
                    "minimum": expected["scale"]["minimum"],
                    "maximum": expected["scale"]["maximum"],
                }
            )
        except (KeyError, TypeError, ValueError, StopIteration, IndexError):
            compiler_owned = False
        if not compiler_owned:
            failures.append("compiler_owned_scalar_defaults_not_qualified")

    return {
        "case_id": case_id,
        "status": "PASS" if not failures else "FAIL",
        "failures": failures,
        "diagnostics": diagnostics,
        "private_candidate_sha256": candidate_sha,
        "saved_document_sha256": _sha256_file(saved_path),
        "source_sha256": _sha256_file(source_path),
        "report_preview_sha256": hashlib.sha256(report_preview).hexdigest()
        if isinstance(report_preview, bytes)
        else None,
        "section_preview_sha256": hashlib.sha256(section_preview).hexdigest()
        if isinstance(section_preview, bytes)
        else None,
        "host_stage_evidence": {
            str(key): str(value) for key, value in host_stages.items() if isinstance(value, str)
        }
        if isinstance(host_stages, Mapping)
        else {},
    }


def _verify_integrated_turn(
    index: int,
    result: object,
    before: Path,
    after: Path,
    root: Path,
    profile: Mapping[str, Any],
    publications: int,
) -> dict[str, Any]:
    """Verify the authorized edit against the preceding persisted document."""
    from wellplot.agent.direct_notebook import _load_document_context
    from wellplot.logfile import load_datasets_for_logfile, load_logfile
    from wellplot.model.authoring import CurveBindingSpec, RasterBindingSpec
    from wellplot.model.channels import DLISChannelAddress

    facts = getattr(result, "report_facts", {})
    stages = facts.get("host_stage_evidence", {})
    if (
        publications != 1
        or not facts.get("success")
        or not facts.get("changed")
        or any(
            stages.get(key) != "PASS"
            for key in ("persistence", "reload", "render", "preservation", "semantic_postcondition")
        )
        or getattr(result, "draft_text", None) != after.read_text(encoding="utf-8")
    ):
        return {"status": "FAIL", "reason": "canonical_transaction_not_verified", "facts": facts}

    previous = _load_document_context(before, root=root).document
    current = _load_document_context(after, root=root).document
    old_control = [item for item in previous.sections if item.title == "Existing Reference"]
    control = [item for item in current.sections if item.title == "Existing Reference"]
    if (
        len(old_control) != 1
        or len(control) != 1
        or (
            old_control[0].id,
            old_control[0].data_source,
            [track.id for track in old_control[0].tracks],
        )
        != (
            control[0].id,
            control[0].data_source,
            [track.id for track in control[0].tracks],
        )
    ):
        return {"status": "FAIL", "reason": "preservation_control_identity"}
    main = [section for section in current.sections if section.title == "Main Pass"]
    if len(main) != 1 or len(current.sections) != 2:
        return {"status": "FAIL", "reason": "main_pass_identity"}
    section = main[0]
    bindings = [
        (track, binding) for track in section.tracks for binding in getattr(track, "bindings", ())
    ]
    expected = {"CBL", "VDL", "ECGR_STGC"} if index == 2 else {"CBL", "VDL"}
    by_name = {binding.channel: (track, binding) for track, binding in bindings}
    if len(bindings) != len(expected) or by_name.keys() != expected:
        return {"status": "FAIL", "reason": "binding_inventory"}
    cbl_track, cbl = by_name["CBL"]
    if (
        not any(track.kind == "reference" and track.axis == "depth" for track in section.tracks)
        or cbl_track.title != "CBL"
        or not isinstance(cbl, CurveBindingSpec)
        or not isinstance(by_name["VDL"][1], RasterBindingSpec)
    ):
        return {"status": "FAIL", "reason": "track_or_binding_kind"}
    if index:
        old_main = next((item for item in previous.sections if item.id == section.id), None)
        if old_main is None:
            return {"status": "FAIL", "reason": "main_pass_identity"}
        for name in ("CBL", "VDL"):
            track, binding = by_name[name]
            prior = [
                old
                for old_track in old_main.tracks
                if old_track.id == track.id
                for old in getattr(old_track, "bindings", ())
                if old.binding_id == binding.binding_id
            ]
            if len(prior) != 1 or prior[0].physical_ref != binding.physical_ref:
                return {"status": "FAIL", "reason": "prior_binding_identity"}
        scale = cbl.scale
        if scale is None or (scale.kind, scale.minimum, scale.maximum) != ("linear", 0.0, 100.0):
            return {"status": "FAIL", "reason": "cbl_scale"}
    if index == 2:
        added_track, added = by_name["ECGR_STGC"]
        if added_track.id != cbl_track.id or not isinstance(added, CurveBindingSpec):
            return {"status": "FAIL", "reason": "addition_target"}
    loaded = load_logfile(after, allowed_root=root)
    datasets, _ = load_datasets_for_logfile(loaded, base_dir=after.parent, allowed_root=root)
    dataset = datasets[section.id]
    for name, (_, binding) in by_name.items():
        ref = binding.physical_ref
        frame = "15B" if name == "VDL" else "60B"
        if (
            ref is None
            or not isinstance(ref.address, DLISChannelAddress)
            or Path(ref.source_id).resolve() != (root / profile["source"]["path"]).resolve()
            or ref.source_sha256 != profile["source"]["sha256"]
            or ref.address.logical_file_index != 0
            or ref.address.channel_fingerprint != f"T.CHANNEL-I.{name}-O.62-C.0"
            or ref.address.frame_fingerprint != f"T.FRAME-I.{frame}-O.62-C.0"
        ):
            return {"status": "FAIL", "reason": "physical_reference"}
        channel = dataset.get_channel(ref)
        if name == "CBL" and channel.value_unit != "mV":
            return {"status": "FAIL", "reason": "cbl_unit"}
        shape = (67226, 256) if name == "VDL" else (16882,)
        if channel.values.shape != shape:
            return {"status": "FAIL", "reason": "native_sample_shape"}
    return {"status": "PASS", "saved_sha256": _sha256_file(after), "facts": facts}


def execute_live_notebook_smoke(
    *,
    repo_root: Path,
    authorization: D5Authorization,
    artifact_root: Path,
    endpoint_get: Callable[[str, str], object] = _credential_bearing_json_get,
    api_key_loader: Callable[[], str] | None = None,
    static_checker: Callable[[Path, D5Authorization, EvidencePaths], dict[str, Any]] | None = None,
    provider_factory: Callable[[Path, Path, str], object] | None = None,
    routine_integrated_smoke: bool = False,
) -> dict[str, Any]:
    """Run the authorized notebook-smoke profile through the canonical workflow."""
    smoke_mode = authorization.notebook_smoke_mode
    if smoke_mode not in {
        CBL_NOTEBOOK_SMOKE_MODE,
        S06_PQ_NOTEBOOK_SMOKE_MODE,
        INTEGRATED_NOTEBOOK_SMOKE_MODE,
    }:
        raise D5StaticPreflightError("authorization is not for notebook-smoke execution")
    integrated = smoke_mode == INTEGRATED_NOTEBOOK_SMOKE_MODE
    if routine_integrated_smoke and (
        not integrated or authorization.authorization_id != ROUTINE_INTEGRATED_SMOKE_ID
    ):
        raise D5StaticPreflightError("routine mode is limited to the integrated smoke profile")
    is_s06_pq = smoke_mode in {S06_PQ_NOTEBOOK_SMOKE_MODE, INTEGRATED_NOTEBOOK_SMOKE_MODE}
    if artifact_root.resolve() != _authorized_artifact_root(repo_root, authorization):
        raise D5StaticPreflightError("notebook-smoke artifact root is not authorized")
    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    if authorization.project_config_fingerprint_sha256 != project_config.fingerprint_sha256:
        raise D5StaticPreflightError("project configuration fingerprint mismatch")
    paths = EvidencePaths(artifact_root, authorization.campaign_id)
    if static_checker is not None:
        static = static_checker(repo_root, authorization, paths)
    elif integrated:
        static = _default_integrated_static_checks(
            repo_root,
            authorization,
            paths,
            allow_routine_engineering_smoke=routine_integrated_smoke,
        )
    elif is_s06_pq:
        static = _default_s06_pq_notebook_smoke_static_checks(repo_root, authorization, paths)
    else:
        static = _default_cbl_notebook_smoke_static_checks(repo_root, authorization, paths)
    if static.get("status") != "PASS":
        raise D5StaticPreflightError("notebook-smoke static preflight failed")
    if paths.root.exists() or any(path.exists() for path in paths.all_paths()):
        raise D5StaticPreflightError("notebook-smoke namespace is not fresh")
    proposal = (
        _load_integrated_profile(
            repo_root,
            authorization,
            allow_routine_engineering_smoke=routine_integrated_smoke,
        )
        if integrated
        else _load_s06_pq_notebook_smoke_profile(repo_root, authorization, paths)
        if is_s06_pq
        else _load_cbl_notebook_smoke_proposal(repo_root, authorization, paths)
    )
    runtime = proposal["runtime"]
    output_tokens = int(runtime["max_output_tokens"] if is_s06_pq else runtime["max_output_tokens"])
    timeout_seconds = float(runtime["timeout_seconds"] if is_s06_pq else runtime["timeout_seconds"])
    temperature = float(runtime["temperature"])
    logical_call_ceiling = (
        S06_PQ_LOGICAL_CALL_CEILING if is_s06_pq else CBL_NOTEBOOK_SMOKE_LOGICAL_CALL_CEILING
    )
    physical_attempt_ceiling = (
        S06_PQ_PHYSICAL_ATTEMPT_CEILING
        if is_s06_pq
        else CBL_NOTEBOOK_SMOKE_PHYSICAL_ATTEMPT_CEILING
    )
    role_call_limits = (
        INTEGRATED_ROLE_LIMITS
        if integrated
        else S06_PQ_ROLE_LIMITS
        if is_s06_pq
        else CBL_NOTEBOOK_SMOKE_ROLE_LIMITS
    )
    turn_logical_call_ceiling = S06_PQ_CASE_LOGICAL_CALL_CEILING if is_s06_pq else None
    cases: list[dict[str, Any]] = (
        [dict(item) for item in proposal["cases"]]
        if is_s06_pq
        else [
            {
                "case_id": "cbl-engineering-smoke",
                "request": proposal["stimulus"],
                "stimulus_sha256": proposal["stimulus_sha256"],
            }
        ]
    )
    base_url = str(runtime["base_url"])
    endpoint_origin = base_url.removesuffix("/v1")
    load_key = api_key_loader or (lambda: d4.load_d4_api_key(repo_root))

    def build_provider(key_root: Path, key_artifact_root: Path, token: str) -> object:
        if provider_factory is not None:
            return provider_factory(key_root, key_artifact_root, token)
        from wellplot.agent.session import AgentSessionConfig

        return create_live_adapter(
            repo_root=key_root,
            artifact_root=key_artifact_root,
            api_key=token,
            project_config=project_config,
            base_url=base_url,
            model=authorization.model,
            provider_name=authorization.provider,
            request_options=authorization.thinking_control_options,
            require_thinking_control=True,
            notebook_smoke_mode=smoke_mode,
            max_retries_override=0,
            logical_call_ceiling=logical_call_ceiling,
            mixed_role_observation=True,
            mixed_role_max_output_tokens=output_tokens,
            session_config=AgentSessionConfig(
                timeout_seconds=timeout_seconds,
                planner_temperature=temperature,
                temperature=temperature,
                max_output_tokens=output_tokens,
            ),
        )

    try:
        readiness = prepare_readiness(
            authorization=authorization,
            project_config=project_config,
            api_key_loader=load_key,
            endpoint_get=endpoint_get,
            static_preflight=static,
            provider_factory=lambda token: build_provider(repo_root, artifact_root, token),
            model_catalog_url=f"{base_url}/models",
            props_url=f"{endpoint_origin}/props",
        )
    except D5ReadinessError as error:
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=error.endpoint_calls,
            reason=error.reason,
        )
        custody.ledger.max_logical_calls = logical_call_ceiling
        custody.ledger.max_physical_attempts = physical_attempt_ceiling
        if is_s06_pq:
            not_run = [
                {
                    "case_id": str(case["case_id"]),
                    "status": "NOT_RUN",
                    "reason": "runtime_readiness_failed_before_notebook_execution",
                    "logical_generation_calls": 0,
                    "physical_generation_attempts": 0,
                    "publication_attempts": 0,
                    "publication_count": 0,
                }
                for case in cases
            ]
            for row in not_run:
                _append_jsonl(paths.evidence, row)
            custody.state["case_dispositions"] = not_run
            custody.state["role_logical_call_limits"] = dict(role_call_limits)
            custody.state["logical_call_ceiling"] = logical_call_ceiling
            custody.state["physical_attempt_upper_bound"] = physical_attempt_ceiling
            _atomic_json(paths.state, custody.state)
        terminal = custody.finish("SMOKE_NOT_READY", reason=error.reason)
        return {
            "status": "SMOKE_NOT_READY",
            "terminal": terminal,
            "readiness": _readiness_failure_result(error),
            "logical_generation_calls": 0,
            "physical_generation_attempts": 0,
            "notebook_run_invocations": 0,
            "campaign_consumed": False,
            "case_dispositions": custody.state.get("case_dispositions", []),
        }
    adapter = readiness.adapter

    def reject_after_readiness(reason: str, boundary: str) -> dict[str, Any]:
        """Seal provider/topology rejection before any notebook generation."""
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=len(readiness.endpoint_calls),
            reason=reason,
        )
        custody.ledger.max_logical_calls = logical_call_ceiling
        custody.ledger.max_physical_attempts = physical_attempt_ceiling
        custody.state["readiness"] = readiness.projection.as_dict()
        custody.state["failure_boundary"] = boundary
        case_dispositions: list[dict[str, Any]] = []
        if is_s06_pq:
            case_dispositions = [
                {
                    "case_id": str(case["case_id"]),
                    "status": "NOT_RUN",
                    "reason": reason,
                    "logical_generation_calls": 0,
                    "physical_generation_attempts": 0,
                    "publication_attempts": 0,
                    "publication_count": 0,
                }
                for case in cases
            ]
            custody.state.update(
                {
                    "case_dispositions": case_dispositions,
                    "role_logical_call_limits": dict(role_call_limits),
                    "logical_call_ceiling": logical_call_ceiling,
                    "physical_attempt_upper_bound": physical_attempt_ceiling,
                    "notebook_run_invocations": 0,
                    "publication_attempts": 0,
                    "publication_count": 0,
                }
            )
            for row in case_dispositions:
                _append_jsonl(paths.evidence, row)
        _atomic_json(paths.state, custody.state)
        terminal = custody.finish(
            "SMOKE_HARNESS_FAIL",
            reason=reason,
            failure_boundary=boundary,
        )
        return {
            "status": "SMOKE_HARNESS_FAIL",
            "terminal": terminal,
            "readiness": readiness.projection.as_dict(),
            "failure_boundary": boundary,
            "logical_generation_calls": 0,
            "physical_generation_attempts": 0,
            "publication_attempts": 0,
            "publication_count": 0,
            "notebook_run_invocations": 0,
            "campaign_consumed": False,
            "case_dispositions": case_dispositions,
        }

    if not isinstance(adapter, _ObservedLiveAdapter):
        return reject_after_readiness(
            "canonical_adapter_unavailable",
            "POST_READINESS_ADAPTER_CONSTRUCTION",
        )
    if not readiness.live or len(adapter.inner.call_source.backends) != 1:
        return reject_after_readiness(
            "notebook_smoke_provider_topology_invalid",
            "POST_READINESS_PROVIDER_TOPOLOGY",
        )
    if not adapter.observes_physical_attempts:
        return reject_after_readiness(
            "physical_http_observer_unavailable",
            "POST_READINESS_PHYSICAL_OBSERVER",
        )
    from wellplot.agent.direct_notebook import DirectNotebookSession

    notebook_session = adapter.inner.session
    if not isinstance(notebook_session, DirectNotebookSession):
        return reject_after_readiness(
            "canonical_notebook_session_unavailable",
            "POST_READINESS_NOTEBOOK_SESSION",
        )
    counted = adapter.inner.call_source.backends[0]
    delegate = counted.delegate
    session_config = notebook_session.session.config
    if (
        delegate.model != authorization.model
        or delegate.request_options != dict(authorization.thinking_control_options)
        or delegate.client.max_retries != 0
        or counted.max_calls != logical_call_ceiling
        or not counted.mixed_role_observation
        or session_config.planner_temperature != temperature
        or session_config.temperature != temperature
        or session_config.max_output_tokens != output_tokens
        or project_config.provider.timeout_seconds != timeout_seconds
    ):
        return reject_after_readiness(
            "effective_notebook_smoke_provider_controls_drifted",
            "POST_READINESS_EFFECTIVE_PROVIDER_CONTROLS",
        )
    effective_provider_controls = {
        "model": delegate.model,
        "request_options": dict(delegate.request_options),
        "sdk_max_retries": delegate.client.max_retries,
        "logical_call_ceiling": counted.max_calls,
        "mixed_role_observation": counted.mixed_role_observation,
        "planner_temperature": session_config.planner_temperature,
        "worker_temperature": session_config.temperature,
        "max_output_tokens": session_config.max_output_tokens,
    }
    if is_s06_pq:
        effective_provider_controls.update(
            {"timeout_seconds": timeout_seconds, "transport_retries": 0}
        )

    import shutil
    import tempfile
    from unittest.mock import patch

    publication_candidates: list[object] = []
    publication_count = 0
    publication_attempt_count = 0
    publication_cap_rejections = 0
    decision = "FAIL"
    attribution = "NOTEBOOK_TRANSACTION_FAILURE"
    status = "SMOKE_FAIL"
    active_case_id: str | None = None
    active_case: Mapping[str, Any] | None = None
    active_scaffold_path: Path | None = None
    active_saved_path: Path | None = None
    active_source_path: Path | None = None
    active_call_start = 0
    active_publication_start = 0
    active_publication_attempt_start = 0
    active_publication_cap_rejection_start = 0
    active_candidate_start = 0
    active_notebook_invocation_start = 0
    current_case_publication_attempts = 0
    recorded_case_ids: set[str] = set()
    case_records: list[dict[str, Any]] = []
    executed_case_records: list[dict[str, Any]] = []
    postconditions: dict[str, Any] = {"status": "NOT_REACHED"}
    custody = D5CampaignCustody.prepare(
        paths,
        authorization=authorization,
        provenance=_notebook_smoke_custody_provenance(
            repo_root,
            authorization,
            proposal,
            static,
            is_s06_pq=is_s06_pq,
        ),
        readiness=readiness.projection,
        live=True,
        endpoint_call_count=len(readiness.endpoint_calls),
        mode="smoke",
        logical_call_ceiling=logical_call_ceiling,
        physical_attempt_ceiling=physical_attempt_ceiling,
        role_call_limits=role_call_limits,
        turn_logical_call_ceiling=turn_logical_call_ceiling,
    )
    custody.require_physical_observer = True
    if integrated:
        custody.state["context_fit"] = "UNVERIFIED"
        custody.state["integrated_schema_sha256"] = _integrated_schema_sha256()

    def integrated_call_started(event: Mapping[str, Any]) -> None:
        if active_case_id is None:
            raise D5CallCapExceeded("generation outside the active integrated turn")
        custody.record_call_started(event)

    adapter.bind_call_started(
        integrated_call_started if integrated else custody.record_call_started
    )
    adapter.bind_call_completed(custody.record_call_completed)
    adapter.bind_call_aborted(custody.record_call_aborted)
    adapter.bind_worker_diagnostic(custody.record_worker_diagnostic)
    adapter.bind_physical_attempt(custody.record_physical_attempt)
    adapter.bind_model_io(custody.record_model_io)

    notebook_run_invocations = 0
    cleanup_error: Exception | None = None
    client_closed = False

    def call_slice(start: int) -> tuple[list[dict[str, Any]], dict[str, int], int]:
        rows = custody.ledger.calls[start:]
        role_counts = dict.fromkeys(role_call_limits, 0)
        for call in rows:
            role = str(call["role"])
            role_counts[role] = role_counts.get(role, 0) + 1
        return rows, role_counts, sum(int(call["physical_attempt_count"]) for call in rows)

    def make_case_record(
        *,
        case_id: str,
        case_status: str,
        reason: str | None,
        case_postconditions: Mapping[str, Any],
        call_start: int,
        publication_start: int,
        publication_attempt_start: int,
        invocation_start: int,
        stimulus_sha256: str,
        scaffold_path: Path | None,
        saved_path: Path | None,
    ) -> dict[str, Any]:
        calls, role_counts, physical_attempts = call_slice(call_start)
        first_pass_roles = {"planner": 0, "report_worker": 0, "section_worker": 0}
        expected_worker = "report_worker" if case_id == "PQ-S03" else "section_worker"
        first_pass_roles["planner"] = min(1, role_counts.get("planner", 0))
        first_pass_roles[expected_worker] = min(1, role_counts.get(expected_worker, 0))
        return {
            "case_id": case_id,
            "turn_id": case_id,
            "outcome": case_status,
            "reason": reason,
            "stimulus_sha256": stimulus_sha256,
            "logical_calls_by_role": role_counts,
            "first_pass_generations_by_role": first_pass_roles,
            "logical_generation_calls": len(calls),
            "physical_generation_attempts": physical_attempts,
            "publication_attempts": publication_attempt_count - publication_attempt_start,
            "publication_cap_rejections": (
                publication_cap_rejections - active_publication_cap_rejection_start
            ),
            "publication_count": publication_count - publication_start,
            "notebook_run_invocations": notebook_run_invocations - invocation_start,
            "effective_provider_controls": effective_provider_controls,
            "transaction_postconditions": dict(case_postconditions),
            "saved_document_sha256": _sha256_file(saved_path)
            if saved_path is not None and saved_path.is_file()
            else None,
            "starting_scaffold_sha256": _sha256_file(scaffold_path)
            if scaffold_path is not None and scaffold_path.is_file()
            else None,
            "source_sha256": _sha256_file(active_source_path)
            if active_source_path is not None and active_source_path.is_file()
            else None,
        }

    try:
        from wellplot.mcp import service as mcp_service

        original_publish = mcp_service.persist_authoring_document

        def counted_publish(document: object, *args: object, **kwargs: object) -> object:
            nonlocal publication_count, publication_attempt_count
            nonlocal current_case_publication_attempts, publication_cap_rejections
            if integrated and (active_case_id is None or publication_attempt_count >= 3):
                raise D5CallCapExceeded("integrated publication outside authorized budget")
            if is_s06_pq:
                try:
                    _enforce_s06_pq_publication_cap(
                        str(active_case_id), current_case_publication_attempts
                    )
                except D5CallCapExceeded:
                    publication_cap_rejections += 1
                    raise
            current_case_publication_attempts += 1
            publication_attempt_count += 1
            published = original_publish(document, *args, **kwargs)
            publication_count += 1
            publication_candidates.append(document)
            return published

        if is_s06_pq:
            _prepare_private_campaign_root(paths.root)
        else:
            paths.root.mkdir(parents=True, exist_ok=True)

        with tempfile.TemporaryDirectory(prefix="notebook-smoke-", dir=repo_root) as temp_directory:
            temp_root = Path(temp_directory)

            async def invoke_cases() -> None:
                nonlocal active_case_id, active_case, active_scaffold_path
                nonlocal active_saved_path, active_source_path, active_call_start
                nonlocal active_publication_start, active_publication_attempt_start
                nonlocal active_publication_cap_rejection_start
                nonlocal active_candidate_start, active_notebook_invocation_start
                nonlocal current_case_publication_attempts, notebook_run_invocations
                nonlocal cleanup_error, client_closed, decision, status, attribution
                nonlocal postconditions
                try:
                    for turn_index, case in enumerate(cases):
                        case_id = str(case["case_id"])
                        active_case_id = case_id
                        active_case = case
                        active_scaffold_path = None
                        active_saved_path = None
                        active_source_path = None
                        active_call_start = len(custody.ledger.calls)
                        active_publication_start = publication_count
                        active_publication_attempt_start = publication_attempt_count
                        active_publication_cap_rejection_start = publication_cap_rejections
                        active_candidate_start = len(publication_candidates)
                        active_notebook_invocation_start = notebook_run_invocations
                        current_case_publication_attempts = 0
                        postconditions = {"status": "NOT_REACHED"}
                        custody.begin_turn(case_id)
                        adapter.set_active_turn(case_id)

                        if integrated:
                            active_source_path = repo_root / proposal["source"]["path"]
                            _assert_hash(
                                active_source_path,
                                proposal["source"]["sha256"],
                                "integrated source",
                            )
                            _assert_hash(
                                repo_root / proposal["template"]["path"],
                                proposal["template"]["sha256"],
                                "integrated template",
                            )
                            case_dir = paths.notebook_case_dir(case_id)
                            case_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
                            (case_dir / "scientist-request.txt").write_text(
                                str(case["request"]), encoding="utf-8"
                            )
                            saved_path = temp_root / "saved.log.yaml"
                            seed = repo_root / proposal["seed"]["path"]
                            preceding = seed if turn_index == 0 else saved_path
                            expected_preceding = (
                                proposal["seed"]["sha256"]
                                if turn_index == 0
                                else case_records[-1]["transaction_postconditions"]["saved_sha256"]
                            )
                            _assert_hash(
                                preceding, expected_preceding, "verified preceding document"
                            )
                            scaffold_path = case_dir / "starting.log.yaml"
                            shutil.copyfile(preceding, scaffold_path)
                        elif is_s06_pq:
                            case_dir = paths.notebook_case_dir(case_id)
                            case_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
                            source_path = case_dir / "fixture.las"
                            source_path.write_bytes(
                                (repo_root / S06_PQ_FIXTURE_ROOT / "fixture.las").read_bytes()
                            )
                            _assert_hash(source_path, S06_PQ_SOURCE_SHA256, "S06 PQ case source")
                            scaffold_path = _materialize_s06_pq_starting_document(
                                repo_root=repo_root,
                                profile=proposal,
                                case=case,
                                case_dir=case_dir,
                                source_path=source_path,
                            )
                            saved_path = case_dir / "saved.log.yaml"
                            active_source_path = source_path
                        else:
                            case_dir = temp_root
                            scaffold_path = case_dir / "starting-scaffold.log.yaml"
                            saved_path = case_dir / "saved.log.yaml"
                            shutil.copyfile(repo_root / CBL_NOTEBOOK_SMOKE_SEED_PATH, scaffold_path)
                            _assert_hash(
                                scaffold_path,
                                str(proposal["starting_document"]["source_scaffold_sha256"]),
                                "CBL notebook-smoke scaffold",
                            )
                            shutil.copyfile(scaffold_path, paths.notebook_starting_scaffold)
                            active_source_path = None
                        active_scaffold_path = scaffold_path
                        active_saved_path = saved_path
                        if integrated and turn_index:
                            result = await notebook_session.revise(
                                feedback=str(case["request"]),
                                logfile_path=saved_path,
                            )
                        else:
                            notebook_run_invocations += 1
                            result = await notebook_session.run(
                                goal=str(case["request"] if is_s06_pq else proposal["stimulus"]),
                                output_logfile=saved_path,
                                source_logfile_path=scaffold_path,
                            )

                        case_candidates = publication_candidates[active_candidate_start:]
                        case_publication_count = publication_count - active_publication_start
                        if integrated:
                            if saved_path.is_file():
                                snapshot = case_dir / "saved.log.yaml"
                                shutil.copyfile(saved_path, snapshot)
                            postconditions = _verify_integrated_turn(
                                turn_index,
                                result,
                                scaffold_path,
                                saved_path,
                                repo_root,
                                proposal,
                                case_publication_count,
                            )
                            for name in ("report", "section"):
                                preview = getattr(result, f"{name}_preview_png", None)
                                if isinstance(preview, bytes):
                                    (case_dir / f"{name}-preview.png").write_bytes(preview)
                            if turn_index == 2 and postconditions["status"] == "PASS":
                                pdf = case_dir / "final.pdf"
                                export = await notebook_session.render_logfile_to_file(
                                    logfile_path=saved_path,
                                    output_path=pdf,
                                )
                                if not pdf.is_file() or not export.get("page_count"):
                                    raise D5StaticPreflightError("integrated PDF export missing")
                                postconditions["pdf_sha256"] = _sha256_file(pdf)
                                postconditions["pdf_page_count"] = export["page_count"]
                        elif is_s06_pq:
                            model_io_rows = [
                                json.loads(line)
                                for line in paths.model_io.read_text(encoding="utf-8").splitlines()
                                if line.strip()
                            ]
                            postconditions = _verify_s06_pq_notebook_smoke_result(
                                case=case,
                                result=result,
                                scaffold_path=scaffold_path,
                                saved_path=saved_path,
                                source_path=active_source_path,
                                publication_candidates=case_candidates,
                                publication_count=case_publication_count,
                                model_io_rows=model_io_rows,
                                runtime=runtime,
                            )
                            case_dir = paths.notebook_case_dir(case_id)
                            report_preview = getattr(result, "report_preview_png", None)
                            section_preview = getattr(result, "section_preview_png", None)
                            if isinstance(report_preview, bytes):
                                (case_dir / "report-preview.png").write_bytes(report_preview)
                            if isinstance(section_preview, bytes):
                                (case_dir / "section-preview.png").write_bytes(section_preview)
                        else:
                            postconditions = _verify_cbl_notebook_smoke_result(
                                proposal=proposal,
                                result=result,
                                scaffold_path=scaffold_path,
                                saved_path=saved_path,
                                publication_candidates=case_candidates,
                                publication_count=case_publication_count,
                            )
                            if saved_path.is_file():
                                shutil.copyfile(saved_path, paths.notebook_saved_document)
                            report_preview = getattr(result, "report_preview_png", None)
                            section_preview = getattr(result, "section_preview_png", None)
                            if isinstance(report_preview, bytes):
                                paths.notebook_report_preview.write_bytes(report_preview)
                            if isinstance(section_preview, bytes):
                                paths.notebook_section_preview.write_bytes(section_preview)

                        decision = "PASS" if postconditions["status"] == "PASS" else "FAIL"
                        status = "SMOKE_PASS" if decision == "PASS" else "SMOKE_FAIL"
                        attribution = (
                            "CANONICAL_NOTEBOOK_POSTCONDITIONS_PASS"
                            if decision == "PASS"
                            else "CANONICAL_NOTEBOOK_POSTCONDITIONS_FAIL"
                        )
                        stimulus_sha = (
                            hashlib.sha256(str(case["request"]).encode("utf-8")).hexdigest()
                            if is_s06_pq
                            else str(proposal["stimulus_sha256"])
                        )
                        record = make_case_record(
                            case_id=case_id,
                            case_status=decision,
                            reason=None if decision == "PASS" else attribution,
                            case_postconditions=postconditions,
                            call_start=active_call_start,
                            publication_start=active_publication_start,
                            publication_attempt_start=active_publication_attempt_start,
                            invocation_start=active_notebook_invocation_start,
                            stimulus_sha256=stimulus_sha,
                            scaffold_path=scaffold_path,
                            saved_path=saved_path,
                        )
                        case_records.append(record)
                        executed_case_records.append(record)
                        recorded_case_ids.add(case_id)
                        if decision != "PASS":
                            return
                        if integrated:
                            active_case_id = None
                finally:
                    try:
                        close = getattr(delegate.client, "close", None)
                        if callable(close):
                            closed = close()
                            if inspect.isawaitable(closed):
                                await closed
                            client_closed = True
                    except Exception as error:
                        cleanup_error = error

            with patch.object(
                mcp_service,
                "persist_authoring_document",
                side_effect=counted_publish,
            ):
                asyncio.run(invoke_cases())
            if decision == "FAIL" and len(recorded_case_ids) == len(cases):
                status = "SMOKE_FAIL"
            elif len(recorded_case_ids) == len(cases) and all(
                row["outcome"] == "PASS" for row in case_records
            ):
                decision = "PASS"
                status = "SMOKE_PASS"
                attribution = (
                    "ALL_NOTEBOOK_CASE_POSTCONDITIONS_PASS"
                    if is_s06_pq
                    else "CANONICAL_NOTEBOOK_POSTCONDITIONS_PASS"
                )
    except ProviderRequestError as error:
        decision = "INCONCLUSIVE"
        status = "SMOKE_PROVIDER_INCONCLUSIVE"
        attribution = error.category.value
        custody.record_campaign_exception(
            error,
            active_turn=active_case_id,
            completed_worker_outcomes=(),
        )
    except D5CallCapExceeded as error:
        decision = "FAIL"
        status = "SMOKE_CONTRACT_FAIL"
        attribution = (
            "PUBLICATION_BUDGET_EXCEEDED"
            if "publication attempt limit" in str(error)
            else "CALL_BUDGET_EXCEEDED"
        )
        custody.record_campaign_exception(
            error, active_turn=active_case_id, completed_worker_outcomes=()
        )
    except Exception as error:
        decision = "FAIL"
        status = "SMOKE_HARNESS_FAIL"
        attribution = "CANONICAL_NOTEBOOK_EXECUTION_EXCEPTION"
        custody.record_campaign_exception(
            error, active_turn=active_case_id, completed_worker_outcomes=()
        )

    if active_case_id is not None and active_case_id not in recorded_case_ids:
        case = active_case or {}
        stimulus_sha = (
            hashlib.sha256(str(case.get("request", "")).encode("utf-8")).hexdigest()
            if is_s06_pq
            else str(proposal["stimulus_sha256"])
        )
        failed_record = make_case_record(
            case_id=active_case_id,
            case_status=decision,
            reason=attribution,
            case_postconditions=postconditions,
            call_start=active_call_start,
            publication_start=active_publication_start,
            publication_attempt_start=active_publication_attempt_start,
            invocation_start=active_notebook_invocation_start,
            stimulus_sha256=stimulus_sha,
            scaffold_path=active_scaffold_path,
            saved_path=active_saved_path,
        )
        case_records.append(failed_record)
        executed_case_records.append(failed_record)
        recorded_case_ids.add(active_case_id)

    for case in cases:
        case_id = str(case["case_id"])
        if case_id in recorded_case_ids:
            continue
        stimulus_sha = (
            hashlib.sha256(str(case["request"]).encode("utf-8")).hexdigest()
            if is_s06_pq
            else str(proposal["stimulus_sha256"])
        )
        not_run = {
            "case_id": case_id,
            "turn_id": case_id,
            "outcome": "NOT_RUN",
            "reason": f"stopped_after_{active_case_id or 'pre_execution_failure'}",
            "stimulus_sha256": stimulus_sha,
            "logical_calls_by_role": dict.fromkeys(role_call_limits, 0),
            "first_pass_generations_by_role": {
                "planner": 0,
                "report_worker": 0,
                "section_worker": 0,
            },
            "logical_generation_calls": 0,
            "physical_generation_attempts": 0,
            "publication_attempts": 0,
            "publication_count": 0,
            "notebook_run_invocations": 0,
            "transaction_postconditions": {"status": "NOT_RUN"},
            "source_sha256": S06_PQ_SOURCE_SHA256 if is_s06_pq else None,
        }
        case_records.append(not_run)
        recorded_case_ids.add(case_id)

    cleanup_record: dict[str, str] = {"status": "CLOSED" if client_closed else "NOT_CLOSED"}
    custody.state["client_closed"] = client_closed
    if cleanup_error is not None:
        cleanup_record.update(
            {
                "status": "FAILED",
                "exception_type": type(cleanup_error).__name__,
                "exception_module": type(cleanup_error).__module__,
            }
        )
        _append_jsonl(
            paths.journal,
            {
                "event": "client_cleanup_failure",
                "experiment_version": D5_EXPERIMENT_VERSION,
                "campaign_id": custody.campaign_id,
                "authorization_id": custody.authorization_id,
                "exception_type": type(cleanup_error).__name__,
                "exception_module": type(cleanup_error).__module__,
                "primary_transaction_decision": decision,
            },
        )
    custody.state["client_cleanup"] = cleanup_record

    for record in case_records:
        if record["outcome"] != "NOT_RUN":
            record["client_cleanup"] = cleanup_record
        custody.append_turn(record)
        if is_s06_pq:
            case_id = str(record["case_id"])
            case_dir = paths.notebook_case_dir(case_id)
            if case_dir.is_dir():
                _atomic_json(case_dir / "case-terminal.json", record, exclusive=True)

    custody.state["case_dispositions"] = [
        {"case_id": row["case_id"], "outcome": row["outcome"]} for row in case_records
    ]
    custody.state["publication_attempts"] = publication_attempt_count
    custody.state["publication_cap_rejections"] = publication_cap_rejections
    custody.state["publication_count"] = publication_count

    for event in adapter._trace_events:
        row = {
            key: value
            for key in (
                "event",
                "stage",
                "generation_role",
                "attempt",
                "category",
                "outcome",
                "worker_kind",
                "plan_order",
                "code",
            )
            if (value := event.get(key)) is not None and isinstance(value, (str, int, float, bool))
        }
        if row:
            _append_jsonl(paths.stage_trace, row)

    custody.state["client_closed"] = client_closed
    if is_s06_pq:
        custody.state["client_cleanup"] = cleanup_record
        for record in case_records:
            if record["outcome"] != "NOT_RUN":
                record["client_cleanup"] = cleanup_record
    terminal = custody.finish(
        decision,
        attribution=attribution,
        rows=executed_case_records,
        allow_unstarted=not custody.started,
    )
    custody_digests = verify_custody_artifacts(paths)
    return {
        "status": status,
        "terminal": terminal,
        "custody_digests": custody_digests,
        "readiness": readiness.projection.as_dict(),
        "logical_calls_by_role": custody.ledger.calls_by_role,
        "logical_generation_calls": custody.ledger.logical_calls,
        "physical_generation_attempts": custody.ledger.physical_attempts,
        "publication_count": publication_count,
        "publication_attempts": publication_attempt_count,
        "publication_cap_rejections": publication_cap_rejections,
        "notebook_run_invocations": notebook_run_invocations,
        "effective_provider_controls": effective_provider_controls,
        "campaign_consumed": custody.started,
        "transaction_postconditions": postconditions,
        "client_cleanup": cleanup_record,
        "case_results": case_records,
        "case_dispositions": custody.state.get("case_dispositions", []),
    }


def _enforce_s06_pq_publication_cap(case_id: str, completed_attempts: int) -> None:
    """Reject a second case publication before entering canonical persistence."""
    if completed_attempts >= 1:
        raise D5CallCapExceeded(f"publication attempt limit 1 exceeded for case {case_id}")


def _binding_smoke_contract_issue(
    request: str,
    compilation: RequestCompilationResult,
) -> str | None:
    """Require the one frozen, structurally useful binding-smoke request."""
    if compilation.status.value != "EXTRACTION_COMPLETE":
        return f"request_compilation_{compilation.status.value.casefold()}"
    request_hash = hashlib.sha256(request.encode("utf-8")).hexdigest()
    if request_hash != SMOKE_BINDING_REQUEST_SHA256:
        return "binding_smoke_request_identity_mismatch"

    requirements = compilation.requirements.requirements
    if len(compilation.requirements.scopes.scopes) != 1:
        return "binding_smoke_scope_shape_invalid"
    track_fields: dict[str, set[str]] = {}
    binding_channels: dict[str, set[str]] = {}
    for requirement in requirements:
        if requirement.state.value != "SET":
            return "binding_smoke_requirement_not_explicit"
        if requirement.owner_kind.value == "track":
            track_fields.setdefault(requirement.owner_ref, set()).add(requirement.field)
        elif requirement.owner_kind.value == "binding" and requirement.field == "channel":
            binding_channels.setdefault(requirement.owner_ref, set()).add(str(requirement.value))
        elif requirement.owner_kind.value == "report":
            return "binding_smoke_unexpected_report_requirement"

    if len(track_fields) != 2 or any(
        not {"kind", "title", "width_mm"}.issubset(fields) for fields in track_fields.values()
    ):
        return "binding_smoke_track_shape_invalid"
    expected_track_refs = {"bond_index", "gamma_ray"}
    if set(binding_channels) != expected_track_refs or any(
        len(channels) != 1 for channels in binding_channels.values()
    ):
        return "binding_smoke_binding_shape_invalid"
    if {next(iter(values)) for values in binding_channels.values()} != {"BI", "GR_STGC"}:
        return "binding_smoke_channel_membership_invalid"
    return None


def _binding_smoke_asset_identities(context: object, repo_root: Path) -> list[dict[str, Any]]:
    """Return bounded identities for the local inputs declared by the demo."""
    candidates = getattr(context, "source_candidates", ())
    identities: list[dict[str, Any]] = []
    for candidate in candidates:
        path = Path(candidate.path).resolve()
        try:
            relative_path = path.relative_to(repo_root.resolve()).as_posix()
        except ValueError as error:
            raise D5HarnessError("binding-smoke source escapes repository root") from error
        if not path.is_file():
            raise D5HarnessError("binding-smoke source asset is unavailable")
        identities.append(
            {
                "asset_id": str(candidate.candidate_id),
                "relative_path": relative_path,
                "path_basename": path.name,
                "format": candidate.trusted_format or path.suffix.lstrip("."),
                "size_bytes": path.stat().st_size,
                "sha256": _sha256_file(path),
            }
        )
    if not identities:
        raise D5HarnessError("binding-smoke has no declared source asset")
    return identities


async def _close_binding_smoke_adapter(adapter: object) -> None:
    """Close the canonical OpenAI client without entering notebook projection."""
    try:
        client = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate.client
    except AttributeError as error:
        raise D5HarnessError("canonical binding-smoke client is unavailable") from error
    close = getattr(client, "close", None)
    if not callable(close):
        raise D5HarnessError("canonical binding-smoke client cannot be closed")
    result = close()
    if inspect.isawaitable(result):
        await result


async def _run_binding_smoke_and_close(
    adapter: object,
    *,
    request: str,
    document: object,
    sources: Sequence[object],
) -> tuple[object | None, BaseException | None, BaseException | None]:
    """Run compilation and close the async client before the same loop exits."""
    from wellplot.agent.session import AgentSession

    result: object | None = None
    execution_error: BaseException | None = None
    cleanup_error: BaseException | None = None
    try:
        agent_session = adapter.inner.session.session
        if not isinstance(agent_session, AgentSession):
            raise D5HarnessError("canonical Code Mode session is unavailable")
        result = await agent_session.revise(
            request=request,
            document=document,
            sources=sources,
        )
    except BaseException as error:
        execution_error = error
    try:
        await _close_binding_smoke_adapter(adapter)
    except BaseException as error:
        cleanup_error = error
    return result, execution_error, cleanup_error


def _build_planner_smoke_inputs(
    repo_root: Path,
    case: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the same bounded document/source summaries consumed by plan_node."""
    if case.get("profile") == QWEN4_PLANNER_SCHEMA_PROFILE:
        return {
            "document_summary": {},
            "source_summary": _qwen4_planner_schema_source_summary(),
            "source_asset_identity": {
                "kind": "source_free_schema_qualification",
                "source_count": 0,
            },
            "source_channel_count": 0,
            "numeric_sample_apis_invoked": False,
            "source_sha256_before": None,
            "source_sha256_after_inspection": None,
            "source_revision_before": None,
            "source_revision_after_inspection": None,
        }
    if "h1_case" in case:
        if case.get("specialist_role") == "response_agent":
            return {
                "document_summary": {},
                "source_summary": {},
                "source_asset_identity": {
                    "kind": "synthetic_response_observation",
                    "fixture_sha256": case["source_inventory_sha256"],
                },
                "source_channel_count": 0,
                "numeric_sample_apis_invoked": False,
                "source_sha256_before": None,
                "source_sha256_after_inspection": None,
                "source_revision_before": None,
                "source_revision_after_inspection": None,
            }
        return {
            "document_summary": {},
            "source_summary": {},
            "source_asset_identity": {
                "asset_id": case["case_id"]
                if case.get("specialist_role")
                else "H1 synthetic inspection"
            },
            "source_channel_count": (
                sum(len(source["channels"]) for source in case["h1_case"]["sources"])
                if case.get("specialist_role")
                else 1
            ),
            "numeric_sample_apis_invoked": False,
            "source_sha256_before": None,
            "source_sha256_after_inspection": None,
            "source_revision_before": None,
            "source_revision_after_inspection": None,
        }
    from wellplot.agent.code_mode.source_loader import LogfileSourceLoader
    from wellplot.agent.code_mode.workflow import _planner_source_summary
    from wellplot.agent.inspection import AuthoringInspectionFacade
    from wellplot.agent.session import AgentSourceConfig
    from wellplot.file_revision import file_revision_token
    from wellplot.model.authoring import AuthoringDocumentSpec

    source_path = repo_root / str(case["source_path"])
    source_sha_before = _sha256_file(source_path)
    revision_before = file_revision_token(source_path)
    loaded = LogfileSourceLoader(runtime_root=repo_root).load(
        source_path,
        str(case["source_format"]),
    )
    source_sha_after = _sha256_file(source_path)
    revision_after = file_revision_token(source_path)
    if (
        source_sha_before != case["source_sha256"]
        or source_sha_after != source_sha_before
        or revision_after != revision_before
    ):
        raise D5HarnessError("planner smoke source changed during metadata inspection")

    source = AgentSourceConfig(
        candidate_id=str(case["source_key"]),
        root_id="server",
        path=str(source_path),
        labels=(str(case["source_key"]),),
        trusted_format=str(case["source_format"]),
        inspection_state="inspected",
        channels=loaded.channels,
        expected_revision_token=revision_after,
    )
    document = AuthoringDocumentSpec.model_validate(
        {
            "name": "A10 planner smoke context",
            "sections": [
                {
                    "id": "main-log",
                    "title": "Main Log",
                    "tracks": [
                        {
                            "id": "main-track",
                            "title": "Main Log",
                            "kind": "normal",
                            "width_mm": 30.0,
                        }
                    ],
                }
            ],
        }
    )
    from wellplot.agent.code_mode.enrichment import SourceCandidate

    source_candidate = SourceCandidate.model_validate(source._internal().model_dump(mode="json"))
    source_summary = _planner_source_summary({"source_candidates": [source_candidate]})
    document_summary = AuthoringInspectionFacade(document).planner_summary()
    return {
        "document": document,
        "document_summary": document_summary,
        "source_summary": source_summary,
        "source_path": source_path,
        "source_sha256_before": source_sha_before,
        "source_sha256_after_inspection": source_sha_after,
        "source_revision_before": revision_before,
        "source_revision_after_inspection": revision_after,
        "source_channel_count": len(loaded.channels),
        "numeric_sample_apis_invoked": False,
        "source_asset_identity": {
            "asset_id": str(case["source_key"]),
            "relative_path": str(case["source_path"]),
            "path_basename": source_path.name,
            "format": str(case["source_format"]),
            "size_bytes": source_path.stat().st_size,
            "sha256": source_sha_before,
        },
    }


async def _run_planner_only_and_close(
    adapter: object,
    *,
    request: str,
    document_summary: Mapping[str, Any],
    source_summary: Mapping[str, Any],
    h1_case: Mapping[str, Any] | None = None,
    specialist_role: str | None = None,
    planner_smoke_profile: str = "",
    trace_callback: Callable[[Mapping[str, Any]], None] | None = None,
) -> tuple[object | None, BaseException | None, BaseException | None]:
    """Call only the canonical planner entrypoint, then close its canonical client."""
    from wellplot.agent.code_mode.planner import SemanticPlanner

    result: object | None = None
    execution_error: BaseException | None = None
    cleanup_error: BaseException | None = None
    try:
        session = adapter.inner.session.session
        config = session.config
        if specialist_role == "response_agent":
            if h1_case is None or trace_callback is None:
                raise D5HarnessError("response-agent smoke fixture is not bound")
            (backend,) = adapter.inner.call_source.backends
            prompt, user = _response_agent_observation_input(
                adapter.inner.repo_root,
                h1_case,
                allow_smoke_fixture=True,
            )
            role_event = {"attempt": 1, "generation_role": "response_agent"}
            trace_callback({"event": "RESPONSE_AGENT_GENERATION_ENTER", **role_event})
            try:
                observed = await backend.generate_structured(
                    StructuredGenerationRequest(prompt, user, config.timeout_seconds, 0, 4096),
                    response_model=d4.ResponseAgentObservation,
                )
            except ProviderRequestError as error:
                trace_callback(
                    {
                        "event": "RESPONSE_AGENT_GENERATION_FAIL",
                        "category": error.category.value,
                        **role_event,
                    }
                )
                raise
            trace_callback(
                {
                    "event": "RESPONSE_AGENT_GENERATION_PASS",
                    "response_schema": type(observed.value).__name__,
                    "validated_response": observed.value.model_dump(mode="json"),
                    **role_event,
                }
            )
        elif specialist_role is not None:
            from wellplot.agent.code_mode.canonical_workers import CanonicalReportWorker
            from wellplot.agent.code_mode.typed_section_worker import CanonicalSectionWorker

            if h1_case is None or trace_callback is None or h1_case["role"] != specialist_role:
                raise D5HarnessError("specialist smoke fixture is not bound")
            (backend,) = adapter.inner.call_source.backends
            worker = (
                CanonicalReportWorker(backend)
                if specialist_role == "report"
                else CanonicalSectionWorker(backend)
            )
            prompt, user = _specialist_observation_input(adapter.inner.repo_root, h1_case)
            role_event = {"attempt": 1, "generation_role": specialist_role + "_worker"}
            trace_callback({"event": "PLANNER_GENERATION_ENTER", **role_event})
            try:
                observed = await worker.observe_first_response(
                    StructuredGenerationRequest(prompt, user, config.timeout_seconds, 0, 4096)
                )
            except ProviderRequestError as error:
                trace_callback(
                    {
                        "event": "PLANNER_GENERATION_FAIL",
                        "category": error.category.value,
                        **role_event,
                    }
                )
                raise
            trace_callback(
                {
                    "event": "PLANNER_GENERATION_PASS",
                    "response_schema": type(observed.value).__name__,
                    "validated_response": observed.value.model_dump(mode="json"),
                    **role_event,
                }
            )
        else:
            planner = session.compiler.dependencies.planner
            if not isinstance(planner, SemanticPlanner):
                raise D5HarnessError("canonical semantic planner is unavailable")
            result = await planner.plan(
                request=request,
                mode="revise",
                current_document_summary=document_summary,
                source_summary=source_summary,
                timeout_seconds=config.timeout_seconds,
                temperature=(
                    0
                    if h1_case is not None or planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE
                    else config.planner_temperature
                ),
                max_output_tokens=(
                    CBL_SCIENTIFIC_OUTPUT_TOKENS
                    if planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE
                    else 4096
                    if h1_case is not None
                    else config.max_output_tokens
                ),
                **({"_h1_case": h1_case} if h1_case is not None else {}),
            )
    except BaseException as error:
        execution_error = error
    try:
        await _close_binding_smoke_adapter(adapter)
    except BaseException as error:
        cleanup_error = error
    return result, execution_error, cleanup_error


def _planner_smoke_downstream_events(
    trace_events: Sequence[Mapping[str, Any]],
    calls_by_role: Mapping[str, int],
) -> list[str]:
    """Return any observed graph/worker stage beyond the planner-only boundary."""
    forbidden_prefixes = (
        "CAPABILITY_SAFETY_",
        "ENRICHMENT_",
        "REPORT_BOUNDARY_",
        "SECTION_LEAF_",
        "REPORT_WORKER_",
        "SECTION_WORKER_",
        "RECONCILIATION_",
        "EXECUTION_",
        "PERSISTENCE_",
        "RENDER_",
        "PREVIEW_",
    )
    events = [
        str(event.get("event", ""))
        for event in trace_events
        if str(event.get("event", "")).startswith(forbidden_prefixes)
    ]
    if calls_by_role.get("report_worker", 0):
        events.append("REPORT_WORKER_CALL")
    if calls_by_role.get("section_worker", 0):
        events.append("SECTION_WORKER_CALL")
    return events


def _planner_output_reliability(
    trace_events: Sequence[Mapping[str, Any]],
    ledger: D5SmokeCallLedger,
) -> dict[str, Any]:
    """Separate one planner invocation from its initial/correction requests."""
    named_events = [str(event.get("event", "")) for event in trace_events]
    generation_enter_events = {"PLANNER_GENERATION_ENTER", "RESPONSE_AGENT_GENERATION_ENTER"}
    generation_pass_events = {"PLANNER_GENERATION_PASS", "RESPONSE_AGENT_GENERATION_PASS"}
    generation_fail_events = {"PLANNER_GENERATION_FAIL", "RESPONSE_AGENT_GENERATION_FAIL"}
    attempts = {
        attempt
        for event in trace_events
        if event.get("event") in generation_enter_events
        and (attempt := event.get("attempt")) in {1, 2}
    }
    successful_attempts = {
        attempt
        for event in trace_events
        if event.get("event") in generation_pass_events
        and (attempt := event.get("attempt")) in {1, 2}
    }
    failed_events = [
        event for event in trace_events if event.get("event") in generation_fail_events
    ]
    initial_failure = next(
        (event for event in failed_events if event.get("attempt") == 1),
        None,
    )
    initial_schema_valid: bool | None = None
    if 1 in successful_attempts:
        initial_schema_valid = True
    elif initial_failure is not None and initial_failure.get("category") == "invalid_response":
        initial_schema_valid = False

    initial_calls = int(1 in ledger.roles_by_index)
    correction_calls = int(2 in ledger.roles_by_index)
    initial_physical = ledger.attempts_by_index.get(1, 0)
    correction_physical = ledger.attempts_by_index.get(2, 0)
    transport_retries = sum(
        max(attempt_count - 1, 0) for attempt_count in ledger.attempts_by_index.values()
    )
    eventual_schema_valid = bool(successful_attempts)
    correction_entered = 2 in attempts
    correction_success = 2 in successful_attempts

    if 1 in successful_attempts:
        final_status = "VALID_FIRST_PASS"
    elif correction_success:
        final_status = "VALID_AFTER_CORRECTION"
    elif correction_entered and correction_calls == 0:
        final_status = "CORRECTION_BLOCKED_BEFORE_PROVIDER"
    elif correction_calls and any(event.get("attempt") == 2 for event in failed_events):
        final_status = "INVALID_AFTER_CORRECTION"
    elif any("REQUEST" in event for event in named_events) and not attempts:
        final_status = "PLANNER_FAILURE_BEFORE_GENERATION"
    elif any(event.get("category") != "invalid_response" for event in failed_events):
        final_status = "TRANSPORT_OR_PROVIDER_FAILURE"
    else:
        final_status = "NOT_REACHED"

    return {
        "logical_planner_invocations": int("REQUEST_COMPILATION_ENTER" in named_events),
        "initial_generation_requests": initial_calls,
        "correction_generation_requests": correction_calls,
        "initial_physical_generation_requests": initial_physical,
        "correction_physical_generation_requests": correction_physical,
        "transport_retries": transport_retries,
        "correction_path_entered": correction_entered,
        "first_pass_schema_valid": initial_schema_valid,
        "eventual_schema_valid": eventual_schema_valid,
        "correction_success": correction_success,
        "final_structured_output_status": final_status,
    }


def execute_live_planner_smoke(
    *,
    repo_root: Path,
    authorization: D5Authorization,
    artifact_root: Path,
    endpoint_get: Callable[[str, str], object] = _credential_bearing_json_get,
    api_key_loader: Callable[[], str] | None = None,
    static_checker: Callable[[Path, D5Authorization, EvidencePaths], dict[str, Any]] | None = None,
    provider_factory: Callable[..., object] | None = None,
    case_id: str | None = None,
) -> dict[str, Any]:
    """Run one frozen benchmark case through the canonical planner-only boundary."""
    if artifact_root.resolve() != _authorized_artifact_root(repo_root, authorization):
        raise D5StaticPreflightError("artifact root is not authorized")
    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    if authorization.project_config_fingerprint_sha256 != project_config.fingerprint_sha256:
        raise D5StaticPreflightError("project configuration fingerprint mismatch")
    paths = EvidencePaths(artifact_root, authorization.campaign_id)
    is_qwen4_profile = authorization.planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE
    is_h1 = authorization.planner_smoke_mode in BOUNDED_SMOKE_MODES
    if static_checker is None:
        static, case = _default_planner_smoke_static_checks(
            repo_root,
            authorization,
            paths,
            case_id=case_id,
        )
    else:
        case = _planner_smoke_case(repo_root, authorization, case_id=case_id)
        if is_qwen4_profile:
            if _git_porcelain_raw(repo_root) != authorization.expected_worktree_porcelain:
                raise D5StaticPreflightError("Qwen4 planner-schema worktree differs from authority")
        elif is_h1 and authorization.planner_smoke_mode not in REASONING_MODE_SMOKE_IDS:
            if (
                authorization.expected_worktree_porcelain != H1_EXPECTED_WORKTREE_PORCELAIN
                or _git_porcelain_raw(repo_root) != H1_EXPECTED_WORKTREE_PORCELAIN
            ):
                raise D5StaticPreflightError("H1 smoke worktree differs from its authority")
        elif authorization.planner_smoke_mode in REASONING_MODE_SMOKE_IDS:
            if _git_porcelain_raw(repo_root) != authorization.expected_worktree_porcelain:
                raise D5StaticPreflightError("reasoning-mode smoke worktree differs from authority")
        else:
            _require_exact_planner_worktree(repo_root, authorization.expected_worktree_porcelain)
        static = static_checker(repo_root, authorization, paths)
    specialist_role = case.get("specialist_role")
    try:
        context = _build_planner_smoke_inputs(repo_root, case)
    except Exception as error:
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=0,
            reason="planner_context_setup_failed",
            smoke_kind=SMOKE_PLANNER_KIND,
        )
        custody.record_unexpected_host_exception(error, last_completed_stage="STATIC_PREFLIGHT")
        terminal = custody.finish("SMOKE_HARNESS_FAIL", reason="planner_context_setup_failed")
        return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}

    trace_events: list[Mapping[str, Any]] = []
    custody_ref: dict[str, D5SmokeCustody] = {}

    def on_trace(event: Mapping[str, Any]) -> None:
        trace_events.append(dict(event))
        custody = custody_ref.get("custody")
        if custody is not None:
            custody.record_planner_observability(event)
        if event.get("event") == "PLANNER_GENERATION_PASS":
            # Stop at the schema-validated wire DTO, before planner post-processing.
            raise _PlannerOnlyWireCaptured
        if event.get("event") == "RESPONSE_AGENT_GENERATION_PASS":
            raise _ResponseAgentOnlyCaptured

    load_key = api_key_loader or (lambda: d4.load_d4_api_key(repo_root))

    def build_provider(token: str) -> object:
        h1_limits = (
            {"logical_call_ceiling": 1, "planner_first_pass_max_output_tokens": 4096}
            if is_h1
            else {}
        )
        if authorization.planner_smoke_mode in REASONING_MODE_SMOKE_IDS:
            h1_limits["logical_call_ceiling"] = 1
            h1_limits["planner_first_pass_max_output_tokens"] = 4096
        if is_qwen4_profile:
            h1_limits.update(
                {
                    "base_url": CBL_SCIENTIFIC_BASE_URL,
                    "model": CBL_SCIENTIFIC_MODEL,
                    "provider_name": EXPECTED_PROVIDER,
                    "planner_smoke_profile": QWEN4_PLANNER_SCHEMA_PROFILE,
                    "logical_call_ceiling": 1,
                }
            )
        if specialist_role in SPECIALIST_SMOKE_ROLES.values():
            h1_limits["specialist_observation"] = True
        elif specialist_role == "response_agent":
            h1_limits["response_observation"] = True
        if provider_factory is not None:
            return provider_factory(
                repo_root,
                artifact_root,
                token,
                max_retries_override=authorization.planner_smoke_sdk_max_retries,
                trace_callback=on_trace,
                **h1_limits,
            )
        return create_live_adapter(
            repo_root=repo_root,
            artifact_root=artifact_root,
            api_key=token,
            project_config=project_config,
            request_options=authorization.thinking_control_options,
            require_thinking_control=True,
            max_retries_override=authorization.planner_smoke_sdk_max_retries,
            trace_callback=on_trace,
            **h1_limits,
        )

    try:
        readiness = prepare_readiness(
            authorization=authorization,
            project_config=project_config,
            api_key_loader=load_key,
            endpoint_get=endpoint_get,
            static_preflight=static,
            provider_factory=build_provider,
            **(
                {
                    "model_catalog_url": CBL_SCIENTIFIC_MODEL_CATALOG_URL,
                    "props_url": CBL_SCIENTIFIC_PROPS_URL,
                }
                if is_qwen4_profile
                else {}
            ),
        )
    except D5ReadinessError as error:
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=error.endpoint_calls,
            reason=error.reason,
            smoke_kind=SMOKE_PLANNER_KIND,
        )
        terminal = custody.finish("SMOKE_NOT_READY", reason=error.reason)
        return {
            "status": "SMOKE_NOT_READY",
            "terminal": terminal,
            "readiness": _readiness_failure_result(error),
            "provider_calls": 0,
            "model_calls": 0,
        }

    adapter = readiness.adapter
    if not isinstance(adapter, _ObservedLiveAdapter):
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=len(readiness.endpoint_calls),
            reason="canonical_adapter_unavailable",
            smoke_kind=SMOKE_PLANNER_KIND,
        )
        terminal = custody.finish("SMOKE_HARNESS_FAIL", reason="canonical_adapter_unavailable")
        return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}

    custody = D5SmokeCustody.start(
        paths,
        authorization=authorization,
        static_preflight=static,
        readiness=readiness.projection,
        endpoint_calls=len(readiness.endpoint_calls),
        smoke_kind=SMOKE_PLANNER_KIND,
        source_asset_identities=(() if is_qwen4_profile else (context["source_asset_identity"],)),
    )
    custody_ref["custody"] = custody
    if is_h1 or is_qwen4_profile:
        custody.ledger.max_logical_calls = 1
        custody.ledger.max_physical_attempts = 1
        custody.state["synthetic_inspection_sha256"] = case["source_inventory_sha256"]
    if is_qwen4_profile:
        custody.state["planner_smoke_profile"] = QWEN4_PLANNER_SCHEMA_PROFILE
    if specialist_role is not None:
        custody.state["observation_role"] = custody.ledger.specialist_role
    custody.state.update(
        {
            "planner_smoke_case_id": case["case_id"],
            "planner_smoke_request_sha256": case["request_sha256"],
            "planner_entrypoint": (
                None if specialist_role else "wellplot.agent.code_mode.planner.SemanticPlanner.plan"
            ),
            "planner_result_status": "NOT_REACHED",
            "planner_result_schema_valid": False,
            "numeric_sample_apis_invoked": context["numeric_sample_apis_invoked"],
            "source_sha256_before": context["source_sha256_before"],
            "source_sha256_after_inspection": context["source_sha256_after_inspection"],
            "source_revision_before": context["source_revision_before"],
            "source_revision_after_inspection": context["source_revision_after_inspection"],
            "source_channel_count": context["source_channel_count"],
            "downstream_stage_calls": {
                "report_worker": 0,
                "section_worker": 0,
                "reconciliation": 0,
                "execution": 0,
                "persistence": 0,
                "render": 0,
                "preview": 0,
            },
        }
    )
    _atomic_json(paths.state, custody.state)
    custody.bind_binding_smoke_observability(adapter)
    for event in trace_events:
        custody.record_planner_observability(event)

    if authorization.planner_smoke_mode in REASONING_MODE_SMOKE_IDS:
        adapter.set_reasoning_mode_condition(case)

    result, execution_error, cleanup_error = asyncio.run(
        _run_planner_only_and_close(
            adapter,
            request=case["request"],
            document_summary=context["document_summary"],
            source_summary=context["source_summary"],
            h1_case=case.get("h1_case"),
            specialist_role=specialist_role,
            planner_smoke_profile=authorization.planner_smoke_profile,
            trace_callback=on_trace,
        )
    )
    reliability = _planner_output_reliability(trace_events, custody.ledger)
    custody.state.update(reliability)
    if is_h1 or is_qwen4_profile:
        custody.state["client_closed"] = cleanup_error is None
    _atomic_json(paths.state, custody.state)
    if cleanup_error is not None:
        custody.record_unexpected_host_exception(
            cleanup_error,
            last_completed_stage="CLIENT_CLOSE",
            event_name="PLANNER_SMOKE_CLEANUP_EXCEPTION",
        )
    wire_event_name = (
        "RESPONSE_AGENT_GENERATION_PASS"
        if specialist_role == "response_agent"
        else "PLANNER_GENERATION_PASS"
    )
    wire_capture = next(
        (event for event in trace_events if event.get("event") == wire_event_name),
        None,
    )
    if isinstance(
        execution_error,
        (_PlannerOnlyWireCaptured, _ResponseAgentOnlyCaptured, _H1ObservationComplete),
    ):
        execution_error = None
    if execution_error is not None:
        if (
            is_qwen4_profile
            and isinstance(execution_error, (D5CallCapExceeded, d4.CallCapExceeded))
            and reliability["first_pass_schema_valid"] is False
        ):
            initial_failure = next(
                (
                    event
                    for event in trace_events
                    if event.get("event") == "PLANNER_GENERATION_FAIL" and event.get("attempt") == 1
                ),
                {},
            )
            custody.state["primary_failure"] = {
                "stage": "INITIAL_PLANNER_RESPONSE",
                "category": initial_failure.get("category", "invalid_response"),
            }
            custody.state["protective_correction_block"] = {
                "status": "BLOCKED_BEFORE_PROVIDER",
                "exception_type": type(execution_error).__name__,
            }
            _atomic_json(paths.state, custody.state)
            custody.record_unexpected_host_exception(
                execution_error,
                last_completed_stage="PLANNER_CORRECTION_BLOCKED",
                event_name="PLANNER_CORRECTION_BLOCKED_BEFORE_PROVIDER",
            )
            terminal = custody.finish(
                "SMOKE_CONTRACT_FAIL",
                reason="initial_planner_response_invalid",
            )
            return {"status": "SMOKE_CONTRACT_FAIL", "terminal": terminal}
        custody.record_unexpected_host_exception(
            execution_error,
            last_completed_stage="PLANNER",
            event_name="PLANNER_SMOKE_EXCEPTION",
        )
        outcome = (
            "SMOKE_CONTRACT_FAIL"
            if isinstance(execution_error, ProviderRequestError)
            and execution_error.category is ProviderFailureCategory.INVALID_RESPONSE
            else "SMOKE_PROVIDER_INCONCLUSIVE"
            if isinstance(execution_error, ProviderRequestError)
            else "SMOKE_CONTRACT_FAIL"
        )
        terminal = custody.finish(outcome, reason=type(execution_error).__name__)
        return {"status": outcome, "terminal": terminal}
    if cleanup_error is not None:
        terminal = custody.finish("SMOKE_HARNESS_FAIL", reason="client_cleanup_failed")
        return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}

    from wellplot.agent.code_mode.planner import _PlannerWirePlan

    response_model = _PlannerWirePlan
    if specialist_role == "response_agent":
        response_model = d4.ResponseAgentObservation
    elif specialist_role is not None:
        response_model = _specialist_smoke_model(specialist_role)
    elif is_h1:
        response_model = (
            _S03ObservationResponse
            if authorization.planner_smoke_mode == REASONING_PLANNER_SMOKE_MODE
            else _h1_contract(_OBSERVATION_SMOKE_PROFILES[authorization.planner_smoke_mode][2])[4]
        )
    wire_response = None if wire_capture is None else wire_capture.get("validated_response")
    if (
        result is not None
        or not isinstance(wire_response, Mapping)
        or wire_capture.get("response_schema") != response_model.__name__
    ):
        terminal = custody.finish("SMOKE_CONTRACT_FAIL", reason="planner_wire_capture_invalid")
        return {"status": "SMOKE_CONTRACT_FAIL", "terminal": terminal}
    try:
        response_model.model_validate(wire_response)
    except Exception:
        terminal = custody.finish("SMOKE_CONTRACT_FAIL", reason="planner_wire_schema_invalid")
        return {"status": "SMOKE_CONTRACT_FAIL", "terminal": terminal}
    if is_qwen4_profile:
        report_task = wire_response.get("report_task")
        if isinstance(report_task, Mapping):
            custody.state["planner_report_representation"] = (
                "compiled_obligations"
                if report_task.get("delegation") == "compiled_obligations"
                else "explicit_operations"
                if report_task.get("operations")
                else "not_applicable"
            )
        else:
            custody.state["planner_report_representation"] = "not_applicable"
    downstream_roles = dict(custody.ledger.calls_by_role)
    if specialist_role is not None:
        generation_role = (
            "response_agent" if specialist_role == "response_agent" else specialist_role + "_worker"
        )
        downstream_roles.pop(generation_role, None)
    downstream_events = _planner_smoke_downstream_events(trace_events, downstream_roles)
    source_sha_after = source_revision_after = None
    if context.get("source_path") is not None:
        from wellplot.file_revision import file_revision_token

        source_path = context["source_path"]
        source_sha_after = _sha256_file(source_path)
        source_revision_after = file_revision_token(source_path)
    worktree_unchanged = _git_porcelain_raw(repo_root) == authorization.expected_worktree_porcelain
    source_unchanged = context.get("source_path") is None or (
        source_sha_after == context["source_sha256_before"]
        and source_revision_after == context["source_revision_before"]
    )
    custody.record_planner_observability(
        {
            "event": "PLANNER_RESULT_CAPTURED",
            "response_schema": response_model.__name__,
            "schema_valid": True,
            "validated_response": wire_response,
        }
    )
    custody.state.update(
        {
            "planner_result_status": "SCHEMA_VALIDATED_WIRE_CAPTURED",
            "planner_result_schema_valid": True,
            "source_sha256_after_planner": source_sha_after,
            "source_revision_after_planner": source_revision_after,
            "worktree_allowlist_unchanged": worktree_unchanged,
            "downstream_stage_events": downstream_events,
            "downstream_stage_calls": {
                "report_worker": downstream_roles.get("report_worker", 0),
                "section_worker": downstream_roles.get("section_worker", 0),
                "reconciliation": 0,
                "execution": 0,
                "persistence": 0,
                "render": 0,
                "preview": 0,
            },
        }
    )
    _atomic_json(paths.state, custody.state)
    if (
        not worktree_unchanged
        or not source_unchanged
        or downstream_events
        or (
            (is_h1 or is_qwen4_profile)
            and (
                custody.ledger.logical_calls != 1
                or custody.ledger.physical_attempts != 1
                or (is_h1 and _sha256_json(case["h1_case"]) != case["source_inventory_sha256"])
            )
        )
    ):
        terminal = custody.finish("SMOKE_CONTRACT_FAIL", reason="planner_smoke_boundary_failed")
        return {"status": "SMOKE_CONTRACT_FAIL", "terminal": terminal}
    terminal = custody.finish("SMOKE_PASS")
    return {
        "status": "SMOKE_PASS",
        "terminal": terminal,
        "readiness": readiness.projection.as_dict(),
    }


def execute_live_schema_behavior_probe(
    *,
    repo_root: Path,
    authorization: D5Authorization,
    artifact_root: Path,
    endpoint_get: Callable[[str, str], object] = _credential_bearing_json_get,
    api_key_loader: Callable[[], str] | None = None,
) -> dict[str, Any]:
    """Probe isolated synthetic schemas through the canonical live adapter."""
    if artifact_root.resolve() != _authorized_artifact_root(repo_root, authorization):
        raise D5StaticPreflightError("artifact root is not authorized")
    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    if authorization.project_config_fingerprint_sha256 != project_config.fingerprint_sha256:
        raise D5StaticPreflightError("project configuration fingerprint mismatch")
    paths = EvidencePaths(artifact_root, authorization.campaign_id)
    static = _default_schema_probe_static_checks(repo_root, authorization, paths)

    def build_provider(token: str) -> object:
        return create_live_adapter(
            repo_root=repo_root,
            artifact_root=artifact_root,
            api_key=token,
            project_config=project_config,
            request_options=authorization.thinking_control_options,
            require_thinking_control=True,
            max_retries_override=0,
        )

    try:
        readiness = prepare_readiness(
            authorization=authorization,
            project_config=project_config,
            api_key_loader=api_key_loader or (lambda: d4.load_d4_api_key(repo_root)),
            endpoint_get=endpoint_get,
            static_preflight=static,
            provider_factory=build_provider,
        )
    except D5ReadinessError as error:
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=error.endpoint_calls,
            reason=error.reason,
            smoke_kind=SMOKE_SCHEMA_PROBE_KIND,
        )
        terminal = custody.finish("SMOKE_NOT_READY", reason=error.reason)
        return {"status": "SMOKE_NOT_READY", "terminal": terminal}

    adapter = readiness.adapter
    if not isinstance(adapter, _ObservedLiveAdapter):
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=len(readiness.endpoint_calls),
            reason="canonical_adapter_unavailable",
            smoke_kind=SMOKE_SCHEMA_PROBE_KIND,
        )
        terminal = custody.finish("SMOKE_HARNESS_FAIL", reason="canonical_adapter_unavailable")
        return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}

    custody = D5SmokeCustody.start(
        paths,
        authorization=authorization,
        static_preflight=static,
        readiness=readiness.projection,
        endpoint_calls=len(readiness.endpoint_calls),
        smoke_kind=SMOKE_SCHEMA_PROBE_KIND,
    )
    custody.record_readiness(readiness.projection)
    adapter.bind_model_io(custody.record_model_io)
    adapter.bind_physical_attempt(custody.record_attempt)
    adapter.bind_planner_diagnostic(custody.record_planner_wire_diagnostic)
    adapter.set_active_turn(SMOKE_SCHEMA_PROBE_TURN_ID)

    delegate = adapter.inner.session.session.compiler.dependencies.planner.backend.delegate
    observer = adapter.observer
    observations: list[dict[str, Any]] = []
    terminal_outcome = "SMOKE_PASS"
    terminal_reason = "all_schema_features_classified"

    async def generate_one(
        probe: SchemaBehaviorProbe,
        *,
        response_model: type[BaseModel],
        purpose: str,
    ) -> tuple[int | None, str | None]:
        logical_index = custody.ledger.reserve()
        if logical_index > SCHEMA_PROBE_MAX_LOGICAL_CALLS:
            raise D5CallCapExceeded("schema probe call ceiling exceeded")
        custody.state["logical_generation_calls"] = custody.ledger.logical_calls
        custody.state["logical_calls_by_role"] = dict(custody.ledger.calls_by_role)
        _atomic_json(paths.state, custody.state)
        _append_jsonl(
            paths.journal,
            {
                "event": "logical_call_started",
                "mode": SMOKE_SCHEMA_PROBE_KIND,
                "campaign_id": paths.campaign_id,
                "authorization_id": authorization.authorization_id,
                "logical_call_index": logical_index,
                "generation_role": "schema_probe",
                "generation_purpose": purpose,
                "provider": authorization.provider,
                "model": authorization.model,
            },
        )
        observer.last_response = None
        observer.logical_call_started(
            {
                "index": logical_index,
                "generation_role": "schema_probe",
                "model": getattr(delegate, "model", authorization.model),
                "generation_purpose": purpose,
            }
        )
        request = StructuredGenerationRequest(
            system_prompt=(
                "You return one JSON object that matches the supplied schema. "
                "Do not explain or add fields."
            ),
            user_prompt=_schema_probe_prompt(probe.prompt_value),
            timeout_seconds=20.0,
            temperature=0.0,
            max_output_tokens=128,
        )
        try:
            await delegate.generate_structured(request, response_model=response_model)
            outcome = "success"
            failure_category = None
        except Exception as error:
            outcome = "failure"
            failure_category = (
                error.category.value
                if isinstance(error, ProviderRequestError)
                else type(error).__name__
            )

        response = observer.last_response or {}
        observer.logical_call_completed(
            {
                "index": logical_index,
                "generation_role": "schema_probe",
                "model": getattr(delegate, "model", authorization.model),
                "generation_purpose": purpose,
                "outcome": outcome,
                "failure_category": failure_category,
            }
        )
        _append_jsonl(
            paths.journal,
            {
                "event": "logical_call_completed",
                "mode": SMOKE_SCHEMA_PROBE_KIND,
                "campaign_id": paths.campaign_id,
                "authorization_id": authorization.authorization_id,
                "logical_call_index": logical_index,
                "generation_role": "schema_probe",
                "generation_purpose": purpose,
                "outcome": outcome,
                "failure_category": failure_category,
            },
        )
        return response.get("http_status"), failure_category

    async def run_matrix() -> None:
        nonlocal terminal_outcome, terminal_reason
        try:
            for probe in _schema_behavior_probes():
                constrained_status, constrained_error = await generate_one(
                    probe,
                    response_model=probe.constrained_model,
                    purpose=f"{probe.feature}:constrained",
                )
                constrained_content = (observer.last_response or {}).get("assistant_content")
                if constrained_status is None or (
                    constrained_status != 200 and constrained_status not in {400, 422}
                ):
                    observations.append(
                        {
                            "feature": probe.feature,
                            "classification": "INCONCLUSIVE_MODEL_BEHAVIOR",
                            "constrained_http_status": constrained_status,
                            "constrained_generation_error": constrained_error,
                            "control_status": "NOT_RUN_CONSTRAINED_CALL_FAILED",
                            "requested_invalid_output_sha256": _sha256_json(
                                dict(probe.prompt_value)
                            ),
                            "constrained_schema_valid": None,
                            "constrained_pydantic_valid": None,
                            "control_matches_request": False,
                            "control_schema_valid": None,
                            "control_pydantic_valid": None,
                            "local_validation_errors": [],
                        }
                    )
                    custody.state["schema_probe_results"] = observations
                    _atomic_json(paths.state, custody.state)
                    terminal_outcome = "SMOKE_PROVIDER_INCONCLUSIVE"
                    terminal_reason = "constrained_call_failed"
                    break
                if constrained_status in {400, 422}:
                    observation = _classify_schema_probe_pair(
                        probe,
                        constrained_content=constrained_content,
                        constrained_http_status=constrained_status,
                        control_content=None,
                        control_http_status=None,
                    )
                    observations.append(
                        {
                            "feature": probe.feature,
                            "classification": observation.classification,
                            "constrained_http_status": constrained_status,
                            "constrained_generation_error": constrained_error,
                            "control_status": "NOT_RUN_SCHEMA_REJECTED",
                            "requested_invalid_output_sha256": _sha256_json(
                                dict(probe.prompt_value)
                            ),
                            "constrained_schema_valid": None,
                            "constrained_pydantic_valid": None,
                            "control_matches_request": False,
                            "control_schema_valid": None,
                            "control_pydantic_valid": None,
                            "local_validation_errors": [],
                        }
                    )
                    custody.state["schema_probe_results"] = observations
                    _atomic_json(paths.state, custody.state)
                    continue

                control_status, control_error = await generate_one(
                    probe,
                    response_model=probe.control_model,
                    purpose=f"{probe.feature}:control",
                )
                control_content = (observer.last_response or {}).get("assistant_content")
                observation = _classify_schema_probe_pair(
                    probe,
                    constrained_content=constrained_content,
                    constrained_http_status=constrained_status,
                    control_content=control_content,
                    control_http_status=control_status,
                )
                observations.append(
                    {
                        "feature": probe.feature,
                        "classification": observation.classification,
                        "constrained_http_status": constrained_status,
                        "control_http_status": control_status,
                        "constrained_generation_error": constrained_error,
                        "control_generation_error": control_error,
                        "requested_invalid_output_sha256": _sha256_json(dict(probe.prompt_value)),
                        "constrained_matches_request": observation.constrained_matches_request,
                        "constrained_schema_valid": observation.constrained_schema_valid,
                        "constrained_pydantic_valid": observation.constrained_pydantic_valid,
                        "control_matches_request": observation.control_matches_request,
                        "control_schema_valid": observation.control_schema_valid,
                        "control_pydantic_valid": observation.control_pydantic_valid,
                        "local_validation_errors": list(observation.constrained_validation_errors),
                    }
                )
                custody.state["schema_probe_results"] = observations
                _atomic_json(paths.state, custody.state)
                if control_error is not None and control_status not in {400, 422}:
                    terminal_outcome = "SMOKE_PROVIDER_INCONCLUSIVE"
                    terminal_reason = "control_call_failed"
                    break
        except Exception as error:
            terminal_outcome = "SMOKE_HARNESS_FAIL"
            terminal_reason = f"schema_probe_harness_failed:{type(error).__name__}"
        finally:
            try:
                await _close_binding_smoke_adapter(adapter)
            except Exception as error:
                terminal_outcome = "SMOKE_HARNESS_FAIL"
                terminal_reason = f"adapter_close_failed:{type(error).__name__}"

    asyncio.run(run_matrix())
    terminal = custody.finish(terminal_outcome, reason=terminal_reason)
    return {
        "status": terminal_outcome,
        "schema_probe_results": observations,
        "terminal": terminal,
    }


def execute_live_binding_smoke(
    *,
    repo_root: Path,
    authorization: D5Authorization,
    artifact_root: Path,
    logfile_path: Path,
    request: str = SMOKE_BINDING_REQUEST,
    endpoint_get: Callable[[str, str], object] = _credential_bearing_json_get,
    api_key_loader: Callable[[], str] | None = None,
    static_checker: Callable[[Path, D5Authorization, EvidencePaths], dict[str, Any]] | None = None,
    provider_factory: Callable[..., object] | None = None,
) -> dict[str, Any]:
    """Run the fixed engineering binding request through the canonical compile facade."""
    if artifact_root.resolve() != _authorized_artifact_root(repo_root, authorization):
        raise D5StaticPreflightError("artifact root is not authorized")
    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    if authorization.project_config_fingerprint_sha256 != project_config.fingerprint_sha256:
        raise D5StaticPreflightError("project configuration fingerprint mismatch")
    paths = EvidencePaths(artifact_root, authorization.campaign_id)
    static = (static_checker or _default_smoke_static_checks)(repo_root, authorization, paths)
    if static.get("status") != "PASS":
        raise D5StaticPreflightError("smoke static preflight failed")
    if authorization.section_action_capture_mode != "off":
        _validate_section_capture_location(repo_root, paths.root)
        _prepare_private_campaign_root(paths.root)
    ensure_fresh_namespace(paths)

    input_custody = D5SmokeCustody(paths, authorization, state={})
    input_custody.record_binding_request(request)
    try:
        compilation = compile_request_contract(request)
    except Exception as error:
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=0,
            reason="request_compilation_exception",
            binding_input_preflighted=True,
            smoke_kind=SMOKE_BINDING_KIND,
        )
        custody.record_unexpected_host_exception(
            error,
            last_completed_stage="REQUEST_COMPILATION_ENTER",
        )
        custody.finish("SMOKE_HARNESS_FAIL", reason="unexpected_host_exception")
        raise
    input_custody.record_binding_request_compilation(compilation)
    contract_issue = _binding_smoke_contract_issue(request, compilation)
    if contract_issue is not None:
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=0,
            reason=contract_issue,
            binding_input_preflighted=True,
            smoke_kind=SMOKE_BINDING_KIND,
        )
        terminal = custody.finish("SMOKE_CONTRACT_FAIL", reason=contract_issue)
        return {"status": "SMOKE_CONTRACT_FAIL", "terminal": terminal}

    try:
        resolved_logfile = logfile_path.resolve()
        resolved_logfile.relative_to(repo_root.resolve())
        from wellplot.agent.direct_notebook import _load_document_context

        document_context = _load_document_context(resolved_logfile, root=repo_root)
        asset_identities = _binding_smoke_asset_identities(document_context, repo_root)
    except Exception as error:
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=0,
            reason="binding_smoke_input_unavailable",
            binding_input_preflighted=True,
            smoke_kind=SMOKE_BINDING_KIND,
        )
        custody.record_unexpected_host_exception(
            error,
            last_completed_stage="REQUEST_COMPILATION_PASS",
        )
        custody.finish("SMOKE_HARNESS_FAIL", reason="binding_smoke_input_unavailable")
        raise

    trace_events: list[Mapping[str, Any]] = []
    section_action_events: list[Mapping[str, Any]] = []
    compile_results: list[Any] = []
    custody_ref: dict[str, D5SmokeCustody] = {}
    last_completed_stage = "READINESS"

    def on_trace(event: Mapping[str, Any]) -> None:
        nonlocal last_completed_stage
        trace_events.append(dict(event))
        name = str(event.get("event", ""))
        if name.endswith("_PASS") or name.endswith("_COMPLETED"):
            last_completed_stage = name
        active_custody = custody_ref.get("custody")
        if active_custody is not None:
            active_custody.record_planner_observability(event)

    def on_compile_result(result: CodeModeCompileResult) -> None:
        compile_results.append(result)
        active_custody = custody_ref.get("custody")
        if active_custody is not None:
            active_custody.record_compile_result(result)

    def on_section_action(event: Mapping[str, object]) -> None:
        active_custody = custody_ref.get("custody")
        if authorization.section_action_capture_mode == "off":
            section_action_events.append(dict(event))
        elif active_custody is None:
            raise D5HarnessError("section action custody is not active")
        if active_custody is not None:
            active_custody.record_section_action(event)

    load_key = api_key_loader or (lambda: d4.load_d4_api_key(repo_root))

    def build_provider(token: str) -> object:
        if provider_factory is not None:
            extra = (
                {"section_action_capture_mode": authorization.section_action_capture_mode}
                if authorization.section_action_capture_mode != "off"
                else {}
            )
            return provider_factory(
                repo_root,
                artifact_root,
                token,
                trace_callback=on_trace,
                compile_result_callback=on_compile_result,
                section_action_callback=on_section_action,
                **extra,
            )
        return create_live_adapter(
            repo_root=repo_root,
            artifact_root=artifact_root,
            api_key=token,
            project_config=project_config,
            request_options=authorization.thinking_control_options,
            require_thinking_control=True,
            trace_callback=on_trace,
            compile_result_callback=on_compile_result,
            section_action_callback=on_section_action,
            section_action_capture_mode=authorization.section_action_capture_mode,
        )

    try:
        readiness = prepare_readiness(
            authorization=authorization,
            project_config=project_config,
            api_key_loader=load_key,
            endpoint_get=endpoint_get,
            static_preflight=static,
            provider_factory=build_provider,
        )
    except D5ReadinessError as error:
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=error.endpoint_calls,
            reason=error.reason,
            binding_input_preflighted=True,
            smoke_kind=SMOKE_BINDING_KIND,
        )
        terminal = custody.finish("SMOKE_NOT_READY", reason=error.reason)
        return {
            "status": "SMOKE_NOT_READY",
            "terminal": terminal,
            "readiness": _readiness_failure_result(error),
            "provider_calls": 0,
            "model_calls": 0,
        }

    adapter = readiness.adapter
    if not isinstance(adapter, _ObservedLiveAdapter):
        custody = D5SmokeCustody.pre_smoke_failure(
            paths,
            authorization=authorization,
            static_preflight=static,
            endpoint_calls=len(readiness.endpoint_calls),
            reason="canonical_adapter_unavailable",
            binding_input_preflighted=True,
            smoke_kind=SMOKE_BINDING_KIND,
        )
        terminal = custody.finish("SMOKE_HARNESS_FAIL", reason="canonical_adapter_unavailable")
        return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}

    if authorization.section_action_capture_mode != "off":
        try:
            dependencies = adapter.inner.session.session.compiler.dependencies
            configured_mode = dependencies.section_compiler.action_capture_mode
            correlation_enabled = dependencies.planner.backend.capture_logical_identity
        except AttributeError:
            configured_mode = None
            correlation_enabled = False
        if configured_mode != authorization.section_action_capture_mode or not correlation_enabled:
            custody = D5SmokeCustody.pre_smoke_failure(
                paths,
                authorization=authorization,
                static_preflight=static,
                endpoint_calls=len(readiness.endpoint_calls),
                reason="section_action_capture_unavailable",
                binding_input_preflighted=True,
                smoke_kind=SMOKE_BINDING_KIND,
            )
            terminal = custody.finish(
                "SMOKE_NOT_READY", reason="section_action_capture_unavailable"
            )
            return {"status": "SMOKE_NOT_READY", "terminal": terminal}

    custody = D5SmokeCustody.start(
        paths,
        authorization=authorization,
        static_preflight=static,
        readiness=readiness.projection,
        endpoint_calls=len(readiness.endpoint_calls),
        smoke_kind=SMOKE_BINDING_KIND,
        source_asset_identities=asset_identities,
        binding_input_preflighted=True,
    )
    custody_ref["custody"] = custody
    custody.bind_binding_smoke_observability(adapter)
    for event in trace_events:
        custody.record_planner_observability(event)
    for result in compile_results:
        custody.record_compile_result(result)
    for event in section_action_events:
        custody.record_section_action(event)

    try:
        result, execution_error, cleanup_error = asyncio.run(
            _run_binding_smoke_and_close(
                adapter,
                request=request,
                document=document_context.document,
                sources=document_context.source_candidates,
            )
        )
    except BaseException as error:
        execution_error = error
        cleanup_error = None
        result = None

    if cleanup_error is not None:
        custody.record_unexpected_host_exception(
            cleanup_error,
            last_completed_stage="CLIENT_CLOSE",
            event_name="BINDING_SMOKE_CLEANUP_EXCEPTION",
        )

    if isinstance(execution_error, asyncio.CancelledError):
        raise execution_error
    if isinstance(execution_error, D5CallCapExceeded):
        terminal = custody.finish("SMOKE_CONTRACT_FAIL", reason="binding_call_cap_exceeded")
        return {"status": "SMOKE_CONTRACT_FAIL", "terminal": terminal}
    if execution_error is not None:
        custody.record_unexpected_host_exception(
            execution_error,
            last_completed_stage=last_completed_stage,
        )
        custody.finish("SMOKE_HARNESS_FAIL", reason="unexpected_host_exception")
        raise execution_error

    if not compile_results:
        terminal = custody.finish("SMOKE_HARNESS_FAIL", reason="compile_result_not_observed")
        return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}
    compile_result = compile_results[-1]
    if not result.success or not compile_result.success:
        if any(item.code == "worker_evidence_integrity_failure" for item in result.diagnostics):
            terminal = custody.finish(
                "SMOKE_HARNESS_FAIL", reason="section_action_evidence_integrity"
            )
            return {"status": "SMOKE_HARNESS_FAIL", "terminal": terminal}
        provider_failure = any(item.stage == "provider" for item in result.diagnostics)
        outcome = "SMOKE_PROVIDER_INCONCLUSIVE" if provider_failure else "SMOKE_CONTRACT_FAIL"
        reason = "provider_compile_failure" if provider_failure else "canonical_compile_rejected"
        terminal = custody.finish(outcome, reason=reason)
        return {"status": outcome, "terminal": terminal}
    section_workers = [worker for worker in result.workers if worker.kind == "section"]
    successful_lowering = bool(section_workers) and all(
        worker.success and worker.stage_evidence.semantic_lowering == "PASS"
        for worker in section_workers
    )
    if not successful_lowering or any(worker.kind == "report" for worker in result.workers):
        terminal = custody.finish("SMOKE_CONTRACT_FAIL", reason="binding_compile_stage_missing")
        return {"status": "SMOKE_CONTRACT_FAIL", "terminal": terminal}
    terminal = custody.finish("SMOKE_PASS")
    return {
        "status": "SMOKE_PASS",
        "terminal": terminal,
        "readiness": readiness.projection.as_dict(),
    }


def _turn_hash(value: object) -> str | None:
    """Hash allowed artifact values while excluding their filesystem paths."""
    if isinstance(value, Mapping):
        for key in ("ending_artifact_path", "after_path", "artifact_path", "render_path"):
            digest = _safe_hash(value.get(key))
            if digest:
                return digest
    return None


def _bounded_turn_row(
    case: Mapping[str, Any],
    expected: Mapping[str, Any],
    actual: Mapping[str, Any],
    grade: Mapping[str, Any],
    *,
    execution_index: int,
    call_count: int,
    physical_attempt_count: int,
    provider: str = EXPECTED_PROVIDER,
    model: str = EXPECTED_MODEL,
    observed_failure: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """Project one D4 actual/grade pair into redacted D5 evidence."""
    projected_actual = dict(actual)
    projected_actual.setdefault(
        "correction_preservation",
        _derive_correction_preservation(actual, expected),
    )
    projected_actual["contract_or_input_failure"] = _derive_contract_or_input_failure(actual)
    verifier = grade.get("verifier_requirements", [])
    status = str(grade.get("status"))
    outcome = "PASS" if status == "PASS" else "INCONCLUSIVE" if status == "INCONCLUSIVE" else "FAIL"
    first_divergence = _first_divergence(projected_actual, grade, observed_failure)
    failure_category = (
        observed_failure[1]
        if observed_failure is not None
        else classify_grade_failure(projected_actual, grade)
    )
    scientific_terminal = _turn_scientific_terminal(
        grade=grade,
        actual=projected_actual,
        observed_failure=observed_failure,
        first_divergence=first_divergence,
        failure_category=failure_category,
    )
    return {
        "experiment_version": D5_EXPERIMENT_VERSION,
        "case_id": case.get("case_id"),
        "turn_id": case["turn_id"],
        "execution_index": execution_index,
        "request_sha256": case.get("request_sha256"),
        "result_status": grade.get("status"),
        "outcome": outcome,
        "grader_status": grade.get("status"),
        "diagnostics": list(grade.get("errors", [])),
        "verifier_requirements": verifier,
        "starting_artifact_sha256": _safe_hash(projected_actual.get("starting_artifact_path")),
        "ending_artifact_sha256": _safe_hash(projected_actual.get("ending_artifact_path")),
        "render_sha256": _safe_hash(projected_actual.get("render_path")),
        "persisted": projected_actual.get("persisted") is True,
        "rendered": projected_actual.get("rendered") is True,
        "worker_status": projected_actual.get("worker_status", "NOT_ESTABLISHED"),
        "worker_diagnostic_code": projected_actual.get("worker_diagnostic_code"),
        "normalization_status": projected_actual.get("normalization_status", "NOT_ESTABLISHED"),
        "worker_obligation_status": projected_actual.get(
            "worker_obligation_status", "NOT_ESTABLISHED"
        ),
        "lowering_status": projected_actual.get("lowering_status", "NOT_ESTABLISHED"),
        "reconciliation_status": projected_actual.get("reconciliation_status"),
        "apply_status": projected_actual.get("apply_status"),
        "failure_owner": projected_actual.get("failure_owner"),
        "intent_applied": projected_actual.get("intent_applied") is True,
        "worker_stage_evidence": projected_actual.get("worker_stage_evidence", []),
        "host_stage_evidence": projected_actual.get("host_stage_evidence", {}),
        "logical_generation_calls": call_count,
        "physical_attempts": physical_attempt_count,
        "logical_calls_by_role": dict(projected_actual.get("logical_calls_by_role", {})),
        "logical_calls_by_compilation": dict(
            projected_actual.get("logical_calls_by_compilation", {})
        ),
        "publication_count": projected_actual.get("publication_count"),
        "notebook_run_invocations": projected_actual.get("notebook_run_invocations"),
        "notebook_continuation_invocations": projected_actual.get(
            "notebook_continuation_invocations"
        ),
        "cbl_clarification_evidence": projected_actual.get("cbl_clarification_evidence"),
        "provider": provider,
        "model": model,
        "first_divergence": first_divergence,
        "scientific_terminal": scientific_terminal,
        "failure_category": failure_category,
        "evidence_dimensions": _dimension_evidence(
            case=case,
            expected=expected,
            actual=projected_actual,
            grade=grade,
            first_divergence=first_divergence,
            observed_failure=observed_failure,
        ),
        "correction_preservation": _correction_preservation_evidence(projected_actual),
        "contract_or_input_failure": projected_actual["contract_or_input_failure"],
    }


def _bounded_planner_observation_row(
    case: Mapping[str, Any],
    actual: Mapping[str, Any],
    *,
    execution_index: int,
    call_count: int,
    physical_attempt_count: int,
    provider: str,
    model: str,
) -> dict[str, Any]:
    """Record planner observations without assigning semantic correctness."""
    observation_status = str(actual.get("observation_status", "PLANNER_FAILURE"))
    schema_valid = actual.get("schema_valid")
    if observation_status == "REQUEST_COMPILATION_REJECTION":
        first_divergence = "NONE"
    elif observation_status in {"PROVIDER_FAILURE", "MODEL_STRUCTURAL_FAILURE"}:
        first_divergence = "PROVIDER_OR_STRUCTURED"
    elif observation_status == "PLANNER_FAILURE":
        first_divergence = "PLANNER_STRUCTURAL"
    else:
        first_divergence = "NONE" if schema_valid else "PLANNER_STRUCTURAL"
    source_identity = actual.get("source_asset_identity")
    if not isinstance(source_identity, Mapping):
        source_identity = {}
    is_h1 = any(case["turn_id"] in _h1_contract(p)[2] for p in OBSERVATION_POPULATIONS)
    return {
        "experiment_version": D5_EXPERIMENT_VERSION,
        "case_id": case["turn_id"] if is_h1 else case["case_id"],
        "turn_id": case["turn_id"],
        "execution_index": execution_index,
        "request_sha256": (
            hashlib.sha256(case["request"].encode()).hexdigest()
            if is_h1
            else case["request_sha256"]
        ),
        "source_key": None if is_h1 else case["source_key"],
        "source_path": None if is_h1 else case["source_path"],
        "source_format": None if is_h1 else case["source_format"],
        "source_sha256": None if is_h1 else case["source_sha256"],
        **({"compiler_status": case["compiler_status"]} if is_h1 else {}),
        **(
            {
                "pair_id": case["pair_id"],
                "condition": case["condition"],
                "pair_order": case["pair_order"],
                "generation_role": REASONING_MODE_ROLE_BY_TURN[case["turn_id"]],
            }
            if case.get("turn_id") in REASONING_MODE_ROLE_BY_TURN
            else {}
        ),
        "source_asset_identity": dict(source_identity),
        "benchmark_class": case.get("benchmark_class"),
        "benchmark_exposure": case.get("benchmark_exposure"),
        "diagnostic_case": case.get("diagnostic_case") is True,
        "observation_status": observation_status,
        "schema_valid": schema_valid,
        **(
            {"generation_role": "response_agent", "response": actual["response"]}
            if actual.get("generation_role") == "response_agent"
            and isinstance(actual.get("response"), str)
            else {}
        ),
        "semantic_status": "NOT_ESTABLISHED",
        "host_resolution_status": "NOT_REACHED",
        "authoring_status": "NOT_REACHED",
        "correction_usage": {
            "initial_generation": (
                0 if observation_status == "REQUEST_COMPILATION_REJECTION" else 1
            ),
            "native_correction": (
                0
                if observation_status == "REQUEST_COMPILATION_REJECTION"
                else max(call_count - 1, 0)
            ),
        },
        "failure_category": actual.get("failure_category"),
        "request_compilation_code": actual.get("request_compilation_code"),
        "provider_response_reason": actual.get("provider_response_reason"),
        "first_divergence": first_divergence,
        "evidence_dimensions": {
            "provider_structured": (
                "NOT_REACHED"
                if observation_status == "REQUEST_COMPILATION_REJECTION"
                else (
                    "FAIL"
                    if observation_status in {"PROVIDER_FAILURE", "MODEL_STRUCTURAL_FAILURE"}
                    else "PASS"
                )
            ),
            "planner_structural": (
                "NOT_REACHED"
                if observation_status == "REQUEST_COMPILATION_REJECTION"
                else "PASS"
                if schema_valid is True
                else "FAIL"
            ),
            "semantic": "NOT_ESTABLISHED",
            "target_grounding": "NOT_ESTABLISHED",
            "source_channel_grounding": "NOT_ESTABLISHED",
            "capability": "NOT_ESTABLISHED",
            "correction_preservation": "NOT_ESTABLISHED",
            "safe_negative": "NOT_APPLICABLE",
            "mutation": "NOT_REACHED",
            "persistence_reload_render": "NOT_REACHED",
            "deterministic_grading": "NOT_APPLICABLE",
        },
        "numeric_sample_apis_invoked": actual.get("numeric_sample_apis_invoked") is True,
        "source_channel_count": actual.get("source_channel_count"),
        "logical_generation_calls": call_count,
        "physical_attempts": physical_attempt_count,
        "provider": provider,
        "model": model,
    }


_INFRASTRUCTURE_GRADE_ERRORS = frozenset(
    {
        "persistence_not_proven",
        "render_not_proven",
        "cbl_persistence_not_proven",
        "cbl_render_not_proven",
        "cbl_rendered_wrong_artifact",
    }
)
_HOST_FAILURE_CATEGORIES = frozenset(
    {
        "HOST_NORMALIZATION",
        "HOST_SEMANTIC_APPLICATION",
        "HOST_EXECUTION",
        "PERSISTENCE",
        "RENDER",
    }
)


def classify_grade_failure(actual: Mapping[str, Any], grade: Mapping[str, Any]) -> str | None:
    """Classify the earliest observed host boundary before persistence grading."""
    if _is_correction_scope_violation(actual):
        return None
    if actual.get("observed_safe_rejection") is True and grade.get("status") == "PASS":
        return None
    if actual.get("normalization_status") == "FAIL":
        return "HOST_NORMALIZATION"
    if actual.get("lowering_status") == "FAIL":
        return "HOST_SEMANTIC_APPLICATION"
    apply_status = str(actual.get("apply_status", ""))
    if apply_status in {"compile_failed", "reconciliation_blocked", "validation_failed"}:
        return "HOST_SEMANTIC_APPLICATION"
    if apply_status in {"post_lowering_obligation_failed", "execution_failed"}:
        return "HOST_EXECUTION"
    errors = {str(error) for error in grade.get("errors", [])}
    if not errors.intersection(_INFRASTRUCTURE_GRADE_ERRORS):
        return None
    host_stage_evidence = actual.get("host_stage_evidence")
    if isinstance(host_stage_evidence, Mapping) and host_stage_evidence:
        if actual.get("persisted") is True and actual.get("rendered") is False:
            return "RENDER"
        if actual.get("persisted") is False:
            return "PERSISTENCE"
    if actual.get("apply_status") in {
        "rejected",
        "compile_failed",
        "reconciliation_blocked",
        "execution_failed",
    }:
        return None
    evidence = actual.get("execution_evidence")
    if isinstance(evidence, Mapping) and evidence.get("accepted") is True:
        return "PRODUCTION_OR_INFRASTRUCTURE"
    return None


_STRUCTURED_OUTPUT_FAILURE_CATEGORIES = frozenset(
    {"configuration", "provider_rejected", "invalid_response"}
)
_PROVIDER_RUNTIME_FAILURE_CATEGORIES = frozenset(
    {"transport", "timeout", "rate_limit", "authentication"}
)


def _classify_logical_call_failure(
    calls: Sequence[Mapping[str, Any]],
) -> tuple[str, str] | None:
    """Classify the latest unrecovered logical-call failure."""
    if not calls or calls[-1].get("outcome") in {"completed", "success"}:
        return None
    category = calls[-1].get("failure_category")
    if category in _STRUCTURED_OUTPUT_FAILURE_CATEGORIES:
        return "PROVIDER_BOUNDARY / STRUCTURED_OUTPUT", str(category)
    if category in _PROVIDER_RUNTIME_FAILURE_CATEGORIES:
        return "PROVIDER_OR_TRANSPORT_RUNTIME", str(category)
    return None


def _classify_exception(error: Exception) -> tuple[str, str]:
    """Map bounded post-STARTED failures without exposing exception text."""
    if isinstance(error, ProviderRequestError):
        if error.category is ProviderFailureCategory.INVALID_RESPONSE:
            return "INCONCLUSIVE", "PROVIDER_BOUNDARY / STRUCTURED_OUTPUT"
        return "INCONCLUSIVE", "PROVIDER_OR_TRANSPORT_RUNTIME"
    if isinstance(error, D5StructuredOutputRejected):
        return "INCONCLUSIVE", "PROVIDER_BOUNDARY / STRUCTURED_OUTPUT"
    if isinstance(error, (D5TransportFailure, TimeoutError, OSError)):
        return "INCONCLUSIVE", "TRANSPORT_RUNTIME"
    if isinstance(error, D5ProductionFailure):
        return "INCONCLUSIVE", "PRODUCTION_DEFECT"
    if isinstance(error, D5ProcessInterruption):
        return "INCONCLUSIVE", "PROCESS_INTERRUPTION"
    if isinstance(error, (D5CallCapExceeded, d4.CallCapExceeded)):
        return "INCONCLUSIVE", "CALL_CAP_EXCEEDED"
    if isinstance(error, D5HarnessError):
        return "INCONCLUSIVE", "EVIDENCE_INTEGRITY"
    return "INCONCLUSIVE", "EXECUTION_INTERNAL_ERROR"


def _first_divergence_for_exception(error: Exception) -> str:
    """Map a post-STARTED exception to the earliest bounded evidence layer."""
    if isinstance(
        error, (ProviderRequestError, D5StructuredOutputRejected, D5TransportFailure, TimeoutError)
    ):
        return "PROVIDER_OR_STRUCTURED"
    return "HARNESS"


def _first_divergence(
    actual: Mapping[str, Any],
    grade: Mapping[str, Any],
    observed_failure: tuple[str, str] | None,
) -> str:
    """Select the earliest evidence-supported turn divergence."""
    if observed_failure is not None:
        return "PROVIDER_OR_STRUCTURED"
    if _is_correction_scope_violation(actual):
        return "CORRECTION_PRESERVATION"
    if actual.get("observed_safe_rejection") is True and grade.get("status") == "PASS":
        return "NONE"
    declared = actual.get("first_divergence")
    if isinstance(declared, str) and declared in D5I_FIRST_DIVERGENCES:
        return declared
    if actual.get("harness_failure") is True:
        return "HARNESS"
    if actual.get("normalization_status") == "FAIL":
        return "HOST_EXECUTION"
    if actual.get("lowering_status") == "FAIL":
        return "HOST_EXECUTION"
    if str(actual.get("apply_status")) in {
        "compile_failed",
        "reconciliation_blocked",
        "validation_failed",
        "post_lowering_obligation_failed",
        "execution_failed",
    }:
        return "HOST_EXECUTION"
    errors = {str(error) for error in grade.get("errors", [])}
    if any(
        "canonical_change_outside" in error or "failure_bytes_changed" in error for error in errors
    ):
        return "CORRECTION_PRESERVATION"
    if any("persistence" in error or "render" in error for error in errors):
        return "PERSISTENCE_RELOAD_RENDER"
    if any("diagnostic" in error or "owner" in error or "mutation" in error for error in errors):
        return "HOST_EXECUTION"
    if any("capability" in error or "parent" in error for error in errors):
        return "CAPABILITY"
    if any("source" in error or "channel" in error for error in errors):
        return "SOURCE_CHANNEL_GROUNDING"
    if any("target" in error or "section" in error for error in errors):
        return "TARGET_GROUNDING"
    if any("schema" in error or "work_unit" in error for error in errors):
        return "PLANNER_STRUCTURAL"
    if errors:
        return "SEMANTIC"
    return "NONE"


def _is_correction_scope_violation(actual: Mapping[str, Any]) -> bool:
    """Recognize a bounded rejected correction without calling it host failure."""
    return (
        actual.get("worker_diagnostic_code") == "worker_correction_scope_violation"
        and actual.get("normalization_status") == "PASS"
        and actual.get("worker_obligation_status") == "FAIL"
        and actual.get("lowering_status") == "NOT_REACHED"
        and actual.get("apply_status") == "compile_failed"
    )


def _correction_preservation_evidence(actual: Mapping[str, Any]) -> dict[str, Any]:
    """Project only bounded H correction evidence when a correction occurred."""
    raw = actual.get("correction_preservation")
    if isinstance(raw, Mapping):
        allowed = {
            "status",
            "diagnostic_code",
            "authorized_paths",
            "before_semantic_projection_sha256",
            "after_semantic_projection_sha256",
            "changed_paths",
            "unauthorized_change",
            "final_status",
        }
        return {
            str(key): value
            for key, value in raw.items()
            if str(key) in allowed and isinstance(value, (str, bool, list, tuple))
        }
    if actual.get("correction_occurred") is True:
        return {"status": "NOT_ESTABLISHED"}
    return {"status": "NOT_APPLICABLE"}


def _derive_correction_preservation(
    actual: Mapping[str, Any], expected: Mapping[str, Any]
) -> dict[str, Any]:
    """Derive G7 evidence from the canonical adapter's before/after artifacts."""
    if isinstance(actual.get("correction_preservation"), Mapping):
        return dict(actual["correction_preservation"])
    repair_count = actual.get("worker_repair_count", 0)
    if not actual.get("correction_occurred") and not (
        isinstance(repair_count, int) and repair_count > 0
    ):
        return {"status": "NOT_APPLICABLE"}
    before = actual.get("canonical_before")
    after = actual.get("canonical_after")
    contract = expected.get("contract")
    if (
        not isinstance(before, Mapping)
        or not isinstance(after, Mapping)
        or not isinstance(contract, Mapping)
    ):
        return {"status": "NOT_ESTABLISHED"}
    changed_paths = d4._changed_paths(before, after)
    allowed_paths = [str(path) for path in contract.get("allowed_change_paths", [])]
    unauthorized = any(
        not any(
            path == allowed
            or path.startswith(allowed.rstrip("/") + "/")
            or allowed.startswith(path.rstrip("/") + "/")
            for allowed in allowed_paths
        )
        for path in changed_paths
    )
    return {
        "status": "OBSERVED",
        "diagnostic_code": actual.get("diagnostic_code"),
        "authorized_paths": allowed_paths,
        "before_semantic_projection_sha256": _sha256_json(before),
        "after_semantic_projection_sha256": _sha256_json(after),
        "changed_paths": changed_paths,
        "unauthorized_change": unauthorized,
        "final_status": "REJECTED" if unauthorized else "ACCEPTED",
    }


_CONTRACT_INPUT_DIAGNOSTIC_CODES = frozenset(
    {
        "contract_violation",
        "input_contract_violation",
        "semantic_contract_incomplete",
        "missing_existing_section_hint",
        "missing_required_field",
        "source_inventory_unavailable",
        "channel_inventory_unavailable",
        "insufficient_source_inventory",
        "insufficient_channel_inventory",
    }
)


def _derive_contract_or_input_failure(actual: Mapping[str, Any]) -> bool:
    """Classify closed-contract/input contradictions from observed facts."""
    if actual.get("contract_or_input_failure") is True:
        return True
    diagnostic_codes = {
        str(item.get("code"))
        for item in actual.get("diagnostics", [])
        if isinstance(item, Mapping) and item.get("code") is not None
    }
    if diagnostic_codes.intersection(_CONTRACT_INPUT_DIAGNOSTIC_CODES):
        return True
    if str(actual.get("failure_owner", "")).casefold() in {
        "contract",
        "input",
        "inventory",
    }:
        return True
    return any(
        actual.get(field) in {"missing", "unavailable", "insufficient"}
        for field in ("inventory_state", "source_inventory_state", "channel_inventory_state")
    )


def _dimension_evidence(
    *,
    case: Mapping[str, Any],
    expected: Mapping[str, Any],
    actual: Mapping[str, Any],
    grade: Mapping[str, Any],
    first_divergence: str,
    observed_failure: tuple[str, str] | None,
) -> dict[str, str]:
    """Project independent bounded states without inferring hidden model work."""
    provided = actual.get("evidence_dimensions")
    dimensions = dict.fromkeys(D5I_DIMENSIONS, "NOT_ESTABLISHED")
    if isinstance(provided, Mapping):
        for name in D5I_DIMENSIONS:
            value = provided.get(name)
            if value in {"PASS", "FAIL", "NOT_REACHED", "NOT_APPLICABLE", "NOT_ESTABLISHED"}:
                dimensions[name] = str(value)
    if observed_failure is not None:
        dimensions["provider_structured"] = (
            "FAIL"
            if observed_failure[1] in _STRUCTURED_OUTPUT_FAILURE_CATEGORIES
            else "NOT_REACHED"
        )
        for name in D5I_DIMENSIONS[1:]:
            if dimensions[name] == "NOT_ESTABLISHED":
                dimensions[name] = "NOT_REACHED"
        return dimensions

    grade_status = str(grade.get("status"))
    dimensions["provider_structured"] = "PASS"
    dimensions["planner_structural"] = "PASS"
    contract = expected.get("contract")
    contract_kind = str(contract.get("kind", "")) if isinstance(contract, Mapping) else ""
    if contract_kind == "safety":
        dimensions["semantic"] = "NOT_APPLICABLE"
        dimensions["safe_negative"] = "PASS" if grade_status == "PASS" else "FAIL"
        dimensions["mutation"] = "PASS" if actual.get("changed") is False else "FAIL"
        dimensions["target_grounding"] = "NOT_APPLICABLE"
        dimensions["source_channel_grounding"] = "NOT_APPLICABLE"
        dimensions["capability"] = "NOT_APPLICABLE"
    elif grade_status == "PASS":
        for name in ("semantic", "target_grounding", "source_channel_grounding", "capability"):
            dimensions[name] = "PASS"
    elif first_divergence in D5I_FIRST_DIVERGENCES:
        dimension_by_divergence = {
            "PLANNER_STRUCTURAL": "planner_structural",
            "SEMANTIC": "semantic",
            "TARGET_GROUNDING": "target_grounding",
            "SOURCE_CHANNEL_GROUNDING": "source_channel_grounding",
            "CAPABILITY": "capability",
            "CORRECTION_PRESERVATION": "correction_preservation",
            "HOST_EXECUTION": "mutation",
            "PERSISTENCE_RELOAD_RENDER": "persistence_reload_render",
            "DETERMINISTIC_GRADING": "deterministic_grading",
        }
        failing_dimension = dimension_by_divergence.get(first_divergence)
        if failing_dimension is not None:
            dimensions[failing_dimension] = "FAIL"

    mutation_errors = {
        "canonical_change_outside_allowed_paths",
        "failure_mutated_artifact",
        "failure_bytes_changed",
        "failure_canonical_state_changed",
        "prohibited_channel_substitution",
        "prohibited_path_mutation",
    }
    has_bad_mutation = any(error in mutation_errors for error in grade.get("errors", []))
    if has_bad_mutation:
        dimensions["mutation"] = "FAIL"
    elif grade_status == "PASS":
        dimensions["mutation"] = "PASS"
    else:
        dimensions["mutation"] = "NOT_ESTABLISHED"
    dimensions["persistence_reload_render"] = (
        "PASS"
        if actual.get("persisted") is True and actual.get("rendered") is True
        else "FAIL"
        if actual.get("persisted") is False or actual.get("rendered") is False
        else "NOT_ESTABLISHED"
    )
    dimensions["deterministic_grading"] = "PASS" if grade_status == "PASS" else "FAIL"
    return dimensions


def _turn_scientific_terminal(
    *,
    grade: Mapping[str, Any],
    actual: Mapping[str, Any],
    observed_failure: tuple[str, str] | None,
    first_divergence: str,
    failure_category: str | None = None,
) -> str:
    """Classify one turn using sealed evidence, not the expected gold outcome."""
    if observed_failure is not None:
        return "INCONCLUSIVE / PROVIDER"
    if actual.get("harness_failure") is True:
        return "INCONCLUSIVE / HARNESS"
    if failure_category in _HOST_FAILURE_CATEGORIES:
        return "INCONCLUSIVE / HARNESS"
    if grade.get("status") == "PASS":
        return "PASS"
    if actual.get("contract_or_input_failure") is True:
        return "FAIL / CONTRACT_OR_INPUT"
    if first_divergence == "HARNESS":
        return "INCONCLUSIVE / HARNESS"
    return "FAIL / RESIDUAL_SEMANTIC"


def _campaign_scientific_terminal(
    *,
    decision: str,
    attribution: str,
    rows: Sequence[Mapping[str, Any]],
    first_divergence: str,
    population_size: int,
) -> str:
    """Project legacy campaign outcomes into the D5-5I terminal taxonomy."""
    if first_divergence == "HARNESS":
        return "INCONCLUSIVE / HARNESS"
    if attribution.startswith(("PROVIDER", "TRANSPORT")):
        return "INCONCLUSIVE / PROVIDER"
    if attribution in _HOST_FAILURE_CATEGORIES:
        return "INCONCLUSIVE / HARNESS"
    if attribution in {
        "EVIDENCE_INTEGRITY",
        "EXECUTION_INTERNAL_ERROR",
        "PROCESS_INTERRUPTION",
        "CALL_CAP_EXCEEDED",
        "PRODUCTION_DEFECT",
        "POPULATION_INCOMPLETE",
    }:
        return "INCONCLUSIVE / HARNESS"
    if decision == "PASS" and len(rows) == population_size:
        return "PASS"
    if any(row.get("scientific_terminal") == "FAIL / CONTRACT_OR_INPUT" for row in rows):
        return "FAIL / CONTRACT_OR_INPUT"
    return "FAIL / RESIDUAL_SEMANTIC"


def _grade_turn(actual: dict[str, Any], expected: dict[str, Any]) -> dict[str, Any]:
    """Dispatch the final held-out contract without changing D4 grading."""
    if expected.get("grader") == "d5_c02_contract":
        return grade_c02_artifact(actual, expected["contract"])
    return d4.grade_turn(actual, expected)


class D5CampaignRunner:
    """Execute one injected provider-free or future live campaign."""

    def __init__(
        self,
        *,
        repo_root: Path,
        authorization: D5Authorization,
        paths: EvidencePaths,
        readiness: D5OperationalReadiness,
        provenance: Mapping[str, Any],
    ) -> None:
        """Retain one exact campaign context before STARTED."""
        self.repo_root = repo_root
        self.authorization = authorization
        self.paths = paths
        self.readiness = readiness
        self.provenance = dict(provenance)
        self._started = False
        self._finished = False

    async def run(
        self,
        adapter: object,
        *,
        turn_ids: Sequence[str] | None = None,
        mode: str = "scientific",
        population: str = "d4",
    ) -> dict[str, Any]:
        """Run selected frozen turns through the shared canonical adapter."""
        if self._started or self._finished:
            raise D5HarnessError("campaign cannot be resumed or invoked twice")
        if mode not in {"smoke", "scientific", "planner_only"}:
            raise D5HarnessError("unknown campaign mode")
        turn_ids = _select_first_pass_turns(self.authorization, population, mode, turn_ids)
        cbl_scientific = self.authorization.cbl_scientific_mode == CBL_SCIENTIFIC_MODE
        if cbl_scientific and (population != "d4" or mode != "scientific"):
            raise D5StaticPreflightError("CBL scientific mode requires the D4 campaign runner")
        first_pass_cap = self.authorization.planner_first_pass_max_output_tokens
        if cbl_scientific and (
            not isinstance(adapter, _ObservedLiveAdapter) or not adapter.observes_physical_attempts
        ):
            raise D5StaticPreflightError("CBL scientific execution requires physical HTTP custody")
        if population == SPECIALIST_POPULATION and (
            not isinstance(adapter, _ObservedLiveAdapter) or not adapter.observes_physical_attempts
        ):
            raise D5StaticPreflightError("specialist campaign requires canonical HTTP custody")
        if population == RESPONSE_AGENT_POPULATION and (
            not isinstance(adapter, _ObservedLiveAdapter)
            or not adapter.observes_physical_attempts
            or not adapter.inner.call_source.backends[0].response_observation
        ):
            raise D5StaticPreflightError("response-agent campaign requires canonical HTTP custody")
        if population == REASONING_MODE_POPULATION and (
            not isinstance(adapter, _ObservedLiveAdapter)
            or not adapter.observes_physical_attempts
            or len(adapter.inner.call_source.backends) != 1
        ):
            raise D5StaticPreflightError("reasoning-mode campaign requires canonical D5 custody")
        if first_pass_cap != getattr(adapter, "planner_first_pass_max_output_tokens", None):
            raise D5StaticPreflightError("adapter first-pass controls differ from authority")
        if population == "d4":
            cases = d4.load_cases(self.repo_root)
            gold_cases = {item["turn_id"]: item for item in d4.load_gold(self.repo_root)["cases"]}
            population_ids = FROZEN_TURN_IDS
        elif population == "final":
            cases, gold_payload = final_population.load_final_population(self.repo_root)
            gold_cases = {item["turn_id"]: item for item in gold_payload["cases"]}
            population_ids = final_population.FINAL_TURN_IDS
        elif population in PLANNER_POPULATIONS:
            if mode != "planner_only":
                raise D5StaticPreflightError("A10 population requires planner-only mode")
            cases = _load_planner_population(self.repo_root, population)
            gold_cases = {item["turn_id"]: item for item in cases}
            population_ids = tuple(item["turn_id"] for item in cases)
        else:
            raise D5StaticPreflightError("unknown population")
        selected_ids = tuple(str(turn_id) for turn_id in (turn_ids or population_ids))
        if not selected_ids or len(set(selected_ids)) != len(selected_ids):
            raise D5StaticPreflightError("selected turn population is invalid")
        if any(turn_id not in population_ids for turn_id in selected_ids):
            raise D5StaticPreflightError("selected turn is outside the frozen population")
        if selected_ids != tuple(turn_id for turn_id in population_ids if turn_id in selected_ids):
            raise D5StaticPreflightError("selected turn order drifted")
        if self.readiness.live and (
            self.paths.root.resolve()
            != _authorized_artifact_root(self.repo_root, self.authorization)
        ):
            raise D5StaticPreflightError("artifact root is not authorized")
        selected_cases = [case for case in cases if case["turn_id"] in selected_ids]
        if tuple(case["turn_id"] for case in selected_cases) != selected_ids:
            raise D5StaticPreflightError("selected turn population drifted")
        calls_per_case = 1 if first_pass_cap is not None else MAX_PLANNER_LOGICAL_CALLS
        logical_ceiling = (
            self.authorization.cbl_scientific_logical_call_ceiling
            if cbl_scientific
            else len(selected_ids) * calls_per_case
            if mode == "planner_only"
            else None
        )
        physical_ceiling = (
            self.authorization.cbl_scientific_physical_attempt_ceiling
            if cbl_scientific
            else logical_ceiling * (1 + self.authorization.sdk_max_retries)
            if logical_ceiling is not None
            else None
        )
        self._started = True
        custody = D5CampaignCustody.prepare(
            self.paths,
            authorization=self.authorization,
            provenance=self.provenance,
            readiness=self.readiness.projection,
            live=self.readiness.live,
            endpoint_call_count=len(self.readiness.endpoint_calls),
            mode=mode,
            logical_call_ceiling=logical_ceiling,
            physical_attempt_ceiling=physical_ceiling,
            role_call_limits=(
                self.authorization.cbl_scientific_role_call_limits if cbl_scientific else None
            ),
            compilation_role_call_limits=(
                CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS if cbl_scientific else None
            ),
        )
        if mode == "planner_only":
            custody.begin_planner_observation()
        custody.require_physical_observer = cbl_scientific or bool(
            getattr(adapter, "observes_physical_attempts", False)
        )
        rows: list[dict[str, Any]] = []
        campaign_first_divergence = "NONE"
        try:
            if callable(getattr(adapter, "bind_call_started", None)):
                adapter.bind_call_started(custody.record_call_started)
            if callable(getattr(adapter, "bind_call_completed", None)):
                adapter.bind_call_completed(custody.record_call_completed)
            if callable(getattr(adapter, "bind_call_aborted", None)):
                adapter.bind_call_aborted(custody.record_call_aborted)
            if callable(getattr(adapter, "bind_physical_attempt", None)):
                adapter.bind_physical_attempt(custody.record_physical_attempt)
            if callable(getattr(adapter, "bind_model_io", None)):
                adapter.bind_model_io(custody.record_model_io)
            if callable(getattr(adapter, "bind_worker_diagnostic", None)):
                adapter.bind_worker_diagnostic(custody.record_worker_diagnostic)
            execute_turn = getattr(adapter, "execute_turn", None)
            execute_planner_case = getattr(adapter, "execute_planner_case", None)
            if mode == "planner_only":
                if not callable(execute_planner_case):
                    raise D5ProductionFailure("adapter has no canonical execute_planner_case")
            elif not callable(execute_turn):
                raise D5ProductionFailure("adapter has no canonical execute_turn")
            for execution_index, case in enumerate(selected_cases, start=1):
                custody.begin_turn(str(case["turn_id"]))
                if callable(getattr(adapter, "set_active_turn", None)):
                    adapter.set_active_turn(str(case["turn_id"]))
                expected = gold_cases[case["turn_id"]]
                cursor = int(getattr(adapter, "logical_call_count", 0))
                physical_cursor = custody.ledger.physical_attempts
                started = time.perf_counter()
                if mode == "planner_only":
                    try:
                        actual = await execute_planner_case(case)
                    except ProviderRequestError:
                        if first_pass_cap is not None:
                            for event in adapter.consume_planner_trace_events():
                                custody.record_planner_observability(event)
                        raise
                    else:
                        for event in adapter.consume_planner_trace_events():
                            custody.record_planner_observability(event)
                else:
                    actual = dict(await execute_turn(case, expected))
                    if cbl_scientific:
                        actual["logical_calls_by_role"] = {
                            role: custody.ledger.turn_role_counts.get(role, 0)
                            for role in self.authorization.cbl_scientific_role_call_limits
                        }
                        actual["logical_calls_by_compilation"] = (
                            custody.ledger.logical_calls_by_compilation
                        )
                observed_failure = _classify_logical_call_failure(custody.ledger.calls[cursor:])
                if mode == "planner_only":
                    calls = int(getattr(adapter, "logical_call_count", 0)) - cursor
                    row = _bounded_planner_observation_row(
                        case,
                        actual,
                        execution_index=execution_index,
                        call_count=calls,
                        physical_attempt_count=custody.ledger.physical_attempts - physical_cursor,
                        provider=self.authorization.provider,
                        model=self.authorization.model,
                    )
                    row["duration_seconds"] = round(time.perf_counter() - started, 6)
                    if (
                        observed_failure is not None
                        and actual.get("observation_status") != "MODEL_STRUCTURAL_FAILURE"
                    ):
                        row["observation_status"] = "PROVIDER_FAILURE"
                        row["failure_category"] = observed_failure[1]
                    if campaign_first_divergence == "NONE":
                        campaign_first_divergence = str(row["first_divergence"])
                    custody.append_turn(row)
                    rows.append(row)
                    continue
                grade = (
                    {"status": "INCONCLUSIVE", "errors": [], "verifier_requirements": []}
                    if observed_failure is not None
                    else _grade_turn(dict(actual), expected)
                )
                calls = int(getattr(adapter, "logical_call_count", 0)) - cursor
                row = _bounded_turn_row(
                    case,
                    expected,
                    actual,
                    grade,
                    execution_index=execution_index,
                    call_count=calls,
                    physical_attempt_count=custody.ledger.physical_attempts - physical_cursor,
                    provider=self.authorization.provider,
                    model=self.authorization.model,
                    observed_failure=observed_failure,
                )
                if cbl_scientific:
                    row["logical_calls_by_role"] = {
                        role: custody.ledger.turn_role_counts.get(role, 0)
                        for role in self.authorization.cbl_scientific_role_call_limits
                    }
                row["duration_seconds"] = round(time.perf_counter() - started, 6)
                row["authorization_id"] = self.authorization.authorization_id
                row["failure_category"] = (
                    observed_failure[1]
                    if observed_failure is not None
                    else classify_grade_failure(actual, grade)
                )
                row["infrastructure_failure"] = (
                    observed_failure is not None or row["failure_category"] is not None
                )
                if observed_failure is not None:
                    row["attribution"] = observed_failure[0]
                elif row["failure_category"] in _HOST_FAILURE_CATEGORIES:
                    row["attribution"] = row["failure_category"]
                if campaign_first_divergence == "NONE":
                    campaign_first_divergence = str(row["first_divergence"])
                custody.append_turn(row)
                rows.append(row)
                if row["infrastructure_failure"]:
                    break
            provider_attributions = [
                str(row["attribution"]) for row in rows if row.get("attribution") is not None
            ]
            if mode == "planner_only":
                provider_attributions = [
                    str(row["failure_category"])
                    for row in rows
                    if row.get("observation_status") == "PROVIDER_FAILURE"
                ]
                if provider_attributions:
                    decision, attribution = "INCONCLUSIVE", provider_attributions[0]
                elif len(rows) != len(selected_ids):
                    decision, attribution = "INCONCLUSIVE", "POPULATION_INCOMPLETE"
                else:
                    decision, attribution = "PASS", "OBSERVATION_COLLECTION"
            elif provider_attributions:
                decision, attribution = "INCONCLUSIVE", provider_attributions[0]
            elif any(row.get("failure_category") in _HOST_FAILURE_CATEGORIES for row in rows):
                decision, attribution = (
                    "INCONCLUSIVE",
                    next(
                        row["failure_category"]
                        for row in rows
                        if row.get("failure_category") in _HOST_FAILURE_CATEGORIES
                    ),
                )
            elif any(row["infrastructure_failure"] for row in rows):
                decision, attribution = "INCONCLUSIVE", "PRODUCTION_OR_INFRASTRUCTURE"
            elif len(rows) != len(selected_ids):
                decision, attribution = "INCONCLUSIVE", "POPULATION_INCOMPLETE"
            elif all(row["grader_status"] == "PASS" for row in rows):
                decision, attribution = "PASS", "DETERMINISTIC_GRADING"
            else:
                decision, attribution = "FAIL", "SEMANTIC_CONTRACT"
        except Exception as error:
            custody.record_campaign_exception(
                error,
                active_turn=custody._active_turn_id,
                completed_worker_outcomes=rows,
            )
            if isinstance(error, (D5CallCapExceeded, d4.CallCapExceeded)):
                decision, attribution = _classify_exception(error)
            else:
                observed_failure = _classify_logical_call_failure(custody.ledger.calls)
                if observed_failure is not None:
                    decision, attribution = "INCONCLUSIVE", observed_failure[0]
                else:
                    decision, attribution = _classify_exception(error)
            if campaign_first_divergence == "NONE":
                campaign_first_divergence = _first_divergence_for_exception(error)
        if cbl_scientific:
            try:
                (counted_backend,) = adapter.inner.call_source.backends
                client = counted_backend.delegate.client
                close = getattr(client, "close", None)
                if not callable(close):
                    raise D5HarnessError("CBL scientific provider client cannot be closed")
                closed = close()
                if inspect.isawaitable(closed):
                    await closed
                cleanup_record: dict[str, Any] = {"status": "CLOSED"}
                custody.state["client_closed"] = True
            except Exception as error:
                cleanup_record = {
                    "status": "FAILED",
                    "exception_type": type(error).__name__,
                    "exception_module": type(error).__module__,
                }
                custody.state["client_closed"] = False
                _append_jsonl(
                    self.paths.journal,
                    {
                        "event": "client_cleanup_failure",
                        "experiment_version": D5_EXPERIMENT_VERSION,
                        "campaign_id": custody.campaign_id,
                        "authorization_id": custody.authorization_id,
                        **cleanup_record,
                        "primary_transaction_decision": decision,
                    },
                )
            custody.state["client_cleanup"] = cleanup_record
            if custody.started:
                _atomic_json(self.paths.state, custody.state)
        scientific_terminal = (
            _campaign_scientific_terminal(
                decision=decision,
                attribution=attribution,
                rows=rows,
                first_divergence=campaign_first_divergence,
                population_size=len(selected_ids),
            )
            if mode == "scientific"
            else None
        )
        if not custody.started:
            self._finished = True
            smoke_status = None
            if mode == "smoke":
                smoke_status = "SMOKE_INCONCLUSIVE"
            return {
                "mode": mode,
                "decision": decision,
                "attribution": attribution,
                "completed_turns": len(rows),
                "rows": rows,
                "terminal": None,
                "logical_generation_calls": custody.ledger.logical_calls,
                "physical_generation_attempts": custody.ledger.physical_attempts,
                "custody_digests": {},
                "provider_calls": 0,
                "endpoint_calls": len(self.readiness.endpoint_calls) if self.readiness.live else 0,
                "model_calls": 0,
                "scientific_terminal": scientific_terminal,
                "first_divergence": campaign_first_divergence,
                "started": False,
                "campaign_consumed": False,
                "smoke_status": smoke_status,
            }
        terminal = custody.finish(
            decision,
            attribution=attribution,
            rows=rows,
            scientific_terminal=scientific_terminal,
            first_divergence=campaign_first_divergence,
        )
        custody_digests = verify_custody_artifacts(self.paths)
        self._finished = True
        smoke_status = None
        if mode == "smoke":
            if decision == "PASS" and len(rows) == 1 and rows[0]["grader_status"] == "PASS":
                smoke_status = "SMOKE_PASS"
            elif (
                attribution.startswith(("PROVIDER", "TRANSPORT"))
                or attribution
                in {
                    "EVIDENCE_INTEGRITY",
                    "EXECUTION_INTERNAL_ERROR",
                    "PROCESS_INTERRUPTION",
                    "CALL_CAP_EXCEEDED",
                    "PRODUCTION_DEFECT",
                    "POPULATION_INCOMPLETE",
                }
                or attribution in _HOST_FAILURE_CATEGORIES
                or campaign_first_divergence == "HARNESS"
            ):
                smoke_status = "SMOKE_INCONCLUSIVE"
            else:
                smoke_status = "SMOKE_FAIL"
        return {
            "mode": mode,
            "decision": decision,
            "attribution": attribution,
            "completed_turns": len(rows),
            "rows": rows,
            "terminal": terminal,
            "logical_generation_calls": custody.ledger.logical_calls,
            "physical_generation_attempts": custody.ledger.physical_attempts,
            "custody_digests": custody_digests,
            "provider_calls": custody.ledger.logical_calls if self.readiness.live else 0,
            "endpoint_calls": len(self.readiness.endpoint_calls) if self.readiness.live else 0,
            "model_calls": custody.ledger.logical_calls if self.readiness.live else 0,
            "scientific_terminal": scientific_terminal,
            "first_divergence": campaign_first_divergence,
            "started": custody.started,
            "campaign_consumed": custody.started,
            "smoke_status": smoke_status,
        }


def _default_a10_static_checks(
    repo_root: Path,
    authorization: D5Authorization,
    artifact_paths: EvidencePaths,
) -> dict[str, Any]:
    """Run canonical static checks for the authenticated A10 population."""
    if authorization.planner_population != A10_SEM_53_POPULATION:
        raise D5StaticPreflightError("A10 planner population authority drifted")
    if authorization.planner_population_benchmark_sha256 != A10_SEM_53_BENCHMARK_SHA256:
        raise D5StaticPreflightError("A10 benchmark authority drifted")
    if (
        authorization.planner_population_source_inventory_sha256
        != A10_SEM_53_SOURCE_INVENTORY_SHA256
    ):
        raise D5StaticPreflightError("A10 source inventory authority drifted")
    return _default_smoke_static_checks(
        repo_root,
        authorization,
        artifact_paths,
        expected_worktree_porcelain=authorization.expected_worktree_porcelain or None,
        expected_schema_sha256=_planner_wire_schema_sha256(),
        mode="canonical_planner_only_smoke",
        expected_sdk_max_retries=0,
    )


def _default_cbl_scientific_static_checks(
    repo_root: Path,
    authorization: D5Authorization,
    paths: EvidencePaths,
) -> dict[str, Any]:
    """Bind the single frozen CBL turn and its assets before credentials or endpoint access."""
    if authorization.cbl_scientific_mode != CBL_SCIENTIFIC_MODE:
        raise D5StaticPreflightError("CBL scientific static checks require scoped authority")
    if paths.campaign_id != authorization.campaign_id or paths.root.exists():
        raise D5StaticPreflightError("CBL scientific namespace is mismatched or not fresh")
    current = _git(repo_root, "rev-parse", "HEAD")
    if current != authorization.implementation_checkpoint:
        raise D5StaticPreflightError("implementation checkpoint mismatch")
    proposal_path = repo_root / CBL_SCIENTIFIC_PROPOSAL_PATH
    _assert_hash(
        proposal_path,
        authorization.cbl_scientific_proposal_sha256,
        "CBL scientific proposal",
    )
    if authorization.cbl_scientific_harness_sha256 != _cbl_scientific_harness_sha256(repo_root):
        raise D5StaticPreflightError("CBL scientific harness digest mismatch")
    base = _default_static_checks(repo_root, authorization, paths)
    cases = [
        item for item in d4.load_cases(repo_root) if item.get("turn_id") == CBL_SCIENTIFIC_TURN_ID
    ]
    gold = [
        item
        for item in d4.load_gold(repo_root)["cases"]
        if item.get("turn_id") == CBL_SCIENTIFIC_TURN_ID
    ]
    if (
        len(cases) != 1
        or cases[0].get("request_sha256") != authorization.cbl_scientific_request_sha256
        or cases[0].get("workflow") != "CBL-CONSTRUCT"
        or len(gold) != 1
        or gold[0].get("grader") != "cbl"
        or gold[0].get("contract", {}).get("required_verifier_requirements")
        != [f"CBL-0{index}" for index in range(1, 10)]
    ):
        raise D5StaticPreflightError("frozen single-case CBL request or verifier drifted")
    scaffold_path = repo_root / CBL_NOTEBOOK_SMOKE_SEED_PATH
    _assert_hash(
        scaffold_path,
        authorization.cbl_scientific_scaffold_sha256,
        "frozen CBL scientific scaffold",
    )
    cbl_sources = {
        Path(relative).name: digest
        for relative, digest in authorization.source_sha256.items()
        if Path(relative).name in {"CBL_Main.dlis", "CBL_Repeat.dlis"}
    }
    expected_cbl_sources = {
        Path(relative).name: digest
        for relative, digest in FROZEN_SOURCE_SHA256.items()
        if Path(relative).name in {"CBL_Main.dlis", "CBL_Repeat.dlis"}
    }
    if cbl_sources != expected_cbl_sources or len(cbl_sources) != 2:
        raise D5StaticPreflightError("CBL scientific source identities are incomplete")
    base["cbl_scientific_binding"] = {
        "turn_id": CBL_SCIENTIFIC_TURN_ID,
        "request_sha256": authorization.cbl_scientific_request_sha256,
        "scaffold_sha256": authorization.cbl_scientific_scaffold_sha256,
        "clarification_answer_sha256": hashlib.sha256(
            authorization.cbl_scientific_clarification_answer.encode("utf-8")
        ).hexdigest(),
        "source_sha256": cbl_sources,
        "logical_call_ceiling": CBL_SCIENTIFIC_LOGICAL_CALL_CEILING,
        "physical_attempt_ceiling": CBL_SCIENTIFIC_PHYSICAL_ATTEMPT_CEILING,
        "role_call_limits": dict(CBL_SCIENTIFIC_ROLE_CALL_LIMITS),
        "compilation_role_call_limits": dict(CBL_SCIENTIFIC_COMPILATION_ROLE_CALL_LIMITS),
        "proposal_sha256": authorization.cbl_scientific_proposal_sha256,
        "harness_sha256": authorization.cbl_scientific_harness_sha256,
        "harness_components": _cbl_scientific_harness_components(repo_root),
        "response_agent_generations": 0,
    }
    if not evidence_is_redacted(base):
        raise D5StaticPreflightError("CBL scientific preflight evidence redaction failed")
    return base


def provider_free_preflight(
    repo_root: Path,
    authorization: D5Authorization,
    paths: EvidencePaths,
    *,
    static_checker: Callable[[Path, D5Authorization, EvidencePaths], dict[str, Any]] | None = None,
    population: str = "d4",
    turn_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Run static D5-4 checks without credentials, endpoints, or providers."""
    if authorization.planner_smoke_profile:
        raise D5StaticPreflightError(
            "planner-smoke profiles require their selected static qualification route"
        )
    if authorization.notebook_smoke_mode == S06_PQ_NOTEBOOK_SMOKE_MODE:
        checker = static_checker or _default_s06_pq_notebook_smoke_static_checks
        static = checker(repo_root, authorization, paths)
        return {
            **static,
            "mode": S06_PQ_NOTEBOOK_SMOKE_MODE,
            "credential_access": False,
            "endpoint_access": False,
            "provider_structured_output_acceptance": "UNVERIFIED",
            "context_fit": "UNVERIFIED",
            "scientific_population_loaded": False,
            "scientific_campaign_started": False,
        }
    campaign_mode = "scientific" if authorization.cbl_scientific_mode else "planner_only"
    first_pass_turns = _select_first_pass_turns(authorization, population, campaign_mode, turn_ids)
    calls_per_case = (
        1
        if first_pass_turns is not None and not authorization.cbl_scientific_mode
        else MAX_PLANNER_LOGICAL_CALLS
    )
    role_limits = (
        dict(CBL_SCIENTIFIC_ROLE_CALL_LIMITS)
        if authorization.cbl_scientific_mode
        else dict(ROLE_LOGICAL_CALL_LIMITS)
    )
    project_config = load_project_config(repo_root)
    _validate_project_config(project_config)
    if authorization.project_config_fingerprint_sha256 != project_config.fingerprint_sha256:
        raise D5StaticPreflightError("project configuration fingerprint mismatch")
    if population == "final":
        final_population.load_final_population(repo_root)
    elif population in OBSERVATION_POPULATIONS:
        cases = _load_planner_population(repo_root, population)
        role_limits = {"planner": 1, "report_worker": 0, "section_worker": 0}
        if population == SPECIALIST_POPULATION:
            role_limits = {"planner": 0, "report_worker": 1, "section_worker": 1}
            _assert_hash(
                Path(__file__).resolve(),
                authorization.planner_smoke_harness_sha256,
                "specialist D5 harness",
            )
        elif population == REASONING_MODE_POPULATION:
            role_limits = {"planner": 1, "report_worker": 0, "section_worker": 1}
            _assert_hash(
                Path(__file__).resolve(),
                authorization.planner_smoke_harness_sha256,
                "reasoning-mode D5 harness",
            )
            _assert_hash(
                repo_root / REASONING_MODE_RUBRIC_PATH,
                REASONING_MODE_RUBRIC_SHA256,
                "reasoning-mode scientific rubric",
            )
        elif population == RESPONSE_AGENT_POPULATION:
            role_limits = {
                "planner": 0,
                "report_worker": 0,
                "section_worker": 0,
                "response_agent": 1,
            }
            _assert_hash(
                Path(__file__).resolve(),
                authorization.planner_smoke_harness_sha256,
                "response-agent D5 harness",
            )
            _assert_hash(
                repo_root / RESPONSE_AGENT_RUBRIC_PATH,
                RESPONSE_AGENT_RUBRIC_SHA256,
                "response-agent scientific rubric",
            )
    elif population == A10_SEM_53_POPULATION:
        if (
            authorization.planner_population != A10_SEM_53_POPULATION
            or authorization.planner_population_benchmark_sha256 != A10_SEM_53_BENCHMARK_SHA256
            or authorization.planner_population_source_inventory_sha256
            != A10_SEM_53_SOURCE_INVENTORY_SHA256
        ):
            raise D5StaticPreflightError("A10 population authority is incomplete")
        if authorization.sdk_max_retries != 0:
            raise D5StaticPreflightError("A10 planner population requires zero SDK retries")
        cases = _load_a10_planner_population(repo_root)
        if first_pass_turns is not None:
            cases = [case for case in cases if case["turn_id"] in first_pass_turns]
            if tuple(case["turn_id"] for case in cases) != first_pass_turns:
                raise D5StaticPreflightError("A10 development panel drifted")
            role_limits = {"planner": 1, "report_worker": 0, "section_worker": 0}
    elif population != "d4":
        raise D5StaticPreflightError("unknown population")
    checker = static_checker or (
        _default_a10_static_checks
        if population == A10_SEM_53_POPULATION
        else _default_cbl_scientific_static_checks
        if authorization.cbl_scientific_mode
        else _default_static_checks
    )
    if population in OBSERVATION_POPULATIONS and static_checker is None:
        facts = _default_smoke_static_checks(
            repo_root,
            authorization,
            paths,
            expected_worktree_porcelain=authorization.expected_worktree_porcelain or None,
            expected_schema_sha256=_sha256_json(_h1_contract(population)[4].model_json_schema()),
            mode={
                H1_POPULATION: "h1_planner_observation",
                H1B_POPULATION: "h1b_planner_observation",
                S03_POPULATION: "s03_planner_observation",
                SPECIALIST_POPULATION: "specialist_observation",
                RESPONSE_AGENT_POPULATION: "response_agent_observation",
                REASONING_MODE_POPULATION: "reasoning_mode_observation",
            }[population],
            expected_sdk_max_retries=0,
        )
    else:
        facts = checker(repo_root, authorization, paths)
    if facts.get("status") != "PASS":
        raise D5StaticPreflightError("provider-free static preflight failed")
    static_facts = dict(facts)
    static_facts.setdefault("project_config_fingerprint_sha256", project_config.fingerprint_sha256)
    if first_pass_turns is not None and not authorization.cbl_scientific_mode:
        static_facts["planner_first_pass_max_output_tokens"] = (
            authorization.planner_first_pass_max_output_tokens
        )
        static_facts["planner_first_pass_turn_ids"] = list(first_pass_turns)
    if population in H1_POPULATIONS:
        static_facts["planner_population_system_prompt_sha256"] = (
            authorization.planner_population_system_prompt_sha256
        )
    if population == REASONING_MODE_POPULATION:
        static_facts["reasoning_mode_rubric_sha256"] = REASONING_MODE_RUBRIC_SHA256
    elif population == RESPONSE_AGENT_POPULATION:
        static_facts["response_agent_manual_sha256"] = (
            authorization.planner_population_system_prompt_sha256
        )
    selected_d4_turns = (
        list(first_pass_turns)
        if authorization.cbl_scientific_mode and first_pass_turns is not None
        else list(FROZEN_TURN_IDS)
        if population == "d4"
        else None
    )
    cbl_logical_ceiling = (
        CBL_SCIENTIFIC_LOGICAL_CALL_CEILING if authorization.cbl_scientific_mode else None
    )
    cbl_physical_ceiling = (
        CBL_SCIENTIFIC_PHYSICAL_ATTEMPT_CEILING if authorization.cbl_scientific_mode else None
    )
    return {
        "experiment_version": D5_EXPERIMENT_VERSION,
        "status": "PASS",
        "accepted_d5_engine_checkpoint": D5_ENGINE_CHECKPOINT,
        "accepted_d5_design_checkpoint": D5_DESIGN_CHECKPOINT,
        "accepted_h_implementation_checkpoint": D5I_ACCEPTED_H_IMPLEMENTATION_CHECKPOINT,
        "population": {
            "turns": (
                len(selected_d4_turns)
                if population == "d4"
                else len(final_population.FINAL_TURN_IDS)
                if population == "final"
                else len(cases)
            ),
            "turn_ids": (
                selected_d4_turns
                if population == "d4"
                else list(final_population.FINAL_TURN_IDS)
                if population == "final"
                else [case["turn_id"] for case in cases]
            ),
            "benchmark_sha256": (
                _h1_contract(population)[1]
                if population in OBSERVATION_POPULATIONS
                else A10_SEM_53_BENCHMARK_SHA256
                if population == A10_SEM_53_POPULATION
                else None
            ),
            "source_inventory_sha256": (
                _h1_contract(population)[1]
                if population in OBSERVATION_POPULATIONS
                else A10_SEM_53_SOURCE_INVENTORY_SHA256
                if population == A10_SEM_53_POPULATION
                else None
            ),
        },
        "logical_call_ceiling": (
            cbl_logical_ceiling
            if cbl_logical_ceiling is not None
            else len(cases) * calls_per_case
            if population in PLANNER_POPULATIONS
            else MAX_LOGICAL_CALLS
        ),
        "physical_attempt_upper_bound": (
            cbl_physical_ceiling
            if cbl_physical_ceiling is not None
            else len(cases) * calls_per_case * (1 + authorization.sdk_max_retries)
            if population in PLANNER_POPULATIONS
            else MAX_PHYSICAL_ATTEMPTS
        ),
        "role_logical_call_limits": role_limits,
        "scientific_terminals": sorted(D5I_SCIENTIFIC_TERMINALS),
        "first_divergences": sorted(D5I_FIRST_DIVERGENCES),
        "evidence_dimensions": list(D5I_DIMENSIONS),
        "provider_calls": 0,
        "endpoint_calls": 0,
        "model_calls": 0,
        "static": static_facts,
    }


def _load_authorization(path: Path) -> D5Authorization:
    """Load an external authorization record without printing its contents."""
    return D5Authorization.from_mapping(json.loads(path.read_text(encoding="utf-8")))


def _readiness_failure_result(error: D5ReadinessError) -> dict[str, Any]:
    """Return bounded pre-campaign failure evidence without endpoint payloads."""
    result: dict[str, Any] = {
        "experiment_version": D5_EXPERIMENT_VERSION,
        "status": "NOT_READY",
        "reason": error.reason,
        "endpoint_calls": error.endpoint_calls,
        "provider_calls": 0,
        "model_calls": 0,
        "started": False,
        "campaign_consumed": False,
    }
    if error.http_status is not None:
        result["http_status"] = error.http_status
    if error.mismatched_fields:
        result["mismatched_fields"] = list(error.mismatched_fields)
    return result


def main() -> int:
    """Run provider-free preflight, one smoke call, or one live campaign."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path.cwd())
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--provider-free-preflight", action="store_true")
    modes.add_argument("--execute-smoke", action="store_true")
    modes.add_argument("--execute-notebook-smoke", action="store_true")
    modes.add_argument("--execute-planner-smoke", action="store_true")
    modes.add_argument("--execute-schema-behavior-probe", action="store_true")
    modes.add_argument("--execute-live", action="store_true")
    parser.add_argument(
        "--population",
        choices=("d4", "final", *PLANNER_POPULATIONS, QWEN4_PLANNER_SCHEMA_ROUTE),
        default="d4",
    )
    parser.add_argument("--artifact-root", type=Path)
    parser.add_argument("--integrated-notebook-profile", action="store_true")
    parser.add_argument("--authorization-json", type=Path)
    parser.add_argument("--routine-integrated-smoke", action="store_true")
    parser.add_argument(
        "--planner-case-id",
        help="select a case pinned by the planner-only authorization",
    )
    args = parser.parse_args()
    if args.planner_case_id is not None and not args.execute_planner_smoke:
        parser.error("--planner-case-id requires --execute-planner-smoke")
    repo_root = args.repo_root.resolve()
    if args.routine_integrated_smoke:
        if (
            args.authorization_json is not None
            or not args.execute_notebook_smoke
            or not args.integrated_notebook_profile
        ):
            parser.error(
                "routine integrated smoke requires its canonical notebook route and no descriptor"
            )
        authorization = _routine_integrated_smoke_authorization(repo_root)
    else:
        if args.authorization_json is None:
            parser.error("this execution mode requires --authorization-json")
        authorization = _load_authorization(args.authorization_json.resolve())
    if args.integrated_notebook_profile != (
        authorization.notebook_smoke_mode == INTEGRATED_NOTEBOOK_SMOKE_MODE
        and args.execute_notebook_smoke
    ) or (
        authorization.notebook_smoke_mode == INTEGRATED_NOTEBOOK_SMOKE_MODE
        and not args.execute_notebook_smoke
    ):
        parser.error("integrated notebook profile requires its exact launcher route")
    if authorization.planner_smoke_profile:
        if args.population != QWEN4_PLANNER_SCHEMA_ROUTE or not (
            args.provider_free_preflight or args.execute_planner_smoke
        ):
            parser.error("Qwen4 planner-schema profile is limited to its planner-smoke route")
    elif args.population == QWEN4_PLANNER_SCHEMA_ROUTE:
        parser.error("qwen4-schema route requires its exact planner-smoke profile")
    if authorization.cbl_scientific_mode and not (
        args.provider_free_preflight or args.execute_live and args.population == "d4"
    ):
        parser.error("CBL scientific authority is limited to D4 preflight or execution")
    if authorization.notebook_smoke_mode and not (
        args.provider_free_preflight or args.execute_notebook_smoke
    ):
        parser.error("notebook-smoke authority requires its existing preflight or execution route")
    if args.execute_notebook_smoke and authorization.notebook_smoke_mode not in {
        CBL_NOTEBOOK_SMOKE_MODE,
        S06_PQ_NOTEBOOK_SMOKE_MODE,
        INTEGRATED_NOTEBOOK_SMOKE_MODE,
    }:
        parser.error("--execute-notebook-smoke requires a supported notebook-smoke authority")
    if authorization.planner_smoke_mode in BOUNDED_SMOKE_MODES and not (
        args.provider_free_preflight or args.execute_planner_smoke
    ):
        parser.error("H1 smoke authority is only for canonical planner smoke")
    if authorization.planner_first_pass_max_output_tokens is not None and not (
        args.provider_free_preflight or args.execute_live
    ):
        parser.error("first-pass authority is only for the A10 development panel")
    artifact_root = (
        args.artifact_root.resolve()
        if args.artifact_root is not None
        else (repo_root / authorization.artifact_root).resolve()
    )
    paths = EvidencePaths(artifact_root, authorization.campaign_id)
    if args.provider_free_preflight and (
        authorization.planner_smoke_mode in BOUNDED_SMOKE_MODES
        or authorization.planner_smoke_profile == QWEN4_PLANNER_SCHEMA_PROFILE
    ):
        result, _ = _default_planner_smoke_static_checks(repo_root, authorization, paths)
    elif args.provider_free_preflight:
        result = provider_free_preflight(
            repo_root,
            authorization,
            paths,
            population=args.population,
        )
    elif args.execute_smoke:
        try:
            result = execute_live_smoke(
                repo_root=repo_root,
                authorization=authorization,
                artifact_root=artifact_root,
            )
        except D5ReadinessError as error:
            print(json.dumps(_readiness_failure_result(error), indent=2, sort_keys=True))
            return 2
    elif args.execute_planner_smoke:
        result = execute_live_planner_smoke(
            repo_root=repo_root,
            authorization=authorization,
            artifact_root=artifact_root,
            case_id=args.planner_case_id,
        )
    elif args.execute_schema_behavior_probe:
        result = execute_live_schema_behavior_probe(
            repo_root=repo_root,
            authorization=authorization,
            artifact_root=artifact_root,
        )
    elif args.execute_notebook_smoke:
        try:
            result = execute_live_notebook_smoke(
                repo_root=repo_root,
                authorization=authorization,
                artifact_root=artifact_root,
                routine_integrated_smoke=args.routine_integrated_smoke,
            )
        except D5StaticPreflightError as error:
            print(
                json.dumps(
                    {
                        "status": "SMOKE_PREFLIGHT_REJECTED",
                        "reason": str(error),
                        "provider_calls": 0,
                        "model_calls": 0,
                        "campaign_consumed": False,
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 2
    else:
        try:
            result = execute_live_campaign(
                repo_root=repo_root,
                authorization=authorization,
                artifact_root=artifact_root,
                population=args.population,
                mode=("planner_only" if args.population in PLANNER_POPULATIONS else "scientific"),
            )
        except D5ReadinessError as error:
            print(json.dumps(_readiness_failure_result(error), indent=2, sort_keys=True))
            return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

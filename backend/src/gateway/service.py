from __future__ import annotations

import asyncio
import json
import logging
import time
from functools import lru_cache
from pathlib import Path

import numpy as np

from gateway.config import Settings, get_settings
from gateway.llm import build_client
from gateway.modules.m2_compressor.compressor import Compressor
from gateway.modules.m3_conformal.conformal import ConformalCalibrator
from gateway.modules.m4_router.certified import load_certified, premium_threshold
from gateway.modules.m4_router.difficulty import DifficultyScorer
from gateway.modules.m4_router.laya import TARGET_MODEL, THRESHOLD, LayaScorer
from gateway.modules.m4_router.router import CascadeRouter, RoutingDecision, Scorer
from gateway.modules.m6_telegram.db import LogDB
from gateway.modules.m9_reasoning.budget import (
    HinglishEnglishBudgetComparator,
    ReasoningBudgetEstimator,
)
from gateway.schemas import (
    CalibSample,
    ChatCompletionRequest,
    ChatCompletionResponse,
    GatewayMeta,
    LayaRouting,
)
from gateway.tokenizer import TokenCounter

logger = logging.getLogger(__name__)


def default_calibration(n: int = 2000, seed: int = 42) -> list[CalibSample]:
    rng = np.random.default_rng(seed)
    samples: list[CalibSample] = []
    for i in range(n):
        fail = rng.random() < 0.30
        s = rng.uniform(0.25, 0.65) if fail else rng.uniform(0.02, 0.22)
        samples.append(
            CalibSample(
                id=f"cal-{i:04d}",
                nonconformity=round(float(np.clip(s, 0.0, 1.0)), 6),
                cheap_success=not fail,
            )
        )
    return samples


def load_calibration(data_dir: Path) -> list[CalibSample]:
    path = data_dir / "calibration.jsonl"
    if path.exists():
        samples = [
            CalibSample.model_validate(json.loads(line))
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if samples:
            return samples
    return default_calibration()


class Gateway:
    """Assembles compressor + conformal router into a single request pipeline."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        s = self.settings
        if s.laya_mode == "dry_run" and (not s.dry_run or s.cheap.model != TARGET_MODEL):
            raise ValueError(f"Laya dry-run routing requires GATEWAY_DRY_RUN=true and cheap model {TARGET_MODEL}")
        general_laya = s.laya_variant == "general"
        self.laya = (
            LayaScorer(
                s.laya_base_path, s.laya_general_head_path if general_laya else s.laya_head_path,
                s.laya_device, general=general_laya,
            )
            if s.laya_mode != "off" else None
        )
        self.counter = TokenCounter()

        distilled_map: dict[str, str] = {}
        try:
            from gateway.modules.m10_train.distill import load_mapping

            distilled_map = load_mapping(s.distilled_checkpoint)
        except Exception:
            distilled_map = {}
        self.compressor = Compressor(
            counter=self.counter,
            client=build_client(
                "local",
                model=s.local.model,
                base_url=s.local.base_url,
                api_key=s.local.api_key,
                dry_run=s.dry_run,
                canned=self._mock_compressed(),
                timeout=s.timeout_s,
            ),
            use_model=not s.dry_run,
            distilled_map=distilled_map,
            use_llmlingua2=s.llmlingua2,
            llmlingua2_rate=s.llmlingua2_rate,
            use_crf=s.use_crf,
            crf_model_path=s.crf_model_path,
            tfidf_path=s.tfidf_path,
        )

        calibration = load_calibration(s.data_dir)
        self.calibration: list[CalibSample] = calibration
        self.calibrator = ConformalCalibrator(alpha=s.alpha).calibrate(calibration)

        # Prefer the router certified on real benchmark data (scripts/bench/certify.py):
        # learned scorer + per-language thresholds. Otherwise keep the heuristic demo router.
        scorer: Scorer = DifficultyScorer(self.counter)
        self.router_source = "heuristic (no certified artifacts)"
        certified = load_certified(s.data_dir) if s.use_certified_router else None
        if certified is not None:
            scorer, thresholds = certified
            serve = thresholds["thresholds"][thresholds["serve_alpha"]]
            self.calibrator.is_mondrian = True
            self.calibrator.group_thresholds = {
                g: premium_threshold(v["cheap_if_score_at_most"]) for g, v in serve["per_language"].items()
            }
            # Languages not certified (e.g. mixed_script) fall back to the marginal threshold.
            self.calibrator.threshold = premium_threshold(serve["marginal"]["cheap_if_score_at_most"])
            self.calibrator.alpha = float(thresholds["serve_alpha"])
            self.router_source = (
                f"certified ({thresholds['n_cert_rows']} cert rows, alpha={thresholds['serve_alpha']}, "
                f"delta={thresholds['delta']}{', preliminary' if thresholds.get('preliminary') else ''})"
            )

        self.router = CascadeRouter(
            calibrator=self.calibrator,
            cheap_client=build_client(
                "cheap", s.cheap.model, s.cheap.base_url, s.cheap.api_key, s.dry_run, timeout=s.timeout_s
            ),
            premium_client=build_client(
                "premium", s.premium.model, s.premium.base_url, s.premium.api_key, s.dry_run, timeout=s.timeout_s
            ),
            scorer=scorer,
            counter=self.counter,
            dry_run=s.dry_run,
        )
        if s.laya_mode == "dry_run":
            self.router_source = f"Laya {s.laya_variant} choice head (uncertified dry run)"

        self.budget_estimator = ReasoningBudgetEstimator(self.counter)
        self.budget_comparator = HinglishEnglishBudgetComparator(self.budget_estimator)

    @staticmethod
    def _mock_compressed() -> str:
        return "[[COMPRESSED]]"

    async def decide_route(self, user_text: str, compressed: str) -> tuple[RoutingDecision, LayaRouting | None]:
        if self.laya is None:
            return self.router.classify(compressed), None
        mode = self.settings.laya_mode
        assert mode != "off"
        preview = LayaRouting(
            mode=mode, checkpoint=self.laya.checkpoint, target_model=TARGET_MODEL, threshold=THRESHOLD,
        )
        try:
            preview.score = await asyncio.to_thread(self.laya.score, user_text)
            preview.suggested_tier = "cheap" if preview.score <= THRESHOLD else "premium"
        except Exception as exc:
            logger.warning("Laya prediction unavailable: %s", type(exc).__name__)
        if mode == "shadow":
            return self.router.classify(compressed), preview
        return RoutingDecision(
            preview.score if preview.score is not None else 1.0,
            THRESHOLD,
            preview.suggested_tier or "premium",
        ), preview

    def build_meta(self, compressed, dispatch, user_text: str, laya: LayaRouting | None = None) -> GatewayMeta:
        premium_cost = self.router._estimate_cost(
            "premium", compressed.token_original, dispatch.completion_tokens
        )
        savings = max(0.0, premium_cost - dispatch.cost_est_usd)
        budget = self.budget_estimator.estimate(user_text)
        gloss = self.budget_comparator.gloss_for(user_text)
        budget_delta = (
            self.budget_comparator.delta(user_text, gloss) if gloss is not None else None
        )
        laya_dispatch = laya is not None and laya.mode == "dry_run"
        n_cal = 0 if laya_dispatch else len(self.calibration)
        # Primary guarantee is the Hoeffding LTT bound from the calibrator
        # (R_hat + sqrt(log(m/delta)/2n)), not the simple 1/(n+1) split-conformal bound.
        error_bound = (
            round(self.calibrator.risk_bound, 6) if n_cal else self.calibrator.alpha
        )
        return GatewayMeta(
            original_tokens=compressed.token_original,
            compressed_tokens=compressed.token_compressed,
            compression_ratio=compressed.ratio,
            compressed_prompt=compressed.compressed,
            difficulty_score=dispatch.score,
            conformal_threshold=dispatch.threshold,
            tier=dispatch.tier,
            model_routed=dispatch.model_routed,
            estimated_cost_usd=dispatch.cost_est_usd,
            estimated_cost_savings_usd=round(savings, 8),
            reasoning_budget=budget.reasoning_tokens,
            budget_delta_hinglish_en=budget_delta,
            error_bound=None if laya_dispatch else error_bound,
            calibration_n=n_cal,
            laya_routing=laya,
        )

    async def handle(self, request: ChatCompletionRequest) -> ChatCompletionResponse:
        user_text = self._last_user_text(request)
        compressed = await self.compressor.compress(user_text)
        decision, preview = await self.decide_route(user_text, compressed.compressed)
        dispatch = await self.router.dispatch_query(
            compressed.compressed, temperature=request.temperature, max_tokens=request.max_tokens, decision=decision,
        )
        meta = self.build_meta(compressed, dispatch, user_text, preview)

        response = ChatCompletionResponse(
            id=dispatch.task_id,
            created=int(time.time()),
            model=dispatch.model_routed,
            choices=[
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": dispatch.response},
                    "finish_reason": "stop",
                }
            ],
            usage={
                "prompt_tokens": dispatch.prompt_tokens,
                "completion_tokens": dispatch.completion_tokens,
                "total_tokens": dispatch.prompt_tokens + dispatch.completion_tokens,
            },
            x_gateway=meta,
        )
        if self.settings.log_requests:
            try:
                user_id = request.user or "anonymous"
                get_log_db().log(
                    user_id=user_id,
                    original_tokens=compressed.token_original,
                    compressed_tokens=compressed.token_compressed,
                    model_routed=dispatch.model_routed,
                    estimated_cost_savings=float(meta.estimated_cost_savings_usd),
                    task_id=dispatch.task_id,
                    compressed_prompt=compressed.compressed,
                    tier=dispatch.tier,
                    difficulty_score=dispatch.score,
                )
            except Exception:
                pass
        return response

    @staticmethod
    def _last_user_text(request: ChatCompletionRequest) -> str:
        for msg in reversed(request.messages):
            if msg.role == "user":
                if isinstance(msg.content, str):
                    return msg.content
                parts = [p.get("text", "") for p in msg.content if isinstance(p, dict)]
                return " ".join(parts)
        raise ValueError("No user message provided.")


@lru_cache
def get_log_db() -> LogDB:
    return LogDB(get_settings().pilot_db)

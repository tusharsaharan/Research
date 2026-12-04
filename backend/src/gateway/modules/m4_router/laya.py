"""Local, frozen Codeforces choice head for the experimental Laya router."""
from __future__ import annotations

from hashlib import file_digest
from math import isfinite
from pathlib import Path
from threading import Lock

TARGET_MODEL = "qwen3.6:35b"
THRESHOLD = 0.5
CHECKPOINT = "laya-codeforces-200-v1"
HEAD_PREFIXES = ("head.", "scorer.", "type_emb.")
HEAD_HASH = "b3f1ac2b9aac8a6e82ed6396cfeb517d60e824134689c002a28942490afe3d70"
GENERAL_HEAD_HASH = "3476054c83650ccaccd00de3ce77025eab0e152d2abb76b475ef985726d304de"
BASE_HASHES = {
    "rl_agent_config.json": "ae287b56bbcf5f8c4f4541ae9dfd00c914c4c48b940b8398c3058af37ba92bbd",
    "model.safetensors": "891102d372688fc2a094dac56a384bc537b87c63f21f9f3dac0be2b7cbc8d86c",
    "tokenizer/tokenizer.json": "6c8aaa9a542084f2457eab775d4eeb51f92a70c0fd9de28d5edb0ddec3c08d30",
    "tokenizer/tokenizer_config.json": "50044de60daaa73df97d262e15a40d4faf0160e7d742df64b377877a1320dd12",
    "encoder/config.json": "bf3ab80598fdccf414855a2ce80f22859e4492d06ca8a62ddd1cfb63972f8979",
}
# Frozen by eval_laya_codeforces.py for the 200-problem choice head.
QUESTIONS = {"qwen_fails": {
    "type": "choice",
    "instructions": (
        "Will Qwen 3.6 35B produce a C++17 solution that passes all hidden Codeforces judge "
        "tests for this problem in one attempt?"
    ),
    "criteria": {"Pass": "Qwen is likely to produce a correct and efficient solution.",
                 "Fail": "Qwen is likely to produce a solution that fails judging."},
}}
# Frozen by finetune_laya_general.py for the mixed-domain choice head.
GENERAL_QUESTIONS = {"qwen_fails": {
    "type": "choice",
    "instructions": (
        "Can Qwen 3.6 35B answer this user request correctly in one attempt? For a programming "
        "problem, require a working C++17 solution. For a math question, require the correct "
        "answer. For ordinary conversation, require a useful, on-topic response."
    ),
    "criteria": {"Pass": "Qwen is likely to meet the request correctly without a premium model.",
                 "Fail": "Qwen is likely to give an incorrect, incomplete, or unusable answer."},
}}


def _verify(path: Path, checksum: str) -> None:
    with path.open("rb") as file:
        if file_digest(file, "sha256").hexdigest() != checksum:
            raise ValueError(f"Unexpected Laya artifact checksum for {path.name}")


class LayaScorer:
    def __init__(self, base: Path, head: Path, device: str, *, general: bool = False) -> None:
        self.base = base
        self.head = head
        self.device = device
        self.checkpoint = "laya-general-v1" if general else CHECKPOINT
        self._head_hash = GENERAL_HEAD_HASH if general else HEAD_HASH
        self._questions = GENERAL_QUESTIONS if general else QUESTIONS
        self._lock = Lock()
        self._agent = None
        self._load_failed = False

    def _load(self):
        import laya
        from safetensors.torch import load_file

        for path, checksum in BASE_HASHES.items():
            _verify(self.base / path, checksum)
        _verify(self.head, self._head_hash)
        agent = laya.load(str(self.base.resolve()), device=self.device)
        if agent.device.type != self.device:
            raise RuntimeError(f"Could not initialize Laya on {self.device}")
        head = load_file(str(self.head))
        expected = {k for k, _ in agent.model.named_parameters() if k.startswith(HEAD_PREFIXES)}
        if head.keys() != expected:
            raise ValueError("Laya checkpoint keys differ from the expected choice-head parameters")
        agent.model.load_state_dict(head, strict=False)
        agent.model.eval()
        return agent

    def score(self, text: str) -> float:
        with self._lock:
            if self._load_failed:
                raise RuntimeError("Laya initialization failed. Restart after correcting its configuration.")
            if self._agent is None:
                try:
                    self._agent = self._load()
                except Exception:
                    self._load_failed = True
                    raise
            result, = self._agent.predict_batch([text], self._questions, batch_size=1, sort_by_length=True)
            score = float(result["answers"]["qwen_fails"]["probabilities"]["Fail"])
            if self._agent.device.type != self.device or not isfinite(score) or not 0 <= score <= 1:
                raise ValueError("Invalid Laya device or failure score")
            return score

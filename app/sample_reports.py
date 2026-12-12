"""Curated examples available without remote search or inference."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Reference:
    title: str
    url: str
    finding: str

    @property
    def provider(self) -> str:
        return "arxiv" if self.url.startswith("https://arxiv.org/") else "web"


@dataclass(frozen=True)
class Example:
    scope: str
    answer: str
    references: tuple[Reference, ...]
    questions: tuple[str, ...]
    next_step: str


MEMORY = Example(
    "How FlashAttention reduces memory use",
    "FlashAttention computes exact attention in small tiles. It avoids storing a full "
    "sequence-by-sequence matrix of attention weights in GPU memory.",
    (
        Reference(
            "FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness",
            "https://arxiv.org/abs/2205.14135",
            "Each tile fits in fast on-chip SRAM. For each query row the kernel updates a running "
            "maximum, a softmax normalization sum and a weighted output. It rescales earlier contributions "
            "as new keys arrive, so it can discard each score tile. The backward pass recomputes "
            "intermediate values instead of reading a saved matrix from high-bandwidth memory.",
        ),
        Reference(
            "FlashAttention project · Memory savings",
            "https://github.com/Dao-AILab/flash-attention",
            "With head size fixed, attention memory grows linearly with sequence length. "
            "Dense attention still compares every query with every key, so arithmetic remains quadratic.",
        ),
    ),
    ("Which intermediate arrays disappear?", "How does the cost change with sequence length?"),
    "Consider one head and 4,096 tokens. One dense matrix of 16-bit scores would occupy "
    "4,096 × 4,096 × 2 bytes = **32 MiB**. Doubling the sequence to 8,192 tokens would take "
    "**128 MiB** for that matrix alone. This calculation illustrates the storage avoided. "
    "Actual peak savings depend on the rest of the model.",
)

VERSIONS = Example(
    "FlashAttention-2 and FlashAttention-3 on Hopper",
    "Both versions tile attention to reduce memory traffic. FlashAttention-2 distributes work more evenly. "
    "FlashAttention-3 overlaps data movement and computation on Hopper GPUs and adds an FP8 path.",
    (
        Reference(
            "FlashAttention-2: Faster Attention with Better Parallelism and Work Partitioning",
            "https://arxiv.org/abs/2307.08691",
            "FlashAttention-2 splits work within one attention head across multiple thread blocks. "
            "Inside a block, warps handle different query rows, reducing communication through shared memory.",
        ),
        Reference(
            "FlashAttention-3: Fast and Accurate Attention with Asynchrony and Low-precision",
            "https://arxiv.org/abs/2407.08608",
            "FlashAttention-3 uses Hopper’s Tensor Memory Accelerator to load tiles while other warps "
            "compute matrix products. The kernel can overlap softmax for one tile with a matrix product for another. "
            "FP8 offers more throughput at lower precision.",
        ),
        Reference(
            "Tri Dao · FlashAttention-3 on Hopper",
            "https://tridao.me/blog/2024/flash3/",
            "The authors report up to 740 TFLOP/s in FP16 and nearly 1.2 PFLOP/s in FP8 on an H100. "
            "These are attention kernel results. FP8 has lower precision, so the authors use block quantization "
            "and techniques to reduce the effect of outliers.",
        ),
    ),
    ("How does each version schedule tiles?", "What does FP8 change for accuracy and throughput?"),
    "Compare both kernels in FP16 on the same Hopper device before switching to FP8. "
    "Keep sequence length, batch size, head size and masking fixed. Check output error against a "
    "higher-precision reference and time the entire model step to see whether a faster kernel helps.",
)

SQLITE = Example(
    "Durable SQLite state at the edge",
    "Use SQLite WAL for local reads and writes on a single device. Add Litestream for off-device "
    "recovery or use a Turso embedded replica when several devices need local reads from a shared primary.",
    (
        Reference(
            "SQLite · Write-Ahead Logging",
            "https://www.sqlite.org/wal.html",
            "WAL appends changes to a local log. Readers can keep a consistent snapshot while a writer "
            "commits, but there is still only one writer at a time. Checkpoints copy changes back "
            "into the database. Losing the host can take both files with it.",
        ),
        Reference(
            "Litestream · How it works",
            "https://litestream.io/how-it-works/",
            "Litestream copies SQLite changes to external storage for recovery. A device can fail "
            "before its latest changes replicate. Test a restore and compare the last recovered "
            "agent event with the last committed event.",
        ),
        Reference(
            "Turso · Embedded Replicas",
            "https://docs.turso.tech/features/embedded-replicas/introduction",
            "With a standard libSQL embedded replica, reads run locally and writes go to the remote "
            "primary. A disconnected device can still read its last synced state. If writes must "
            "succeed offline, evaluate a local write queue or a dedicated offline sync design.",
        ),
    ),
    ("Must writes work offline?", "How much state can be lost after device failure?"),
    "For an agent that must resume after a crash, save a checkpoint and a stable action ID in the "
    "same transaction. Test a restart between an external action and its acknowledgement. "
    "Use the action ID to prevent a retry from repeating the side effect.",
)

ISOLATION = Example(
    "Firecracker and gVisor for untrusted Python",
    "Firecracker runs a workload behind a virtual machine boundary with its own Linux kernel. "
    "gVisor handles application system calls in a userspace kernel. The choice depends on host "
    "support for virtualization and the Linux features your Python packages need.",
    (
        Reference(
            "Firecracker · Lightweight virtualization for serverless computing",
            "https://firecracker-microvm.github.io/",
            "Firecracker uses Linux KVM and a minimal virtual device model to run microVMs. "
            "Each guest has its own kernel. Plan for KVM access, a guest image and a lifecycle "
            "for creating and retiring each instance.",
        ),
        Reference(
            "gVisor · Architecture guide",
            "https://gvisor.dev/docs/architecture_guide/intro/",
            "The gVisor Sentry implements the application-facing Linux system call interface in "
            "userspace. Test native Python extensions and any workload that depends on less common "
            "kernel functionality before choosing this runtime.",
        ),
        Reference(
            "gVisor · Performance guide",
            "https://gvisor.dev/docs/architecture_guide/performance/",
            "Crossing the sandbox boundary adds work to system calls. A CPU-heavy numerical task "
            "and a Python script that imports thousands of small files can therefore behave differently.",
        ),
    ),
    ("Which isolation boundary does each runtime use?", "Which packages and workload patterns must work?"),
    "Use the same Python environment to compare a cold import, a file-heavy job and a CPU-heavy job. "
    "Record startup time, memory per concurrent job and unsupported operations separately. "
    "Apply resource limits and restrict credentials and network access in either design.",
)


def match_example(topic: str) -> Example | None:
    query = topic.casefold()
    if re.search(r"\bflash[\s-]*attention[23]?\b", query):
        versions = set(re.findall(r"attention[- ]?([23])\b", query))
        if versions == {"2", "3"} or re.search(r"\b(fp8|throughput|hopper|parallelism)\b", query):
            return VERSIONS
        if re.search(r"\b(memory|sram|hbm|tiling|tiles|space complexity)\b", query):
            return MEMORY
    if re.search(r"\bsqlite\b", query) and re.search(r"\b(wal|durability|edge|litestream|turso)\b", query):
        return SQLITE
    if re.search(r"\bfirecracker\b", query) and re.search(r"\bgvisor\b", query):
        return ISOLATION
    return None


def sample_report(
    topic: str, providers: list[str], depth: str
) -> tuple[str, list[str], list[dict[str, Any]], str]:
    """Build a sample from matching references or a plan with zero evidence."""
    example = match_example(topic)
    refs = [ref for ref in example.references if ref.provider in providers] if example else []
    if not example or not refs:
        if example:
            needed = "Web or arXiv" if example in (MEMORY, VERSIONS) else "Web"
            reason = f"This sample needs {needed} sources. Enable {needed} and run the question again."
        else:
            reason = (
                "The offline demo has no saved answer for this question. Try one of the example topics "
                "or run live research with B3IQ configured."
            )
        questions = [
            "Which terms, time period and constraints should the answer cover?",
            "Which primary sources can establish the facts?",
            "What evidence would challenge the leading explanation?",
        ]
        report = (
            f"## Research plan\n\n{reason} No sources were retrieved.\n\n"
            "## Questions to investigate\n\n" + "\n".join(f"- {q}" for q in questions)
        )
        return reason, questions, [], report

    rows = [
        {
            "citation_index": i,
            "provider": ref.provider,
            "title": ref.title,
            "url": ref.url,
            "snippet": ref.finding,
            "content_markdown": ref.finding,
            "scraped": False,
        }
        for i, ref in enumerate(refs, 1)
    ]
    citations = " ".join(f"[{row['citation_index']}]" for row in rows)
    sections = [f"## Executive Summary\n\n{example.answer} {citations}"]
    if depth == "deep":
        details = "\n\n".join(f"{row['snippet']} [{row['citation_index']}]" for row in rows)
        sections.append(f"## {example.scope}\n\n{details}")
        heading = "Worked example" if example is MEMORY else "How to evaluate it"
        sections.append(f"## {heading}\n\n{example.next_step}")
    return example.scope, list(example.questions), rows, "\n\n".join(sections)



def sample_followup(dossier: dict[str, Any], question: str) -> str:
    """Show the closest saved note only when the question shares a substantive term."""
    if (dossier.get("telemetry") or {}).get("sample_kind") == "reference":
        terms = set(re.findall(r"\b(?:[a-z0-9]{4,}|fp8|wal|kvm)\b", question.casefold()))
        terms -= {
            "what", "when", "where", "which", "from", "does", "that", "this", "with", "have", "about",
            "your", "more", "give", "would", "there", "could", "other", "some", "they", "their", "should",
        }
        best = None
        score = 0
        for source in dossier.get("sources") or []:
            words = re.findall(r"[a-z0-9]+", source["snippet"].casefold())
            overlap = len(terms.intersection(words))
            if overlap > score:
                score, best = overlap, source
        if best:
            return (
                f"**Related sample note**\n\n{best['snippet']} [{best['citation_index']}]\n\n"
                "The offline demo can only show saved notes."
            )
    return (
        "The offline demo cannot research a follow-up. Run live research with B3IQ configured "
        "to investigate this question."
    )

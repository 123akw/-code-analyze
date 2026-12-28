from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from pathlib import Path

from code_analyze.backend import Backend, BackendError
from code_analyze.chunks import Chunk, make_chunks, marks
from code_analyze.config import Config
from code_analyze.files import SourceFile, file_lines, write_json
from code_analyze.gitio import git_output
from code_analyze.knowledge import LAYER_CN, Item, checklist_version
from code_analyze.metrics import Func, measure_file
from code_analyze.validate import FINDINGS_SCHEMA, SEVERITIES, Finding, dedupe, validate

_TEMPLATE = Path(__file__).resolve().parent / "knowledge" / "prompt_deep.md"
_STATE_VERSION = 1
MAX_FAILURES_IN_A_ROW = 2


@dataclass
class FileDeep:
    path: str
    status: str                       # checked | partial
    digest: str
    commit: str | None
    checked_at: str
    backend: str
    covered: list[tuple[int, int]]
    uncovered: list[tuple[int, int]]
    findings: list[Finding]
    dropped: int


def ensure_state_dir(state_dir: Path) -> Path:
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    ignore = state_dir / ".gitignore"
    if not ignore.exists():
        ignore.write_text("cache/\nreport.json\n", encoding="utf-8")
    return state_dir


def keep_aside(path: Path) -> None:
    """要盖掉一个读不懂的文件（合并冲突留下了标记，或者是别的版本写的）之前，先另存成 <名字>.broken，别让里面的记录无声消失。"""
    try:
        path.replace(path.with_name(path.name + ".broken"))
    except OSError:
        pass


def _known(cls, raw: dict) -> dict:
    """只取这个版本认识的字段：同事用的新版可能多写了几样。"""
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in raw.items() if k in names}


def _finding_from(raw: dict) -> Finding:
    f = Finding(**_known(Finding, raw))
    if f.severity not in SEVERITIES or f.layer not in LAYER_CN:
        raise ValueError("不认识的严重程度或层")
    return f


def _file_deep_from(raw: dict) -> FileDeep:
    known = _known(FileDeep, raw)
    known.update(covered=[tuple(r) for r in raw["covered"]], uncovered=[tuple(r) for r in raw["uncovered"]],
                 findings=[_finding_from(f) for f in raw["findings"]])
    return FileDeep(**known)


def prompt_version() -> str:
    """提示词模板的指纹。提示词改了口径，以前按老口径查出来的缓存就不能再用。"""
    try:
        return hashlib.sha256(_TEMPLATE.read_bytes()).hexdigest()[:12]
    except OSError:
        return ""


def _key(parts: list) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()


def _shift(raw: list, by: int) -> list:
    return [{**r, "line": r["line"] + by} if isinstance(r, dict) and type(r.get("line")) is int else r for r in raw] if by else raw


class DeepStore:
    def __init__(self, state_dir: Path):
        self.state_dir = Path(state_dir)
        self.chunk_dir = self.state_dir / "cache" / "chunks"
        self.cuts_dir = self.state_dir / "cache" / "cuts"
        self.state_file = self.state_dir / "state.json"

    def _cuts_file(self, path: str) -> Path:
        return self.cuts_dir / f"{_key([path])}.json"

    def plan(self, sf: SourceFile, funcs: tuple[Func, ...], max_lines: int, force: bool = False) -> list[Chunk]:
        """这个文件切成哪几块。上次查过的话，没变的块照上次的切法，好接着用上次的答案。"""
        before: list[dict] = []
        if not force:
            try:
                before = [{"size": int(m["size"]), "digest": str(m["digest"]), "first": str(m["first"]), "last": str(m["last"])}
                          for m in json.loads(self._cuts_file(sf.path).read_text(encoding="utf-8"))]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return make_chunks(sf, funcs, max_lines, before)

    def remember_plan(self, sf: SourceFile, chunks: list[Chunk]) -> None:
        ensure_state_dir(self.state_dir)
        self.cuts_dir.mkdir(parents=True, exist_ok=True)
        write_json(self._cuts_file(sf.path), marks(chunks, file_lines(sf)))

    def chunk_key(self, chunk: Chunk, checklist_ver: str, backend_id: str, declarations: list[str]) -> str:
        """认内容，不认行号：文件开头多一行，后面没变的代码不用重查。"""
        return _key([chunk.file, chunk.digest, checklist_ver, backend_id, sorted(declarations), prompt_version()])

    def old_chunk_key(self, chunk: Chunk, checklist_ver: str, backend_id: str, declarations: list[str]) -> str:
        """0.1.6 和更早的版本连行号一起记。那时花额度查出来的答案接着用。"""
        return _key([chunk.file, chunk.start, chunk.end, chunk.digest, checklist_ver, backend_id, sorted(declarations), prompt_version()])

    def _read(self, key: str) -> dict | None:
        try:
            saved = json.loads((self.chunk_dir / f"{key}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return saved if isinstance(saved, dict) and isinstance(saved.get("raw"), list) else None

    def read_chunk(self, chunk: Chunk, *ctx) -> list | None:
        """上次对这段代码的回答；没有就是 None。代码挪了位置的，行号跟着挪。"""
        saved = self._read(self.chunk_key(chunk, *ctx))
        if saved is None:
            saved = self._read(self.old_chunk_key(chunk, *ctx))
            return None if saved is None else saved["raw"]
        start = saved.get("start")
        return _shift(saved["raw"], chunk.start - start) if type(start) is int else saved["raw"]

    def write_chunk(self, chunk: Chunk, raw: list, *ctx) -> None:
        ensure_state_dir(self.state_dir)
        self.chunk_dir.mkdir(parents=True, exist_ok=True)
        write_json(self.chunk_dir / f"{self.chunk_key(chunk, *ctx)}.json", {"raw": raw, "start": chunk.start})

    def drop_chunk(self, chunk: Chunk, *ctx) -> None:
        for key in (self.chunk_key(chunk, *ctx), self.old_chunk_key(chunk, *ctx)):
            try:
                (self.chunk_dir / f"{key}.json").unlink()
            except OSError:
                pass

    def cached_chunks(self, chunks: list[Chunk], checklist_ver: str, backend_id: str, declarations: list[str]) -> set[Chunk]:
        return {c for c in chunks if self.read_chunk(c, checklist_ver, backend_id, declarations) is not None}

    def _read_state(self) -> dict[str, FileDeep] | None:
        """没有这个文件是 {}；有但读不懂是 None。"""
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            return {path: _file_deep_from(fd) for path, fd in raw["files"].items()} if raw.get("version") == _STATE_VERSION else None
        except OSError:
            return {}
        except (ValueError, KeyError, TypeError, AttributeError):
            return None

    def load_state(self) -> dict[str, FileDeep]:
        return self._read_state() or {}

    def save_state(self, state: dict[str, FileDeep]) -> None:
        ensure_state_dir(self.state_dir)
        if self._read_state() is None:
            keep_aside(self.state_file)
        write_json(self.state_file, {"version": _STATE_VERSION, "files": {p: asdict(fd) for p, fd in state.items()}})

    def save_file(self, fd: FileDeep) -> None:
        state = self.load_state()
        state[fd.path] = fd
        self.save_state(state)


def declarations_of(cfg: Config) -> list[str]:
    return [f"alert:{x}" for x in cfg.alert_entrypoints] + [f"guard:{x}" for x in cfg.guard_helpers]


def _checklist_text(items: list[Item]) -> str:
    out = []
    for i in items:
        tag = "，系统层面" if i.system_level else ""
        out.append(f"### {i.id} {i.name}（{LAYER_CN[i.layer]}层，缺省严重程度 {i.severity}{tag}）\n"
                   f"模式：{i.pattern}\n"
                   "怎么认出来：\n" + "\n".join(f"- {x}" for x in i.look_for) + "\n"
                   "不算问题：\n" + "\n".join(f"- {x}" for x in i.not_a_problem) + "\n"
                   f"真实病例：{i.case}")
    return "\n\n".join(out)


def build_prompt(items: list[Item], chunk: Chunk, cfg: Config, code_lines: list[str] | None = None) -> str:
    decl = []
    if cfg.alert_entrypoints:
        decl.append("这个项目发告警、发通知用的是：" + "、".join(f"`{x}`" for x in cfg.alert_entrypoints) + "。调用了它们就算有主动通知。")
    if cfg.guard_helpers:
        decl.append("这个项目做防重复、重试、超时等防护用的是：" + "、".join(f"`{x}`" for x in cfg.guard_helpers) + "。用了它们就算有对应的防护。")
    code = ""
    if code_lines is not None:
        body = "\n".join(f"{n}: {code_lines[n - 1]}" for n in range(chunk.start, min(chunk.end, len(code_lines)) + 1))
        code = f"## 范围内的代码（每行开头是行号，不属于代码）\n\n<code>\n{body}\n</code>"
    filled = {"file": chunk.file, "start": str(chunk.start), "end": str(chunk.end),
              "declarations": ("## 项目的约定\n\n" + "\n".join(decl)) if decl else "", "checklist": _checklist_text(items), "code": code}
    text = _TEMPLATE.read_text(encoding="utf-8")
    for key in ("declarations", "checklist", "file", "start", "end"):     # code 最后填，里面出现 {{…}} 也不会被再次替换
        text = text.replace("{{" + key + "}}", filled[key])
    return text.replace("{{code}}", filled["code"]).strip() + "\n"


def head_commit(root: Path) -> str | None:
    out = (git_output(root, "rev-parse", "HEAD") or b"").decode("ascii", errors="replace").strip()
    return out if len(out) in (40, 64) and all(c in "0123456789abcdef" for c in out) else None


def _merge(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def run_deep(root: Path, targets: list[SourceFile], *, backend: Backend, items: list[Item], cfg: Config,
             store: DeepStore, force: bool = False, on_event=None, should_stop=None) -> list[FileDeep]:
    emit = on_event or (lambda e: None)
    version, decls, by_id = checklist_version(items), declarations_of(cfg), {i.id: i for i in items}
    plan = []
    for sf in targets:
        funcs = measure_file(sf)
        chunks = store.plan(sf, funcs, cfg.chunk_max_lines, force)
        store.remember_plan(sf, chunks)
        plan.append((sf, funcs, file_lines(sf), chunks))
    every = [c for _, _, _, chunks in plan for c in chunks]
    ctx = (version, backend.id, decls)
    if force:           # 全部重查：先把旧答案扔掉。中途断了再接着查，只会用到这次新查的，不拿旧的充数，也不重花额度
        for c in every:
            store.drop_chunk(c, *ctx)
    cached_now = len(store.cached_chunks(every, *ctx))
    emit({"event": "start", "chunks": len(every), "cached": cached_now})

    commit, done, failures, halted = head_commit(root), 0, 0, False
    results: list[FileDeep] = []
    for sf, funcs, lines, chunks in plan:
        covered, uncovered, found, dropped = [], [], [], 0
        for chunk in chunks:
            if not halted and should_stop is not None and should_stop():
                halted = True
            raw = store.read_chunk(chunk, *ctx)
            was_cached = raw is not None
            if halted and not was_cached:       # 停下以后不再问 AI；以前查过的照样算数
                uncovered.append((chunk.start, chunk.end))
                continue
            if raw is None:
                try:
                    answer = backend.analyze(prompt=build_prompt(items, chunk, cfg, lines), schema=FINDINGS_SCHEMA,
                                             cwd=Path(root), timeout_s=cfg.deep_timeout_s)
                    raw = answer.get("findings") if isinstance(answer, dict) else None
                    if not isinstance(raw, list):
                        raise BackendError("bad_output", "AI 返回的结果里没有发现列表")
                except Exception as e:
                    if not isinstance(e, BackendError):     # 后端出了没想到的错：只丢这一块，不让整次深查崩掉
                        e = BackendError("failed", f"AI 这一块出了意外的错（{type(e).__name__}）")
                    if e.kind == "not_found":
                        raise e
                    if e.kind == "stopped":                 # 使用者叫停的：不算失败，后面的也不查了
                        uncovered.append((chunk.start, chunk.end))
                        halted = True
                        continue
                    emit({"event": "error", "kind": e.kind, "message": str(e)})
                    uncovered.append((chunk.start, chunk.end))
                    failures += 1
                    if failures >= MAX_FAILURES_IN_A_ROW:
                        halted = True
                    continue
                store.write_chunk(chunk, raw, *ctx)
            failures = 0
            kept, lost = validate(raw, chunk, lines, funcs, by_id)
            found += kept
            dropped += lost
            covered.append((chunk.start, chunk.end))
            done += 1
            emit({"event": "chunk", "file": sf.path, "done": done, "total": len(every), "findings": len(kept), "cached": was_cached})
        fd = FileDeep(
            path=sf.path, status="partial" if uncovered else "checked", digest=sf.digest, commit=commit,
            checked_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), backend=backend.id,
            covered=_merge(covered), uncovered=_merge(uncovered), findings=sorted(dedupe(found), key=lambda f: f.line), dropped=dropped)
        # 这次一块都没查成：以前有过结果就留着以前的；以前也没有，就不留「查过」的痕迹（不然会显示成满分）
        if fd.covered or not chunks:
            store.save_file(fd)
        results.append(fd)
        emit({"event": "file", "path": sf.path, "status": fd.status})
    return results

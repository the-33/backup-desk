"""Per-profile rules. Backup rules override the complete Git rule hierarchy.

Traversal must not prune ignored directories: a backup inclusion can recover a
file in a directory ignored by Git. No rule overrides reserved paths or links.
"""
from __future__ import annotations
from dataclasses import dataclass
import re
from pathlib import Path
from pathspec import GitIgnoreSpec, PathSpec
from pathspec.patterns.gitignore.spec import GitIgnoreSpecPattern
from . import platform_io as io

MAX_RULE_BYTES = 1024 * 1024


def compile_backup(text):
    if not isinstance(text, str) or len(text.encode('utf-8')) > MAX_RULE_BYTES:
        raise ValueError('El .bckignore no es válido o supera 1 MiB')
    if '\x00' in text:
        raise ValueError('El .bckignore contiene un carácter NUL')
    # PathSpec, not GitIgnoreSpec: the last matching Backup Desk rule wins,
    # including negations within a previously excluded parent directory.
    try: return PathSpec.from_lines(GitIgnoreSpecPattern, text.splitlines(), backend='simple')
    except re.error as ex: raise ValueError(f'Patrón .bckignore no válido: {ex}') from ex


def read_rule_file(path: Path):
    io.check_components(path)
    try:
        with io.stable_reader(path) as f:
            data = f.read(MAX_RULE_BYTES + 1)
    except FileNotFoundError:
        return None
    if len(data) > MAX_RULE_BYTES:
        raise ValueError(f'Archivo de reglas demasiado grande: {path.name}')
    text = data.decode('utf-8-sig')
    if '\x00' in text:
        raise ValueError(f'Archivo de reglas con NUL: {path.name}')
    return text


@dataclass(frozen=True)
class RuleDecision:
    excluded: bool
    origin: str = ''
    line: int | None = None


class IgnoreRules:
    def __init__(self, backup='', respect_gitignore=False):
        self.backup = compile_backup(backup)
        self.respect_gitignore = respect_gitignore
        self.git = {}
        self._directory_cache = {}

    def enter(self, rel, directory):
        """Called in top-down walk order, including excluded directories."""
        if not self.respect_gitignore:
            return
        rel = rel.strip('/')
        if rel and self._git_decision(rel, True).excluded:
            # Git does not read ignore files within an ignored directory.
            return
        text = read_rule_file(Path(directory) / '.gitignore')
        if text is not None:
            self.git[rel] = GitIgnoreSpec.from_lines(text.splitlines(), backend='simple')

    @staticmethod
    def _check_git(spec, local, directory):
        if not directory:
            return spec.check_file(local)
        path = local + '/'
        # A trailing /** matches contents, not the directory itself; pathspec
        # accepts the trailing slash as a match, so exclude this special case
        # when testing ancestor traversal.
        patterns = []
        adjusted = False
        for p in spec.patterns:
            match = p.match_file(path) if p.include is not None else None
            raw = p.pattern if isinstance(p.pattern, str) else ''
            if match and raw.rstrip().endswith('/**') and not p.match_file(local) and match.match.end() == len(path):
                patterns.append(GitIgnoreSpecPattern('')); adjusted = True
            else:
                patterns.append(p)
        return (GitIgnoreSpec(patterns, backend='simple') if adjusted else spec).check_file(path)

    def _git_at(self, rel, directory):
        decision = RuleDecision(False)
        parts = rel.split('/')
        for depth in range(len(parts)):
            scope = '/'.join(parts[:depth])
            spec = self.git.get(scope)
            if spec is None:
                continue
            result = self._check_git(spec, '/'.join(parts[depth:]), directory)
            if result.include is not None:
                decision = RuleDecision(bool(result.include), (scope+'/' if scope else '')+'.gitignore', result.index+1)
        return decision

    def _git_directory(self, rel):
        if rel not in self._directory_cache:
            self._directory_cache[rel]=self._git_at(rel,True)
        return self._directory_cache[rel]

    def _git_decision(self, rel, directory):
        parts = rel.split('/')
        for depth in range(1, len(parts)):
            parent = self._git_directory('/'.join(parts[:depth]))
            if parent.excluded:
                return parent
        return self._git_directory(rel) if directory else self._git_at(rel, False)

    def decide(self, rel, directory=False):
        rel = rel.strip('/')
        if not rel:
            return RuleDecision(False)
        result = self.backup.check_file(rel + ('/' if directory else ''))
        if result.include is not None:
            return RuleDecision(bool(result.include), '.bckignore', result.index+1)
        if self.respect_gitignore:
            return self._git_decision(rel, directory)
        return RuleDecision(False)

"""tree-sitter로 소스 파일에서 함수/메서드 단위를 뽑는다."""
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from tree_sitter_language_pack import get_parser

EXT_LANG = {
    ".py": "python", ".ts": "typescript", ".tsx": "tsx", ".js": "javascript", ".jsx": "javascript",
    ".mjs": "javascript", ".java": "java", ".kt": "kotlin", ".dart": "dart", ".cs": "csharp",
    ".go": "go", ".swift": "swift", ".rs": "rust", ".cpp": "cpp", ".cc": "cpp", ".c": "c", ".php": "php",
}

SKIP_DIRS = {
    "node_modules", "venv", ".venv", "env", "dist", "build", "out", "vendor", "__pycache__", ".next", ".nuxt",
    "site-packages", "Pods", ".gradle", "target", "migrations", "Library", "Packages", "ThirdParty", "Plugins",
    "generated", "__generated__", ".dart_tool", "coverage", ".expo", "android/app/build", "bin", "obj",
}
SKIP_FILE_RE = re.compile(
    r"(\.min\.|\.bundle\.|\.d\.ts$|\.g\.dart$|\.freezed\.dart$|_pb2|\.pb\.|generated|"
    r"(^|/)(setupTests|reportWebVitals|vite-env\.d|next-env\.d)\.)", re.I)
TEST_FILE_RE = re.compile(r"(^|/)(tests?|__tests__|spec|androidTest|testing)(/|$)|(_test|\.test|\.spec|Test|Tests)\.\w+$")
MAX_FILE_BYTES = 200_000

FUNC_TYPES = {
    "python": {"function_definition"},
    "typescript": {"function_declaration", "method_definition", "generator_function_declaration"},
    "tsx": {"function_declaration", "method_definition", "generator_function_declaration"},
    "javascript": {"function_declaration", "method_definition", "generator_function_declaration"},
    "java": {"method_declaration", "constructor_declaration"},
    "kotlin": {"function_declaration"},
    "csharp": {"method_declaration", "constructor_declaration", "local_function_statement"},
    "go": {"function_declaration", "method_declaration"},
    "swift": {"function_declaration", "init_declaration"},
    "rust": {"function_item"},
    "cpp": {"function_definition"},
    "c": {"function_definition"},
    "php": {"function_definition", "method_declaration"},
    "dart": set(),
}
CONTAINER_TYPES = {
    "class_definition", "class_declaration", "abstract_class_declaration", "interface_declaration",
    "object_declaration", "enum_declaration", "struct_declaration", "impl_item", "class", "record_declaration",
    "protocol_declaration", "extension_declaration", "class_specifier", "struct_specifier", "trait_item",
    "mixin_declaration", "extension_type_declaration",
}
JS_LANGS = {"typescript", "tsx", "javascript"}


@dataclass
class Unit:
    path: str
    language: str
    kind: str
    name: str
    qualified_name: str
    start_line: int
    end_line: int
    code: str
    signature: str
    code_hash: str = ""
    norm_hash: str = ""
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        self.code_hash = hashlib.sha256(self.code.encode()).hexdigest()
        self.norm_hash = hashlib.sha256(re.sub(r"\s+", "", self.code).encode()).hexdigest()

    @property
    def loc(self):
        return self.end_line - self.start_line + 1


def is_source_file(path: str) -> bool:
    p = PurePosixPath(path)
    if p.suffix.lower() not in EXT_LANG:
        return False
    if any(part in SKIP_DIRS or part.startswith(".") for part in p.parts[:-1]):
        return False
    return not SKIP_FILE_RE.search(path)


def is_test_file(path: str) -> bool:
    return bool(TEST_FILE_RE.search(path))


def _text(node, src: bytes) -> str:
    return src[node.start_byte:node.end_byte].decode("utf-8", "replace")


def _name(node, src: bytes):
    n = node.child_by_field_name("name")
    if n is None:
        for c in node.children:
            if c.type in ("identifier", "simple_identifier", "type_identifier", "property_identifier", "name"):
                n = c
                break
    return _text(n, src) if n is not None else None


def _signature(code: str) -> str:
    head = code.split("{", 1)[0] if "{" in code.split("\n", 1)[0] else code.split("\n", 1)[0]
    return " ".join(head.split())[:300]


def extract_units(path: str, src: bytes) -> list[Unit]:
    lang = EXT_LANG[PurePosixPath(path).suffix.lower()]
    tree = get_parser(lang).parse(src)
    units: list[Unit] = []
    func_types = FUNC_TYPES[lang]
    src_lines = src.decode("utf-8", "replace").splitlines()

    def add(node, name, scope, kind, start_node=None):
        start = start_node or node
        code = "\n".join(src_lines[start.start_point[0]:node.end_point[0] + 1])
        qn = ".".join([*scope, name])
        if kind == "function" and scope:
            kind = "method"
        if lang in ("tsx", "javascript") and kind == "function" and name[:1].isupper() and "<" in code:
            kind = "component"
        units.append(Unit(path, lang, kind, name, qn, start.start_point[0] + 1, node.end_point[0] + 1,
                          code, _signature(code)))

    def walk(node, scope):
        t = node.type
        if t in CONTAINER_TYPES:
            name = _name(node, src) or "<anonymous>"
            for c in node.children:
                walk(c, [*scope, name])
            return
        if t in func_types:
            name = _name(node, src)
            if name:
                start = node.parent if node.parent is not None and node.parent.type == "decorated_definition" else None
                add(node, name, scope, "function", start)
            for c in node.children:
                walk(c, [*scope, name or "<anonymous>"])
            return
        if lang in JS_LANGS and t == "variable_declarator":
            value = node.child_by_field_name("value")
            if value is not None and value.type in ("arrow_function", "function_expression", "function"):
                name = _name(node, src)
                if name:
                    decl = node.parent if node.parent is not None else node
                    add(decl, name, scope, "function")
                    for c in value.children:
                        walk(c, [*scope, name])
                    return
        if lang == "dart" and t in ("function_signature", "method_signature"):
            body = node.next_named_sibling
            if body is not None and body.type == "function_body":
                sig = node if t == "function_signature" else next(
                    (c for c in node.named_children if "signature" in c.type), node)
                name = _name(sig, src)
                if name:
                    add(body, name, scope, "function", start_node=node)
                return
        for c in node.children:
            walk(c, scope)

    walk(tree.root_node, [])
    return units

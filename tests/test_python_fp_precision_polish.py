from __future__ import annotations

from mipdelta.delta import analyze_delta, audit_workspace


def test_not_implemented_override_stubs_suppressed_but_conditional_logic_fires():
    files = {
        "pkg/clients.py": """
class BaseClient:
    def rerank(self, query, documents, *, top_n=10):
        return (query, documents, top_n)

    async def arerank(self, query, documents, *, top_n=10):
        return (query, documents, top_n)

class BareStubClient(BaseClient):
    def rerank(self, *, query, documents, top_n=10):
        raise NotImplementedError("unsupported")

class DocstringStubClient(BaseClient):
    def rerank(self, *, query, documents, top_n=10):
        \"\"\"Not supported by this backend.\"\"\"
        raise NotImplementedError

    async def arerank(self, *, query, documents, top_n=10):
        \"\"\"Async stub.\"\"\"
        raise NotImplementedError("unsupported")

class ConditionalClient(BaseClient):
    def rerank(self, *, query, documents, top_n=10):
        if not documents:
            raise NotImplementedError("empty documents unsupported")
        return (query, documents[:top_n])
""",
    }
    findings = audit_workspace(files)
    override_hits = [
        (f.detector, f.symbol)
        for f in findings
        if f.detector == "override_signature_review"
    ]
    assert override_hits == [("override_signature_review", "ConditionalClient.rerank")]

    # Delta mode: adding a base parameter also suppresses NotImplementedError-only stubs
    # while still flagging conditional NotImplementedError overrides.
    before = {
        "pkg/clients.py": (
            "class Base:\n"
            "    def run(self, x):\n"
            "        return x\n\n"
            "class StubChild(Base):\n"
            "    def run(self, x):\n"
            "        '''Unsupported.'''\n"
            "        raise NotImplementedError('no')\n\n"
            "class RealChild(Base):\n"
            "    def run(self, x):\n"
            "        if x is None:\n"
            "            raise NotImplementedError('none')\n"
            "        return x + 1\n"
        )
    }
    after = {
        "pkg/clients.py": before["pkg/clients.py"].replace(
            "def run(self, x):\n        return x",
            "def run(self, x, *, strict=False):\n        return (x, strict)",
        )
    }
    delta_hits = [
        (f.detector, f.symbol)
        for f in analyze_delta(before, after)
        if f.detector == "override_signature_review"
    ]
    assert delta_hits == [("override_signature_review", "RealChild.run")]


def test_deprecation_sentinel_defaults_suppressed_while_plain_defaults_still_fire():
    files = {
        "pkg/settings.py": """
DEPRECATED = object()

class Sentinels:
    _DEPRECATED_ARG = object()

def apply_update(
    data,
    loader_identifier=None,
    is_secret="DeprecatedArgument",
    legacy_flag=DEPRECATED,
    old_mode=Sentinels._DEPRECATED_ARG,
    env=False,
    scroll_visible=True,
    retries=0,
    tag="",
):
    return (data, loader_identifier, is_secret, legacy_flag, old_mode, env, scroll_visible, retries, tag)

def update(
    data,
    loader_identifier=None,
    is_secret="DeprecatedArgument",
    legacy_flag=DEPRECATED,
    old_mode=Sentinels._DEPRECATED_ARG,
    env=False,
    scroll_visible=True,
    retries=0,
    tag="",
):
    return apply_update(data, loader_identifier=loader_identifier)
""",
    }
    findings = audit_workspace(files)
    wrapper_evidence = [
        f.evidence[0]
        for f in findings
        if f.detector == "delegating_wrapper_review" and f.symbol == "update"
    ]
    # Explicit deprecation sentinels must be suppressed.
    assert not any("is_secret" in ev for ev in wrapper_evidence)
    assert not any("legacy_flag" in ev for ev in wrapper_evidence)
    assert not any("old_mode" in ev for ev in wrapper_evidence)
    # Plain False / True / 0 / "" defaults must still fire.
    assert any("env" in ev for ev in wrapper_evidence)
    assert any("scroll_visible" in ev for ev in wrapper_evidence)
    assert any("retries" in ev for ev in wrapper_evidence)
    assert any("tag" in ev for ev in wrapper_evidence)


def test_leaf_callee_ignoring_param_suppressed_without_weakening_non_leaf_delegates():
    files = {
        "pkg/converters.py": """
_ESCAPE_TABLE = str.maketrans({"'": "\\\\'"})

def escape_string(value, mapping=None):
    return value.translate(_ESCAPE_TABLE)

def escape_str(value, mapping=None):
    return f"'{escape_string(value)}'"

class BaseRunner:
    def execute(self, cmd, *, strict=False):
        return (cmd, strict)

class SuperDelegate(BaseRunner):
    def execute(self, cmd, *, strict=False):
        return super().execute(cmd)

def run_via_super(runner: SuperDelegate, cmd, *, strict=False):
    return runner.execute(cmd)
""",
    }
    findings = audit_workspace(files)
    wrapper_hits = [
        (f.detector, f.symbol)
        for f in findings
        if f.detector == "delegating_wrapper_review"
    ]
    # Leaf converter ignores `mapping` and does not delegate -> suppressed.
    assert ("delegating_wrapper_review", "escape_str") not in wrapper_hits
    # SuperDelegate delegates via super().execute(...) -> non-leaf, must NOT suppress.
    assert ("delegating_wrapper_review", "run_via_super") in wrapper_hits


def test_two_hop_trogon_focus_pattern_keeps_both_hops_flagged():
    files = {
        "pkg/widgets.py": """
class Leaf:
    def focus(self, scroll_visible: bool = True):
        return scroll_visible

class Inner:
    child: Leaf

    def focus(self, scroll_visible: bool = True):
        return self.child.focus()

class Outer:
    inner: Inner

    def focus(self, scroll_visible: bool = True):
        return self.inner.focus()
""",
    }
    findings = audit_workspace(files)
    wrapper_hits = {
        (f.detector, f.symbol)
        for f in findings
        if f.detector == "delegating_wrapper_review"
        and any("scroll_visible" in ev for ev in f.evidence)
    }
    assert ("delegating_wrapper_review", "Outer.focus") in wrapper_hits
    assert ("delegating_wrapper_review", "Inner.focus") in wrapper_hits


def test_chonkie_pattern_unread_stored_batch_dynamic_still_fires_parameter_sink_review():
    files = {
        "pkg/handshake.py": """
class WeaviateHandshake:
    def __init__(
        self,
        batch_size: int = 100,
        batch_dynamic: bool = True,
    ):
        self.batch_size = batch_size
        self.batch_dynamic = batch_dynamic

    def write(self, collection, items):
        with collection.batch.fixed_size(batch_size=self.batch_size) as batch:
            for item in items:
                batch.add_object(item)
""",
    }
    findings = audit_workspace(files)
    sink_hits = [
        (f.detector, f.symbol, f.evidence[0])
        for f in findings
        if f.detector == "parameter_sink_review"
    ]
    assert any(
        sym == "WeaviateHandshake.__init__" and "batch_dynamic" in ev
        for _, sym, ev in sink_hits
    )


def test_ctypes_structure_and_property_setter_suppressed_while_diffapp_dead_store_fires():
    files = {
        "pkg/ffi_options.py": """
from ctypes import Structure, c_uint8


def init_driver(logger_level: int) -> None:
    return None


class DriverOptions(Structure):
    _fields_ = [("logger_level", c_uint8)]

    def apply(self, *, logger_level: c_uint8) -> None:
        self.logger_level = logger_level
        init_driver(logger_level=0)
""",
        "pkg/scales.py": """
def _scale_sync(goal_weight: float | None = None) -> None:
    return None


class Scale:
    def __init__(self, goal_weight: float | None = None) -> None:
        self.goal_weight = goal_weight
        _scale_sync()

    @property
    def goal_weight(self) -> float | None:
        return self._goal_weight

    @goal_weight.setter
    def goal_weight(self, value: float | None) -> None:
        self._goal_weight = value
""",
        "pkg/diff_app.py": """
def diff_directories(directories, changed=None):
    return [{}]


class App:
    pass


class DiffApp(App):
    def __init__(self, directories, changed=None):
        super().__init__()
        self.directories = directories
        self.changed = changed

    def on_mount(self):
        return diff_directories(self.directories)
""",
    }
    findings = audit_workspace(files)
    sink_hits = [
        (f.detector, f.symbol, f.evidence[0])
        for f in findings
        if f.detector == "parameter_sink_review"
    ]
    assert not any("DriverOptions" in sym for _, sym, _ in sink_hits)
    assert not any("Scale" in sym for _, sym, _ in sink_hits)
    assert any(sym == "DiffApp.__init__" and "changed" in ev for _, sym, ev in sink_hits)


def test_dynamic_getattr_and_slots_introspection_suppressed_while_literal_getattr_and_normal_class_fire():
    files = {
        "pkg/prompt.py": """
def _build_session(search_ignore_case: bool = False) -> None:
    return None


class PromptSession:
    def __init__(self, search_ignore_case: bool = False) -> None:
        self.search_ignore_case = search_ignore_case
        _build_session()

    def _dyncond(self, attr_name: str):
        return getattr(self, attr_name)
""",
        "pkg/tbutils.py": """
def _record_callpoint(module_name: str = "") -> None:
    return None


class Callpoint:
    __slots__ = ("module_name", "lineno")

    def __init__(self, module_name: str = "", lineno: int = 0) -> None:
        self.module_name = module_name
        self.lineno = lineno
        _record_callpoint()

    def to_dict(self):
        return {slot: getattr(self, slot) for slot in self.__slots__}
""",
        "pkg/literal_only.py": """
def _sync_cfg(timeout: int = 10) -> None:
    return None


class LiteralOnlyConfig:
    def __init__(self, timeout: int = 10, name: str = "x") -> None:
        self.timeout = timeout
        self.name = name
        _sync_cfg()

    def read_name(self):
        return getattr(self, "name")
""",
    }
    findings = audit_workspace(files)
    sink_hits = [
        (f.symbol, f.evidence[0])
        for f in findings
        if f.detector == "parameter_sink_review"
    ]
    assert not any("PromptSession" in sym for sym, _ in sink_hits)
    assert not any("Callpoint" in sym for sym, _ in sink_hits)
    assert any(sym == "LiteralOnlyConfig.__init__" and "timeout" in ev for sym, ev in sink_hits)


def test_custom_setattr_and_data_descriptor_suppressed_while_plain_attr_fires():
    files = {
        "pkg/gitlab_obj.py": """
def _save_remote(commit_message: str = "") -> None:
    return None


class RESTObject:
    def __setattr__(self, name: str, value) -> None:
        object.__setattr__(self, name, value)


class ProjectFile(RESTObject):
    def save(self, commit_message: str = "") -> None:
        self.commit_message = commit_message
        _save_remote()
""",
        "pkg/nicegui_color.py": """
def _apply_theme(text_color: str = "") -> None:
    return None


class BindableProperty:
    def __set__(self, owner, value) -> None:
        owner._bound = value


class TextColorElement:
    text_color = BindableProperty()

    def set_text_color(self, text_color: str = "") -> None:
        self.text_color = text_color
        _apply_theme()
""",
        "pkg/plain_obj.py": """
def _sync_plain(retries: int = 1) -> None:
    return None


class PlainObject:
    def __init__(self, retries: int = 1) -> None:
        self.retries = retries
        _sync_plain()
""",
    }
    findings = audit_workspace(files)
    sink_hits = [f.symbol for f in findings if f.detector == "parameter_sink_review"]
    assert "ProjectFile.save" not in sink_hits
    assert "TextColorElement.set_text_color" not in sink_hits
    assert sink_hits == ["PlainObject.__init__"]


def test_inline_unused_param_comment_suppressed_while_undocumented_omission_fires():
    files = {
        "pkg/mutation.py": """
from typing import dataclass_transform


def field(*, init: bool = True, description: str | None = None):
    return (init, description)


@dataclass_transform(field_specifiers=(field,))
def mutation(
    cls=None,
    *,
    init: bool = True,  # only for @dataclass_transform static type-checker marker, unused at runtime
    description: str | None = None,
):
    return field(description=description)


def plain_wrapper(
    cls=None,
    *,
    init: bool = True,
    description: str | None = None,
):
    return field(description=description)
""",
    }
    findings = audit_workspace(files)
    wrapper_hits = [f.symbol for f in findings if f.detector == "delegating_wrapper_review"]
    assert wrapper_hits == ["plain_wrapper"]


def test_sync_async_annotation_mismatch_suppressed_while_matching_type_fires():
    files = {
        "pkg/video_cfg.py": """
class HTTPHandler:
    pass


class AsyncHTTPHandler:
    pass


class BaseVideoConfig:
    def transform_response(
        self,
        raw_response: dict,
        client: HTTPHandler | None = None,
        logging_obj=None,
    ):
        return (raw_response, client, logging_obj)

    async def async_transform_response(
        self,
        raw_response: dict,
        client: AsyncHTTPHandler | None = None,
        logging_obj=None,
    ):
        return self.transform_response(raw_response, logging_obj=logging_obj)

    def sync_wrapper(
        self,
        raw_response: dict,
        client: HTTPHandler | None = None,
        logging_obj=None,
    ):
        return self.transform_response(raw_response, logging_obj=logging_obj)
""",
    }
    findings = audit_workspace(files)
    wrapper_hits = [
        (f.symbol, f.evidence[0])
        for f in findings
        if f.detector == "delegating_wrapper_review"
    ]
    assert wrapper_hits == [
        (
            "BaseVideoConfig.sync_wrapper",
            "delegating wrapper BaseVideoConfig.sync_wrapper calls BaseVideoConfig.transform_response without forwarding optional parameter client",
        )
    ]


def test_override_signature_review_skips_sync_async_mro_mismatch_while_same_kind_fires():
    files = {
        "pkg/async_conn.py": """
class Connection:
    async def read_response(self, disable_decoding: bool = False):
        return disable_decoding
""",
        "pkg/sync_sentinel.py": """
class SentinelManagedConnection(Connection):
    def read_response(self, *, disable_decoding: bool = False):
        return disable_decoding
""",
        "pkg/sync_real.py": """
class SyncBase:
    def fetch(self, timeout: int = 5):
        return timeout


class SyncChild(SyncBase):
    def fetch(self, *, timeout: int = 5):
        return timeout
""",
    }
    findings = audit_workspace(files)
    override_hits = [f.symbol for f in findings if f.detector == "override_signature_review"]
    assert override_hits == ["SyncChild.fetch"]


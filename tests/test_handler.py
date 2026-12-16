"""Tests for the `handler` module."""

from __future__ import annotations

import os
import sys
from dataclasses import replace
from glob import glob
from io import BytesIO
from pathlib import Path
from textwrap import dedent
from typing import TYPE_CHECKING

import bs4
import mkdocstrings
import pytest
from griffe import (
    Alias,
    Docstring,
    DocstringSectionExamples,
    DocstringSectionKind,
    Module,
    temporary_inspected_module,
    temporary_pypackage,
    temporary_visited_module,
)
from mkdocstrings import CollectionError

from mkdocstrings_handlers.python import Inventory, PythonConfig, PythonHandler, PythonOptions

if TYPE_CHECKING:
    from markdown import Markdown
    from mkdocstrings import MkdocstringsPlugin


def test_collect_missing_module(handler: PythonHandler) -> None:
    """Assert error is raised for missing modules."""
    with pytest.raises(CollectionError):
        handler.collect("aaaaaaaa", PythonOptions())


def test_collect_missing_module_item(handler: PythonHandler) -> None:
    """Assert error is raised for missing items within existing modules."""
    with pytest.raises(CollectionError):
        handler.collect("mkdocstrings.aaaaaaaa", PythonOptions())


def test_collect_module(handler: PythonHandler) -> None:
    """Assert existing module can be collected."""
    assert handler.collect("mkdocstrings", PythonOptions())


def test_collect_with_null_parser(handler: PythonHandler) -> None:
    """Assert we can pass `None` as parser when collecting."""
    assert handler.collect("mkdocstrings", PythonOptions(docstring_style=None))


def test_get_aliases(handler: PythonHandler) -> None:
    """Assert aliases are unique, ordered, and extended with parameter identifiers."""
    with temporary_visited_module(
        "def target(parameter): ...",
        module_name="package",
        modules_collection=handler._modules_collection,
    ) as module:
        target = module["target"]
        module["alias"] = Alias("alias", target=target)
        module["other_alias"] = Alias("other_alias", target=target)
        module["unresolved"] = Alias("unresolved", target="missing.target")

        assert handler.get_aliases("package.target") == (
            "package.target",
            "package.alias",
            "package.other_alias",
        )
        assert handler.get_aliases("package.alias(parameter)") == (
            "package.alias(parameter)",
            "package.target(parameter)",
            "package.other_alias(parameter)",
        )
        assert handler.get_aliases("package.unresolved") == ("package.unresolved",)
        assert handler.get_aliases("package.missing") == ()


@pytest.mark.parametrize(
    "handler",
    [
        {"theme": "mkdocs"},
        {"theme": "readthedocs"},
        {"theme": {"name": "material"}},
    ],
    indirect=["handler"],
)
def test_render_docstring_examples_section(handler: PythonHandler) -> None:
    """Assert docstrings' examples section can be rendered.

    Parameters:
        handler: A handler instance (parametrized).
    """
    section = DocstringSectionExamples(
        value=[
            (DocstringSectionKind.text, "This is an example."),
            (DocstringSectionKind.examples, ">>> print('Hello')\nHello"),
        ],
    )
    template = handler.env.get_template("docstring/examples.html.jinja")
    rendered = template.render(section=section, locale="en")
    template.render(section=section, locale="not_existing")
    assert "<p>This is an example.</p>" in rendered
    assert "print" in rendered
    assert "Hello" in rendered


def test_expand_globs(tmp_path: Path, plugin: MkdocstringsPlugin) -> None:
    """Assert globs are correctly expanded.

    Parameters:
        tmp_path: Pytext fixture that creates a temporary directory.
    """
    globbed_names = (
        "expanded_a",
        "expanded_b",
        "other_expanded_c",
        "other_expanded_d",
    )
    globbed_paths = [tmp_path.joinpath(globbed_name) for globbed_name in globbed_names]
    for path in globbed_paths:
        path.touch()
    plugin.handlers._tool_config.config_file_path = str(tmp_path.joinpath("mkdocs.yml"))
    handler: PythonHandler = plugin.handlers.get_handler("python", {"paths": ["*exp*"]})  # type: ignore[assignment]
    for path in globbed_paths:
        assert str(path) in handler._paths


def test_expand_globs_without_changing_directory(plugin: MkdocstringsPlugin) -> None:
    """Assert globs are correctly expanded when we are already in the right directory."""
    plugin.handlers._tool_config.config_file_path = "mkdocs.yml"
    handler: PythonHandler = plugin.handlers.get_handler("python", {"paths": ["*.md"]})  # type: ignore[assignment]
    for path in list(glob(os.path.abspath(".") + "/*.md")):
        assert path in handler._paths


@pytest.mark.parametrize(
    ("expect_change", "extension"),
    [
        (True, "extension.py"),
        (True, "extension.py:SomeExtension"),
        (True, "path/to/extension.py"),
        (True, "path/to/extension.py:SomeExtension"),
        (True, {"extension.py": {"option": "value"}}),
        (True, {"extension.py:SomeExtension": {"option": "value"}}),
        (True, {"path/to/extension.py": {"option": "value"}}),
        (True, {"path/to/extension.py:SomeExtension": {"option": "value"}}),
        # True because OS path normalization.
        (True, "/absolute/path/to/extension.py"),
        (True, "/absolute/path/to/extension.py:SomeExtension"),
        (True, {"/absolute/path/to/extension.py": {"option": "value"}}),
        (True, {"/absolute/path/to/extension.py:SomeExtension": {"option": "value"}}),
        (False, "dot.notation.path.to.extension"),
        (False, "dot.notation.path.to.pyextension"),
        (False, {"dot.notation.path.to.extension": {"option": "value"}}),
        (False, {"dot.notation.path.to.pyextension": {"option": "value"}}),
    ],
)
def test_extension_paths(
    tmp_path: Path,
    expect_change: bool,
    extension: str | dict,
    plugin: MkdocstringsPlugin,
) -> None:
    """Assert extension paths are resolved relative to config file."""
    plugin.handlers._tool_config.config_file_path = str(tmp_path.joinpath("mkdocs.yml"))
    handler: PythonHandler = plugin.handlers.get_handler("python")  # type: ignore[assignment]
    normalized = handler.normalize_extension_paths([extension])[0]
    if expect_change:
        if isinstance(normalized, str) and isinstance(extension, str):
            assert normalized == str(tmp_path.joinpath(extension))
        elif isinstance(normalized, dict) and isinstance(extension, dict):
            pth, options = next(iter(extension.items()))
            assert normalized == {str(tmp_path.joinpath(pth)): options}
        else:
            raise ValueError("Normalization must not change extension items type")
    else:
        assert normalized == extension


def test_rendering_object_source_without_lineno(handler: PythonHandler) -> None:
    """Test rendering objects without a line number."""
    code = dedent(
        """
        '''Module docstring.'''

        class Class:
            '''Class docstring.'''

            def function(self):
                '''Function docstring.'''

        attribute = 0
        '''Attribute docstring.'''
        """,
    )
    with temporary_visited_module(code) as module:
        module["Class"].lineno = None
        module["Class.function"].lineno = None
        module["attribute"].lineno = None
        assert handler.render(module, PythonOptions(show_source=True))


@pytest.mark.parametrize("annotations_path", ["brief", "source", "full"])
@pytest.mark.parametrize(
    ("code", "expected_text", "expected_targets"),
    [
        ("value = intro", "intro", []),
        ("value = intro.attr", "intro.attr", []),
        ("value = intro(keyword=1)", "intro(keyword=1)", []),
        ("value = int", "int", ["int"]),
        ("from pathlib import Path\nvalue = Path", None, ["pathlib.Path"]),
        ("def factory(keyword): ...\nvalue = factory(keyword=1)", None, ["module.factory", "module.factory(keyword)"]),
    ],
)
def test_expression_crossrefs(
    handler: PythonHandler,
    annotations_path: str,
    code: str,
    expected_text: str | None,
    expected_targets: list[str],
) -> None:
    """Cross-reference resolved names and builtins while leaving unknown names as text."""
    with temporary_visited_module(code) as module:
        template = handler.env.get_template("expression.html.jinja")

        html = template.render(
            expression=module["value"].value,
            config=handler.get_options({"annotations_path": annotations_path, "signature_crossrefs": True}),
        )

    soup = bs4.BeautifulSoup(html, "html.parser")
    targets = [ref["identifier"] for ref in soup.find_all("autoref")]

    # Full paths can also link their prefixes, but unknown names must have no targets.
    assert all(target in targets for target in expected_targets)
    if not expected_targets:
        assert not targets
    if expected_text is not None:
        if annotations_path == "brief":
            expected_text = expected_text.rsplit(".", 1)[-1]
        assert soup.get_text() == expected_text


@pytest.mark.parametrize("signature_crossrefs", [True, False])
def test_instance_attribute_local_value_crossref(handler: PythonHandler, signature_crossrefs: bool) -> None:
    """Keep a local variable's name visible without linking it to an unrelated heading."""
    code = """
        class Class:
            def __init__(self):
                intro = "Some text"
                self.attr: str = intro
    """
    with temporary_visited_module(code) as module:
        options = handler.get_options(
            {
                "separate_signature": True,
                "signature_crossrefs": signature_crossrefs,
                "show_signature_annotations": True,
                "show_root_heading": True,
                "show_source": False,
            },
        )

        html = handler.render(module["Class.attr"], options)

    soup = bs4.BeautifulSoup(html, "html.parser")
    signature = soup.select_one(".doc-signature")
    assert signature is not None
    assert signature.get_text(strip=True) == "attr:str=intro"

    # The builtin annotation can link; the unresolved local value cannot.
    targets = [ref["identifier"] for ref in signature.find_all("autoref")]
    assert targets == (["str"] if signature_crossrefs else [])


@pytest.mark.skipif(sys.version_info < (3, 12), reason="requires PEP 695 syntax")
@pytest.mark.parametrize("mkdocs_conf", [{"theme": "material"}, {"theme": "readthedocs"}], indirect=True)
@pytest.mark.parametrize("separate_signature", [False, True])
@pytest.mark.parametrize("show_type_parameters", [False, True])
@pytest.mark.parametrize("merge_init", [False, True])
def test_class_signature_type_parameters(
    handler: PythonHandler,
    separate_signature: bool,
    show_type_parameters: bool,
    merge_init: bool,
) -> None:
    """Show class type parameters only when rendering the class signature."""
    code = """
        class Box[T]:
            pass

        class Pair[T]:
            def __init__(self, first: T, second: T):
                pass
    """
    options = handler.get_options(
        {
            "merge_init_into_class": merge_init,
            "separate_signature": separate_signature,
            "show_root_full_path": False,
            "show_root_heading": True,
            "show_signature_type_parameters": show_type_parameters,
            "show_source": False,
        },
    )

    # An ordinary merged constructor has no type parameters of its own.
    selector = ".doc-signature" if separate_signature else ".doc-heading"
    with temporary_visited_module(code) as module:
        box_html = bs4.BeautifulSoup(handler.render(module["Box"], options), "html.parser")
        pair_html = bs4.BeautifulSoup(handler.render(module["Pair"], options), "html.parser")

    box_signature = box_html.select_one(selector)
    pair_signature = pair_html.select_one(selector)
    for name, signature, constructor in (
        ("Box", box_signature, ""),
        ("Pair", pair_signature, "(first,second)" if merge_init else ""),
    ):
        type_parameters = "[T]" if show_type_parameters and not constructor else ""
        if separate_signature and not (type_parameters or constructor):
            assert signature is None
        else:
            assert signature is not None
            assert signature.get_text(strip=True) == f"{name}{type_parameters}{constructor}"


@pytest.mark.skipif(sys.version_info < (3, 12), reason="requires PEP 695 syntax")
@pytest.mark.parametrize("mkdocs_conf", [{"theme": "material"}, {"theme": "readthedocs"}], indirect=True)
@pytest.mark.parametrize("separate_signature", [False, True])
@pytest.mark.parametrize("merge_init", [False, True])
@pytest.mark.parametrize("generic_class", [False, True])
def test_generic_constructor_type_parameters(
    handler: PythonHandler,
    separate_signature: bool,
    merge_init: bool,
    generic_class: bool,
) -> None:
    """Preserve a constructor's own type parameters when merging its signature."""
    # The constructor's U is independent of the class's optional T.
    class_type_parameters = "[T]" if generic_class else ""
    code = f"""
        class Box{class_type_parameters}:
            def __init__[U](self, value: U):
                pass
    """
    options = handler.get_options(
        {
            "members": ["__init__"],
            "merge_init_into_class": merge_init,
            "separate_signature": separate_signature,
            "show_root_full_path": False,
            "show_root_heading": True,
            "show_signature_annotations": True,
            "show_signature_type_parameters": True,
            "show_source": False,
        },
    )

    with temporary_visited_module(code) as module:
        soup = bs4.BeautifulSoup(handler.render(module["Box"], options), "html.parser")

    selector = ".doc-signature" if separate_signature else ".doc-heading"
    signatures = [node.get_text(strip=True) for node in soup.select(selector)]
    if merge_init:
        assert signatures == ["Box[U](value:U)"]
    else:
        expected = [] if separate_signature and not generic_class else [f"Box{class_type_parameters}"]
        assert signatures == [*expected, "__init__[U](value:U)"]


@pytest.mark.skipif(sys.version_info < (3, 12), reason="requires PEP 695 syntax")
@pytest.mark.parametrize("mkdocs_conf", [{"theme": "material"}], indirect=True)
@pytest.mark.parametrize("separate_signature", [False, True])
@pytest.mark.parametrize("overloads_only", [False, True])
def test_merged_constructor_overload_type_parameters(
    handler: PythonHandler,
    separate_signature: bool,
    overloads_only: bool,
) -> None:
    """Preserve each merged overload's type parameters in the Material theme."""
    # Each overload and the implementation declare their own type parameter.
    code = """
        from typing import overload

        class Box[T]:
            @overload
            def __init__[U](self, value: U): ...

            @overload
            def __init__[V](self, value: V, other: V): ...

            def __init__[W](self, value: W, other: W | None = None):
                pass
    """
    options = handler.get_options(
        {
            "merge_init_into_class": True,
            "overloads_only": overloads_only,
            "separate_signature": separate_signature,
            "show_overloads": True,
            "show_root_full_path": False,
            "show_root_heading": True,
            "show_signature_annotations": True,
            "show_signature_type_parameters": True,
            "show_source": False,
        },
    )

    with temporary_visited_module(code) as module:
        soup = bs4.BeautifulSoup(handler.render(module["Box"], options), "html.parser")

    signatures = [node.get_text(strip=True) for node in soup.select(".doc-signature")]
    expected = ["Box[U](value:U)", "Box[V](value:V,other:V)"]
    if separate_signature and not overloads_only:
        expected.append("Box[W](value:W,other:W|None=None)")
    assert signatures == expected


@pytest.mark.parametrize(
    ("handler", "merge_init_into_class"),
    [
        (
            {
                "theme": theme,
                "markdown_extensions": [
                    {
                        "pymdownx.highlight": {
                            "anchor_linenums": True,
                            "line_spans": "custom-span",
                            "line_anchors": "custom-line",
                            "linenums_style": linenums_style,
                        },
                    },
                    {"pymdownx.superfences": {}},
                ],
            },
            merge_init_into_class,
        )
        for theme in ("material", "readthedocs", "mkdocs")
        for linenums_style in ("table", "inline")
        for merge_init_into_class in (True, False)
    ],
    indirect=["handler"],
)
def test_source_code_ids_are_unique(
    handler: PythonHandler,
    ext_markdown: Markdown,
    merge_init_into_class: bool,
) -> None:
    """Keep source line IDs unique across modules, overlapping sources, and inherited methods."""
    # Both modules put their source at the same line numbers. Class source also overlaps method source.
    code = '''
        class Base:
            """Base class."""

            def __init__(self):
                """Initialize the base class."""
                self.value = 1

            def method(self):
                """Return a value."""
                return self.value

        class Derived(Base):
            """Derived class."""
    '''
    markdown = f"""
::: source_ids.first
    options:
      show_source: true
      inherited_members: true
      merge_init_into_class: {str(merge_init_into_class).lower()}

::: source_ids.second
    options:
      show_source: true
      inherited_members: true
      merge_init_into_class: {str(merge_init_into_class).lower()}
"""
    with temporary_pypackage("source_ids", {"first.py": code, "second.py": code}) as package:
        handler._paths = [str(package.tmpdir)]

        html = ext_markdown.convert(markdown)

    soup = bs4.BeautifulSoup(html, "html.parser")
    source_blocks = soup.select("details.mkdocstrings-source, details.quote")
    assert len(source_blocks) == (8 if merge_init_into_class else 12)

    # Every source ID is unique, including methods repeated under Derived.
    ids = [element["id"] for block in source_blocks for element in block.select("[id]")]
    assert ids
    assert len(ids) == len(set(ids))
    assert all(
        str(identifier).startswith("source_ids.") and "--source--custom-" in str(identifier) for identifier in ids
    )

    # Line-number links and legacy anchor names still point to IDs in their own source block.
    for block in source_blocks:
        block_ids = {element["id"] for element in block.select("[id]")}
        links = block.select('a[href^="#"]')
        assert links
        assert all(str(link["href"])[1:] in block_ids for link in links)
        assert all(anchor["name"] == anchor["id"] for anchor in block.select("a[name]"))


@pytest.mark.parametrize(
    "handler",
    [
        {
            "markdown_extensions": [
                {"pymdownx.highlight": {"anchor_linenums": True, "line_spans": "__span"}},
                {"pymdownx.superfences": {}},
            ],
        },
    ],
    indirect=True,
)
def test_source_and_docstring_code_ids_do_not_collide(handler: PythonHandler) -> None:
    """Keep source and docstring code IDs distinct."""
    # Both the function's source and the fenced example start at line 1.
    code = '''def function():
    """An example.

    ```python linenums="1"
    print("example")
    ```
    """
    return 1
'''
    with temporary_visited_module(code, module_name="code_ids") as module:
        html = handler.render(module["function"], handler.get_options({"show_source": True}))

    soup = bs4.BeautifulSoup(html, "html.parser")
    ids = [element["id"] for element in soup.select("[id]")]

    assert len(ids) == len(set(ids))
    assert "code_ids.function--__span-0-1" in ids
    assert "code_ids.function--source--__span-0-1" in ids
    assert "code_ids.function--__codelineno-0-1" in ids
    assert "code_ids.function--source--__codelineno-0-1" in ids


def test_give_precedence_to_user_paths() -> None:
    """Assert user paths take precedence over default paths."""
    last_sys_path = sys.path[-1]
    handler = PythonHandler(
        theme="material",
        custom_templates=None,
        base_dir=Path("."),
        config=PythonConfig.from_data(paths=[last_sys_path]),
        mdx=[],
        mdx_config={},
    )
    assert handler._paths[0] == last_sys_path


@pytest.mark.parametrize(
    ("section", "code"),
    [
        (
            "Attributes",
            """
            class A:
                '''Summary.

                Attributes:
                    x: X.
                    y: Y.
                '''
                x: int = 0
                '''X.'''
                y: int = 0
                '''Y.'''
            """,
        ),
        (
            "Methods",
            """
            class A:
                '''Summary.

                Methods:
                    x: X.
                    y: Y.
                '''
                def x(self): ...
                '''X.'''
                def y(self): ...
                '''Y.'''
            """,
        ),
        (
            "Functions",
            """
            '''Summary.

            Functions:
                x: X.
                y: Y.
            '''
            def x(): ...
            '''X.'''
            def y(): ...
            '''Y.'''
            """,
        ),
        (
            "Classes",
            """
            '''Summary.

            Classes:
                A: A.
                B: B.
            '''
            class A: ...
            '''A.'''
            class B: ...
            '''B.'''
            """,
        ),
        (
            "Modules",
            """
            '''Summary.

            Modules:
                a: A.
                b: B.
            '''
            """,
        ),
    ],
)
def test_deduplicate_summary_sections(handler: PythonHandler, section: str, code: str) -> None:
    """Assert summary sections are deduplicated."""
    summary_section = section.lower()
    summary_section = "functions" if summary_section == "methods" else summary_section
    with temporary_visited_module(code, docstring_parser="google") as module:
        if summary_section == "modules":
            module.set_member("a", Module("A", docstring=Docstring("A.")))
            module.set_member("b", Module("B", docstring=Docstring("B.")))
        html = handler.render(
            module,
            handler.get_options(
                {
                    "summary": {summary_section: True},
                    "show_source": False,
                    "show_submodules": True,
                },
            ),
        )
        assert html.count(f"{section}:") == 1


def test_inheriting_self_from_parent_class(handler: PythonHandler) -> None:
    """Inspect self only once when inheriting it from parent class."""
    with temporary_inspected_module(
        """
        class A: ...
        class B(A): ...
        A.B = B
        """,
    ) as module:
        # Assert no recusrion error.
        handler.render(
            module,
            handler.get_options({"inherited_members": True}),
        )


def test_specifying_inventory_base_url(handler: PythonHandler) -> None:
    """Assert that the handler renders inventory URLs using the specified base_url."""
    # Update handler config to include an inventory with a base URL
    base_url = "https://docs.com/my_library"
    inventory = Inventory(url="https://example.com/objects.inv", base_url=base_url)
    handler.config = replace(handler.config, inventories=[inventory])

    # Mock inventory bytes
    item_name = "my_library.my_module.MyClass"
    mocked_inventory = mkdocstrings.Inventory()
    mocked_inventory.register(
        name=item_name,
        domain="py",
        role="class",
        uri=f"api-reference/#{item_name}",
        dispname=item_name,
    )
    mocked_bytes = BytesIO(mocked_inventory.format_sphinx())

    # Get inventory URL and config
    url, config = handler.get_inventory_urls()[0]

    # Load the mocked inventory
    _, item_url = next(handler.load_inventory(mocked_bytes, url, **config))

    # Assert the URL is based on the provided base URL
    msg = "Expected inventory URL to start with base_url"
    assert item_url.startswith(base_url), msg


def _source_labels(html: str) -> list[Path]:
    soup = bs4.BeautifulSoup(html, features="html.parser")
    labels = []
    for summary in soup.find_all("summary"):
        if "Source code in" in summary.get_text():
            code_tag = summary.find("code")
            assert code_tag is not None
            labels.append(Path(code_tag.get_text(strip=True)))
    return labels


def _write_site_packages_package(tmp_path: Path, *, single_module: bool) -> None:
    """Lay out the issue-333 scenario: a package installed in a virtual environment inside the project.

    The environment's `site-packages` directory is relative to the current
    working directory, so the package's `relative_filepath` is relative too,
    slipping past `is_absolute()` checks.
    """
    code = """
    class Model:
        '''Model docstring.'''

        def __init__(self) -> None:
            '''Init docstring.'''
            self.model_attribute = 0

        def method(self) -> None:
            '''Method docstring.'''
    """
    site = tmp_path / "site-packages"
    module_path = site / "pkg.py" if single_module else site / "pkg" / "__init__.py"
    module_path.parent.mkdir(parents=True)
    module_path.write_text(dedent(code), encoding="utf-8")


@pytest.mark.parametrize(
    "handler",
    [
        {"theme": "readthedocs"},
        {"theme": {"name": "material"}},
    ],
    indirect=["handler"],
)
@pytest.mark.parametrize(
    ("single_module", "extra_options", "expected_label"),
    [
        pytest.param(False, {"merge_init_into_class": True}, Path("pkg", "__init__.py"), id="merged-init"),
        pytest.param(False, {}, Path("pkg", "__init__.py"), id="class-and-methods"),
        pytest.param(True, {"merge_init_into_class": True}, Path("pkg.py"), id="single-module"),
    ],
)
def test_no_environment_path_in_source_labels(
    *,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    handler: PythonHandler,
    single_module: bool,
    extra_options: dict,
    expected_label: Path,
) -> None:
    """Assert source labels never show an environment path."""
    _write_site_packages_package(tmp_path, single_module=single_module)
    monkeypatch.chdir(tmp_path)
    # `collect()` reads the search paths lazily from this attribute.
    handler._paths = [str(tmp_path / "site-packages")]
    options = handler.get_options({"show_source": True, **extra_options})
    html = handler.render(handler.collect("pkg.Model", options), options)
    labels = _source_labels(html)
    assert labels
    assert set(labels) == {expected_label}
    # The source bodies themselves are still rendered.
    assert "model_attribute" in html

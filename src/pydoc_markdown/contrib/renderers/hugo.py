# -*- coding: utf8 -*-
# Copyright (c) 2019 Niklas Rosenstein
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to
# deal in the Software without restriction, including without limitation the
# rights to use, copy, modify, merge, publish, distribute, sublicense, and/or
# sell copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
# FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
# IN THE SOFTWARE.

from __future__ import annotations

import abc
import dataclasses
import logging
import os
import platform as _platform
import posixpath
import shutil
import subprocess
import sys
import tarfile
import tempfile
import typing as t
import zipfile
from urllib.parse import urljoin, urlparse

import docspec
import requests
import tomli_w
import typing_extensions as te
import yaml
from databind.core import Remainder
from nr.util.fs import chmod

from pydoc_markdown.contrib.renderers.markdown import MarkdownRenderer
from pydoc_markdown.interfaces import Builder, Context, Renderer, Resolver, Server
from pydoc_markdown.util.knownfiles import KnownFiles
from pydoc_markdown.util.pages import GenericPage, Pages

logger = logging.getLogger(__name__)


@dataclasses.dataclass
class GetHugo:
    enabled: bool = True
    version: t.Optional[str] = None
    extended: bool = True


@dataclasses.dataclass
class HugoPage(GenericPage["HugoPage"]):
    """
    A subclass of #Page which adds Hugo-specific overrides.

    ### Options
    """

    children: t.List["HugoPage"] = dataclasses.field(default_factory=list)

    #: The Hugo preamble of the page. This is merged with the #HugoRenderer.default_preamble.
    preamble: t.Dict[str, t.Any] = dataclasses.field(default_factory=dict)

    #: Override the directory that this page is rendered into (relative to the
    #: content directory). Defaults to `null`.
    directory: t.Optional[str] = None


class HugoTheme(abc.ABC):
    @abc.abstractproperty
    def name(self) -> str: ...

    @abc.abstractmethod
    def install(self, theme_dir: str) -> None: ...


@dataclasses.dataclass
class HugoThemePath(HugoTheme):
    path: str

    @property
    def name(self):
        return os.path.basename(self.path)

    def install(self, theme_dir: str):
        # TODO (@NiklasRosenstein): Support Windows (which does not support symlinking).
        dst = os.path.join(theme_dir, self.name)
        if not os.path.lexists(dst):
            os.symlink(self.path, dst)


@dataclasses.dataclass
class HugoThemeGitUrl(HugoTheme):
    clone_url: str
    postinstall: t.List[str] = dataclasses.field(default_factory=list)

    @property
    def name(self):
        return posixpath.basename(self.clone_url).removesuffix(".git").removeprefix("hugo-")

    def install(self, theme_dir: str):
        dst = os.path.join(theme_dir, self.name)
        if not os.path.isdir(dst):
            command = ["git", "clone", self.clone_url, dst, "--depth", "1", "--recursive", "--shallow-submodules"]
            subprocess.check_call(command)
            for postinstall_command in self.postinstall:
                subprocess.check_call(postinstall_command, shell=True, cwd=dst)


@dataclasses.dataclass
class HugoConfig:
    """
    Represents the Hugo configuration file that is rendered into the build directory.

    ### Options
    """

    #: Title of the site. This is a mandatory field.
    title: str

    #: The theme of the site. This is a mandatory field. It must be a string, a #HugoThemePath
    #: or a #HugoThemeGitUrl object. Examples:
    #:
    #: ```yml
    #: theme: antarctica
    #: theme: {clone_url: "https://github.com/alex-shpak/hugo-book.git"}
    #: theme: docs/hugo-theme/
    #: ```
    theme: t.Union[str, HugoThemeGitUrl, HugoThemePath]

    #: Base URL.
    baseURL: t.Optional[str] = None

    #: Server URL. Default: `127.0.0.1` aka `localhost`
    serverURL: t.Optional[str] = "127.0.0.1"

    #: Server Port. Default: `1313`
    serverPort: t.Optional[int] = 1313

    #: Language code. Default: `en-us`
    languageCode: t.Optional[str] = "en-us"

    #: This field collects all remaining options that do not match any of the above
    #: and will be forwarded directly into the Hugo `config.toml` when it is rendered
    #: into the build directory.
    # TODO(@NiklasRosenstein): Test if this still works as expected.
    additional_options: te.Annotated[t.Dict[str, t.Any], Remainder()] = dataclasses.field(default_factory=dict)

    def to_toml(self, fp: t.TextIO) -> None:
        data = self.additional_options.copy()
        for field in dataclasses.fields(self):
            if field.name in ("additional_options", "theme", "serverURL", "serverPort"):
                continue
            value = getattr(self, field.name)
            if value:
                data[field.name] = value
        if isinstance(self.theme, str):
            data["theme"] = self.theme
        elif isinstance(self.theme, (HugoThemePath, HugoThemeGitUrl)):
            data["theme"] = self.theme.name
        else:
            assert False

        # We want to enable the Hugo "markup.goldmark.renderer.unsafe" option by default because we
        # generate HTML code with #MarkdownRenderer.insert_header_anchors that should be
        # included in the generated site.
        data.setdefault("markup", {}).setdefault("goldmark", {}).setdefault("renderer", {}).setdefault("unsafe", True)

        fp.write(tomli_w.dumps(data))


@dataclasses.dataclass
class HugoRenderer(Renderer, Server, Builder):
    """
    A renderer that produces Markdown files compatible with [Hugo][0]. The `--bootstrap hugo`
    option can be used to create a Pydoc-Markdown configuration file with the Hugo template.

    * Adds a YAML preamble to every generated Markdown file.
    * Produces files in a layout suitable for Hugo (e.g. `_index.md` files).
    * Produces a `config.toml` if #config is not set to `null`.
    * Can be used with the Pydoc-Markdown `--server` option to live-preview the generated docs.
    * Downloads a suitable Hugo binary from Github if Hugo is not already installed (see #get_hugo).

    Example configuration:

    ```yaml
    renderer:
      type: hugo
      config:
        title: My Project
        theme: {clone_url: "https://github.com/alex-shpak/hugo-book.git"}
      # The "book" theme only renders pages in "content/docs" into the nav.
      content_directory: content/docs
      default_preamble: {menu: main}
      pages:
        - title: Home
          name: index
          source: README.md
        - title: API Documentation
          contents:
            - '*'
    ```

    [0]: https://gohugo.io/

    ### Options
    """

    #: The directory where all generated files are placed. Default: `build/docs`
    build_directory: str = "build/docs"

    #: The directory _inside_ the build directory where the generated
    #: pages are written to. Default: `content`
    content_directory: str = "content"

    #: Clean up files that were previously generated by the renderer before the next
    #: render pass. Defaults to `True`.
    clean_render: bool = True

    #: The pages to render.
    pages: Pages[HugoPage] = dataclasses.field(default_factory=Pages)

    #: The default Hugo preamble that is applied to every page. Example:
    #:
    #: ```yml
    #: default_preamble:
    #:   menu: main
    #: ```
    default_preamble: t.Dict[str, t.Any] = dataclasses.field(default_factory=dict)

    #: The #MarkdownRenderer configuration.
    markdown: MarkdownRenderer = dataclasses.field(default_factory=MarkdownRenderer)

    #: The contents of the Hugo `config.toml` file as YAML. This can be set to `null` in
    #: order to not produce the `config.toml` file in the #build_directory. Must be deserializable
    #: into a #HugoConfig.
    config: t.Optional[HugoConfig] = None

    #: Options for when the Hugo binary is not present and should be downloaded
    #: automatically. Example:
    #:
    #: ```yml
    #: get_hugo:
    #:   enabled: true
    #:   version: '0.71'
    #:   extended: true
    #: ```
    get_hugo: GetHugo = dataclasses.field(default_factory=GetHugo)

    def __post_init__(self) -> None:
        self._context: Context

    def _render_page(self, modules: t.List[docspec.Module], page: HugoPage, filename: str):
        os.makedirs(os.path.dirname(filename), exist_ok=True)
        preamble = dict(**self.default_preamble, **{"title": page.title}, **page.preamble)

        def _write_prefix(fp: t.TextIO) -> None:
            fp.write("---\n")
            fp.write(yaml.safe_dump(preamble))
            fp.write("---\n\n")

        page.render(filename, modules, self.markdown, self._context.directory, _write_prefix)

    def _get_hugo_bin(self):
        hugo_bin = shutil.which("hugo")
        if not hugo_bin and self.get_hugo.enabled:
            hugo_bin = os.path.abspath(os.path.join(self.build_directory, ".bin", "hugo"))
            if sys.platform.startswith("win32"):
                hugo_bin += ".exe"
            if not os.path.isfile(hugo_bin):
                install_hugo(hugo_bin, self.get_hugo.version, self.get_hugo.extended)
        if not hugo_bin:
            raise RuntimeError("Hugo is not installed")
        return hugo_bin

    # Renderer

    def render(self, modules: t.List[docspec.Module]) -> None:
        known_files = KnownFiles(self.build_directory)
        content_dir = os.path.join(self.build_directory, self.content_directory)

        if self.clean_render:
            for file_ in known_files.load():
                try:
                    os.remove(file_.name)
                except FileNotFoundError:
                    pass

        # Render the pages.
        with known_files:
            for item in self.pages.iter_hierarchy():
                if item.page.name == "index":
                    item.page.name = "_index"
                page_content_dir = content_dir
                if item.page.directory:
                    page_content_dir = os.path.normpath(os.path.join(content_dir, item.page.directory))
                filename = item.filename(page_content_dir, ".md", index_name="_index", skip_empty_pages=False)
                if not filename:
                    continue
                self._render_page(modules, item.page, filename)
                known_files.append(filename)

            # Render the config file.
            if self.config is not None:
                if isinstance(self.config.theme, (HugoThemePath, HugoThemeGitUrl)):
                    self.config.theme.install(os.path.join(self.build_directory, "themes"))
                filename = os.path.join(self.build_directory, "config.toml")
                logger.info('Rendering "%s"', filename)
                with known_files.open(filename, "w") as fp:
                    self.config.to_toml(fp)

    def get_resolver(self, modules: t.List[docspec.Module]) -> t.Optional[Resolver]:
        # TODO (@NiklasRosenstein): The resolver returned by the Markdown
        #   renderer does not implement linking across multiple pages.
        return self.markdown.get_resolver(modules)

    def get_watch_files(self) -> t.Iterable[str]:
        context = getattr(self, "_context", None)
        if context is None:
            raise RuntimeError("HugoRenderer must be initialized before retrieving watch files")
        for item in self.pages.iter_hierarchy():
            source_path = item.page.resolve_source_path(context.directory)
            if source_path is not None:
                yield source_path

    # Server

    def get_server_url(self) -> str:
        assert self.config
        urlinfo = urlparse(self.config.baseURL or "")
        return urljoin(f"http://{self.config.serverURL}:{self.config.serverPort}/", urlinfo.path)

    def start_server(self) -> subprocess.Popen:
        assert self.config
        hugo_bin = self._get_hugo_bin()
        bind = self.config.serverURL or "127.0.0.1"
        command: t.List[str] = [hugo_bin, "server", "--bind", bind, "--port", str(self.config.serverPort)]

        if self.config.baseURL is not None:
            command.extend(["--baseUrl", self.get_server_url()])

        logger.info('Running %s in "%s"', command, self.build_directory)
        return subprocess.Popen(command, cwd=self.build_directory)

    # Builder

    def build(self, site_dir: t.Optional[str]) -> None:
        command = [self._get_hugo_bin()]
        if site_dir is not None:
            command += ["--destination", os.path.abspath(site_dir)]
        subprocess.check_call(command, cwd=self.build_directory)

    # PluginBase

    def init(self, context: Context) -> None:
        self._context = context
        self.markdown.init(context)


def install_hugo(to: str, version: str | None = None, extended: bool = True) -> None:
    """
    Downloads a release of *Hugo* from [Github](https://github.com/gohugoio/hugo/releases)
    and places it at the path specified by *to*. This will install the extended version if it is
    available and *extended* is set to `True`.

    :param to: The file to write the Hugo binary to.
    :param version: The Hugo version to get. If not specified, the latest release will be used.
    :param extended: Whether to download the "Hugo extended" version. Defaults to True.
    """

    if version:
        version = version.lstrip("v")
        response = requests.get(f"{_HUGO_RELEASES_API}/tags/v{version}")
        if response.status_code == 404:
            raise ValueError("no Hugo release for version {!r} found".format(version))
    else:
        response = requests.get(f"{_HUGO_RELEASES_API}/latest")
    response.raise_for_status()
    release = response.json()
    version = release["tag_name"].lstrip("v")

    files = {asset["name"]: asset["browser_download_url"] for asset in release["assets"]}
    filename = select_hugo_asset(files, version, sys.platform, _platform.machine(), extended)
    if filename is None:
        raise EnvironmentError(
            "Hugo v{} has no downloadable archive for platform {!r} and machine {!r}; install Hugo yourself and "
            "make sure it is on your PATH.".format(version, sys.platform, _platform.machine())
        )

    logger.info('Downloading Hugo v%s from "%s"', version, files[filename])
    os.makedirs(os.path.dirname(to), exist_ok=True)
    with tempfile.TemporaryDirectory() as tempdir:
        path = os.path.join(tempdir, filename)
        with requests.get(files[filename], stream=True) as download:
            download.raise_for_status()
            with open(path, "wb") as fp:
                for chunk in download.iter_content(chunk_size=1 << 16):
                    fp.write(chunk)
        _extract_hugo_binary(path, to)

    chmod.update(to, "+x")
    logger.info('Hugo v%s installed to "%s"', version, to)


_HUGO_RELEASES_API = "https://api.github.com/repos/gohugoio/hugo/releases"

#: Names that Hugo release assets use for each platform, in order of preference. Hugo switched from names like
#: `Linux-64bit` to `linux-amd64` in v0.103.0.
_HUGO_PLATFORM_NAMES = {
    "linux": ["linux", "Linux"],
    "darwin": ["darwin", "macOS"],
    "win32": ["windows", "Windows"],
    "freebsd": ["freebsd", "FreeBSD"],
    "openbsd": ["openbsd", "OpenBSD"],
    "netbsd": ["netbsd", "NetBSD"],
}

_HUGO_ARCH_NAMES = {
    "x86_64": ["amd64", "64bit"],
    "amd64": ["amd64", "64bit"],
    "arm64": ["arm64", "ARM64"],
    "aarch64": ["arm64", "ARM64"],
    "i386": ["386", "32bit"],
    "i686": ["386", "32bit"],
    "x86": ["386", "32bit"],
}


def select_hugo_asset(
    assets: t.Collection[str], version: str, platform: str, machine: str, extended: bool = True
) -> t.Optional[str]:
    """
    Returns the name of the Hugo release asset to download for the given *platform* (as in #sys.platform) and
    *machine* (as in #platform.machine()), or `None` if the release has no suitable archive.
    """

    platform_key = next((key for key in _HUGO_PLATFORM_NAMES if platform.startswith(key)), None)
    if platform_key is None:
        return None
    platforms = _HUGO_PLATFORM_NAMES[platform_key]
    archs = list(_HUGO_ARCH_NAMES.get(machine.lower(), []))
    if platform_key == "darwin":
        archs.insert(0, "universal")

    prefixes = ["hugo_extended_", "hugo_"] if extended else ["hugo_"]
    for prefix in prefixes:
        for platform_name in platforms:
            for arch in archs:
                for suffix in (".tar.gz", ".zip"):
                    candidate = "{}{}_{}-{}{}".format(prefix, version, platform_name, arch, suffix)
                    if candidate in assets:
                        return candidate
    return None


def _extract_hugo_binary(archive_path: str, to: str) -> None:
    if archive_path.endswith(".zip"):
        with zipfile.ZipFile(archive_path) as zip_archive:
            member = next((name for name in ("hugo.exe", "hugo") if name in zip_archive.namelist()), None)
            if member is None:
                raise RuntimeError("no Hugo binary found in {!r}".format(archive_path))
            with zip_archive.open(member) as src, open(to, "wb") as dst:
                shutil.copyfileobj(src, dst)
    else:
        with tarfile.open(archive_path) as tar_archive:
            src_fp = tar_archive.extractfile("hugo")
            if src_fp is None:
                raise RuntimeError("no Hugo binary found in {!r}".format(archive_path))
            with src_fp, open(to, "wb") as dst:
                shutil.copyfileobj(src_fp, dst)


def get_github_releases(repo: str) -> t.Generator[dict, None, None]:
    """
    Returns an iterator for all releases of a Github repository.
    """

    url: t.Optional[str] = "https://api.github.com/repos/{}/releases".format(repo)
    while url:
        response = requests.get(url)
        response.raise_for_status()
        link = response.headers.get("Link")
        url = parse_links_header(link).get("next") if link else None
        yield from response.json()


def parse_links_header(link_header: str) -> t.Dict[str, str]:
    """
    Parses the `Link` HTTP header and returns a map of the links. Logic from
    [PageLinks.java](https://github.com/eclipse/egit-github/blob/master/org.eclipse.egit.github.core/src/org/eclipse/egit/github/core/client/PageLinks.java#L43-75).
    """

    links = {}

    for link in link_header.split(","):
        segments = link.split(";")
        if len(segments) < 2:
            continue
        link_part = segments[0].strip()
        if not link_part.startswith("<") or not link_part.endswith(">"):
            continue
        link_part = link_part[1:-1]
        for rel in (x.strip().split("=") for x in segments[1:]):
            if len(rel) < 2 or rel[0] != "rel":
                continue
            rel_value = rel[1]
            if rel_value.startswith('"') and rel_value.endswith('"'):
                rel_value = rel_value[1:-1]
            links[rel_value] = link_part

    return links

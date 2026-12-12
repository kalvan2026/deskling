"""文档站（docs/site/）：页面齐、没有死链、双语互链、手机 viewport。

不渲染页面，只查结构和链接：站内每个 href、src 都要落到 docs/site/ 里的一个真实
文件（带锚点的还要有那个 id），外链只认 https。站点文案里不出现日期时间。
"""

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parent.parent / "docs" / "site"

PAGES = (
    "index.html",
    "en/index.html",
    "zh/getting-started.html",
    "zh/config.html",
    "zh/extend.html",
    "zh/design.html",
    "zh/privacy.html",
    "en/getting-started.html",
    "en/config.html",
    "en/extend.html",
    "en/design.html",
    "en/privacy.html",
)

DOC_PAGES = "getting-started", "config", "extend", "design", "privacy"


class _Page(HTMLParser):
    """收集一页里的链接、id、nav 成员、viewport。"""

    def __init__(self):
        super().__init__()
        self.hrefs = []  # a/link 的 href
        self.srcs = []  # img 的 src
        self.ids = set()
        self.in_nav = False
        self.nav_hrefs = []
        self.viewport = False

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if d.get("id"):
            self.ids.add(d["id"])
        if tag == "nav":
            self.in_nav = True
        if tag == "meta" and d.get("name") == "viewport":
            self.viewport = True
        if tag == "a" and d.get("href"):
            self.hrefs.append(d["href"])
            if self.in_nav:
                self.nav_hrefs.append(d["href"])
        elif tag == "link" and d.get("href"):
            self.hrefs.append(d["href"])
        elif tag == "img" and d.get("src"):
            self.srcs.append(d["src"])

    def handle_endtag(self, tag):
        if tag == "nav":
            self.in_nav = False


def _parse(page: str) -> _Page:
    p = _Page()
    p.feed((SITE / page).read_text(encoding="utf-8"))
    return p


def _resolve(page: str, url: str) -> Path:
    """站内相对链接落到 SITE 下的路径（不带锚点）。"""
    return (SITE / Path(page).parent / url).resolve()


@pytest.fixture(scope="module")
def parsed():
    return {page: _parse(page) for page in PAGES}


# ---------------------------------------------------------------- 页面齐
def test_the_site_is_exactly_these_pages():
    # as_posix()：Windows 的分隔符是反斜杠，清单是正斜杠，先统一再比
    on_disk = {p.relative_to(SITE).as_posix() for p in SITE.rglob("*.html")}
    assert on_disk == set(PAGES), "多出来或少了页面都要在这里登记，死链检查靠这份清单"


def test_assets_are_present_and_used():
    for name in ("demo.gif", "hero.png"):
        assert (SITE / "assets" / name).is_file(), f"assets/{name} 没拷过来"
    src = (SITE / "index.html").read_text(encoding="utf-8")
    assert "assets/demo.gif" in src and "assets/hero.png" in src


# ---------------------------------------------------------------- 每页的门面
@pytest.mark.parametrize("page", PAGES)
def test_every_page_has_the_basics(parsed, page):
    p = parsed[page]
    text = (SITE / page).read_text(encoding="utf-8")
    assert p.viewport, "手机上要看得清，viewport 不能少"
    assert "<title>" in text and text.index("<title>") < text.index("</head>"), "标题要在 head 里"
    lang = re.search(r'<html lang="([^"]+)"', text).group(1)
    want = "en" if page.startswith("en/") else "zh"
    assert lang.startswith(want), "html lang 要和目录里的语言一致"


# ---------------------------------------------------------------- 死链
@pytest.mark.parametrize("page", PAGES)
def test_no_dead_links(parsed, page):
    p = parsed[page]
    targets = {}  # 站内目标文件 -> 该页上出现过的锚点
    for url in p.hrefs + p.srcs:
        if url.startswith("https://"):
            continue
        assert not url.startswith("http://"), "外链一律 https"
        assert url.startswith("mailto:") is False or url[7:] != ""
        if url.startswith("#"):
            assert url[1:] in p.ids, f"{page} 的页内锚点 {url} 落不到 id 上"
            continue
        path_part, _, frag = url.partition("#")
        target = _resolve(page, path_part)
        assert SITE in target.parents or target == SITE / path_part, f"{page} 链接 {url} 跑出站点了"
        assert target.is_file(), f"{page} 死链：{url}"
        if frag:
            targets.setdefault(target, set()).add(frag)
    for target, frags in targets.items():
        ids = _parse(str(target.relative_to(SITE))).ids
        for frag in frags:
            assert frag in ids, (
                f"{page} -> {url if False else target.name}#{frag} 在目标页上没有这个 id"
            )


# ---------------------------------------------------------------- 双语互链
@pytest.mark.parametrize("page", PAGES)
def test_language_switch_points_at_the_counterpart(parsed, page):
    p = parsed[page]
    name = page.rsplit("/", 1)[-1]
    if page.startswith("en/"):
        want = f"../zh/{name}" if name != "index.html" else "../index.html"
    else:
        want = f"../en/{name}" if name != "index.html" else "en/index.html"
    assert want in p.hrefs, f"{page} 的语言切换要指向 {want}"


# ---------------------------------------------------------------- 导航一致
@pytest.mark.parametrize("page", PAGES)
def test_nav_is_the_same_everywhere(parsed, page):
    nav = sorted(_resolve(page, url).relative_to(SITE).as_posix() for url in parsed[page].nav_hrefs)
    d = "en" if page.startswith("en/") else "zh"
    want = sorted(f"{d}/{n}.html" for n in DOC_PAGES)
    assert nav == want, "每页的导航都是同一份：本语言的五个文档页"


# ---------------------------------------------------------------- 文案
@pytest.mark.parametrize("page", PAGES)
def test_no_dates_or_times_in_the_copy(page):
    text = (SITE / page).read_text(encoding="utf-8")
    assert not re.search(r"\d{4}[-/.]\d{1,2}([-/.]\d{1,2})?", text), "站点文案不写日期"
    assert not re.search(r"\d{1,2}:\d{2}", text), "站点文案不写时刻"

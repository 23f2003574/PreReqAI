"""Text on the page meets WCAG 2.1 AA contrast in the light and the dark theme, and every table header names its column.

An axe-core audit found the study links at 1.73:1 in the dark theme (the page set no link colour, so the browser's default blue sat on the dark card) and an empty header over the plan table's
last column. This test computes the contrast of every visible text element of the analysed page itself, in both colour schemes, so it needs no extra dependency: 4.5:1 for normal text, 3:1 for
large text (24px, or 18.66px bold), against the first opaque background behind the element (an element over a background image or gradient is skipped and counted)."""
import pytest

from backend.tests.test_browser_web_workflow import analyse, browser, server  # noqa: F401  (the module's real-server launcher and Chromium fixture)

pytestmark = pytest.mark.browser

CONTRAST = """(onlyLinks) => {
  function rgba(text) { var m = (text || "").match(/rgba?\\(([^)]+)\\)/); if (!m) return null; var p = m[1].split(/[ ,\\/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1]; }
  function lum(c) { return c.slice(0, 3).map(function (v) { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }).reduce(function (s, v, i) { return s + v * [0.2126, 0.7152, 0.0722][i]; }, 0); }
  function over(top, under) { var a = top[3]; return [0, 1, 2].map(function (i) { return top[i] * a + under[i] * (1 - a); }).concat([1]); }
  function background(node) {
    var layers = [];
    for (var n = node; n && n.nodeType === 1; n = n.parentElement) {
      var style = getComputedStyle(n);
      if (style.backgroundImage && style.backgroundImage !== "none") return null;
      var c = rgba(style.backgroundColor);
      if (c && c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
    }
    var base = [255, 255, 255, 1];
    for (var i = layers.length - 1; i >= 0; i--) base = over(layers[i], base);
    return base;
  }
  var failures = [], checked = 0, skipped = 0;
  document.querySelectorAll(onlyLinks ? "a[href]" : "body *").forEach(function (node) {
    var own = Array.prototype.some.call(node.childNodes, function (c) { return c.nodeType === 3 && c.textContent.trim(); });
    if (!own || !node.getClientRects().length) return;
    var style = getComputedStyle(node);
    if (style.visibility === "hidden" || style.display === "none" || parseFloat(style.opacity) === 0) return;
    if (node.closest("[aria-hidden=true], svg, option, script, style")) return;
    var under = background(node);
    if (!under) { skipped++; return; }
    var fg = over(rgba(style.color), under), x = lum(fg), y = lum(under), ratio = (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
    var size = parseFloat(style.fontSize), bold = parseInt(style.fontWeight, 10) >= 700, large = size >= 24 || (bold && size >= 18.66);
    checked++;
    if (ratio < (large ? 3 : 4.5)) failures.push({tag: node.tagName.toLowerCase(), id: node.id, cls: node.className && String(node.className), text: node.textContent.trim().slice(0, 40), ratio: Math.round(ratio * 100) / 100, color: style.color});
  });
  return {checked: checked, skipped: skipped, failures: failures};
}"""


def _analysed(browser, server, scheme):  # noqa: F811
    context = browser.new_context(viewport={"width": 1100, "height": 1600}, bypass_csp=True, color_scheme=scheme)
    page = context.new_page()
    page.set_default_timeout(15000)
    page.goto(server)
    analyse(page)
    page.wait_for_selector("#plan table a[href]")
    return context, page


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_every_visible_text_meets_aa_contrast_in_both_themes(browser, server, scheme):  # noqa: F811
    context, page = _analysed(browser, server, scheme)
    try:
        result = page.evaluate(CONTRAST, False)
        assert result["checked"] > 100 and result["failures"] == [], result["failures"][:10]
    finally:
        context.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_links_read_clearly_unvisited_and_visited_and_show_focus(browser, server, scheme):  # noqa: F811
    context, page = _analysed(browser, server, scheme)
    try:
        links = page.evaluate(CONTRAST, True)
        assert links["checked"] >= 3 and links["failures"] == [], links["failures"]  # was 1.73:1 in the dark theme
        colours = page.evaluate("""() => { const a = document.querySelector('#plan table a[href]'); a.focus(); const s = getComputedStyle(a);
          return {color: s.color, outline: s.outlineStyle, width: parseFloat(s.outlineWidth), link: getComputedStyle(document.documentElement).getPropertyValue('--link').trim(),
                  visited: getComputedStyle(document.documentElement).getPropertyValue('--link-visited').trim()}; }""")
        assert colours["link"] and colours["visited"] and colours["link"] != colours["visited"]
        page.keyboard.press("Shift+Tab")
        page.keyboard.press("Tab")
        focused = page.evaluate("() => { const s = getComputedStyle(document.activeElement); return {tag: document.activeElement.tagName, outline: s.outlineStyle, width: parseFloat(s.outlineWidth)}; }")
        assert focused["tag"] == "A" and focused["outline"] != "none" and focused["width"] >= 2
    finally:
        context.close()


def test_every_table_header_names_its_column(browser, server):  # noqa: F811
    context, page = _analysed(browser, server, "light")
    try:
        empty = page.evaluate("() => Array.from(document.querySelectorAll('th')).filter(th => th.getClientRects().length && !th.textContent.trim() && !th.getAttribute('aria-label')).map(th => th.closest('[id]') && th.closest('[id]').id)")
        assert empty == []  # the plan table's last column had no header
        assert "Already known?" in page.locator("#plan table tr").first.inner_text()
    finally:
        context.close()

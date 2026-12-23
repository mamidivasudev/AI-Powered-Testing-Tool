"""Find menus that plain link/button scanning misses: a side panel behind an icon button,
groups made of clickable <div>s, and rows of module tiles. Nothing here is specific to one site."""

from __future__ import annotations

import re
from typing import Any

from core.browser.engine import BrowserEngine

_HELPERS_JS = r"""
  const cssPath = (el) => {
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur.tagName.toLowerCase() !== 'html') {
      if (cur.id && /^[a-zA-Z_][\w-]*$/.test(cur.id)) { parts.unshift('#' + cur.id); break; }
      let idx = 1;
      for (let sib = cur.previousElementSibling; sib; sib = sib.previousElementSibling)
        if (sib.tagName === cur.tagName) idx++;
      parts.unshift(cur.tagName.toLowerCase() + ':nth-of-type(' + idx + ')');
      cur = cur.parentElement;
    }
    return parts.join(' > ');
  };
  const pointer = (el) => getComputedStyle(el).cursor === 'pointer';
  const isTarget = (el) => el.matches('a[href], button, [role=button], [role=menuitem], [role=tab]')
    || (pointer(el) && !(el.parentElement && pointer(el.parentElement)));
  const shown = (el) => {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 1 && r.height > 1
      && r.right > 0 && r.left < innerWidth;  // a closed drawer is parked off-screen
  };
  const text = (el) => (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '')
    .trim().replace(/\s+/g, ' ');
  const targets = (scope) => [...scope.querySelectorAll('*')].filter(
    (el) => isTarget(el) && shown(el) && !el.disabled && !el.querySelector('a[href], button, [role=menuitem]'));
  const entry = (el) => ({
    label: text(el), href: el.getAttribute('href') || '', selector: cssPath(el),
    role: el.getAttribute('role') || (el.tagName === 'A' ? 'link' : 'button'),
  });
"""

_CLICKABLES_JS = (
    "(root) => {" + _HELPERS_JS + r"""
  const scope = root ? document.querySelector(root) : document.body;
  return scope ? targets(scope).map(entry).filter((e) => e.label && e.label.length <= 60) : [];
}"""
)

# A row of 4+ short, similar clickable items outside menus, tables and forms: module switchers, card tabs.
_TILES_JS = (
    "() => {" + _HELPERS_JS + r"""
  const groups = new Map();
  for (const el of targets(document.body)) {
    if (el.closest('table, [role=row], form, [role=dialog], nav, header, aside, [role=tablist]')) continue;
    const label = text(el);
    if (!label || label.length > 25 || /^[\d\W]+$/.test(label)) continue;
    let box = el.parentElement;
    if (box && box.children.length === 1) box = box.parentElement;  // each tile in its own wrapper
    const key = cssPath(box) + '@' + Math.round(el.getBoundingClientRect().top / 10);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(entry(el));
  }
  return [...groups.values()].filter((g) => g.length >= 4).flat();
}"""
)

# A column of 3+ clickable entries down the left edge: a section's own menu (e.g. a list of reports).
_SIDE_LIST_JS = (
    "() => {" + _HELPERS_JS + r"""
  const groups = new Map();
  for (const el of targets(document.body)) {
    if (el.closest('table, [role=row], form, [role=dialog], [role=menu], [role=listbox], .modal, nav, header, label')) continue;
    if (el.hasAttribute('aria-haspopup') || el.querySelector('input, select')) continue;
    const r = el.getBoundingClientRect(), label = text(el);
    if (!label || label.length > 60 || /^[\d\W]+$/.test(label)) continue;
    if (r.left > innerWidth * 0.3 || r.width > innerWidth * 0.35) continue;
    let box = el.parentElement;
    if (box && box.children.length === 1) box = box.parentElement;
    const key = cssPath(box) + '@' + Math.round(r.left / 10);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({top: Math.round(r.top), entry: entry(el)});
  }
  return [...groups.values()].filter((g) => new Set(g.map((i) => i.top)).size >= 3)
    .flat().map((i) => i.entry);
}"""
)

# Icon-only controls at the top of the page that look like they open a menu, best guess first.
_OPENERS_JS = (
    "() => {" + _HELPERS_JS + r"""
  const out = [];
  for (const el of targets(document.body)) {
    const r = el.getBoundingClientRect();
    if (r.top > 130 || (el.innerText || '').trim().length > 2 || el.getAttribute('href')?.length > 1) continue;
    const icon = el.querySelector('svg, i, img');
    const hint = [el, icon].filter(Boolean).map((n) => [n.getAttribute('aria-label'), n.getAttribute('title'),
      n.getAttribute('class'), n.id, n.getAttribute('data-testid')].join(' ')).join(' ').toLowerCase();
    if (/log.?out|profile|account|notif|search|theme|language|avatar|help/.test(hint)) continue;
    const score = (/hamburger|menu|sidebar|sidenav|drawer|\bbars\b|fa-bars|toggle/.test(hint) ? 2 : 0)
      + (r.left < 80 ? 1 : 0);
    if (score) out.push({score, selector: cssPath(el)});
  }
  return out.sort((a, b) => b.score - a.score).slice(0, 3).map((o) => o.selector);
}"""
)


def clickables(browser: BrowserEngine, root: str | None = None) -> list[dict[str, Any]]:
    return list(browser.page.evaluate(_CLICKABLES_JS, root) or [])


def tiles(browser: BrowserEngine) -> list[dict[str, Any]]:
    return list(browser.page.evaluate(_TILES_JS) or [])


_MAX_SIDE_LIST = 30  # a longer column is data (rows of a catalogue), not a menu


def side_list(browser: BrowserEngine) -> list[dict[str, Any]]:
    found = list(browser.page.evaluate(_SIDE_LIST_JS) or [])
    return found if len(found) <= _MAX_SIDE_LIST else []


def _common_ancestor(selectors: list[str]) -> str | None:
    parts = [s.split(" > ") for s in selectors]
    common: list[str] = []
    for level in zip(*parts):
        if len(set(level)) != 1:
            break
        common.append(level[0])
    return " > ".join(common) or None


def open_side_menu(browser: BrowserEngine) -> list[dict[str, Any]]:
    """Click likely menu icons; return the entries that appear (each knows how to get back to itself).

    A candidate that reveals nothing is clicked again, so an already open sidebar is left open.
    """
    for selector in browser.page.evaluate(_OPENERS_JS) or []:
        before = {e["label"] for e in clickables(browser)}
        url = browser.page.url
        try:
            browser.page.locator(selector).first.click(timeout=3000)
            browser.wait_until_loaded()
            if browser.page.url != url:
                browser.back()
                browser.wait_until_loaded()
                continue
            new = [e for e in clickables(browser) if e["label"] not in before]
            if len(new) >= 2:
                panel = _common_ancestor([e["selector"] for e in new])
                opener = {"label": "(menu button)", "href": "", "role": "button", "selector": selector}
                return [{**e, "panel": panel, "path": [opener]} for e in new]
            browser.page.locator(selector).first.click(timeout=2000)
        except Exception:  # noqa: BLE001
            browser.page.keyboard.press("Escape")
    return []


def _on_screen(browser: BrowserEngine, loc: Any) -> bool:
    try:
        box = loc.bounding_box(timeout=1000)
        width = browser.page.evaluate("() => window.innerWidth")
    except Exception:  # noqa: BLE001
        return True  # cannot tell: do not touch anything
    return bool(box) and box["x"] + box["width"] > 0 and box["x"] < width


def hittable(loc: Any) -> bool:
    """True when a click at the middle of `loc` would land on it (nothing else sits on top)."""
    try:
        return bool(loc.evaluate(
            "el => { const r = el.getBoundingClientRect(); if (!r.width || !r.height) return false;"
            " const t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);"
            " return !!t && (el.contains(t) || t.contains(el)); }", timeout=1000))
    except Exception:  # noqa: BLE001
        return True  # cannot tell: leave the choice as it was


def reveal(browser: BrowserEngine, loc: Any) -> bool:
    """Open a sidebar that slides in from off-screen (overlay layouts close it after every page change).

    True when `loc` can be seen. A menu button that does not help is clicked again, to leave things as they were.
    """
    if _on_screen(browser, loc):
        return True
    for selector in browser.page.evaluate(_OPENERS_JS) or []:
        try:
            button = browser.page.locator(selector).first
            button.click(timeout=2000)
            browser.page.wait_for_timeout(600)
            if _on_screen(browser, loc):
                return True
            button.click(timeout=2000)
        except Exception:  # noqa: BLE001
            continue
    return False


_DIALOGS = '[role="dialog"]:visible, [aria-modal="true"]:visible, .modal:visible'
_CLOSE_NAME_RE = re.compile(r"^\s*(close|cancel|dismiss|×|✕)\s*$", re.IGNORECASE)


def _clickable(loc: Any, timeout: int) -> bool:
    try:
        loc.click(trial=True, timeout=timeout)  # all click checks (nothing on top), without clicking
        return True
    except Exception:  # noqa: BLE001
        return False


def close_popup(browser: BrowserEngine, loc: Any) -> bool:
    """Close whatever covers `loc`, usually a pop-up an earlier click left open. True once it can be clicked."""
    if _clickable(loc, 1500):
        return True
    browser.page.keyboard.press("Escape")
    browser.page.wait_for_timeout(300)
    if _clickable(loc, 500):
        return True
    dialogs = browser.page.locator(_DIALOGS)
    buttons = dialogs.get_by_role("button", name=_CLOSE_NAME_RE).or_(
        dialogs.locator('.btn-close, .close, [data-dismiss="modal"], [data-bs-dismiss="modal"]')
    )
    for i in range(min(buttons.count(), 6)):
        try:
            buttons.nth(i).click(timeout=800)  # a close button that is itself covered just fails
        except Exception:  # noqa: BLE001
            continue
        browser.page.wait_for_timeout(300)
        if _clickable(loc, 500):
            return True
    return False

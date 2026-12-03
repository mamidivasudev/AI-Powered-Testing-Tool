"""Compact DOM, table, dialog, iframe & open-shadow-DOM webpage observer (Section 14)."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any
from playwright.sync_api import Frame, Page

from core.models import ObservedElement, PageObservation


_INSPECT_SCRIPT = """() => {
  const selector = 'a, button, input, select, textarea, h1, h2, h3, p, strong, table, dialog, iframe, [role], [data-testid]';
  const collected = [];
  const seen = new Set();

  function cssPath(el) {
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && cur.tagName.toLowerCase() !== 'html') {
      if (cur.id && /^[a-zA-Z_][\\w-]*$/.test(cur.id)) {
        parts.unshift('#' + cur.id);
        break;
      }
      let idx = 1;
      let sib = cur.previousElementSibling;
      while (sib) {
        if (sib.tagName === cur.tagName) idx++;
        sib = sib.previousElementSibling;
      }
      parts.unshift(cur.tagName.toLowerCase() + ':nth-of-type(' + idx + ')');
      cur = cur.parentElement;
    }
    return parts.join(' > ');
  }

  function walk(root) {
    const els = root.querySelectorAll(selector);
    for (const el of els) {
      if (seen.has(el)) continue;
      seen.add(el);
      collected.push(el);
      if (el.shadowRoot) {
        walk(el.shadowRoot);
      }
      if (collected.length >= 120) return;
    }
  }
  walk(document);

  const results = [];
  for (const rawEl of collected) {
    let el = rawEl;
    let tag = el.tagName.toLowerCase();
    const rawStyle = window.getComputedStyle(el);
    const rawBox = el.getBoundingClientRect();
    const isZeroOrOpaque = rawStyle.opacity === '0' || rawBox.width === 0 || rawBox.height === 0;
    if ((tag === 'input' && (el.type === 'checkbox' || el.type === 'radio')) && isZeroOrOpaque) {
      const lbl = el.closest('label');
      if (lbl && !seen.has(lbl)) {
        el = lbl;
        tag = 'label';
      } else {
        continue;
      }
    } else if (isZeroOrOpaque && tag !== 'iframe') {
      continue;
    }
    const rects = el.getClientRects();
    if ((!rects || rects.length === 0) && tag !== 'iframe') continue;
    const style = window.getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') continue;
    const inputType = (el.getAttribute('type') || '').toLowerCase();
    let label = '';
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) label = lbl.innerText.trim();
    }
    if (!label && el.closest('label')) {
      label = el.closest('label').innerText.trim();
    }
    const childInput = tag === 'label' ? el.querySelector('input[aria-label]') : null;
    const ariaLabel = el.getAttribute('aria-label') || (childInput ? childInput.getAttribute('aria-label') : '') || '';
    const testId = el.getAttribute('data-testid') || '';
    const role = el.getAttribute('role') || (tag === 'label' && childInput ? 'switch' : (tag === 'button' ? 'button' : (tag === 'a' ? 'link' : (tag === 'table' ? 'table' : ''))));
    const text = tag === 'table'
      ? `Table (${el.querySelectorAll('tr').length} rows)`
      : (el.innerText || '').trim().slice(0, 160);
    const placeholder = el.getAttribute('placeholder') || '';
    let value = '';
    if (tag === 'input' || tag === 'textarea' || tag === 'select') {
      value = inputType === 'password' ? (el.value ? '***' : '') : String(el.value || '').slice(0, 80);
    }
    const attrs = {};
    for (const k of ['id', 'name', 'data-testid', 'data-action', 'href', 'type', 'class', 'src']) {
      const v = el.getAttribute(k);
      if (v) attrs[k] = v.slice(0, 120);
    }
    results.push({
      tag,
      role,
      accessible_name: (ariaLabel || label || text || placeholder).slice(0, 120),
      label: label.slice(0, 80),
      placeholder: placeholder.slice(0, 80),
      input_type: inputType,
      text,
      value,
      enabled: !el.disabled,
      visible: true,
      attributes: attrs,
      css_path: cssPath(el)
    });
    if (results.length >= 80) break;
  }
  const bodyText = (document.body ? document.body.innerText : '').trim().slice(0, 1500);
  return { elements: results, bodyText };
}"""


def _build_candidate_locators(raw: dict[str, Any]) -> list[str]:
    """Build prioritized Playwright locators (Section 15)."""
    attrs = raw.get("attributes", {})
    locators: list[str] = []
    if test_id := attrs.get("data-testid"):
        locators.append(f'[data-testid="{test_id}"]')
    if (role := raw.get("role")) and (acc := raw.get("accessible_name")) and role in ("button", "link", "switch", "checkbox", "menuitem"):
        safe_acc = acc.replace('"', '\\"')[:60]
        locators.append(f'role={role}[name="{safe_acc}"]')
    if el_id := attrs.get("id"):
        locators.append(f"#{el_id}")
    if name := attrs.get("name"):
        locators.append(f'{raw["tag"]}[name="{name}"]')
    if placeholder := raw.get("placeholder"):
        locators.append(f'{raw["tag"]}[placeholder="{placeholder}"]')
    if text := raw.get("text"):
        safe_text = text.replace('"', '\\"')
        if raw["tag"] in ("button", "a", "h1", "h2", "h3", "p"):
            locators.append(f'{raw["tag"]}:has-text("{safe_text[:60]}")')
    if css_path := raw.get("css_path"):
        locators.append(css_path)
    return locators


class DOMObserver:
    """Extracts compact structured page observations from a Playwright Page or Frame."""

    def observe(
        self,
        target: Page | Frame,
        console_errors: list[str] | None = None,
        failed_requests: list[str] | None = None,
    ) -> PageObservation:
        raw_data = target.evaluate(_INSPECT_SCRIPT)
        elements: list[ObservedElement] = []
        for idx, raw in enumerate(raw_data.get("elements", []), start=1):
            elements.append(
                ObservedElement(
                    ref=f"e{idx}",
                    tag=raw["tag"],
                    role=raw.get("role", ""),
                    accessible_name=raw.get("accessible_name", ""),
                    label=raw.get("label", ""),
                    placeholder=raw.get("placeholder", ""),
                    input_type=raw.get("input_type", ""),
                    text=raw.get("text", ""),
                    value=raw.get("value", ""),
                    enabled=bool(raw.get("enabled", True)),
                    visible=bool(raw.get("visible", True)),
                    attributes=raw.get("attributes", {}),
                    candidate_locators=_build_candidate_locators(raw),
                )
            )
        url = target.url
        title = target.title() if isinstance(target, Page) else (target.name or target.url)
        excerpt = raw_data.get("bodyText", "")
        fp_payload = json.dumps(
            {
                "url": url,
                "title": title,
                "els": [
                    (e.tag, e.attributes.get("id", ""), e.text[:60], e.value, e.enabled)
                    for e in elements
                ],
                "excerpt": excerpt[:600],
            },
            sort_keys=True,
        )
        fingerprint = hashlib.sha256(fp_payload.encode("utf-8")).hexdigest()[:16]
        return PageObservation(
            url=url,
            title=title,
            elements=elements,
            visible_text_excerpt=excerpt,
            console_errors=list(console_errors or []),
            failed_requests=list(failed_requests or []),
            fingerprint=fingerprint,
            timestamp=time.time(),
        )

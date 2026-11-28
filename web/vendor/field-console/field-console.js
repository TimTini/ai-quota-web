(() => {
  'use strict';

  for (const group of document.querySelectorAll('[data-fc-tabs]')) {
    const pairs = [...group.querySelectorAll('[role="tab"]')]
      .filter((tab) => tab.closest('[data-fc-tabs]') === group)
      .map((tab) => [tab, document.getElementById(tab.getAttribute('aria-controls'))]);
    const panels = pairs.map(([, panel]) => panel);
    if (panels.includes(null) || new Set(panels).size !== panels.length ||
        panels.some((panel) => !group.contains(panel) || panel.getAttribute('role') !== 'tabpanel')) continue;

    const enabled = pairs.map(([tab]) => tab)
      .filter((tab) => !tab.disabled && tab.getAttribute('aria-disabled') !== 'true');
    if (!enabled.length) continue;

    let active;
    const select = (next, focus = false) => {
      if (next !== active) {
        for (const [tab, panel] of pairs) {
          const selected = tab === next;
          tab.setAttribute('aria-selected', String(selected));
          tab.tabIndex = selected ? 0 : -1;
          panel.hidden = !selected;
        }
        active = next;
        next.dispatchEvent(new CustomEvent('fc:tabchange', { bubbles: true }));
      }
      if (focus) next.focus();
    };

    select(enabled.find((tab) => tab.getAttribute('aria-selected') === 'true') || enabled[0]);
    const vertical = enabled[0].closest('[role="tablist"]')?.getAttribute('aria-orientation') === 'vertical';
    const previousKey = vertical ? 'ArrowUp' : 'ArrowLeft';
    const nextKey = vertical ? 'ArrowDown' : 'ArrowRight';

    enabled.forEach((tab, index) => {
      tab.addEventListener('click', () => select(tab));
      tab.addEventListener('keydown', (event) => {
        let next;
        if (event.key === 'Home') next = enabled[0];
        if (event.key === 'End') next = enabled.at(-1);
        if (event.key === previousKey) next = enabled[(index + enabled.length - 1) % enabled.length];
        if (event.key === nextKey) next = enabled[(index + 1) % enabled.length];
        if (next) {
          event.preventDefault();
          select(next, true);
        }
      });
    });
  }

  document.addEventListener('click', (event) => {
    const trigger = event.target.closest('[data-fc-dialog]');
    if (!trigger) return;
    const dialog = document.getElementById(trigger.dataset.fcDialog);
    if (dialog instanceof HTMLDialogElement && !dialog.open) dialog.showModal();
  });
})();

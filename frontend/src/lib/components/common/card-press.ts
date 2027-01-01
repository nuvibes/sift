// SPDX-License-Identifier: AGPL-3.0-or-later
import { goto } from '$app/navigation';

export type CardOpens = string | ((event: MouseEvent) => void);

const ACTIONS =
	'a, button, input, select, textarea, label, summary, [role="button"], [role="menuitem"], [role="checkbox"], [contenteditable], [inert]';

export function pressOnCard(event: MouseEvent, opens: CardOpens | undefined): void {
	const card = event.currentTarget as HTMLElement | null;
	const target = event.target as Element | null;
	if (!opens || !card || event.defaultPrevented || event.button !== 0) return;
	if (target?.closest(ACTIONS)) return;
	if (String(globalThis.getSelection?.() ?? '') !== '') return;
	if (typeof opens !== 'string') return opens(event);
	const link = [...card.querySelectorAll('a[href]')].find(
		(one) => one.getAttribute('href') === opens
	);
	if (link) link.dispatchEvent(new MouseEvent('click', event));
	else if (event.ctrlKey || event.metaKey || event.shiftKey) window.open(opens, '_blank');
	else void goto(opens);
}

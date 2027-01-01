export const LEAVE_MS = 300;

const OPENED_FROM_INSIDE = '[role="listbox"], [role="menu"]';

const TYPED_INTO =
	'input:not([type="button"]):not([type="checkbox"]):not([type="radio"]):not([type="range"]):not([type="file"]):not([type="submit"]), textarea, [contenteditable="true"]';

export function onThePanel(
	target: EventTarget | null,
	panel: Element | null,
	trigger: Element | null
): boolean {
	if (!(target instanceof Node)) return false;
	if (panel?.contains(target) || trigger?.contains(target)) return true;
	return target instanceof Element && target.closest(OPENED_FROM_INSIDE) !== null;
}

export function inTheGap(
	x: number,
	y: number,
	panel: Element | null,
	trigger: Element | null
): boolean {
	if (!panel || !trigger) return false;
	const p = panel.getBoundingClientRect();
	const t = trigger.getBoundingClientRect();
	if (p.width <= 0 || t.width <= 0) return false;
	const across = (from: number, to: number, at: number) => at >= from && at <= to;
	const wide = across(Math.min(p.left, t.left), Math.max(p.right, t.right), x);
	const tall = across(Math.min(p.top, t.top), Math.max(p.bottom, t.bottom), y);
	if (p.top >= t.bottom) return wide && across(t.bottom, p.top, y);
	if (p.bottom <= t.top) return wide && across(p.bottom, t.top, y);
	if (p.left >= t.right) return tall && across(t.right, p.left, x);
	if (p.right <= t.left) return tall && across(p.right, t.left, x);
	return false;
}

export function typingIn(panel: Element | null, active: Element | null): boolean {
	return panel !== null && active !== null && panel.contains(active) && active.matches(TYPED_INTO);
}

interface PointerLeave {
	open: () => boolean;
	hover: () => boolean;
	asked: () => boolean;
	panel: () => Element | null;
	trigger: () => Element | null;
	close: () => void;
}

export function closesWhenThePointerLeaves(on: PointerLeave): void {
	$effect(() => {
		if (!on.open() || !on.hover() || on.asked()) return;
		const panel = on.panel();
		const doc = panel?.ownerDocument ?? (typeof document === 'undefined' ? null : document);
		if (!doc) return;
		let timer: ReturnType<typeof setTimeout> | null = null;
		const stop = (): void => {
			if (timer !== null) clearTimeout(timer);
			timer = null;
		};

		const moved = (event: PointerEvent): void => {
			if (event.pointerType !== 'mouse') return;
			const box = on.panel();
			const trigger = on.trigger();
			if (
				onThePanel(event.target, box, trigger) ||
				inTheGap(event.clientX, event.clientY, box, trigger) ||
				typingIn(box, doc.activeElement)
			) {
				stop();
				return;
			}
			if (timer !== null) return;
			timer = setTimeout(() => {
				timer = null;
				if (!typingIn(on.panel(), doc.activeElement)) on.close();
			}, LEAVE_MS);
		};

		doc.addEventListener('pointermove', moved, true);
		return () => {
			doc.removeEventListener('pointermove', moved, true);
			stop();
		};
	});
}

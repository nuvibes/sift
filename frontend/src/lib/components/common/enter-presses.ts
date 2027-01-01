export const SHEET_ACT = 'data-sheet-act';

const ONE_LINE = new Set(['', 'text', 'search', 'email', 'url', 'tel', 'password', 'number']);

const ACTS = `[${SHEET_ACT}], button.btn.primary`;

function plainEnter(event: KeyboardEvent): event is KeyboardEvent & { target: HTMLInputElement } {
	if (event.key !== 'Enter' || event.defaultPrevented) return false;
	if (event.isComposing || event.keyCode === 229) return false;
	if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return false;
	const box = event.target;
	if (!(box instanceof HTMLInputElement) || !ONE_LINE.has(box.getAttribute('type') ?? '')) {
		return false;
	}
	if (box.form !== null || box.readOnly) return false;
	return box.getAttribute('role') !== 'combobox' && box.getAttribute('aria-expanded') !== 'true';
}

function enterAct(sheet: HTMLElement): HTMLButtonElement | null {
	const acts = [...sheet.querySelectorAll<HTMLButtonElement>(ACTS)].filter(
		(act) => !act.closest('[hidden], [inert]')
	);
	if (acts.length !== 1) return null;
	const [act] = acts;
	return act.disabled || act.getAttribute('aria-disabled') === 'true' ? null : act;
}

export function onEnter(act: () => void, ready: () => boolean = () => true) {
	return (event: KeyboardEvent): void => {
		if (!plainEnter(event) || !ready()) return;
		event.preventDefault();
		act();
	};
}

export function enterPresses(event: KeyboardEvent, sheet: HTMLElement): void {
	if (!plainEnter(event)) return;
	const act = enterAct(sheet);
	if (!act) return;
	event.preventDefault();
	act.click();
}

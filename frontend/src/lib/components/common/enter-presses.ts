/* Enter in a one-line box presses the one act of the sheet it is in, as it would in a form. */

/** The mark on a sheet's act that Enter may press: `ConfirmDialog` sets it unless destructive. */
export const SHEET_ACT = 'data-sheet-act';

/** The boxes Enter finishes. A multi-line box keeps Enter for a new line. */
const ONE_LINE = new Set(['', 'text', 'search', 'email', 'url', 'tel', 'password', 'number']);

/** What Enter presses: an act `ConfirmDialog` marked, or the one `primary` Button. A danger
 *  Button is never one, so a destructive answer stays a deliberate press. */
const ACTS = `[${SHEET_ACT}], button.btn.primary`;

/** Whether this key is a plain Enter in a one-line box nothing else answered. */
function plainEnter(event: KeyboardEvent): event is KeyboardEvent & { target: HTMLInputElement } {
	if (event.key !== 'Enter' || event.defaultPrevented) return false;
	// An input method still putting a word together uses Enter to accept it.
	if (event.isComposing || event.keyCode === 229) return false;
	if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return false;
	const box = event.target;
	if (!(box instanceof HTMLInputElement) || !ONE_LINE.has(box.getAttribute('type') ?? '')) {
		return false;
	}
	// A form answers its own Enter; a list box open under the field takes it for its row.
	if (box.form !== null || box.readOnly) return false;
	return box.getAttribute('role') !== 'combobox' && box.getAttribute('aria-expanded') !== 'true';
}

/** The act Enter presses in `sheet`: the one there is, enabled; none where there are several. */
export function enterAct(sheet: HTMLElement): HTMLButtonElement | null {
	const acts = [...sheet.querySelectorAll<HTMLButtonElement>(ACTS)].filter(
		(act) => !act.closest('[hidden], [inert]')
	);
	if (acts.length !== 1) return null;
	const [act] = acts;
	return act.disabled || act.getAttribute('aria-disabled') === 'true' ? null : act;
}

/** A one-line box on a page, outside any sheet or form, whose Enter does `act` while `ready`
 *  says the press beside it could be pressed. */
export function onEnter(act: () => void, ready: () => boolean = () => true) {
	return (event: KeyboardEvent): void => {
		if (!plainEnter(event) || !ready()) return;
		event.preventDefault();
		act();
	};
}

/** Press the sheet's act for a plain Enter in one of its one-line boxes. */
export function enterPresses(event: KeyboardEvent, sheet: HTMLElement): void {
	if (!plainEnter(event)) return;
	const act = enterAct(sheet);
	if (!act) return;
	event.preventDefault();
	act.click();
}

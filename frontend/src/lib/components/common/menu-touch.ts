import { takesTyping } from '$lib/shell/keyboard.svelte';

export function handOn(handler: unknown, event: Event): void {
	if (typeof handler === 'function') handler(event);
}

export function libraryMaySee(event: PointerEvent): boolean {
	return event.pointerType === 'mouse';
}

// quirk: WebKit raises no click for a touch whose pointerdown was prevented
export function keepFocusOnPress(event: PointerEvent): void {
	if (event.pointerType !== 'touch') event.preventDefault();
}

interface TouchPress {
	down(event: PointerEvent): void;
	readonly kind: string | null;
}

export function touchPress(): TouchPress {
	let kind: string | null = null;
	const ended = () => {
		kind = null;
		window.removeEventListener('pointerup', ended, true);
		window.removeEventListener('pointercancel', ended, true);
	};
	return {
		down(event) {
			ended();
			if (event.button !== 0) return;
			kind = event.pointerType || null;
			window.addEventListener('pointerup', ended, true);
			window.addEventListener('pointercancel', ended, true);
		},
		get kind() {
			return kind;
		}
	};
}

export function refusesTheHold(event: MouseEvent, pressKind: string | null): boolean {
	const said = 'pointerType' in event ? (event as PointerEvent).pointerType : '';
	const hold =
		said === 'touch' || (pressKind !== null && (pressKind === 'touch' || pressKind === 'pen'));
	if (hold) event.preventDefault();
	return hold;
}

export function opensOnAPress(event: PointerEvent): void {
	if (event.pointerType !== 'mouse') return;
	event.preventDefault();
	const row = event.currentTarget;
	if (row instanceof HTMLElement && !row.hasAttribute('data-disabled'))
		row.focus({ preventScroll: true });
}

const PICTURES = 'img, video, canvas';

const solid = (colour: string): boolean => !/^transparent$|^rgba\(|\//.test(colour);

function showsAPicture(event: MouseEvent): boolean {
	const { target } = event;
	if (!(target instanceof Element) || takesTyping(target)) return false;
	if (target.matches(PICTURES)) return true;
	for (const layer of document.elementsFromPoint(event.clientX, event.clientY)) {
		if (layer.matches(PICTURES)) return true;
		if (solid(getComputedStyle(layer).backgroundColor)) return false;
	}
	return false;
}

export function refuseHoldsOnPictures(): () => void {
	const press = touchPress();
	const down = (event: PointerEvent) => press.down(event);
	const raised = (event: MouseEvent) => {
		if (showsAPicture(event)) refusesTheHold(event, press.kind);
	};
	window.addEventListener('pointerdown', down, true);
	window.addEventListener('contextmenu', raised);
	return () => {
		window.removeEventListener('pointerdown', down, true);
		window.removeEventListener('contextmenu', raised);
	};
}

interface SheetPresses {
	reset(): void;
	down(): void;
	up(event: PointerEvent): void;
	click(event: MouseEvent): void;
}

export function sheetPresses(): SheetPresses {
	let pressedInside = false;
	return {
		reset() {
			pressedInside = false;
		},
		down() {
			pressedInside = true;
		},
		up(event) {
			if (!pressedInside) event.preventDefault();
		},
		click(event) {
			if (pressedInside || event.detail === 0) return;
			event.preventDefault();
			event.stopPropagation();
		}
	};
}

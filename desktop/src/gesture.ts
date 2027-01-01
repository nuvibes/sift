export const GESTURE_WINDOW_MS = 5000;

const PRESSES = new Set(['mouseDown', 'rawKeyDown', 'keyDown', 'gestureTap', 'touchStart']);

const POINTER_PRESSES = new Set(['mouseDown', 'gestureTap', 'touchStart']);
const BUTTON_KEYS = new Set(['enter', 'return', 'space', ' ']);

export type PressKind = 'any' | 'button';

export interface Input {
	type: string;
	key?: string;
	keyCode?: string;
}

export interface InputSource {
	on(event: 'input-event', listener: (event: unknown, input: Input) => void): unknown;
}

export function worksAButton(input: Input): boolean {
	if (POINTER_PRESSES.has(input.type)) return true;
	return (
		PRESSES.has(input.type) && BUTTON_KEYS.has((input.key ?? input.keyCode ?? '').toLowerCase())
	);
}

const lastPress = new WeakMap<object, { at: number; button: boolean }>();

export function notePress(contents: object, at: number = performance.now(), button = true): void {
	lastPress.set(contents, { at, button });
}

export function watchGestures(contents: InputSource & object): void {
	contents.on('input-event', (_event, input) => {
		if (PRESSES.has(input.type)) notePress(contents, performance.now(), worksAButton(input));
	});
}

export function takeGesture(
	contents: object,
	now: number = performance.now(),
	kind: PressKind = 'any'
): boolean {
	const last = lastPress.get(contents);
	if (last === undefined || now - last.at > GESTURE_WINDOW_MS || now < last.at) return false;
	if (kind === 'button' && !last.button) return false;
	lastPress.delete(contents);
	return true;
}

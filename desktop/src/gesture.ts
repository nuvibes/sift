/* Whether somebody has just pressed a key or clicked in a window. */

/** How long a press stays good for. The browser's own user-activation window is about this long. */
export const GESTURE_WINDOW_MS = 5000;

/** The input that counts as somebody acting: a press, not a hover, a scroll or a key coming up. */
const PRESSES = new Set(['mouseDown', 'rawKeyDown', 'keyDown', 'gestureTap', 'touchStart']);

/** The presses that work a button: a click, a tap, or Enter or Space. Typing in a field is not one. */
const POINTER_PRESSES = new Set(['mouseDown', 'gestureTap', 'touchStart']);
const BUTTON_KEYS = new Set(['enter', 'return', 'space', ' ']);

/** What a press must have been: any key or click, or one that works a button. */
export type PressKind = 'any' | 'button';

/** The input as the window reports it. A key is named by `key`, or by `keyCode` as its types say. */
export interface Input {
	type: string;
	key?: string;
	keyCode?: string;
}

/** The one event this needs from a window's contents, named so a test can hand in its own. */
export interface InputSource {
	on(event: 'input-event', listener: (event: unknown, input: Input) => void): unknown;
}

/** Whether this input works a button. */
export function worksAButton(input: Input): boolean {
	if (POINTER_PRESSES.has(input.type)) return true;
	return (
		PRESSES.has(input.type) && BUTTON_KEYS.has((input.key ?? input.keyCode ?? '').toLowerCase())
	);
}

/* On the monotonic clock: a wall clock that is corrected backwards would otherwise make a press
   look as if it had not happened yet. */
const lastPress = new WeakMap<object, { at: number; button: boolean }>();

/** Record a press on this window's contents. Exported for the tests; `watchGestures` is what calls it. */
export function notePress(contents: object, at: number = performance.now(), button = true): void {
	lastPress.set(contents, { at, button });
}

/** Start noticing presses in one window. Called once, when the window is made. */
export function watchGestures(contents: InputSource & object): void {
	contents.on('input-event', (_event, input) => {
		if (PRESSES.has(input.type)) notePress(contents, performance.now(), worksAButton(input));
	});
}

/** Whether the latest press happened recently enough and was of the kind asked, and if so, use it up. */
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

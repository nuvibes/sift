/*
 * Whether the window is a phone's, as something script can read, watched rather than read once:
 * what a primitive draws there is a decision about markup, which a media query cannot reach.
 *
 * A phone is a phone whichever way it is held: narrow, or a touch screen too short to be anything
 * else. The short half stops where a window has room for the rail's labels, because the window gives
 * way to the on-screen keyboard: a tablet on its side is that short while somebody types on it.
 *
 * CSS cannot read a constant, so every stylesheet writes these same words out, and
 * `phone-width.test.ts` refuses one that writes others. Absent `matchMedia` (the unit environment)
 * the answer is false; a test that wants the phone sets `phoneWidth.yes` itself.
 */

/** The window a phone is drawn in. Absolute lengths, as every floor is. */
export const PHONE_WIDTH =
	'(max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)';

/** Every other window: the exact negation, written so that more conditions can follow it. */
export const DESK_WIDTH =
	'(min-width: 768px) and (not ((pointer: coarse) and (max-height: 500px) and (max-width: 1023px)))';

/** A phone on its side; the floor keeps out one held upright whose keyboard is up. */
export const SIDEWAYS_PHONE =
	'(pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px)';

class PhoneWidth {
	/** Whether the window is a phone's now. */
	yes = $state(false);
	/** Whether that phone is on its side. */
	sideways = $state(false);

	constructor() {
		if (typeof matchMedia !== 'function') return;
		const media = matchMedia(PHONE_WIDTH);
		this.yes = media.matches;
		media.addEventListener('change', (event) => (this.yes = event.matches));
		const side = matchMedia(SIDEWAYS_PHONE);
		this.sideways = side.matches;
		side.addEventListener('change', (event) => (this.sideways = event.matches));
	}
}

/** The one reading of the phone's window, shared by every primitive that reshapes on a phone. */
export const phoneWidth = new PhoneWidth();

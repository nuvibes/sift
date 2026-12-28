// SPDX-License-Identifier: AGPL-3.0-or-later
/** Taps of a finger counted together while they keep coming at one place: 2 is a double tap. */

/** The longest between two taps of one double tap, and so how long a single tap may have to wait. */
export const TAP_AGAIN_MS = 300;

/** How far apart, in CSS pixels, two of them may land. */
const TAP_AGAIN_PX = 48;

interface Tap {
	clientX: number;
	clientY: number;
	timeStamp: number;
}

export class Taps {
	#last: { x: number; y: number; at: number } | null = null;
	#count = 0;

	count({ clientX: x, clientY: y, timeStamp: at }: Tap): number {
		const last = this.#last;
		const again =
			last !== null &&
			at - last.at <= TAP_AGAIN_MS &&
			Math.hypot(x - last.x, y - last.y) <= TAP_AGAIN_PX;
		this.#count = again ? this.#count + 1 : 1;
		this.#last = { x, y, at };
		return this.#count;
	}
}

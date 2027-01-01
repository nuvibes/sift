// SPDX-License-Identifier: AGPL-3.0-or-later

const A_FINGER = '(pointer: coarse)';

class Finger {
	yes = $state(false);

	constructor() {
		if (typeof matchMedia !== 'function') return;
		const media = matchMedia(A_FINGER);
		this.yes = media.matches;
		media.addEventListener('change', (event) => (this.yes = event.matches));
	}
}

export const finger = new Finger();

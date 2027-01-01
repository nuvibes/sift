// SPDX-License-Identifier: AGPL-3.0-or-later

export const NARROW_DOWNLOADS = '(max-width: 719px)';

export const FACTS_UNDER_THE_NAME = '(max-width: 1439px)';

export class Narrow {
	yes = $state(false);

	constructor(query: string = NARROW_DOWNLOADS) {
		if (typeof matchMedia !== 'function') return;
		const media = matchMedia(query);
		this.yes = media.matches;
		media.addEventListener('change', (event) => (this.yes = event.matches));
	}
}

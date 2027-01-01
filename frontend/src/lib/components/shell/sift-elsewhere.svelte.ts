// SPDX-License-Identifier: AGPL-3.0-or-later

import { bridge } from '$lib/bridge';

class SiftElsewhere {
	#asked = false;
	#yes = $state(false);

	get yes(): boolean {
		if (!this.#asked) {
			this.#asked = true;
			bridge.localHardware().then(
				(machine) => (this.#yes = machine !== null),
				() => {}
			);
		}
		return this.#yes;
	}
}

export const siftElsewhere = new SiftElsewhere();

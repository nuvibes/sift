// SPDX-License-Identifier: AGPL-3.0-or-later
/* Why Smart Search is greyed in the search box, and the setting that answers each reason. */

import type { SemanticAvailable } from '$lib/search/semantic.svelte';
import { GREYED } from '$lib/tips/greyed';

/** The server's closed set, and `no_answer` where the server could not be asked. */
export type SmartSearchGreyed = NonNullable<SemanticAvailable['why']> | 'no_answer';

/** The pane every one of these settings is on. */
export const SMART_SEARCH_PANE = 'semantic';

interface Reason {
	says: string;
	/** What a guest is told, where the sentence above asks for something only an admin can do. */
	guest?: string;
	/** The row on Settings > Smart Search a press opens for an admin. */
	setting?: string;
}

/** Where the pane says what is wrong in full, for a reason no switch on it answers. */
const STATUS = 'semantic.status';

const REASONS: Record<SmartSearchGreyed, Reason> = {
	off: {
		says: GREYED.smartSearchOff,
		guest: GREYED.smartSearchOffForGuests,
		setting: 'semantic.enabled'
	},
	held_off: { says: GREYED.smartSearchHeld, setting: STATUS },
	no_models: {
		says: GREYED.smartSearchNoModels,
		guest: GREYED.smartSearchNoModelsForGuests,
		setting: 'semantic.download'
	},
	device: {
		says: GREYED.smartSearchDevice,
		guest: GREYED.smartSearchDeviceForGuests,
		setting: 'semantic.device'
	},
	gpu_stopped: { says: GREYED.smartSearchGpuStopped, setting: STATUS },
	runtime: { says: GREYED.smartSearchRuntime, setting: STATUS },
	unsupported: { says: GREYED.smartSearchUnsupported, setting: STATUS },
	no_answer: { says: GREYED.smartSearchNoAnswer }
};

/** The one sentence, and for an admin the setting a press opens. */
export function whyGreyed(
	why: SmartSearchGreyed,
	isAdmin: boolean
): { why: string; setting?: string } {
	const { says, guest, setting } = REASONS[why];
	return isAdmin ? { why: says, setting } : { why: guest ?? says };
}

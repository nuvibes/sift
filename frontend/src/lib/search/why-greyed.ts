// SPDX-License-Identifier: AGPL-3.0-or-later

import type { SemanticAvailable } from '$lib/search/semantic.svelte';
import { GREYED } from '$lib/tips/greyed';

export type SmartSearchGreyed = NonNullable<SemanticAvailable['why']> | 'no_answer';

export const SMART_SEARCH_PANE = 'semantic';

interface Reason {
	says: string;
	guest?: string;
	setting?: string;
}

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

export function whyGreyed(
	why: SmartSearchGreyed,
	isAdmin: boolean
): { why: string; setting?: string } {
	const { says, guest, setting } = REASONS[why];
	return isAdmin ? { why: says, setting } : { why: guest ?? says };
}

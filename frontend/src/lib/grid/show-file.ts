/* SPDX-License-Identifier: AGPL-3.0-or-later */
/* Open in Explorer: the file shown in its folder by the Sift app, or a sentence saying why not. */

import { bridge, type ShowFileOutcome } from '$lib/bridge';
import { toasts } from '$lib/shell/toasts.svelte';

/** What each way of not showing it says. Never silence: a press with no answer looks broken. */
export const NOT_SHOWN: Record<Exclude<ShowFileOutcome, 'shown'>, string> = {
	elsewhere: "This file isn't on this device, so Explorer can't open its folder",
	missing: "The file isn't in its folder. The drive it's on may not be connected.",
	unavailable: "Explorer couldn't open the file's folder"
};

export async function showFile(assetId: string): Promise<void> {
	const outcome = await bridge.showFile(assetId);
	if (outcome !== 'shown') toasts.show(NOT_SHOWN[outcome], { tone: 'error' });
}

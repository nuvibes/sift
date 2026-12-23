// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A file of the run that the server will not give this user: deleted, or hidden since the list was
 * read. The answer is the same for both on purpose, so a player steps past the file and says
 * nothing. A file merely missing from its folder is given: its record says so.
 */
import { isMissing } from '$lib/api/client';
import { forgetAsset } from './asset-view';
import { run } from './run.svelte';

export function notGiven(failure: unknown): boolean {
	return isMissing(failure) || (failure as { status?: number } | null)?.status === 403;
}

/** Take the file out of the run, so neither direction meets it again. */
export function passBy(id: string): void {
	forgetAsset(id);
	run.moved();
}

// SPDX-License-Identifier: AGPL-3.0-or-later
import { isMissing } from '$lib/api/client';
import { forgetAsset } from './asset-view';
import { run } from './run.svelte';

export function notGiven(failure: unknown): boolean {
	return isMissing(failure) || (failure as { status?: number } | null)?.status === 403;
}

export function passBy(id: string): void {
	forgetAsset(id);
	run.moved();
}

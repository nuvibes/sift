// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '$lib/api/schema';

/** Everything a task still has to do, by its record. */
export function leftOf({ left }: components['schemas']['TaskRecord']): number {
	return left.queued + left.coming + left.on_request;
}

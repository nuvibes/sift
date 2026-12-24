// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '$lib/api/schema';

type FilterProblem = components['schemas']['FilterProblem'];

/** The server's sentence for a search it refused whole, among what it could not read, or null. */
export function refusalIn(problems: readonly FilterProblem[] | undefined): string | null {
	return problems?.find((one) => one.kind === 'too_many')?.reason ?? null;
}

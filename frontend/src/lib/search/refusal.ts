// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '$lib/api/schema';

type FilterProblem = components['schemas']['FilterProblem'];

/** The filters whose value could not be read, each of which matches nothing. */
export function unreadIn(problems: readonly FilterProblem[] | undefined): FilterProblem[] {
	return (problems ?? []).filter((one) => one.kind !== 'too_many');
}

/** Which value could not be read, and why. */
export function unreadSays(problem: FilterProblem): string {
	return `${problem.field}:${problem.value} couldn't be read: ${problem.reason}.`;
}

/** The server's sentence for a search it refused whole, among what it could not read, or null. */
export function refusalIn(problems: readonly FilterProblem[] | undefined): string | null {
	return problems?.find((one) => one.kind === 'too_many')?.reason ?? null;
}

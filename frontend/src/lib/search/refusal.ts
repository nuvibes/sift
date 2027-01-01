// SPDX-License-Identifier: AGPL-3.0-or-later
import type { components } from '$lib/api/schema';

type FilterProblem = components['schemas']['FilterProblem'];

export function unreadIn(problems: readonly FilterProblem[] | undefined): FilterProblem[] {
	return (problems ?? []).filter((one) => one.kind !== 'too_many');
}

export function unreadSays(problem: FilterProblem): string {
	return `${problem.field}:${problem.value} couldn't be read: ${problem.reason}.`;
}

export function refusalIn(problems: readonly FilterProblem[] | undefined): string | null {
	return problems?.find((one) => one.kind === 'too_many')?.reason ?? null;
}

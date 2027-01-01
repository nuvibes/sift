import type { Verb } from '$lib/components/common/verbs';

export function withDelete(
	options: readonly Verb[] | undefined,
	offered: boolean,
	run: () => void
): Verb[] {
	const listed = [...(options ?? [])];
	if (offered) {
		listed.push({ id: 'delete', label: 'Delete', icon: 'delete', destructive: true, run });
	}
	return listed;
}

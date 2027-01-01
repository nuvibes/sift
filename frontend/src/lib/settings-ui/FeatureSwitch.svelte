<script lang="ts" module>
	import type { Searchable } from '$lib/settings-ui/search';
	import type { SettingEntry } from '$lib/settings-ui/settings';

	export const COPY = {
		off: 'Off'
	} as const;

	export function namesOf(
		keys: readonly string[],
		entries: ReadonlyMap<string, SettingEntry>,
		searchable: readonly Searchable[]
	): Record<string, string> {
		const named: Record<string, string> = {};
		for (const key of keys) {
			const name =
				entries.get(key)?.label ?? searchable.find((one) => one.key === key)?.name ?? undefined;
			if (name) named[key] = name;
		}
		return named;
	}
</script>

<script lang="ts">
	import { explainAbsentRows, hiddenWhile } from '$lib/settings-ui/settings-anchor.svelte';
	import SettingRow from './SettingRow.svelte';

	interface Props {
		entry: SettingEntry;
		on: boolean;
		onchange: (on: boolean) => void;
		hides?: Record<string, string>;
	}

	let { entry, on, onchange, hides = {} }: Props = $props();

	$effect(() =>
		explainAbsentRows((key) => {
			const row = hides[key];
			if (on || !row || !entry.label) return null;
			return { because: hiddenWhile(row, entry.label, COPY.off), near: entry.key };
		})
	);
</script>

<SettingRow {entry} value={on} onchange={(next: unknown) => onchange(next === true)} />

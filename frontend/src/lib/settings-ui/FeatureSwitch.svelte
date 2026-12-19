<script lang="ts" module>
	import type { Searchable } from '$lib/settings-ui/search';
	import type { SettingEntry } from '$lib/settings-ui/settings';

	/** The words this row writes itself. The switch's own name and help are its registered ones. */
	export const COPY = {
		off: 'Off'
	} as const;

	/** Rows drawn only while on, by key, under a setting's label or the search entry's name. */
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
	/* A recognition feature's switch, first on the feature's own pane. The same setting is drawn on
	 * Identify's page too (`RecognitionSection`): one stored value, read again wherever it changes. */
	import { explainAbsentRows, hiddenWhile } from '$lib/settings-ui/settings-anchor.svelte';
	import SettingRow from './SettingRow.svelte';

	interface Props {
		/** The switch's registered declaration: its key, name and help. */
		entry: SettingEntry;
		/** Whether it is on now. */
		on: boolean;
		/** Saves the switch, the pane's own write, so its rollback is the pane's. */
		onchange: (on: boolean) => void;
		/** Rows drawn only while it is on (`namesOf`): a link to one rings this row instead. */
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

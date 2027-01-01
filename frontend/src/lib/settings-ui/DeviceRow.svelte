<script lang="ts">
	import SettingRow from './SettingRow.svelte';
	import type { SettingEntry } from './settings';
	import { STILL_CHECKING } from './still-checking';

	interface Props {
		entry: SettingEntry;
		value: unknown;
		onchange: (value: unknown) => Promise<void>;
	}

	let { entry, value, onchange }: Props = $props();

	const SAID_AFTER_MS = 400;
	const TAKEN_AS_THEY_ARE = ['auto', 'cpu'];

	let waiting = $state(false);
	let newest = 0;

	async function choose(next: unknown) {
		const mine = ++newest;
		waiting = false;
		const late = TAKEN_AS_THEY_ARE.includes(String(next))
			? undefined
			: setTimeout(() => (waiting = mine === newest), SAID_AFTER_MS);
		try {
			await onchange(next);
		} finally {
			clearTimeout(late);
			if (mine === newest) waiting = false;
		}
	}
</script>

{#snippet checking()}<span role="status">{STILL_CHECKING}</span>{/snippet}

<SettingRow
	{entry}
	{value}
	onchange={(next) => void choose(next)}
	foot={waiting ? checking : undefined}
/>

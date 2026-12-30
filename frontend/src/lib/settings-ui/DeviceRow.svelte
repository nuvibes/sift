<script lang="ts">
	/* What a feature's models run on. Choosing a GPU asks the model runtime first, which can take a
	   while just after a start, so the row says what it is waiting for. */
	import SettingRow from './SettingRow.svelte';
	import type { SettingEntry } from './settings';
	import { STILL_CHECKING } from './still-checking';

	interface Props {
		entry: SettingEntry;
		value: unknown;
		/** Saves the choice; settles once the server has answered. */
		onchange: (value: unknown) => Promise<void>;
	}

	let { entry, value, onchange }: Props = $props();

	/* A save this quick says nothing. */
	const SAID_AFTER_MS = 400;
	/* The two the server takes without asking the runtime. */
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

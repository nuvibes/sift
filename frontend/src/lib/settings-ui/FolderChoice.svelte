<script lang="ts">
	/* A setting that holds a folder, chosen by pointing at it rather than typed. */
	import { withinSentence } from '$lib/shell/within-sentence';
	import { Button } from '$lib/components/common';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import PathText from '$lib/components/PathText.svelte';
	import FolderSheet from '$lib/library/FolderSheet.svelte';
	import type { Scope } from '$lib/library/picker.svelte';
	import type { SettingEntry } from '$lib/settings-ui/settings';

	interface Props {
		/** The setting's declaration: its key (the row's address), its name and its help. */
		entry: SettingEntry;
		/** The folder chosen now, or empty for the default place. */
		value: string;
		/** What an empty value means, said in the row: "Beside Sift's own data". */
		empty: string;
		/** The press that goes back to the default place, where there is one. */
		reset?: string;
		/** The sheet's title, where "Choose the" and the row's name do not read as one. */
		title?: string;
		/** Where the sheet's list starts: the folders Sift has, or that computer's drives. */
		scope?: Scope;
		onchange: (folder: string) => void;
	}

	let { entry, value, empty, reset, title, scope = 'granted', onchange }: Props = $props();

	const COPY = {
		choose: 'Choose\u2026',
		title: (name: string) => `Choose the ${withinSentence(name)}`,
		help: "Select folders until you're in the one you want.",
		use: 'Use this folder'
	} as const;

	let sheet = $state<FolderSheet>();
	let open = $state(false);
</script>

<LabelledRow
	id={entry.key}
	label={entry.label ?? entry.key}
	help={entry.help ?? undefined}
	wide
	besideField
>
	<div class="choice">
		{#if value}
			<span class="chosen"><bdi><PathText path={value} /></bdi></span>
			{#if reset}
				<Button tone="ghost" onclick={() => onchange('')}>{reset}</Button>
			{/if}
		{:else}
			<span class="chosen">{empty}</span>
		{/if}
		<Button tone="secondary" icon="folder" onclick={() => void sheet?.show()}>{COPY.choose}</Button>
	</div>
</LabelledRow>

<FolderSheet
	bind:this={sheet}
	bind:open
	title={title ?? COPY.title(entry.label ?? entry.key)}
	{scope}
	help={COPY.help}
	use={COPY.use}
	onchoose={({ path }) => {
		/* Nothing given back: the sheet reads a string as a refusal to say. */
		onchange(path);
	}}
/>

<style>
	/* A press goes to a line of its own where the words before it leave no room. */
	.choice {
		display: flex;
		flex: 1;
		flex-wrap: wrap;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
		min-inline-size: 0;
	}

	/* Read whole, on as many lines as it takes: a folder with no break in it wraps anywhere. */
	.chosen {
		min-inline-size: 0;
		overflow-wrap: anywhere;
		color: var(--sift-ink-2);
		font: var(--text-body);
	}
</style>

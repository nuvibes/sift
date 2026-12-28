<script lang="ts">
	/* A setting that holds a folder, chosen by pointing at it rather than typed. */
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
		title: (name: string) => `Choose the ${name.toLowerCase()}`,
		help: 'Press the folder you want, or open one to choose a folder inside.',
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
	<span class="chosen">
		<bdi>
			{#if value}<PathText path={value} />{:else}{empty}{/if}
		</bdi>
	</span>
	{#if value && reset}
		<Button tone="ghost" onclick={() => onchange('')}>{reset}</Button>
	{/if}
	<Button tone="secondary" icon="folder" onclick={() => void sheet?.show()}>{COPY.choose}</Button>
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
	/* A long folder loses its start, so its own name stays in sight. */
	.chosen {
		flex: 1 1 0;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--sift-ink-2);
		font: var(--text-body);
		direction: rtl;
		text-align: start;
	}

	/* On a phone the press stands beside the folder, at the row's start. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.chosen {
			flex: 0 1 auto;
		}
	}
</style>

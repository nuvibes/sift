<script lang="ts">
	import { withinSentence } from '$lib/shell/within-sentence';
	import Button from '$lib/components/common/Button.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import PathText from '$lib/components/PathText.svelte';
	import FolderSheet from '$lib/library/FolderSheet.svelte';
	import type { Scope } from '$lib/library/picker.svelte';
	import type { SettingEntry } from '$lib/settings-ui/settings';

	interface Props {
		entry: SettingEntry;
		value: string;
		empty: string;
		reset?: string;
		title?: string;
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
		onchange(path);
	}}
/>

<style>
	.choice {
		display: flex;
		flex: 1;
		flex-wrap: wrap;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.chosen {
		min-inline-size: 0;
		overflow-wrap: anywhere;
		color: var(--sift-ink-2);
		font: var(--text-body);
	}
</style>

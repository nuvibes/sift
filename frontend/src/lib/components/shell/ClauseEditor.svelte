<script lang="ts">
	/* NOT ON THE GALLERY: the filters bar's own editor for one typed filter, made of the shared panel, chooser and box. */

	import Button from '$lib/components/common/Button.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import type { Rule } from '$lib/search/search.svelte';

	interface Props {
		rule: Rule;
		onapply: () => void;
	}

	let { rule = $bindable(), onapply }: Props = $props();

	const MATCHES = [
		{ value: 'any', label: 'any of' },
		{ value: 'all', label: 'all of' },
		{ value: 'none', label: 'none of' },
		{ value: 'present', label: 'has any' },
		{ value: 'empty', label: 'has none' }
	];
</script>

<Panel corner="md" elevated="low" label="Edit this filter">
	<div class="editor">
		<label>
			<span>Match</span>
			<Select
				value={rule.how}
				options={MATCHES}
				label="How this filter matches"
				onValueChange={(next) => (rule.how = next)}
			/>
		</label>
		{#if rule.how !== 'present' && rule.how !== 'empty'}
			<label>
				<span>Values</span>
				<TextInput bind:value={rule.values} placeholder="beach, sunset" />
			</label>
		{/if}
		<Button tone="primary" onclick={onapply}>Apply</Button>
	</div>
</Panel>

<style>
	.editor {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-end;
		gap: var(--space-3);
	}

	.editor label {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		color: var(--sift-ink-3);
		font: var(--text-label);
	}
</style>

<script lang="ts">
	/* NOT ON THE GALLERY: the filters bar's own editor for one typed filter, made of the shared
	   panel, chooser and box. */

	/* One typed filter, edited where its chip stands: how it matches, and the values it names. */
	import { Button, Panel, Select, TextInput } from '$lib/components/common';
	import type { Rule } from '$lib/search/search.svelte';

	interface Props {
		rule: Rule;
		onapply: () => void;
	}

	let { rule = $bindable(), onapply }: Props = $props();

	/* Offered only for a clause `rowFor` can write back unchanged. The ways a filter can match, in
	   the query language's own values (`ruleText` spells a rule). */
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
	/* Wraps on a phone, where one line would squeeze the match's words away. */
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

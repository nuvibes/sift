<script lang="ts">
	import Chip from '$lib/components/common/Chip.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import { onEnter } from '$lib/components/common/enter-presses';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { api, ApiError } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { COPY as BLOCK } from './NamingTemplate.search';

	const COPY = BLOCK.field;

	interface Props {
		value: string | null;
		shipped?: string;
		site?: string | null;
		words: string[];
		tokens: Record<string, string>;
		scope?: string | null;
		label?: string;
		help?: string;
		onsave: (next: string | null) => void;
	}

	let {
		value,
		shipped = '',
		site = null,
		words,
		tokens,
		scope = null,
		label = BLOCK.name,
		help = '',
		onsave
	}: Props = $props();

	const PRESETS: { label: string; template: string }[] = [
		{ label: 'Creator - name', template: '{creator} - {name}' },
		{ label: 'Site - name', template: '{site} - {name}' },
		{ label: 'Date - name', template: '{date} - {name}' },
		{ label: 'Creator - date - name', template: '{creator} - {date} - {name}' }
	];

	const SIFTS_NAME = '__sifts_name__';
	const KEEP = '__keep__';
	const OWN_RULE = '__own_rule__';

	const SEPARATOR = ' - ';
	const ENDS_IN_A_WORD = /[\p{L}\p{N}\}]$/u;
	const STARTS_WITH_A_WORD = /^[\p{L}\p{N}\{]/u;

	let box = $state<HTMLInputElement | null>(null);
	let typed = $state('');
	let example = $state('');
	let problem = $state<string | null>(null);

	$effect(() => {
		typed = value ?? '';
	});

	const keeps = $derived(value === '' || (value === null && shipped === ''));

	const effective = $derived(typed.trim() !== '' ? typed : value === '' ? '' : shipped);

	$effect(() => {
		void preview(effective);
	});

	const offered = $derived(words.filter((word) => word in tokens));

	const presets = $derived(
		PRESETS.filter((preset) =>
			[...preset.template.matchAll(/\{(\w+)\}/g)].every((found) => offered.includes(found[1]))
		)
	);

	const chosenPreset = $derived.by(() => {
		if (value === null && shipped) return SIFTS_NAME;
		if (keeps) return KEEP;
		return presets.some((preset) => preset.template === value) ? (value ?? OWN_RULE) : OWN_RULE;
	});

	const presetChoices = $derived([
		...(shipped ? [{ value: SIFTS_NAME, label: COPY.siftsName }] : []),
		{ value: KEEP, label: COPY.keep },
		...presets.map((preset) => ({ value: preset.template, label: preset.label })),
		...(chosenPreset === OWN_RULE ? [{ value: OWN_RULE, label: COPY.ownRule, disabled: true }] : [])
	]);

	function choosePreset(chosen: string) {
		if (chosen === OWN_RULE) return;
		if (chosen === SIFTS_NAME) usePreset(null);
		else if (chosen === KEEP) usePreset('');
		else usePreset(chosen);
	}

	const standing = $derived.by(() => {
		if (help) return help;
		const name = site ?? '';
		if (value === null) return shipped ? COPY.shippedRule(name, shipped) : COPY.shippedKeep(name);
		if (value === '') return COPY.chosenKeep(name);
		return shipped ? COPY.typedRule(shipped) : COPY.typedKeep(name);
	});

	let asked = 0;

	async function preview(template: string) {
		const mine = ++asked;
		try {
			const shown = await api.post('/site-options/preview', {
				body: { naming: template, scope }
			});
			if (mine !== asked) return;
			example = shown.example;
			problem = null;
		} catch (error) {
			if (mine !== asked) return;
			problem = error instanceof ApiError ? (error.detail ?? error.message) : null;
		}
	}

	function usePreset(template: string | null) {
		typed = template ?? '';
		onsave(template);
	}

	function settle() {
		const next = typed.trim() === '' ? (value === '' ? '' : null) : typed;
		if (next !== value) onsave(next);
	}

	function insert(token: string) {
		const field = box;
		const at = field?.selectionStart ?? typed.length;
		const to = field?.selectionEnd ?? at;
		const before = typed.slice(0, at);
		const after = typed.slice(to);
		const lead = ENDS_IN_A_WORD.test(before) ? SEPARATOR : '';
		const word = `{${token}}`;
		const tail = STARTS_WITH_A_WORD.test(after) ? SEPARATOR : '';
		typed = before + lead + word + tail + after;
		onsave(typed);
		const caret = at + lead.length + word.length;
		queueMicrotask(() => {
			field?.focus();
			field?.setSelectionRange(caret, caret);
		});
	}
</script>

<LabelledRow label={COPY.presets} help={COPY.presetsHelp}>
	<Select
		label={site ? COPY.presetsFor(site) : COPY.presets}
		value={chosenPreset}
		options={presetChoices}
		onValueChange={choosePreset}
	/>
</LabelledRow>

<LabelledRow {label} help={standing}>
	<TextInput
		bind:element={box}
		bind:value={typed}
		aria-label={label}
		placeholder={keeps ? COPY.keep : shipped}
		spellcheck="false"
		onblur={settle}
		onkeydown={onEnter(settle)}
	/>
</LabelledRow>

{#if offered.length > 0}
	<Fold summary={COPY.tokensFold(offered.length)}>
		<p class="tokens-help">{site ? COPY.tokensFor(site) : COPY.tokens}</p>
		<dl class="tokens">
			{#each offered as token (token)}
				<dt>
					<Chip size="sm" shape="square" tone="neutral" onselect={() => insert(token)}>
						<span class="token">{'{' + token + '}'}</span>
					</Chip>
				</dt>
				<dd>{tokens[token]}</dd>
			{/each}
		</dl>
	</Fold>
{/if}

{#if problem}
	<p class="example" role="alert">{problem}</p>
{:else}
	<p class="example" role="status">
		{#if example}
			{COPY.wouldBe} <strong>{example}</strong>
		{:else}
			{COPY.keeps}
		{/if}
	</p>
{/if}

<style>
	.tokens-help {
		margin: 0 0 var(--space-2);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.tokens {
		display: grid;
		grid-template-columns: auto 1fr;
		gap: var(--space-2) var(--space-3);
		align-items: baseline;
		max-inline-size: var(--reading-measure);
		margin: 0 0 var(--space-3);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	dt {
		margin: 0;
	}

	dd {
		margin: 0;
	}

	.token {
		font: var(--text-data);
	}

	.example {
		margin: 0 0 var(--space-4);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}
</style>

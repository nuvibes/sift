<script lang="ts">
	import { withinSentence } from '$lib/shell/within-sentence';
	import { tick, untrack, type Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import EditMarks from '$lib/components/common/EditMarks.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import FieldEditor from '$lib/components/record/FieldEditor.svelte';
	import RecordValue from '$lib/components/record/RecordValue.svelte';
	import {
		appliesToKind,
		fields,
		filledIn,
		inGroup,
		linkFor,
		saveProblem,
		type FieldDescription,
		type FieldGroup,
		type RecordSubject
	} from '$lib/entity/records.svelte';

	interface Props {
		subject: RecordSubject;
		values: Record<string, unknown>;
		editing?: boolean;
		onsave?: (draft: Record<string, unknown>) => Promise<void>;
		oncancel?: () => void;
		label: string;
		formId?: string;
		onlyFilled?: boolean;
		group?: FieldGroup;
		onadd?: (key: string) => void;
		focusField?: string | null;
		mediaType?: string | null;
		under?: Snippet<[FieldDescription]>;
	}

	let {
		subject,
		values,
		editing = false,
		onsave,
		oncancel,
		label,
		formId,
		onlyFilled = false,
		group,
		onadd,
		focusField = null,
		mediaType = null,
		under
	}: Props = $props();

	const uid = $props.id();

	const all = $derived(
		fields
			.drawn(subject)
			.filter((one) => group === undefined || inGroup(one, group))
			.filter((one) => appliesToKind(one, mediaType))
			.filter((one) => !onlyFilled || editing || filledIn(values[one.key]))
	);

	const adds = $derived(
		phoneWidth.yes && onadd && !editing
			? all.filter((one) => one.editable && !filledIn(values[one.key]))
			: []
	);
	const facts = $derived(all.filter((one) => !adds.includes(one)));

	const SAID: Record<string, string> = {
		title: 'a title',
		site_code: 'a Site code',
		release_date: 'a release date',
		production_date: 'the date it was shot on',
		download_url: 'where it was downloaded from'
	};
	const addSaid = (one: FieldDescription) => `Add ${SAID[one.key] ?? withinSentence(one.label)}`;

	const WIDE = ['paragraph', 'names', 'links', 'tags', 'accounts', 'sources'];
	const shown = $derived(facts.filter((one) => !WIDE.includes(one.kind)));

	const wide = $derived(
		facts
			.filter((one) => WIDE.includes(one.kind))
			.toSorted((a, b) => Number(a.kind === 'paragraph') - Number(b.kind === 'paragraph'))
	);

	let busy = $state(false);
	let problem = $state<string | undefined>();

	let draft = $state<Record<string, unknown>>({});
	let open = false;
	$effect(() => {
		if (editing && !open) {
			open = true;
			draft = untrack(() => ({ ...values }));
			problem = undefined;
		} else if (!editing) {
			open = false;
		}
	});

	let focused = false;
	$effect(() => {
		if (!editing) {
			focused = false;
			return;
		}
		if (focused) return;
		focused = true;
		const key = untrack(() => focusField);
		if (!key) return;
		const box = document.getElementById(`${uid}-${key}-box`);
		if (box instanceof HTMLElement) box.focus();
	});

	function cleaned(held: Record<string, unknown>): Record<string, unknown> {
		const out: Record<string, unknown> = { ...held };
		for (const one of all) {
			if (one.kind !== 'names' && one.kind !== 'links') continue;
			if (!(one.key in out)) continue;
			const list = Array.isArray(out[one.key]) ? (out[one.key] as unknown[]) : [];
			out[one.key] = list.map((entry) => String(entry ?? '').trim()).filter(Boolean);
		}
		return out;
	}

	let alone = $state<string | null>(null);
	let aloneValue = $state<unknown>(null);

	function add(key: string) {
		if (onsave) void openAlone(key);
		else onadd?.(key);
	}

	async function openAlone(key: string) {
		alone = key;
		aloneValue = values[key] ?? null;
		problem = undefined;
		await tick();
		const box = document.getElementById(`${uid}-${key}-box`);
		if (box instanceof HTMLElement) box.focus();
	}

	function closeAlone() {
		alone = null;
		problem = undefined;
	}

	async function keepAlone() {
		if (busy || !onsave || alone === null) return;
		busy = true;
		problem = undefined;
		try {
			await onsave(cleaned({ [alone]: $state.snapshot(aloneValue) }));
			alone = null;
		} catch (failure) {
			problem = saveProblem(failure);
		} finally {
			busy = false;
		}
	}

	function aloneKeys(event: KeyboardEvent, one: FieldDescription) {
		if (event.key === 'Escape') {
			event.preventDefault();
			event.stopPropagation();
			closeAlone();
		} else if (event.key === 'Enter' && !WIDE.includes(one.kind)) {
			event.preventDefault();
			void keepAlone();
		}
	}

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (busy || !onsave || !editing) return;
		busy = true;
		problem = undefined;
		try {
			await onsave(cleaned($state.snapshot(draft)));
		} catch (failure) {
			problem = saveProblem(failure);
		} finally {
			busy = false;
		}
	}
</script>

{#snippet cell(one: FieldDescription)}
	{#if editing && one.editable}
		<FieldEditor
			field={one}
			id="{uid}-{one.key}-box"
			value={draft[one.key]}
			onchange={(next) => (draft[one.key] = next)}
		/>
	{:else if !editing && alone === one.key}
		<!-- svelte-ignore a11y_no_static_element_interactions: the keys are the box's own, caught on the way out -->
		<div class="alone" onkeydown={(event) => aloneKeys(event, one)}>
			<EditMarks
				wide={WIDE.includes(one.kind)}
				{busy}
				oncancel={closeAlone}
				onkeep={() => void keepAlone()}
				cancelLabel="Keep what was in {one.label}"
				keepLabel="Save {one.label}"
			>
				<FieldEditor
					field={one}
					id="{uid}-{one.key}-box"
					value={aloneValue}
					onchange={(next) => (aloneValue = next)}
				/>
			</EditMarks>
		</div>
	{:else if onadd && one.editable && !filledIn(values[one.key])}
		<Button tone="link" aria-label="Add {one.label}" onclick={() => add(one.key)}>Add</Button>
	{:else}
		<RecordValue
			kind={one.kind}
			value={editing ? draft[one.key] : values[one.key]}
			link={linkFor(one, editing ? draft : values)}
			copyable={!editing}
		/>
	{/if}
{/snippet}

{#if all.length > 0}
	<form id={formId} onsubmit={save} aria-label={editing ? `Editing ${label}` : label}>
		<dl class="record">
			{#each shown as one (one.key)}
				<div class="fact">
					<dt id="{uid}-{one.key}">
						<label for={editing && one.editable ? `${uid}-${one.key}-box` : undefined}>
							{one.label}
						</label>
					</dt>
					<dd>
						{@render cell(one)}{#if under && !editing}{@render under(one)}{/if}
					</dd>
				</div>
			{/each}
		</dl>

		{#if wide.length > 0}
			<dl class="wide">
				{#each wide as one (one.key)}
					<div class="fact">
						<dt id="{uid}-{one.key}">
							<label for={editing && one.editable ? `${uid}-${one.key}-box` : undefined}>
								{one.label}
							</label>
						</dt>
						<dd>
							{@render cell(one)}{#if under && !editing}{@render under(one)}{/if}
						</dd>
					</div>
				{/each}
			</dl>
		{/if}

		{#if adds.length > 0}
			<ul class="adds">
				{#each adds as one (one.key)}
					<li>
						{#if alone === one.key}
							<label for="{uid}-{one.key}-box">{one.label}</label>
							{@render cell(one)}
						{:else}
							<Button tone="ghost" icon="add" full onclick={() => add(one.key)}>
								{addSaid(one)}
							</Button>
						{/if}
						{@render under?.(one)}
					</li>
				{/each}
			</ul>
		{/if}

		{#if editing || alone !== null}<Problem message={problem} />{/if}
	</form>
{/if}

<style>
	.record {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr));
		gap: var(--space-4) var(--space-6);
		margin: 0;
	}

	.fact {
		min-inline-size: 0;
	}

	dt {
		font: var(--text-label);
		color: var(--sift-ink-3);
		margin-block-end: var(--space-1);
	}

	dt label {
		font: inherit;
		color: inherit;
	}

	dd {
		margin: 0;
		min-inline-size: 0;
		min-block-size: var(--control-height);
		display: grid;
		align-content: center;
	}

	dd > :global(.link) {
		justify-self: start;
	}

	dd :global(.copyable) {
		justify-self: start;
		position: relative;
		inset-inline-start: calc(-1 * var(--space-1));
	}

	.alone {
		min-inline-size: 0;
	}

	.adds {
		margin: var(--space-3) 0 0;
		padding: 0;
		list-style: none;
	}

	.adds li > :global(button) {
		justify-content: flex-start;
		padding-inline: 0;
	}

	.adds label {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.wide {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr));
		gap: var(--space-4) var(--space-6);
		margin: var(--space-4) 0 0;
		align-items: end;
	}

	.wide dd {
		min-block-size: 0;
		display: block;
	}

	.wide dd :global(textarea),
	.wide dd :global(input) {
		inline-size: 100%;
		box-sizing: border-box;
	}
</style>

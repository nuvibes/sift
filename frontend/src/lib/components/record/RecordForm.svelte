<script lang="ts">
	import { tick, untrack } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import FieldEditor from '$lib/components/record/FieldEditor.svelte';
	import RecordValue from '$lib/components/record/RecordValue.svelte';
	import {
		fields,
		linkFor,
		refusedField,
		saveProblem,
		type FieldDescription,
		type RecordSubject
	} from '$lib/entity/records.svelte';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		subject: RecordSubject;
		values: Record<string, unknown>;
		onsave: (draft: Record<string, unknown>) => Promise<void>;
		oncancel: () => void;
		label: string;
		formId?: string;
	}

	let { subject, values, onsave, oncancel, label, formId }: Props = $props();

	const uid = $props.id();

	const shown = $derived(fields.drawn(subject));

	let draft = $state<Record<string, unknown>>(untrack(() => ({ ...values })));

	let busy = $state(false);
	let problem = $state<string | undefined>();
	let problemAt = $state<string | undefined>();
	let said = $state<HTMLElement | null>(null);

	async function save(event: SubmitEvent) {
		event.preventDefault();
		if (busy) return;
		busy = true;
		problem = undefined;
		problemAt = undefined;
		try {
			await onsave(cleaned($state.snapshot(draft)));
		} catch (failure) {
			problem = saveProblem(failure);
			const at = refusedField(failure);
			problemAt = at && shown.some((one) => one.key === at) ? at : undefined;
			await tick();
			said?.scrollIntoView?.({ block: 'nearest' });
		} finally {
			busy = false;
		}
	}

	function cleaned(held: Record<string, unknown>): Record<string, unknown> {
		const out: Record<string, unknown> = { ...held };
		for (const one of shown) {
			if (!isList(one)) continue;
			const list = Array.isArray(out[one.key]) ? (out[one.key] as unknown[]) : [];
			out[one.key] = list.map((entry) => asText(entry).trim()).filter(Boolean);
		}
		return out;
	}

	function isList(one: FieldDescription): boolean {
		return one.kind === 'names' || one.kind === 'links';
	}

	function asText(one: unknown): string {
		if (typeof one === 'string') return one;
		const held = one as { url?: string; alias?: string; name?: string };
		return held.url ?? held.alias ?? held.name ?? String(one);
	}
</script>

<form id={formId} class="form" onsubmit={save} aria-label={label}>
	<div class="fields">
		{#each shown as one (one.key)}
			<div class="field">
				{#if !one.editable}
					<span class="label">{one.label}</span>
					<div class="fixed">
						<RecordValue kind={one.kind} value={draft[one.key]} link={linkFor(one, draft)} />
					</div>
				{:else if one.kind === 'tags'}
					<span class="label" id="{uid}-{one.key}">{one.label}</span>
					<div class="tags" role="group" aria-labelledby="{uid}-{one.key}">
						<FieldEditor
							field={one}
							value={draft[one.key]}
							onchange={(next) => (draft[one.key] = next)}
						/>
					</div>
					{#if one.help}<p class="help">{one.help}</p>{/if}
				{:else}
					<Field label={one.label} help={one.help ?? undefined}>
						{#snippet control({ id, describedBy })}
							<FieldEditor
								field={one}
								{id}
								{describedBy}
								value={draft[one.key]}
								onchange={(next) => (draft[one.key] = next)}
								self={typeof values.name === 'string' ? values.name : undefined}
							/>
						{/snippet}
					</Field>
				{/if}
				{#if problemAt === one.key}
					<div bind:this={said}><Problem message={problem} /></div>
				{/if}
			</div>
		{/each}
	</div>

	{#if !problemAt}
		<div bind:this={said}><Problem message={problem} /></div>
	{/if}

	<div class="close">
		<Button type="button" onclick={oncancel} disabled={momentary(busy)}>Cancel</Button>
		<Button type="submit" tone="primary" icon="save" {busy}>Save</Button>
	</div>
</form>

<style>
	.form {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
	}

	.fields {
		display: flex;
		flex-direction: column;
		gap: var(--space-5);
	}

	.field {
		min-inline-size: 0;
	}

	.label {
		display: block;
		font: var(--text-label);
		color: var(--sift-ink-2);
		margin-block-end: var(--space-2);
	}

	.help {
		margin: var(--space-2) 0 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.fixed {
		padding-block: var(--space-2);
	}

	.tags {
		min-inline-size: 0;
	}

	.close {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-3);
		padding-block-start: var(--space-4);
		border-block-start: 1px solid var(--sift-line);
	}
</style>

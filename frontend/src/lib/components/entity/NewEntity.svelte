<script lang="ts">
	/* NOT ON THE GALLERY: it is a whole screen rather than a component (a page frame with the record form inside it), and its fields are fetched from the running install. */
	import Avatar from '$lib/components/common/Avatar.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ChooseFile from '$lib/components/common/ChooseFile.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import RecordForm from '$lib/components/record/RecordForm.svelte';
	import { ApiError } from '$lib/api/client';
	import { saveProblem, SaveRefused, type RecordSubject } from '$lib/entity/records.svelte';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		subject?: RecordSubject;
		noun: string;
		oncreate: (draft: Record<string, unknown>, cover: File | null) => Promise<void>;
		oncancel: () => void;
		crumbs: Crumb[];
		maxlength?: number;
		picture?: boolean;
	}

	let {
		subject,
		noun,
		oncreate,
		oncancel,
		crumbs,
		maxlength = 120,
		picture = true
	}: Props = $props();

	const uid = $props.id();
	const formId = `${uid}-new`;

	const heading = $derived(`New ${noun}`);

	let name = $state('');
	let busy = $state(false);
	let problem = $state<string | undefined>();

	let cover = $state<File | null>(null);

	let preview = $state<string | undefined>();

	function choose(file: File): void {
		if (preview) URL.revokeObjectURL(preview);
		cover = file;
		preview = URL.createObjectURL(file);
	}

	function unchoose(): void {
		if (preview) URL.revokeObjectURL(preview);
		cover = null;
		preview = undefined;
	}

	$effect(() => () => {
		if (preview) URL.revokeObjectURL(preview);
	});

	async function make(draft: Record<string, unknown>): Promise<void> {
		const typed = String(draft.name ?? '').trim();
		if (!typed) throw new SaveRefused(`Enter a name for the ${noun}.`);
		try {
			await oncreate({ ...draft, name: typed }, cover);
		} catch (failure) {
			if (failure instanceof ApiError && failure.status === 409 && !failure.said) {
				throw new SaveRefused(`You already have a ${noun} called "${typed}".`);
			}
			throw failure;
		}
	}

	async function makeNamed(event: SubmitEvent): Promise<void> {
		event.preventDefault();
		if (busy) return;
		busy = true;
		problem = undefined;
		try {
			await make({ name });
		} catch (failure) {
			problem = saveProblem(failure, `Sift couldn't save the ${noun}.`);
		} finally {
			busy = false;
		}
	}
</script>

<svelte:head><title>{heading}</title></svelte:head>

{#snippet titleRow()}
	<PageHeader title={heading} controls={ends} />
{/snippet}

{#snippet ends()}
	<Button type="button" onclick={() => oncancel()}>Cancel</Button>
	<Button type="submit" form={formId} icon="save" tone="primary">Save</Button>
{/snippet}

<PageFrame {crumbs} header={titleRow}>
	{#snippet children()}
		{#if picture}{@render cover_()}{/if}

		{#if subject}
			<RecordForm
				{subject}
				{formId}
				label={heading}
				values={{}}
				onsave={make}
				oncancel={() => oncancel()}
			/>
		{:else}
			<form id={formId} class="named" onsubmit={makeNamed} aria-label={heading}>
				<Field label="Name">
					{#snippet control({ id, describedBy })}
						<!-- svelte-ignore a11y_autofocus: this screen exists to be typed into -->
						<TextInput
							{id}
							bind:value={name}
							{maxlength}
							autocomplete="off"
							autofocus
							{describedBy}
						/>
					{/snippet}
				</Field>
				<Problem message={problem} />
				<div class="close">
					<Button type="button" onclick={() => oncancel()} disabled={momentary(busy)}>
						Cancel
					</Button>
					<Button type="submit" tone="primary" icon="save" {busy}>Save</Button>
				</div>
			</form>
		{/if}
	{/snippet}
</PageFrame>

{#snippet cover_()}
	<div class="picture">
		<div class="thumb">
			<Avatar src={preview} name={name || heading} shape="portrait" />
		</div>
		<div class="pick">
			<ChooseFile accept="image/*" icon="upload" onchoose={choose} label="Choose a picture">
				{preview ? 'Change the picture' : 'Choose a picture'}
			</ChooseFile>
			{#if preview}
				<Button type="button" tone="ghost" icon="close" onclick={unchoose}>Remove</Button>
			{/if}
		</div>
	</div>
{/snippet}

<style>
	.named {
		display: flex;
		flex-direction: column;
		gap: var(--space-6);
	}

	.close {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-3);
		padding-block-start: var(--space-4);
		border-block-start: 1px solid var(--sift-line);
	}

	.picture {
		display: flex;
		align-items: center;
		gap: var(--space-4);
		margin-block-end: var(--space-6);
	}

	.thumb {
		flex: none;
		inline-size: var(--space-16);
		border-radius: var(--radius-md);
		overflow: hidden;
	}

	.pick {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}
</style>

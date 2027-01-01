<script lang="ts">
	import { goto } from '$app/navigation';
	import Button from '$lib/components/common/Button.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { ApiError } from '$lib/api/client';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { onRecord } from '$lib/shell/when';
	import NamesakeDialog from '$lib/components/faces/NamesakeDialog.svelte';
	import { NamesakeQuestion } from '$lib/people/namesakes.svelte';
	import {
		removeWaitingFingerprints,
		waitingFingerprints,
		type WaitingFingerprints
	} from '$lib/people/fingerprint-offers';
	import SettingGroup from './SettingGroup.svelte';
	import { COPY } from './Faces.search';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		enabled: boolean;
		read: number;
		onchanged: () => void;
		onread?: (answer: WaitingFingerprints | null) => void;
	}

	let { enabled, read, onchanged, onread }: Props = $props();

	let held = $state<WaitingFingerprints['items']>([]);
	let lookingFor = $state('');
	const shown = $derived.by(() => {
		const needle = lookingFor.trim().toLowerCase();
		return needle ? held.filter((one) => one.name.toLowerCase().includes(needle)) : held;
	});
	const steps = new FirstFew(() => shown.length);
	let busy = $state<string | null>(null);
	let removing = $state<{ id: string; name: string } | null>(null);
	let removeOpen = $state(false);
	const namesakes = new NamesakeQuestion();

	async function readHeld() {
		try {
			const answer = await waitingFingerprints();
			held = answer.items;
			onread?.(answer);
		} catch {
			held = [];
			onread?.(null);
		}
	}

	$effect(() => {
		void read;
		void readHeld();
	});

	async function create(entryId: string, name: string) {
		if (busy) return;
		busy = entryId;
		try {
			const person = await namesakes.create(entryId, name);
			if (!person) return;
			toasts.show(
				person.joined ? COPY.waiting.joined(person.name) : COPY.waiting.created(person.name),
				{
					tone: 'success',
					action: { label: COPY.waiting.open, run: () => void goto(`/people/${person.id}`) }
				}
			);
			await readHeld();
			onchanged();
		} catch (error) {
			toasts.show((error instanceof ApiError && error.detail) || COPY.waiting.couldNotCreate, {
				tone: 'error'
			});
		} finally {
			busy = null;
		}
	}

	async function remove(entryId: string) {
		busy = entryId;
		try {
			await removeWaitingFingerprints(entryId);
			await readHeld();
		} catch {
			toasts.show(COPY.waiting.couldNotRemove, { tone: 'error' });
		} finally {
			busy = null;
		}
	}
</script>

<SettingGroup id="faces.waiting" heading={COPY.lists.waiting.name} help={COPY.lists.waiting.help}>
	{#if held.length === 0}
		<Empty scope="block">{COPY.waiting.none}</Empty>
	{:else}
		{@render list()}
	{/if}
</SettingGroup>

{#snippet list()}
	<div class="stack">
		<NarrowBox label={COPY.waiting.search} bind:value={lookingFor} oninput={() => steps.fewer()} />
		{#if shown.length === 0}
			<Empty scope="block">{COPY.waiting.noMatch(lookingFor.trim())}</Empty>
		{:else}
			<p class="count">{COPY.waiting.count(shown.length)}</p>
			<ul class="held">
				{#each steps.of(shown) as entry (entry.entry_id)}
					<li>
						<span class="entry">
							<span class="who">{entry.name}</span>
							<span class="line">
								{COPY.waiting.faces(entry.faces, entry.confirmed)} &middot; {COPY.waiting.from(
									entry.source,
									onRecord(entry.added_at / 1000, { inline: true })
								)}
							</span>
						</span>
						<span class="presses">
							<Button
								tone="ghost"
								disabled={momentary(busy !== null)}
								onclick={() => {
									removing = { id: entry.entry_id, name: entry.name };
									removeOpen = true;
								}}
							>
								{COPY.waiting.remove}
							</Button>
							<Hint onlyWhy heading={COPY.waiting.create} sentence={enabled ? '' : GREYED.facesOff}>
								<Button
									busy={busy === entry.entry_id}
									disabled={busy !== null || !enabled}
									onclick={() => void create(entry.entry_id, entry.name)}
								>
									{COPY.waiting.create}
								</Button>
							</Hint>
						</span>
					</li>
				{/each}
			</ul>
			<ShowMore of={steps} noun={COPY.lists.noun} />
		{/if}
	</div>
{/snippet}

<ConfirmDialog
	bind:open={removeOpen}
	destructive
	title={COPY.waiting.removeTitle(removing?.name ?? '')}
	consequence={COPY.waiting.removeConsequence}
	confirmLabel={COPY.waiting.remove}
	onconfirm={() => {
		if (removing) void remove(removing.id);
	}}
/>

<NamesakeDialog question={namesakes} />

<style>
	.stack {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.count {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.held {
		margin: 0;
		padding: var(--space-1) 0;
		list-style: none;
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.held li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-3);
	}

	.entry {
		display: flex;
		flex-direction: column;
		flex: 1 1 14rem;
		min-inline-size: 0;
	}

	.who {
		color: var(--sift-ink);
	}

	.line {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.presses {
		display: flex;
		gap: var(--space-2);
		flex-shrink: 0;
		margin-inline-start: auto;
	}
</style>

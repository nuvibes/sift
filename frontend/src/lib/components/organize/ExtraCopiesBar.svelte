<script lang="ts">
	/* Removing extra copies by themselves: off until somebody turns it on here, and a confirm
	 * naming the count before every change into a mode, since each starts a pass. */
	import { ConfirmDialog, FirstFew, Hint, Problem, Select, ShowMore } from '$lib/components/common';
	import PathText from '$lib/components/PathText.svelte';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import {
		ExtraCopies,
		askConsequence,
		askLabel,
		askMore,
		askTitle,
		lastPassSaid,
		stayedFor,
		type ExtraCopiesCount,
		type Mode
	} from '$lib/organize/extra-copies.svelte';

	const copies = new ExtraCopies();
	void copies.load();
	/* A task removing copies changes the library: what it did is read again then. */
	whenChanged(libraryChanges, () => void copies.load());

	/* What the control shows: the saved mode, or the one being asked about. */
	let shown = $state<Mode>('off');
	$effect(() => {
		shown = copies.view?.mode ?? 'off';
	});

	let asking = $state<Mode | null>(null);
	let counting = $state<ExtraCopiesCount | null>(null);
	let askOpen = $state(false);

	const options = $derived(
		(copies.view?.choices ?? []).map((one) => ({ value: one.key, label: one.label }))
	);

	async function choose(next: string): Promise<void> {
		const mode = next as Mode;
		const now = copies.view?.mode ?? 'off';
		if (mode === now) return;
		shown = mode;
		if (mode === 'off') {
			await copies.choose('off');
			return;
		}
		const count = await copies.count();
		if (count === null) {
			shown = now;
			return;
		}
		counting = count;
		asking = mode;
		askOpen = true;
	}

	async function confirm(): Promise<void> {
		if (asking) await copies.choose(asking);
	}

	/* Closed without the press: the control goes back to what is saved. */
	$effect(() => {
		if (!askOpen && asking) {
			asking = null;
			shown = copies.view?.mode ?? 'off';
		}
	});

	/* The copies left, a few at a time, the next page read from the server when a step needs it. */
	const total = $derived(copies.view?.left_total ?? 0);
	const steps = new FirstFew(() => total, {
		held: () => copies.left.length,
		fetch: (wanted) => copies.more(wanted)
	});

	const said = $derived(copies.view ? lastPassSaid(copies.view) : '');
</script>

{#if copies.view}
	<div class="extra">
		<Problem message={copies.problem} />
		<div class="dial">
			<span class="dial-label">Remove extra copies</span>
			<Hint
				heading="Remove extra copies automatically"
				sentence="Automatically remove newer copies when you have the same file more than once on the same disk."
			>
				<Select
					value={shown}
					{options}
					label="Remove extra copies automatically"
					disabled={copies.busy || options.length === 0}
					onValueChange={(one) => void choose(one)}
				/>
			</Hint>
		</div>
		{#if said}
			<p class="last">{said}</p>
		{/if}
		{#if total > 0}
			<ul class="left">
				{#each steps.of(copies.left) as one (one.location_id)}
					<li>
						<!-- No path where its library is gone: the reason still says why it stayed. -->
						<PathText path={one.path ?? 'A library folder you removed'} />
						<span class="why">{stayedFor(one.reason)}</span>
					</li>
				{/each}
			</ul>
			<ShowMore of={steps} noun="copies that stayed" />
		{/if}
	</div>
{/if}

<ConfirmDialog
	bind:open={askOpen}
	title={asking ? askTitle(asking) : ''}
	consequence={asking && counting ? askConsequence(asking, counting) : ''}
	more={asking ? askMore(asking) : undefined}
	confirmLabel={asking ? askLabel(asking) : ''}
	destructive={asking === 'disk'}
	onconfirm={() => void confirm()}
/>

<style>
	.extra {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-end: var(--space-3);
	}

	.dial {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.dial-label {
		font: var(--text-body);
		color: var(--sift-ink-2);
		white-space: nowrap;
	}

	.last {
		margin: 0;
		color: var(--sift-ink-2);
	}

	.left {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.left li {
		display: flex;
		gap: var(--space-2);
		align-items: baseline;
		min-width: 0;
	}

	.why {
		flex: none;
		color: var(--sift-ink-2);
	}
</style>
